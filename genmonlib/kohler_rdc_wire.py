#!/usr/bin/env python
# -------------------------------------------------------------------------------
#    FILE: kohler_rdc_wire.py
# PURPOSE: The wire format of the Kohler (Rehlko) RDC2 residential controller:
#          the messages it exchanges with the Kohler cloud on TCP port 5253.
#          Splits a TCP stream into messages, decodes them and builds them
#          (for the simulator, the tests and writing settings).
#
#          Nothing here touches the network: it only works on bytes.
#
#          Based on the protocol research by Andrew Shayes
#          (https://github.com/andrewroydshayes/rdc-protocol-research) and on
#          captures shared in https://github.com/jgyates/genmon/discussions/1161
#
#  AUTHOR: Jason G Yates
#    DATE: 20-Dec-2026
#
# MODIFICATIONS:
# -------------------------------------------------------------------------------

# The session (RDC connects to the cloud):
#
#   cloud -> RDC   greeting, 576 bytes: device token (8 bytes), four uint32
#                  (1, 0, 0, 1), zeros
#   RDC -> cloud   response, 576 bytes: device token (8), four uint32, the
#                  device credential (20 bytes at 0x40), capability blocks
#                  (the RDC streams to any server that sends the greeting it
#                  expects, so a captured greeting lets genmon stand in for
#                  the cloud)
#   cloud -> RDC   config message, 36 bytes
#   RDC -> cloud   telemetry messages from then on: an identity message, a dump
#                  of all values, then the values as they change
#   cloud -> RDC   writes (settings changed in the app), each answered by the
#                  RDC with an ack
#
# After the handshake every message, in both directions, starts with its total
# length (uint32). All numbers are little endian. The message types:
#
#   telemetry (RDC -> cloud)
#       [length:u32][version=2:u16][record count:u16][reserved:u32]
#       records: [param id:u16][tag:u16][value length:u32][value][pad=0:u16]
#   ack (RDC -> cloud), 14 bytes, answers a write
#       [length=14:u32][sequence:u16][status=1:u16][0:u16][result:i16][0:u16]
#       result: 0, or -1 if the controller refused the value (status is 1
#       then too; seen for an exercise mode the model does not have)
#   write (cloud -> RDC)
#       [length:u32][sequence:u16][version=2:u16][record count:u16][0:u16]
#       records: [param id:u16][value length:u32][value]   (no tag, no pad)
#       (the Rehlko cloud's sequence is always 0x00fe; the older Kohler
#       cloud numbers its writes)
#   config (cloud -> RDC), 36 bytes, sent once in the handshake
#       [length=36:u32][version=2:u16][8:u16][1:u32] six uint32 values
#   command (cloud -> RDC), 12 bytes, from the Kohler app (Rehlko cloud)
#       [length=12:u32][0x00fe:u16][command:u16][0:u16][argument:u16]
#       answered by the RDC with 8 bytes:
#       [length=8:u32][0x00fe:u16][result:i16]
#       result: 0, or -21 if refused (seen for a start exercise while the
#       engine was still stopping)
#       (see build_command; read as "other" messages)
#   other: any other message of up to OTHER_MAX_SIZE bytes, read by its
#       length and passed on, its layout not known yet (discussion #1161)
#
# Values: 4 bytes are int32, 8 bytes int64 (timestamps are .NET ticks, device
# local time), other lengths are text (not null terminated) or binary records.

import datetime
import struct

RDC_PORT = 5253
CLOUD_HOST = "devices.kohler.com"
# the cloud names a controller may use (Kohler's generator business is now
# Rehlko; newer firmware may use the second)
CLOUD_HOSTS = (CLOUD_HOST, "devices.rehlko.com")

