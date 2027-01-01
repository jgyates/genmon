#!/usr/bin/env python
# -------------------------------------------------------------------------------
#    FILE: kohler_rdc_capture.py
# PURPOSE: Kohler RDC2 capture files: the messages between the controller and
#          the Kohler cloud, with the private data replaced. Made by genmon
#          (the kohler_rdc_capture setting, CaptureRecorder) or from a
#          Wireshark capture (tests/sim/rdc_capture.py), and replayed by the
#          simulator (tests/sim/rdcsim.py) and the tests.
#
#          The format (JSON, one message a line):
#              {"Comment": "...", "Format": "kohler_rdc_capture", "Version": 1,
#               "Handshake": {"cloud_greeting": hex, "rdc_response": hex,
#                             "config": hex} or null,
#               "Messages": [[seconds, "rdc" | "cloud", hex], ...]}
#
#          "rdc_skipped" and "cloud_skipped" in place of the direction: bytes
#          that were not read as messages, passed on as they are. These and
#          messages of a layout genmon does not know yet (wire.MSG_OTHER, such
#          as commands from the Kohler app) are recorded only when the
#          session's handshake gave its private values, which are replaced in
#          them too.
#
#          Private data is replaced with made up values of the same length,
#          everywhere it appears: the device token and credential (from the
#          handshake) and the serial number, account id and controller id
#          texts. The controller's MAC address, its network addresses and the
#          number 0x05A1 (different on each controller, probably its serial
#          number) are replaced too. Other text values are kept: check a
#          capture before posting
#          it (readable_text lists them). The token and credential are found
#          by their place in the handshake: a handshake that is not laid out
#          as genmon knows it (wire.handshake_is_valid) is left out of the
#          capture ("Handshake": null), as its private values can not be found.
#
#  AUTHOR: Jason G Yates
#    DATE: 20-Dec-2026
#
# MODIFICATIONS:
# -------------------------------------------------------------------------------

import binascii
import datetime
import json
import os
import threading
import time
import zipfile
import zlib

from genmonlib import kohler_rdc_wire as wire

FORMAT = "kohler_rdc_capture"
VERSION = 1
FILE_PREFIX = "kohler_rdc_"
# Send Logs attaches the newest capture files as one zip of at most this size
# (the email is about a third larger, and some mail servers refuse 10 MB)
SUPPORT_ZIP_NAME = "kohler_rdc_captures.zip"
SKIPPED = "_skipped"  # added to the direction for bytes not read as messages
SUPPORT_ZIP_MAX_BYTES = 5 * 1024 * 1024

# text values that identify the generator or its owner
PRIVATE_TEXT_PARAMS = {
    0x058D: "serial number",
    0x05B1: "account id",
    0x0597: "controller id",
}
# number values that identify the controller: the fake value, and what it is
PRIVATE_NUMBER_PARAMS = {
    0x05A1: (bytes([0x12, 0x34, 0x56, 0x78]), "controller number"),
    0x0FAA: (bytes([0x00, 0x14, 0x6F, 0x12, 0x34, 0x56, 0, 0]), "MAC address"),
}
# the network addresses of the controller, its router and name servers and the
# cloud (or genmon), with the made up address for each (192.0.2.0/24 is
# reserved for examples). Replaced in these values only, not wherever the same
# 4 bytes appear: an address such as 1.1.1.1 is also part of other values.
ADDRESS_PARAMS = {
    0x0F3D: bytes([192, 0, 2, 10]),
    0x0F41: bytes([192, 0, 2, 1]),
    0x0F43: bytes([192, 0, 2, 2]),
    0x0F45: bytes([192, 0, 2, 3]),
    0x0FA0: bytes([192, 0, 2, 10]),
    0x0FA4: bytes([192, 0, 2, 1]),
    0x0FA6: bytes([192, 0, 2, 2]),
    0x0FA8: bytes([192, 0, 2, 3]),
    0x0FAE: bytes([192, 0, 2, 20]),
}
# a number is replaced everywhere it appears only if it has this many bytes
# that are not 0, so a small one does not change unrelated values
MIN_NUMBER_BYTES = 4
FAKE_TOKEN = bytes(range(0x11, 0x11 + wire.TOKEN_SIZE))
FAKE_CREDENTIAL = bytes(range(0x21, 0x21 + wire.CREDENTIAL_SIZE))


