#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: rdc_capture.py
# PURPOSE: Makes a Kohler RDC capture file for the RDC simulator
#          (tests/sim/rdcsim.py) and the tests from a Wireshark / tcpdump
#          capture (.pcap or .pcapng) of the traffic between a Kohler RDC2
#          controller and the Kohler cloud (TCP port 5253).
#
#            - the TCP streams are put back together (retransmitted segments
#              are used once) and split into messages
#            - the handshake (cloud greeting, RDC response, config message) is
#              kept when the capture has it
#            - private data is replaced with made up values of the same length
#              (genmonlib/kohler_rdc_capture.py),
#              everywhere it appears: the device token and credential (from
#              the handshake) and the serial number, account id and controller
#              id texts. Every other text value is listed, to check by hand
#              before the file is added to the repository.
#
#          The output (JSON):
#              {"Comment": "...", "Format": "kohler_rdc_capture", "Version": 1,
#               "Handshake": {"cloud_greeting": hex, "rdc_response": hex,
#                             "config": hex} or null,
#               "Messages": [[seconds, "rdc" | "cloud", hex], ...]}
#
#          Needs tshark (Wireshark's command line program). Only used to make
#          capture files: genmon and the simulator do not need it.
#
#   USAGE: from the root of the repository:
#              python3 tests/sim/rdc_capture.py <capture.pcap> <output.json>
#                  [--comment "<what the capture is>"]
#
# -------------------------------------------------------------------------------

import argparse
import binascii
import os
import subprocess
import sys

REPO_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO_DIR)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from genmonlib import kohler_rdc_wire as wire  # noqa: E402
# the format and the anonymizing are shared with genmon's recorder
from genmonlib.kohler_rdc_capture import (  # noqa: E402,F401
    FAKE_CREDENTIAL,
    FAKE_TOKEN,
    FORMAT,
    PRIVATE_TEXT_PARAMS,
    VERSION,
    anonymize,
    fake_text,
    private_values,
    readable_text,
    to_json,
    write_json,
)


# ---------- read_pcap -----------------------------------------------------------
# the TCP segments with data to or from port 5253:
# list of (time, stream, direction, seq, payload bytes)
def read_pcap(path, port=wire.RDC_PORT):
    fields = ["frame.time_relative", "tcp.stream", "tcp.dstport", "tcp.seq", "tcp.payload"]
    command = ["tshark", "-r", path, "-Y", "tcp.port==%d and tcp.len>0" % port, "-T", "fields"]
    for field in fields:
        command += ["-e", field]
    output = subprocess.run(command, check=True, stdout=subprocess.PIPE,
                            universal_newlines=True).stdout
    segments = []
    for line in output.splitlines():
        parts = line.split("\t")
        if len(parts) < 5 or not parts[4]:
            continue
        direction = wire.FROM_RDC if int(parts[2]) == port else wire.FROM_CLOUD
        payload = binascii.unhexlify(parts[4].replace(":", ""))
        segments.append((float(parts[0]), parts[1], direction, int(parts[3]), payload))
    return segments


# ---------- reassemble ----------------------------------------------------------
# the bytes of one direction of one stream in order, each with the time of the
# segment it arrived in: list of (time, bytes). Retransmitted bytes are used
# once; a gap (a lost segment) ends the data used.
def reassemble(segments):
    chunks = []
    expected = None
    for time, seq, payload in sorted(segments, key=lambda s: (s[1], s[0])):
        if expected is None:
            expected = seq
        if seq + len(payload) <= expected:
            continue  # all of it seen before
        if seq > expected:
            print("warning: %d bytes missing at sequence %d, the rest of the stream is not used"
                  % (seq - expected, expected))
            break
        new = payload[expected - seq:]
        chunks.append((time, new))
        expected += len(new)
    return chunks