HANDSHAKE_SIZE = 576  # greeting and response
CONFIG_SIZE = 36
ACK_SIZE = 14
HEADER_SIZE = 12
MIN_MESSAGE_SIZE = 8  # the controller's answer to a command from the app
# messages genmon does not know the layout of are read by their length up to
# this size; longer ones are skipped as bytes that are not a message (still
# counted and recorded). Kept small: when bytes are skipped, any four of them
# that make a length up to this size would be taken as a message.
OTHER_MAX_SIZE = 64
VERSION = 2
TAG_SCALAR = 0x00C0  # almost every record; 0x0000 in some session start records
ACK_OK = 1
RESULT_OK = 0  # the result in an ack or an answer to a command
# the largest message seen is 50140 bytes (the event log, param 0x2715)
MAX_MESSAGE_SIZE = 1024 * 1024

FROM_RDC = "rdc"  # messages the RDC sends (telemetry, acks)
FROM_CLOUD = "cloud"  # messages the cloud sends (config, writes)

MSG_TELEMETRY = "telemetry"
MSG_ACK = "ack"
MSG_WRITE = "write"
MSG_CONFIG = "config"
MSG_OTHER = "other"  # a message of a layout genmon does not know yet
MSG_UNKNOWN = "unknown"  # a message that could not be decoded

# handshake layout
TOKEN_SIZE = 8
CREDENTIAL_OFFSET = 0x40
CREDENTIAL_SIZE = 20
# eight 32 byte blocks starting with 1 (as captured; the research notes say
# 0x100, the capture has them at 0x148)
CAPABILITY_OFFSET = 0x148
CAPABILITY_BLOCK_SIZE = 32
CAPABILITY_BLOCKS = 8

# commands (see build_command)
COMMAND_SIZE = 12
COMMAND_MARKER = 0x00FE  # word 4 of every Rehlko cloud message, also writes
COMMAND_START_EXERCISE = 5
COMMAND_REPLY = struct.pack("<IHH", 8, COMMAND_MARKER, 0)
# the exercise types of COMMAND_START_EXERCISE, as sent by the Kohler app
EXERCISE_START_CODES = {
    "Loaded Full Speed": 0x11,
    "Unloaded Full Speed": 0x12,
    "Unloaded Cycle": 0x13,
    "Eco Exercise Cycle": 0x27,
}
# the exercise mode setting (0x0E12): the values the Kohler app writes
EXERCISE_MODE_PARAM = 0x0E12
NEXT_EXERCISE_PARAM = 0x0E14
# the exercise duration setting in minutes, and the range the Kohler app offers
EXERCISE_DURATION_PARAM = 0x0E11
EXERCISE_DURATION_MIN = 10
EXERCISE_DURATION_MAX = 30
EXERCISE_MODES = {
    1: "Unloaded Full Speed",
    2: "Unloaded Cycle",
    3: "Loaded Full Speed",
    4: "Eco Exercise Cycle",
}

# .NET ticks (100 ns since 1-Jan-0001)
# values that are text: serial number, controller ID, model code, engine model,
# Kohler account id and cloud name
TEXT_PARAMS = (0x058D, 0x0597, 0x05A3, 0x05AD, 0x05B1, 0x2717)

TICKS_PER_SECOND = 10000000
DOTNET_EPOCH = datetime.datetime(1, 1, 1)


# ------------ Record -----------------------------------------------------------
# one parameter value: param_id (int), raw (the value bytes as sent), tag
class Record(object):

    __slots__ = ("param_id", "raw", "tag")

    def __init__(self, param_id, raw, tag=TAG_SCALAR):
        self.param_id = param_id
        self.raw = bytes(raw)
        self.tag = tag

    # ---------- Record::value --------------------------------------------------
    # the value decoded: int for 4 and 8 bytes, str for text, else bytes
    @property
    def value(self):
        return decode_value(self.raw)

    def __eq__(self, other):
        return (isinstance(other, Record) and self.param_id == other.param_id
                and self.raw == other.raw and self.tag == other.tag)

    def __ne__(self, other):
        return not self.__eq__(other)

    def __repr__(self):
        return "Record(0x%04X, %r)" % (self.param_id, self.value)