# ---------- fake_text -----------------------------------------------------------
# a made up value of the same length and form: digits 1234567890..., letters
# X, other characters (spaces, padding, dashes) kept
def fake_text(text):
    digits = "1234567890"
    out, count = [], 0
    for char in text:
        if char.isdigit():
            out.append(digits[count % len(digits)])
            count += 1
        elif char.isalpha():
            out.append("X")
        else:
            out.append(char)
    return "".join(out)


# ---------- handshake_layout_known ----------------------------------------------
# True if the greeting and the response are laid out as genmon knows them, so
# the token and credential can be found (and replaced)
def handshake_layout_known(handshake):
    return bool(handshake) and all(
        isinstance(handshake.get(k), (bytes, bytearray)) and wire.handshake_is_valid(handshake[k])
        for k in ("cloud_greeting", "rdc_response"))


# ---------- handshake_private_values --------------------------------------------
# the private byte strings of a handshake (dict of bytes): list of
# (original, fake, what)
def handshake_private_values(handshake):
    found = []
    if handshake:
        found.append((handshake["cloud_greeting"][:wire.TOKEN_SIZE], FAKE_TOKEN, "device token"))
        response = handshake["rdc_response"]
        found.append((response[:wire.TOKEN_SIZE], FAKE_TOKEN[::-1], "device token (response)"))
        start = wire.CREDENTIAL_OFFSET
        found.append((response[start:start + wire.CREDENTIAL_SIZE], FAKE_CREDENTIAL,
                      "device credential"))
    return found


# ---------- message_private_values ----------------------------------------------
# the private values in a message from the controller that are replaced
# everywhere they appear: list of (original, fake, what)
def message_private_values(message):
    found = []
    for record in message.records:
        raw = bytes(record.raw)
        if record.param_id in PRIVATE_TEXT_PARAMS:
            # by the bytes: a text of 4 or 8 characters is decoded as a number
            if all(byte == 0 or 32 <= byte < 127 for byte in raw):
                fake = fake_text(raw.decode("latin-1")).encode("latin-1")
                found.append((raw, fake, PRIVATE_TEXT_PARAMS[record.param_id]))
        elif record.param_id in PRIVATE_NUMBER_PARAMS:
            fake, what = PRIVATE_NUMBER_PARAMS[record.param_id]
            if len(raw) == len(fake) and sum(1 for byte in raw if byte) >= MIN_NUMBER_BYTES:
                size = 6 if record.param_id == 0x0FAA else len(raw)  # a MAC address is padded
                found.append((raw[:size], fake[:size], what))
    return found


# ---------- replace_numbers -----------------------------------------------------
# the frame of a message with the private numbers and network addresses in its
# records replaced (a value that is all zeros is not set, and kept)
def replace_numbers(frame, message):
    if message.kind == wire.MSG_TELEMETRY:
        before, after = 8, 2  # the record's header, and the padding
    elif message.kind == wire.MSG_WRITE:
        before, after = 6, 0
    else:
        return frame
    frame = bytearray(frame)
    offset = wire.HEADER_SIZE
    for record in message.records:
        start = offset + before
        end = start + len(record.raw)
        fake = ADDRESS_PARAMS.get(record.param_id)
        if fake is None:
            fake = PRIVATE_NUMBER_PARAMS.get(record.param_id, (None, None))[0]
        if fake is not None and len(fake) == len(record.raw) and any(record.raw):
            frame[start:end] = fake
        offset = end + after
    return bytes(frame)


# ---------- add_unique ----------------------------------------------------------
# a value that is all zeros is not private (an empty field): replacing it
# would change every run of zeros in the capture
def add_unique(replacements, found):
    for item in found:
        if any(item[0]) and item[0] != item[1] and item[0] not in [r[0] for r in replacements]:
            replacements.append(item)
    return replacements


# ---------- private_values ------------------------------------------------------
# the private byte strings in a capture (dict, frames as bytes): list of
# (original, fake, what)
def private_values(capture):
    found = handshake_private_values(capture.get("Handshake"))
    for _, direction, frame in capture["Messages"]:
        if direction == wire.FROM_RDC:
            found += message_private_values(wire.decode_message(frame, direction))
    return add_unique([], found)