# ---------- take_bytes ----------------------------------------------------------
# remove count bytes from the front of chunks; returns (bytes, time of the
# chunk the last byte was in) or (None, None) if there are not enough
def take_bytes(chunks, count):
    data = bytearray()
    time = None
    while len(data) < count and chunks:
        chunk_time, chunk = chunks[0]
        need = count - len(data)
        data += chunk[:need]
        time = chunk_time
        if need >= len(chunk):
            chunks.pop(0)
        else:
            chunks[0] = (chunk_time, chunk[need:])
    if len(data) < count:
        return None, None
    return bytes(data), time


# ---------- peek_bytes ----------------------------------------------------------
# the first count bytes of chunks (fewer if there are not enough), not removed
def peek_bytes(chunks, count):
    data = bytearray()
    for _, chunk in chunks:
        if len(data) >= count:
            break
        data += chunk[:count - len(data)]
    return bytes(data)


# ---------- build_capture -------------------------------------------------------
# the capture (a dict, the output format) from the segments of read_pcap
def build_capture(segments, comment=""):
    streams = {}
    for time, stream, direction, seq, payload in segments:
        streams.setdefault((stream, direction), []).append((time, seq, payload))

    handshake = None
    messages = []
    for stream in sorted(set(key[0] for key in streams), key=str):
        cloud = reassemble(streams.get((stream, wire.FROM_CLOUD), []))
        rdc = reassemble(streams.get((stream, wire.FROM_RDC), []))

        # the handshake, when the stream starts with it
        if wire.handshake_is_valid(peek_bytes(cloud, wire.HANDSHAKE_SIZE)):
            greeting, _ = take_bytes(cloud, wire.HANDSHAKE_SIZE)
            config, _ = take_bytes(cloud, wire.CONFIG_SIZE)
            response = None
            if wire.handshake_is_valid(peek_bytes(rdc, wire.HANDSHAKE_SIZE)):
                response, _ = take_bytes(rdc, wire.HANDSHAKE_SIZE)
            if handshake is None and response and config:
                handshake = {"cloud_greeting": greeting, "rdc_response": response,
                             "config": config}

        for direction, chunks in ((wire.FROM_CLOUD, cloud), (wire.FROM_RDC, rdc)):
            framer = wire.StreamFramer(direction)
            for time, chunk in chunks:
                for frame in framer.feed(chunk):
                    messages.append((time, direction, frame))
            if framer.skipped:
                print("warning: stream %s %s: %d bytes are not part of a message"
                      % (stream, direction, framer.skipped))
            if framer.pending():
                print("warning: stream %s %s: %d bytes at the end are an incomplete message"
                      % (stream, direction, framer.pending()))

    messages.sort(key=lambda m: m[0])
    start = messages[0][0] if messages else 0.0
    return {
        "Comment": comment,
        "Format": FORMAT,
        "Version": VERSION,
        "Handshake": handshake,
        "Messages": [[round(t - start, 3), d, frame] for t, d, frame in messages],
    }


# ---------- main ----------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="Make a Kohler RDC capture file from a pcap file")
    parser.add_argument("pcap", help="the Wireshark / tcpdump capture")
    parser.add_argument("output", help="the capture file to write (JSON)")
    parser.add_argument("--comment", default="", help="what the capture is")
    args = parser.parse_args()

    capture = build_capture(read_pcap(args.pcap), comment=args.comment)
    counts = {}
    for _, direction, frame in capture["Messages"]:
        kind = wire.decode_message(frame, direction).kind
        counts[(direction, kind)] = counts.get((direction, kind), 0) + 1
    print("handshake: %s" % ("yes" if capture["Handshake"] else "no"))
    for (direction, kind), count in sorted(counts.items()):
        print("%-5s %-9s %d" % (direction, kind, count))

    for _, fake, what in anonymize(capture):
        print("replaced the %s (now %s)" % (what, fake.decode("latin-1") if fake.isascii()
                                            and fake.decode("latin-1").isprintable()
                                            else binascii.hexlify(fake).decode()))
    print("\nText left in the capture, check it before adding the file:")
    for param_id, texts in sorted(readable_text(capture).items()):
        print("  0x%04X: %s" % (param_id, ", ".join(sorted(texts))))

    write_json(capture, args.output)
    print("\nwrote " + args.output)


if __name__ == "__main__":
    main()