# ------------ Message ----------------------------------------------------------
# a decoded message. kind is one of the MSG_ values; raw is the whole message.
#   telemetry: records, reserved
#   write: records, sequence
#   ack: sequence, status, result (RESULT_OK or why refused)
#   config: values (list of int)
#   unknown: error says why it could not be decoded
class Message(object):

    def __init__(self, kind, raw, records=None, sequence=None, status=None,
                 reserved=None, values=None, error=None, result=None):
        self.kind = kind
        self.raw = bytes(raw)
        self.records = records if records is not None else []
        self.sequence = sequence
        self.status = status
        self.reserved = reserved
        self.values = values if values is not None else []
        self.error = error
        self.result = result

    def __repr__(self):
        if self.kind == MSG_UNKNOWN:
            return "Message(unknown, %d bytes, %s)" % (len(self.raw), self.error)
        return "Message(%s, %d bytes, seq %s, %d records)" % (
            self.kind, len(self.raw), self.sequence, len(self.records))


# ---------- decode_value --------------------------------------------------------
def decode_value(raw):
    raw = bytes(raw)
    if len(raw) == 4:
        return struct.unpack("<i", raw)[0]
    if len(raw) == 8:
        return struct.unpack("<q", raw)[0]
    text = raw.rstrip(b"\x00")
    if len(text) and all(0x20 <= b < 0x7F for b in text):
        return text.decode("ascii")
    return raw


# ---------- value_to_hex --------------------------------------------------------
# a value as genmon keeps register values (a hex string, most significant byte
# first): 4 and 8 byte numbers in normal order ("00000086" for 134), anything
# else (text, binary records) as the bytes were sent. param_id: text stays
# text when it is 4 or 8 characters long
def value_to_hex(raw, param_id=None):
    raw = bytes(raw)
    if len(raw) in (4, 8) and param_id not in TEXT_PARAMS:
        raw = raw[::-1]
    return "".join("%02x" % b for b in raw)


# ---------- hex_to_value --------------------------------------------------------
# the reverse of value_to_hex: the value bytes as sent
def hex_to_value(text, param_id=None):
    raw = bytes(bytearray.fromhex(text))
    if len(raw) in (4, 8) and param_id not in TEXT_PARAMS:
        raw = raw[::-1]
    return raw


# ---------- encode_int32 / encode_int64 / encode_text ---------------------------
def encode_int32(value):
    return struct.pack("<i", value)


def encode_int64(value):
    return struct.pack("<q", value)


def encode_text(text):
    return text.encode("ascii")