# ---------- replace_private -----------------------------------------------------
def replace_private(data, replacements):
    for original, fake, _ in replacements:
        data = data.replace(original, fake)
    return data


# ---------- anonymize -----------------------------------------------------------
# replace the private values in the capture (in place); returns what was replaced
def anonymize(capture):
    replacements = private_values(capture)
    if capture.get("Handshake") and not handshake_layout_known(capture["Handshake"]):
        capture["Handshake"] = None  # its private values can not be found
    if capture.get("Handshake"):
        for key in capture["Handshake"]:
            capture["Handshake"][key] = replace_private(capture["Handshake"][key], replacements)
    messages = []
    for t, direction, frame in capture["Messages"]:
        if direction in (wire.FROM_RDC, wire.FROM_CLOUD):
            frame = replace_numbers(frame, wire.decode_message(frame, direction))
        messages.append([t, direction, replace_private(frame, replacements)])
    capture["Messages"] = messages

    # nothing private may be left
    for original, _, what in replacements:
        for _, _, frame in capture["Messages"]:
            if original in frame:
                raise RuntimeError("the %s is still in the capture" % what)
    return replacements


# ---------- readable_text -------------------------------------------------------
# the text values left in the capture, to check by hand: {param id: set of texts}
def readable_text(capture):
    texts = {}
    for _, direction, frame in capture["Messages"]:
        if direction not in (wire.FROM_RDC, wire.FROM_CLOUD):
            continue  # bytes not read as messages
        message = wire.decode_message(frame, direction)
        for record in message.records:
            if isinstance(record.value, str):
                texts.setdefault(record.param_id, set()).add(record.value)
    return texts


# ---------- to_json -------------------------------------------------------------
def to_json(capture):
    output = dict(capture)
    if capture.get("Handshake"):
        output["Handshake"] = {k: binascii.hexlify(v).decode()
                               for k, v in capture["Handshake"].items()}
    output["Messages"] = [[t, d, binascii.hexlify(frame).decode()]
                          for t, d, frame in capture["Messages"]]
    return output


# ---------- header_lines --------------------------------------------------------
# the start of a capture file, up to the first message
def header_lines(comment, handshake):
    output = {"Comment": comment, "Format": FORMAT, "Version": VERSION, "Handshake": None}
    if handshake:
        output["Handshake"] = {k: binascii.hexlify(v).decode() for k, v in handshake.items()}
    lines = ["{"]
    for key, value in output.items():
        lines.append(" %s: %s," % (json.dumps(key), json.dumps(value)))
    lines.append(' "Messages": [')
    return lines


FOOTER = "\n ]\n}\n"


# ---------- complete_capture ----------------------------------------------------
# the text of a capture file that was not closed (genmon stopped, the power
# failed or the file is still being recorded) made a complete capture: a
# message line left half written is cut and the footer added
def complete_capture(data):
    if data.endswith(b"}\n"):
        return data
    start = data.find(b'"Messages": [')
    if start < 0:
        return data
    start += len(b'"Messages": [')
    cut = data.rfind(b"]")
    cut = start if cut <= start else cut + 1
    return data[:cut] + FOOTER.encode()


# ---------- zip_capture_files ---------------------------------------------------
# writes the newest of the capture files (paths) to one zip at zip_path, as
# many as fit in max_bytes (the newest always). open_path: the file being
# recorded, read up to open_size (what was flushed). Returns zip_path, or None
# if there is no file. The zip is written under another name first, so an
# email still sending the zip before is not changed.
def zip_capture_files(paths, zip_path, max_bytes=SUPPORT_ZIP_MAX_BYTES,
                      open_path=None, open_size=None):
    chosen, total = [], 0
    for path in sorted(paths, reverse=True):
        try:
            with open(path, "rb") as f:
                data = f.read(open_size) if path == open_path else f.read()
        except OSError:
            continue  # removed as the oldest since listed
        data = complete_capture(data)
        size = len(zlib.compress(data))
        if chosen and total + size > max_bytes:
            break
        chosen.append((path, data))
        total += size
    if not chosen:
        return None
    temp_path = zip_path + ".tmp"
    with zipfile.ZipFile(temp_path, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for path, data in reversed(chosen):
            zip_file.writestr(os.path.basename(path), data)
    os.replace(temp_path, zip_path)
    return zip_path


# ---------- message_line --------------------------------------------------------
def message_line(seconds, direction, frame):
    return "  " + json.dumps([round(seconds, 3), direction, binascii.hexlify(frame).decode()])


# ---------- write_json ----------------------------------------------------------
# a capture (frames as bytes) to a file, one message a line
def write_json(capture, path):
    lines = header_lines(capture.get("Comment", ""), capture.get("Handshake"))
    messages = [message_line(t, d, frame) for t, d, frame in capture["Messages"]]
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n" + ",\n".join(messages) + FOOTER)


# ---------- CaptureRecorder class -----------------------------------------------
# Records the sessions genmon serves to capture files in folder, private
# data replaced as the messages arrive (the private texts are sent at the
# start of a session, before they could appear anywhere else). A file is
# written as it goes, so a capture survives a power failure; one left open is
# completed the next time genmon starts. A new file is started for each
# session and when a file reaches max_file_bytes; the oldest files are
# removed past max_files.
class CaptureRecorder(object):

    def __init__(self, folder, max_file_bytes=5 * 1024 * 1024, max_files=40,
                 flush_seconds=10, comment="", log=None):
        self.folder = folder
        self.max_file_bytes = max_file_bytes
        self.max_files = max_files
        self.flush_seconds = flush_seconds
        self.comment = comment
        self.log = log
        self.lock = threading.Lock()
        self.file = None
        self.path = None
        self.size = 0
        self.count = 0  # messages in the file
        self.start_time = None
        self.last_flush = 0
        self.replacements = []
        self.session_comment = ""
        self.messages = 0  # messages recorded since genmon started
        self.files = 0  # files started since genmon started
        self.session = 0  # the number of the session being recorded
        self.record_skipped = False  # the session's private values are known
        os.makedirs(folder, exist_ok=True)
        self.complete_open_files()

    # ---------- CaptureRecorder::Log -------------------------------------------
    def Log(self, text):
        if self.log is not None:
            self.log(text)

    # ---------- CaptureRecorder::capture_files ---------------------------------
    def capture_files(self):
        names = [n for n in os.listdir(self.folder)
                 if n.startswith(FILE_PREFIX) and n.endswith(".json")]
        return sorted(os.path.join(self.folder, n) for n in names)

    # ---------- CaptureRecorder::complete_open_files ---------------------------
    # files left open (genmon stopped or the power failed while recording)
    def complete_open_files(self):
        for path in self.capture_files():
            try:
                with open(path, "rb") as f:
                    f.seek(0, os.SEEK_END)
                    f.seek(max(0, f.tell() - len(FOOTER)))
                    end = f.read()
                if end.endswith(b"}\n"):
                    continue
                with open(path, "rb+") as f:
                    data = complete_capture(f.read())
                    f.seek(0)
                    f.write(data)
                    f.truncate()
                self.Log("Capture file completed: " + os.path.basename(path))
            except Exception as e1:
                self.Log("Error completing capture file %s: %s" % (path, str(e1)))

    # ---------- CaptureRecorder::start_session ---------------------------------
    # handshake: dict of bytes (cloud_greeting, rdc_response, config) or None.
    # Returns the session's number, for end_session.
    def start_session(self, handshake, comment=""):
        with self.lock:
            self.close_file()
            self.session += 1
            self.replacements = add_unique([], handshake_private_values(handshake))
            self.session_comment = comment
            safe, note = None, None
            # bytes not read as messages, and messages of an unknown layout,
            # could hold the device keys anywhere: recorded only if the
            # handshake tells what the keys are
            self.record_skipped = bool(handshake) and handshake_layout_known(handshake)
            if self.record_skipped:
                safe = {k: replace_private(v, self.replacements) for k, v in handshake.items()}
            elif handshake:
                note = "handshake not recorded (not laid out as genmon knows it)"
                self.Log("Capture: the handshake is not laid out as genmon knows it, so its "
                         "private values can not be found: it is not recorded")
            self.open_file(safe, note)
            return self.session

    # ---------- CaptureRecorder::add -------------------------------------------
    # a message of the session; message: frame decoded (or None)
    def add(self, direction, frame, message=None):
        with self.lock:
            if self.file is None:
                return
            if message is None:
                message = wire.decode_message(frame, direction)
            if message.kind == wire.MSG_OTHER and not self.record_skipped:
                return  # its layout is not known: like skipped bytes
            if direction == wire.FROM_RDC:
                add_unique(self.replacements, message_private_values(message))
            self.write_line(direction, replace_numbers(frame, message))

    # ---------- CaptureRecorder::add_skipped -----------------------------------
    # bytes from direction that were not read as messages (passed on as they
    # are), recorded as direction + "_skipped"
    def add_skipped(self, direction, data):
        with self.lock:
            if self.file is None or not data or not self.record_skipped:
                return
            self.write_line(direction + SKIPPED, data)

    # ---------- CaptureRecorder::write_line ------------------------------------
    # with the lock held
    def write_line(self, direction, frame):
        frame = replace_private(bytes(frame), self.replacements)
        for original, _, what in self.replacements:
            if original in frame:
                # can not happen (replaced above); never write it
                self.Log("Capture: the %s is in a message, not recorded" % what)
                return
        if self.size >= self.max_file_bytes:
            self.close_file()
            self.open_file(None)
        line = message_line(time.time() - self.start_time, direction, frame)
        self.file.write((",\n" if self.count else "\n") + line)
        self.size += len(line) + 2
        self.count += 1
        self.messages += 1
        if time.time() - self.last_flush >= self.flush_seconds:
            self.file.flush()
            self.last_flush = time.time()

    # ---------- CaptureRecorder::end_session -----------------------------------
    # session: the number start_session returned (a session that was replaced
    # by a newer one does not close the newer one's file); None for any
    def end_session(self, session=None):
        with self.lock:
            if session is None or session == self.session:
                self.close_file()

    # ---------- CaptureRecorder::open_file -------------------------------------
    # note: why a new session's file has no handshake
    def open_file(self, handshake, note=None):
        now = datetime.datetime.now()
        name = FILE_PREFIX + now.strftime("%Y%m%d_%H%M%S")
        path = os.path.join(self.folder, name + ".json")
        number = 1
        while os.path.exists(path):
            number += 1
            path = os.path.join(self.folder, "%s_%d.json" % (name, number))
        comment = "Recorded by genmon %s" % now.strftime("%Y-%m-%d %H:%M:%S")
        for text in (self.comment, self.session_comment):
            if text:
                comment += ", " + text
        if note:
            comment += ", " + note
        elif handshake is None:
            comment += ", continued (the handshake is in the file before)"
        self.file = open(path, "w")
        header = "\n".join(header_lines(comment, handshake))
        self.file.write(header)
        self.file.flush()
        self.path = path
        self.size = len(header)
        self.count = 0
        self.start_time = time.time()
        self.last_flush = self.start_time
        self.files += 1
        self.remove_old_files()

    # ---------- CaptureRecorder::close_file ------------------------------------
    def close_file(self):
        if self.file is None:
            return
        try:
            self.file.write(FOOTER)
            self.file.close()
        except Exception as e1:
            self.Log("Error closing capture file: " + str(e1))
        self.file = None

    # ---------- CaptureRecorder::remove_old_files ------------------------------
    def remove_old_files(self):
        files = self.capture_files()
        for path in files[:max(0, len(files) - self.max_files)]:
            try:
                os.remove(path)
            except OSError:
                pass

    # ---------- CaptureRecorder::zip_files -------------------------------------
    # the newest capture files as one zip at zip_path (Send Logs), the file
    # being recorded included up to now. Returns zip_path, or None if there is
    # no file.
    def zip_files(self, zip_path, max_bytes=SUPPORT_ZIP_MAX_BYTES):
        with self.lock:
            open_path, open_size = None, None
            if self.file is not None:
                self.file.flush()
                open_path = self.path
                open_size = os.path.getsize(open_path)
            paths = self.capture_files()
        # read and compressed without the lock, so recording goes on (the
        # file being recorded is only added to, after open_size)
        return zip_capture_files(paths, zip_path, max_bytes, open_path, open_size)

    # ---------- CaptureRecorder::close -----------------------------------------
    def close(self):
        self.end_session()