# ---------- ticks_to_datetime ---------------------------------------------------
# .NET ticks to a datetime (device local time, no time zone); None if the value
# is not a valid time
def ticks_to_datetime(ticks):
    try:
        if ticks <= 0:
            return None
        return DOTNET_EPOCH + datetime.timedelta(microseconds=ticks // 10)
    except (OverflowError, TypeError, ValueError):
        return None


# ---------- datetime_to_ticks ---------------------------------------------------
def datetime_to_ticks(value):
    delta = value - DOTNET_EPOCH
    return (delta.days * 86400 + delta.seconds) * TICKS_PER_SECOND + delta.microseconds * 10


# ---------- header_is_valid -----------------------------------------------------
# True if the first 8 bytes of data can start a message from direction
# (FROM_RDC or FROM_CLOUD), used to find the start of the next message
def header_is_valid(data, direction, max_size=MAX_MESSAGE_SIZE):
    if len(data) < 8:
        return False
    length, word4, word6 = struct.unpack_from("<IHH", data, 0)
    if length < MIN_MESSAGE_SIZE or length > max_size:
        return False
    return header_is_known(length, word4, word6, direction) or length <= OTHER_MAX_SIZE


# ---------- header_is_known -----------------------------------------------------
# True if the header is one of a message type genmon knows: telemetry or an
# ack from the RDC, a write or the config from the cloud
def header_is_known(length, word4, word6, direction):
    if length < HEADER_SIZE:
        return False
    if direction == FROM_RDC:
        return word4 == VERSION or length == ACK_SIZE
    # cloud: a write has the version after the sequence number
    return word6 == VERSION or (word4 == VERSION and length == CONFIG_SIZE)


# ------------ StreamFramer -----------------------------------------------------
# splits the bytes of one direction of a session (after the handshake) into
# messages. feed() returns the complete messages (bytes); a partial message is
# kept until the rest arrives. Bytes that cannot start a message are dropped
# one at a time (counted in skipped) until a valid header is found
# (a known message type, or a length of up to OTHER_MAX_SIZE).
class StreamFramer(object):

    def __init__(self, direction, max_size=MAX_MESSAGE_SIZE):
        if direction not in (FROM_RDC, FROM_CLOUD):
            raise ValueError("invalid direction: " + str(direction))
        self.direction = direction
        self.max_size = max_size
        self.buffer = bytearray()
        self.skipped = 0
        self.skipped_data = bytearray()  # the bytes skipped, until take_skipped

    # ---------- StreamFramer::feed ---------------------------------------------
    def feed(self, data):
        return [chunk for is_frame, chunk in self.feed_items(data) if is_frame]

    # ---------- StreamFramer::feed_items ---------------------------------------
    # like feed, but returns all the bytes read, in order, as (is_frame, bytes):
    # the messages and the runs of bytes skipped. Used to pass a stream on
    # message by message (all bytes but a message taken out).
    def feed_items(self, data):
        self.buffer.extend(data)
        items = []
        run = bytearray()  # bytes skipped since the last message
        while len(self.buffer) >= 8:
            if not header_is_valid(self.buffer, self.direction, self.max_size):
                run.append(self.buffer[0])
                self.skipped_data.append(self.buffer[0])
                del self.buffer[0]
                self.skipped += 1
                continue
            length = struct.unpack_from("<I", self.buffer, 0)[0]
            if len(self.buffer) < length:
                break
            if run:
                items.append((False, bytes(run)))
                run = bytearray()
            items.append((True, bytes(self.buffer[:length])))
            del self.buffer[:length]
        if run:
            items.append((False, bytes(run)))
        return items

    # ---------- StreamFramer::take_skipped -------------------------------------
    # the bytes skipped (not the start of a message) since the last call
    def take_skipped(self):
        data = bytes(self.skipped_data)
        self.skipped_data = bytearray()
        return data

    # ---------- StreamFramer::pending ------------------------------------------
    # number of bytes waiting for the rest of a message
    def pending(self):
        return len(self.buffer)

    # ---------- StreamFramer::reset --------------------------------------------
    def reset(self):
        self.buffer = bytearray()


# ---------- _parse_records ------------------------------------------------------
# records of a message body; with_tag: telemetry records (tag and pad).
# returns (records, error); error is None when the body is used exactly
def _parse_records(body, count, with_tag):
    records = []
    offset = 0
    for index in range(count):
        if with_tag:
            if offset + 8 > len(body):
                return records, "record %d header past the end" % index
            param_id, tag, vlen = struct.unpack_from("<HHI", body, offset)
            start = offset + 8
            end = start + vlen
            if end + 2 > len(body):
                return records, "record %d (0x%04X) value past the end" % (index, param_id)
            offset = end + 2
        else:
            if offset + 6 > len(body):
                return records, "record %d header past the end" % index
            param_id, vlen = struct.unpack_from("<HI", body, offset)
            tag = TAG_SCALAR
            start = offset + 6
            end = start + vlen
            if end > len(body):
                return records, "record %d (0x%04X) value past the end" % (index, param_id)
            offset = end
        records.append(Record(param_id, body[start:end], tag))
    if offset != len(body):
        return records, "%d bytes after the last record" % (len(body) - offset)
    return records, None


# ---------- decode_message ------------------------------------------------------
# decode one message (as returned by StreamFramer) from direction
def decode_message(frame, direction):
    if direction not in (FROM_RDC, FROM_CLOUD):
        raise ValueError("invalid direction: " + str(direction))
    frame = bytes(frame)
    if len(frame) < MIN_MESSAGE_SIZE:
        return Message(MSG_UNKNOWN, frame, error="too short")
    length, word4, word6 = struct.unpack_from("<IHH", frame, 0)
    if length != len(frame):
        return Message(MSG_UNKNOWN, frame, error="length %d, %d bytes" % (length, len(frame)))
    if not header_is_known(length, word4, word6, direction):
        return Message(MSG_OTHER, frame)

    if direction == FROM_RDC:
        reserved = struct.unpack_from("<I", frame, 8)[0]
        if word4 != VERSION:  # the known header without the version: an ack
            # the result is the second of three values; any that is not 0
            # is taken as a refusal
            results = [value for value in struct.unpack_from("<3h", frame, 8) if value != RESULT_OK]
            return Message(MSG_ACK, frame, sequence=word4, status=word6,
                           result=results[0] if results else RESULT_OK)
        records, error = _parse_records(frame[HEADER_SIZE:], word6, with_tag=True)
        if error:
            return Message(MSG_UNKNOWN, frame, error=error)
        return Message(MSG_TELEMETRY, frame, records=records, reserved=reserved)

    # cloud: a write (the version after the sequence number) or the config
    sequence, version, count = struct.unpack_from("<HHH", frame, 4)
    if version == VERSION:
        records, error = _parse_records(frame[HEADER_SIZE:], count, with_tag=False)
        if error:
            return Message(MSG_UNKNOWN, frame, error=error)
        return Message(MSG_WRITE, frame, records=records, sequence=sequence)
    values = list(struct.unpack_from("<6I", frame, HEADER_SIZE))
    return Message(MSG_CONFIG, frame, values=values)


# ------------ MessageReader ----------------------------------------------------
# StreamFramer and decode_message together: feed() returns decoded messages.
# Counts what was read for the communication statistics.
class MessageReader(object):

    def __init__(self, direction, max_size=MAX_MESSAGE_SIZE):
        self.direction = direction
        self.framer = StreamFramer(direction, max_size)
        self.messages = 0
        self.records = 0
        self.errors = 0  # messages that could not be decoded

    # ---------- MessageReader::feed --------------------------------------------
    def feed(self, data):
        result = []
        for frame in self.framer.feed(data):
            message = decode_message(frame, self.direction)
            self.messages += 1
            if message.kind == MSG_UNKNOWN:
                self.errors += 1
            self.records += len(message.records)
            result.append(message)
        return result

    # ---------- MessageReader::feed_items --------------------------------------
    # all the bytes read, in order, as (message, bytes): message is None for
    # bytes skipped (see StreamFramer.feed_items)
    def feed_items(self, data):
        result = []
        for is_frame, chunk in self.framer.feed_items(data):
            if not is_frame:
                result.append((None, chunk))
                continue
            message = decode_message(chunk, self.direction)
            self.messages += 1
            if message.kind == MSG_UNKNOWN:
                self.errors += 1
            self.records += len(message.records)
            result.append((message, chunk))
        return result

    # ---------- MessageReader::pending -----------------------------------------
    # number of bytes waiting for the rest of a message
    def pending(self):
        return self.framer.pending()

    # ---------- MessageReader::skipped -----------------------------------------
    @property
    def skipped(self):
        return self.framer.skipped

    # ---------- MessageReader::take_skipped ------------------------------------
    def take_skipped(self):
        return self.framer.take_skipped()


# ---------- build_telemetry -----------------------------------------------------
# records: Record objects or (param_id, raw) tuples
def build_telemetry(records, reserved=0):
    body = bytearray()
    count = 0
    for record in records:
        if not isinstance(record, Record):
            record = Record(record[0], record[1])
        body += struct.pack("<HHI", record.param_id, record.tag, len(record.raw))
        body += record.raw
        body += b"\x00\x00"
        count += 1
    header = struct.pack("<IHHI", HEADER_SIZE + len(body), VERSION, count, reserved)
    return bytes(header + body)


# ---------- build_write ---------------------------------------------------------
def build_write(sequence, records):
    body = bytearray()
    count = 0
    for record in records:
        if not isinstance(record, Record):
            record = Record(record[0], record[1])
        body += struct.pack("<HI", record.param_id, len(record.raw))
        body += record.raw
        count += 1
    header = struct.pack("<IHHHH", HEADER_SIZE + len(body), sequence, VERSION, count, 0)
    return bytes(header + body)


# ---------- build_command -------------------------------------------------------
# a command from the Kohler app (Rehlko cloud), as captured (discussion #1161):
# [length=12:u32][0x00fe:u16][command:u16][0:u16][argument:u16]. The controller
# answers with COMMAND_REPLY (see command_result). COMMAND_START_EXERCISE starts an exercise, its
# argument the exercise type (EXERCISE_START_CODES).
def build_command(command, argument=0):
    return struct.pack("<IHHHH", COMMAND_SIZE, COMMAND_MARKER, command, 0, argument)


# ---------- is_command_reply ----------------------------------------------------
# True if frame (from the controller) is its answer to a command
def is_command_reply(frame):
    return len(frame) == len(COMMAND_REPLY) and bytes(frame[:6]) == COMMAND_REPLY[:6]


# ---------- command_result ------------------------------------------------------
# the result in an answer to a command (is_command_reply): RESULT_OK or why
# the controller refused it
def command_result(frame):
    return struct.unpack_from("<h", frame, 6)[0]


# ---------- build_ack -----------------------------------------------------------
def build_ack(sequence, status=ACK_OK, result=RESULT_OK):
    return struct.pack("<IHH2xh2x", ACK_SIZE, sequence, status, result)


# ---------- build_config --------------------------------------------------------
# the six values seen in captures are the default
DEFAULT_CONFIG_VALUES = [1000, 10000, 60000, 600, 15000, 0]


def build_config(values=None):
    values = DEFAULT_CONFIG_VALUES if values is None else values
    if len(values) != 6:
        raise ValueError("the config message has 6 values")
    return struct.pack("<IHHI6I", CONFIG_SIZE, VERSION, 8, 1, *values)


# ---------- build_greeting ------------------------------------------------------
def build_greeting(token):
    if len(token) != TOKEN_SIZE:
        raise ValueError("the device token is %d bytes" % TOKEN_SIZE)
    data = bytes(token) + struct.pack("<4I", 1, 0, 0, 1)
    return data + bytes(HANDSHAKE_SIZE - len(data))


# ---------- build_rdc_response --------------------------------------------------
def build_rdc_response(token, credential):
    if len(token) != TOKEN_SIZE:
        raise ValueError("the device token is %d bytes" % TOKEN_SIZE)
    if len(credential) != CREDENTIAL_SIZE:
        raise ValueError("the device credential is %d bytes" % CREDENTIAL_SIZE)
    data = bytearray(HANDSHAKE_SIZE)
    data[0:TOKEN_SIZE] = token
    data[TOKEN_SIZE:TOKEN_SIZE + 16] = struct.pack("<4I", 1, 0, 0, 1)
    data[CREDENTIAL_OFFSET:CREDENTIAL_OFFSET + CREDENTIAL_SIZE] = credential
    for block in range(CAPABILITY_BLOCKS):
        data[CAPABILITY_OFFSET + block * CAPABILITY_BLOCK_SIZE] = 1
    return bytes(data)


# ---------- handshake_is_valid --------------------------------------------------
# True if data looks like a cloud greeting or RDC response (576 bytes with the
# 1, 0, 0, 1 words after the token)
def handshake_is_valid(data):
    return (len(data) == HANDSHAKE_SIZE
            and data[TOKEN_SIZE:TOKEN_SIZE + 16] == struct.pack("<4I", 1, 0, 0, 1))
