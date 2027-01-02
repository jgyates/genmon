#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: test_kohler_rdc_wire.py
# PURPOSE: Tests for genmonlib/kohler_rdc_wire.py, the wire format of the
#          Kohler RDC2 controller (TCP port 5253), and for the capture tool
#          tests/sim/rdc_capture.py:
#
#            - values (int32, int64, text, binary) and .NET ticks
#            - each message type, decoded from bytes seen in captures and built
#            - splitting a stream into messages: pieces of any size, several
#              messages at once, bytes that are not a message, a message
#              larger than 64 KB
#            - the whole capture tests/sim/captures/kohler_rdc_handshake.json
#            - putting TCP streams back together and removing private data
#              (no tshark needed: the segments are made up)
#
#   USAGE: from the root of the repository:
#              python3 -m unittest discover -s tests
#          or only these tests:
#              python3 -m unittest tests.test_kohler_rdc_wire
#
# -------------------------------------------------------------------------------

import binascii
import contextlib
import datetime
import io
import json
import os
import random
import struct
import sys
import unittest

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_DIR)
sys.path.insert(0, os.path.join(REPO_DIR, "tests", "sim"))

from genmonlib import kohler_rdc_capture as capture_module  # noqa: E402
from genmonlib import kohler_rdc_wire as wire  # noqa: E402
import rdc_capture  # noqa: E402

CAPTURES = os.path.join(REPO_DIR, "tests", "sim", "captures")
HANDSHAKE_CAPTURE = os.path.join(CAPTURES, "kohler_rdc_handshake.json")
STANDBY_CAPTURE = os.path.join(CAPTURES, "kohler_rdc_standby.json")

# messages as captured
VOLTAGES = binascii.unhexlify(  # the example in the protocol research notes
    "360000000200030000000000"      # length 54, version 2, 3 records
    "e609c00004000000e70900000000"  # 0x09E6 utility voltage 2535
    "ec09c00004000000e70900000000"  # 0x09EC utility voltage phase B 2535
    "fe09c00004000000580200000000")  # 0x09FE utility frequency 600
WRITE = binascii.unhexlify("160000000300020001000000120e0400000001000000")
WRITE_TICKS = binascii.unhexlify("1a0000000600020001000000140e080000000038fb64544bdd08")
ACK = binascii.unhexlify("0e00000003000100000000000000")
CONFIG = binascii.unhexlify(
    "240000000200080001000000e80300001027000060ea000058020000983a000000000000")


def load_capture(path):
    with open(path) as f:
        data = json.load(f)
    handshake = None
    if data["Handshake"]:
        handshake = {k: binascii.unhexlify(v) for k, v in data["Handshake"].items()}
    messages = [(t, d, binascii.unhexlify(h)) for t, d, h in data["Messages"]]
    return data, handshake, messages


class ValueTests(unittest.TestCase):

    def test_numbers(self):
        self.assertEqual(wire.decode_value(struct.pack("<i", 134)), 134)
        self.assertEqual(wire.decode_value(struct.pack("<i", -20)), -20)  # null temperature
        self.assertEqual(wire.decode_value(struct.pack("<q", 638745648320000000)),
                         638745648320000000)

    def test_text_and_binary(self):
        self.assertEqual(wire.decode_value(b"CH-1000"), "CH-1000")  # 7 bytes, not padded
        self.assertEqual(wire.decode_value(b"devices.kohler.com"), "devices.kohler.com")
        self.assertEqual(wire.decode_value(b"AB\x00\x00\x00"), "AB")
        blob = binascii.unhexlify("060000000100080002000d0005000600")  # 0x2711
        self.assertEqual(wire.decode_value(blob), blob)
        self.assertEqual(wire.decode_value(b""), b"")

    def test_encode(self):
        self.assertEqual(wire.encode_int32(-1), b"\xff\xff\xff\xff")
        self.assertEqual(wire.decode_value(wire.encode_int64(123456789012345)), 123456789012345)
        self.assertEqual(wire.encode_text("CH-1000"), b"CH-1000")

    def test_hex(self):
        # numbers most significant byte first; text as sent, whatever its length
        self.assertEqual(wire.value_to_hex(wire.encode_int32(134), 0x0453), "00000086")
        self.assertEqual(wire.hex_to_value("00000086", 0x0453), wire.encode_int32(134))
        for text in [b"AB12", b"AB123456", b"CH-1000"]:
            with self.subTest(text=text):
                value = wire.value_to_hex(text, 0x05A3)
                self.assertEqual(bytes.fromhex(value), text)
                self.assertEqual(wire.hex_to_value(value, 0x05A3), text)

    def test_ticks(self):
        # the next exercise time the cloud wrote (0x0E14)
        self.assertEqual(wire.ticks_to_datetime(638749548000000000),
                         datetime.datetime(2025, 2, 12, 11, 0))
        when = datetime.datetime(2026, 12, 20, 15, 30, 45, 123400)
        self.assertEqual(wire.ticks_to_datetime(wire.datetime_to_ticks(when)), when)
        self.assertIsNone(wire.ticks_to_datetime(0))
        self.assertIsNone(wire.ticks_to_datetime(-1))
        self.assertIsNone(wire.ticks_to_datetime(2 ** 63 - 1))

    def test_record(self):
        record = wire.Record(0x0453, wire.encode_int32(134))
        self.assertEqual(record.value, 134)
        self.assertEqual(record.tag, wire.TAG_SCALAR)
        self.assertEqual(record, wire.Record(0x0453, struct.pack("<i", 134)))
        self.assertNotEqual(record, wire.Record(0x0453, struct.pack("<i", 135)))
        self.assertIn("0x0453", repr(record))


class MessageTests(unittest.TestCase):

    def test_telemetry(self):
        message = wire.decode_message(VOLTAGES, wire.FROM_RDC)
        self.assertEqual(message.kind, wire.MSG_TELEMETRY)
        self.assertEqual(message.reserved, 0)
        self.assertEqual([(r.param_id, r.value) for r in message.records],
                         [(0x09E6, 2535), (0x09EC, 2535), (0x09FE, 600)])
        rebuilt = wire.build_telemetry([(r.param_id, r.raw) for r in message.records])
        self.assertEqual(rebuilt, VOLTAGES)

    def test_telemetry_tag_kept(self):
        records = [wire.Record(0x044E, wire.encode_int32(0), tag=0),
                   wire.Record(0x058D, b"123XXXXX4567")]
        message = wire.decode_message(wire.build_telemetry(records), wire.FROM_RDC)
        self.assertEqual(message.records, records)

    def test_write(self):
        message = wire.decode_message(WRITE, wire.FROM_CLOUD)
        self.assertEqual(message.kind, wire.MSG_WRITE)
        self.assertEqual(message.sequence, 3)
        self.assertEqual([(r.param_id, r.value) for r in message.records], [(0x0E12, 1)])
        self.assertEqual(wire.build_write(3, [(0x0E12, wire.encode_int32(1))]), WRITE)

        message = wire.decode_message(WRITE_TICKS, wire.FROM_CLOUD)
        self.assertEqual(message.sequence, 6)
        self.assertEqual(message.records[0].param_id, 0x0E14)
        self.assertEqual(wire.ticks_to_datetime(message.records[0].value),
                         datetime.datetime(2025, 2, 12, 11, 0))

    def test_ack(self):
        message = wire.decode_message(ACK, wire.FROM_RDC)
        self.assertEqual(message.kind, wire.MSG_ACK)
        self.assertEqual(message.sequence, 3)
        self.assertEqual(message.status, wire.ACK_OK)
        self.assertEqual(wire.build_ack(3), ACK)

    def test_config(self):
        message = wire.decode_message(CONFIG, wire.FROM_CLOUD)
        self.assertEqual(message.kind, wire.MSG_CONFIG)
        self.assertEqual(message.values, [1000, 10000, 60000, 600, 15000, 0])
        self.assertEqual(wire.build_config(), CONFIG)
        with self.assertRaises(ValueError):
            wire.build_config([1, 2])

    def test_bad_messages(self):
        # record count larger than the records
        bad = bytearray(VOLTAGES)
        bad[6] = 4
        self.assertEqual(wire.decode_message(bytes(bad), wire.FROM_RDC).kind, wire.MSG_UNKNOWN)
        # bytes after the last record
        bad = bytearray(VOLTAGES)
        bad[6] = 2
        message = wire.decode_message(bytes(bad), wire.FROM_RDC)
        self.assertEqual(message.kind, wire.MSG_UNKNOWN)
        self.assertIn("after the last record", message.error)
        # length field does not match
        self.assertEqual(wire.decode_message(VOLTAGES[:-2], wire.FROM_RDC).kind, wire.MSG_UNKNOWN)
        self.assertEqual(wire.decode_message(b"\x01\x02", wire.FROM_RDC).kind, wire.MSG_UNKNOWN)
        # a write is not telemetry, telemetry is not a write: from the other
        # side they are messages of a layout genmon does not know
        self.assertEqual(wire.decode_message(WRITE, wire.FROM_RDC).kind, wire.MSG_OTHER)
        self.assertEqual(wire.decode_message(VOLTAGES, wire.FROM_CLOUD).kind, wire.MSG_OTHER)
        with self.assertRaises(ValueError):
            wire.decode_message(VOLTAGES, "nowhere")
        self.assertIn("unknown", repr(wire.decode_message(b"\x01\x02", wire.FROM_RDC)))

    def test_handshake(self):
        token = bytes(range(8))
        greeting = wire.build_greeting(token)
        self.assertEqual(len(greeting), wire.HANDSHAKE_SIZE)
        self.assertTrue(wire.handshake_is_valid(greeting))
        self.assertFalse(wire.handshake_is_valid(greeting[:-1]))
        self.assertFalse(wire.handshake_is_valid(bytes(wire.HANDSHAKE_SIZE)))
        response = wire.build_rdc_response(token, bytes(range(20)))
        self.assertTrue(wire.handshake_is_valid(response))
        with self.assertRaises(ValueError):
            wire.build_greeting(b"short")
        with self.assertRaises(ValueError):
            wire.build_rdc_response(token, b"short")

    def test_handshake_layout_matches_capture(self):
        # the capture has made up token and credential (rdc_capture.py), the
        # rest is as the controller and the cloud sent it
        _, handshake, _ = load_capture(HANDSHAKE_CAPTURE)
        self.assertEqual(handshake["cloud_greeting"],
                         wire.build_greeting(rdc_capture.FAKE_TOKEN))
        self.assertEqual(handshake["rdc_response"],
                         wire.build_rdc_response(rdc_capture.FAKE_TOKEN[::-1],
                                                 rdc_capture.FAKE_CREDENTIAL))
        self.assertEqual(handshake["config"], CONFIG)


class FramerTests(unittest.TestCase):

    def stream(self):
        return [VOLTAGES, ACK, wire.build_telemetry([(0x05DC, wire.encode_int64(1))]), VOLTAGES]

    def test_one_byte_at_a_time(self):
        framer = wire.StreamFramer(wire.FROM_RDC)
        frames = []
        for byte in b"".join(self.stream()):
            frames += framer.feed(bytes([byte]))
        self.assertEqual(frames, self.stream())
        self.assertEqual(framer.skipped, 0)
        self.assertEqual(framer.pending(), 0)

    def test_all_at_once(self):
        framer = wire.StreamFramer(wire.FROM_RDC)
        self.assertEqual(framer.feed(b"".join(self.stream())), self.stream())

    def test_partial_message_kept(self):
        framer = wire.StreamFramer(wire.FROM_RDC)
        self.assertEqual(framer.feed(VOLTAGES[:20]), [])
        self.assertEqual(framer.pending(), 20)
        self.assertEqual(framer.feed(VOLTAGES[20:]), [VOLTAGES])
        framer.feed(VOLTAGES[:5])
        framer.reset()
        self.assertEqual(framer.pending(), 0)

    def test_bytes_that_are_not_messages(self):
        framer = wire.StreamFramer(wire.FROM_RDC)
        garbage = b"\x00\x01\x02\x03\xff\xff\xff\xff\x02\x00\x05"
        self.assertEqual(framer.feed(garbage + VOLTAGES), [VOLTAGES])
        self.assertEqual(framer.skipped, len(garbage))

    def test_skipped_bytes_kept(self):
        # what was skipped can be taken (to record it), once
        framer = wire.StreamFramer(wire.FROM_RDC)
        garbage = b"\x00\x01\x02\x03\xff\xff\xff\xff\x02\x00\x05"
        framer.feed(garbage[:4])
        framer.feed(garbage[4:] + VOLTAGES + b"\xff" * 3)
        self.assertEqual(framer.take_skipped(), garbage)
        self.assertEqual(framer.take_skipped(), b"")
        reader = wire.MessageReader(wire.FROM_CLOUD)
        reader.feed(b"\xee" * 12)
        self.assertEqual(reader.take_skipped(), b"\xee" * 5)  # 7 kept: too short for a header
        self.assertEqual(reader.skipped, 5)

    def test_impossible_length_skipped(self):
        # a length past the limit is not waited for
        framer = wire.StreamFramer(wire.FROM_RDC, max_size=1000)
        big = struct.pack("<IHHI", 5000, 2, 1, 0)
        self.assertEqual(framer.feed(big + VOLTAGES), [VOLTAGES])
        self.assertEqual(framer.skipped, len(big))

    def test_large_message(self):
        # the event log (0x2715) comes as one 50 KB message
        record = (0x2715, bytes(range(256)) * 400)  # 102400 bytes
        frame = wire.build_telemetry([record, (0x0453, wire.encode_int32(134))])
        reader = wire.MessageReader(wire.FROM_RDC)
        messages = []
        for start in range(0, len(frame), 1460):
            messages += reader.feed(frame[start:start + 1460])
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].records[0].raw, record[1])
        self.assertEqual(messages[0].records[1].value, 134)

    def test_cloud_direction(self):
        framer = wire.StreamFramer(wire.FROM_CLOUD)
        self.assertEqual(framer.feed(CONFIG + WRITE + WRITE_TICKS), [CONFIG, WRITE, WRITE_TICKS])
        # an ack is not a cloud message: read by its length, layout unknown
        reader = wire.MessageReader(wire.FROM_CLOUD)
        self.assertEqual([m.kind for m in reader.feed(ACK)], [wire.MSG_OTHER])
        self.assertEqual(reader.errors, 0)

    def test_other_messages(self):
        # a test started from the Kohler app through the Rehlko cloud
        # (discussion #1161): a 12 byte command, of which genmon saw the
        # first 5 bytes, and the controller's 8 byte answer
        command = bytes.fromhex("0c000000fe") + bytes(7)
        reply = bytes.fromhex("08000000fe000000")
        reader = wire.MessageReader(wire.FROM_CLOUD)
        messages = []
        for byte in WRITE + command + WRITE:
            messages += reader.feed(bytes([byte]))
        self.assertEqual([m.kind for m in messages], [wire.MSG_WRITE, wire.MSG_OTHER, wire.MSG_WRITE])
        self.assertEqual(messages[1].raw, command)
        self.assertEqual(messages[1].records, [])
        self.assertEqual((reader.skipped, reader.errors), (0, 0))
        reader = wire.MessageReader(wire.FROM_RDC)
        messages = reader.feed(VOLTAGES + reply + VOLTAGES)
        self.assertEqual([m.kind for m in messages],
                         [wire.MSG_TELEMETRY, wire.MSG_OTHER, wire.MSG_TELEMETRY])
        self.assertEqual(messages[1].raw, reply)
        self.assertEqual((reader.skipped, reader.errors), (0, 0))
        self.assertIn("other", repr(messages[1]))

    def test_feed_items_in_order(self):
        # every byte read comes back, in order: the messages and the runs of
        # bytes skipped (to pass a stream on with a message taken out)
        garbage = b"\x00\x01\x02\x03\xff\xff\xff\xff\x02\x00\x05"
        stream = VOLTAGES + garbage + VOLTAGES + VOLTAGES
        framer = wire.StreamFramer(wire.FROM_RDC)
        items = framer.feed_items(stream[:len(VOLTAGES) + 20]) + framer.feed_items(stream[len(VOLTAGES) + 20:])
        self.assertEqual(items, [(True, VOLTAGES), (False, garbage), (True, VOLTAGES), (True, VOLTAGES)])
        self.assertEqual(b"".join(chunk for _, chunk in items), stream)
        self.assertEqual(framer.take_skipped(), garbage)
        reader = wire.MessageReader(wire.FROM_RDC)
        items = reader.feed_items(VOLTAGES + ACK + VOLTAGES[:5])
        self.assertEqual([(m.kind, chunk) for m, chunk in items],
                         [(wire.MSG_TELEMETRY, VOLTAGES), (wire.MSG_ACK, ACK)])
        self.assertEqual(reader.pending(), 5)
        self.assertEqual(reader.messages, 2)

    def test_commands(self):
        # Start an Exercise in the Kohler app, as captured (discussion #1161)
        captured = {"Loaded Full Speed": "0c000000fe00050000001100",
                    "Unloaded Full Speed": "0c000000fe00050000001200",
                    "Unloaded Cycle": "0c000000fe00050000001300",
                    "Eco Exercise Cycle": "0c000000fe00050000002700"}
        for name, frame in captured.items():
            command = wire.build_command(wire.COMMAND_START_EXERCISE, wire.EXERCISE_START_CODES[name])
            self.assertEqual(command.hex(), frame)
            message = wire.decode_message(command, wire.FROM_CLOUD)
            self.assertEqual(message.kind, wire.MSG_OTHER)
        reply = bytes.fromhex("08000000fe000000")
        self.assertEqual(wire.COMMAND_REPLY, reply)
        self.assertTrue(wire.is_command_reply(reply))
        self.assertEqual(wire.command_result(reply), wire.RESULT_OK)
        # refused, as captured from a 48RCLC whose engine was still stopping
        refused = bytes.fromhex("08000000fe00ebff")
        self.assertTrue(wire.is_command_reply(refused))
        self.assertEqual(wire.command_result(refused), -21)
        self.assertFalse(wire.is_command_reply(ACK))
        self.assertFalse(wire.is_command_reply(bytes.fromhex("08000000fd000000")))
        self.assertEqual(sorted(wire.EXERCISE_MODES.values()), sorted(wire.EXERCISE_START_CODES))

    def test_ack_result(self):
        # a write taken and one refused (exercise mode 4 on a 48RCLC, which has
        # no Eco), as captured (discussion #1161): the status is 1 in both
        for frame, result in [("0e000000fe000100000000000000", wire.RESULT_OK),
                              ("0e000000fe0001000000ffff0000", -1)]:
            message = wire.decode_message(bytes.fromhex(frame), wire.FROM_RDC)
            self.assertEqual((message.kind, message.status, message.result), (wire.MSG_ACK, wire.ACK_OK, result))
            self.assertEqual(wire.build_ack(0xFE, result=result).hex(), frame)

    def test_long_other_message_skipped(self):
        # past OTHER_MAX_SIZE a message of an unknown layout is skipped
        long_one = struct.pack("<I", wire.OTHER_MAX_SIZE + 1) + b"\xfe" * (wire.OTHER_MAX_SIZE - 3)
        reader = wire.MessageReader(wire.FROM_CLOUD)
        self.assertEqual([m.raw for m in reader.feed(long_one + WRITE)], [WRITE])
        self.assertEqual(reader.skipped, len(long_one))
        largest = struct.pack("<I", wire.OTHER_MAX_SIZE) + b"\xfe" * (wire.OTHER_MAX_SIZE - 4)
        self.assertEqual([m.kind for m in reader.feed(largest)], [wire.MSG_OTHER])
        # shorter than 8 bytes is not a message
        self.assertFalse(wire.header_is_valid(struct.pack("<II", 7, 0xFE), wire.FROM_CLOUD))
        self.assertEqual(wire.decode_message(bytes.fromhex("07000000fe0000"), wire.FROM_RDC).kind,
                         wire.MSG_UNKNOWN)

    def test_invalid_direction(self):
        with self.assertRaises(ValueError):
            wire.StreamFramer("nowhere")
        self.assertFalse(wire.header_is_valid(b"\x01\x02", wire.FROM_RDC))

    def test_reader_counts(self):
        reader = wire.MessageReader(wire.FROM_RDC)
        bad = bytearray(VOLTAGES)
        bad[6] = 2
        messages = reader.feed(b"\xee" + VOLTAGES + ACK + bytes(bad))
        self.assertEqual([m.kind for m in messages],
                         [wire.MSG_TELEMETRY, wire.MSG_ACK, wire.MSG_UNKNOWN])
        self.assertEqual(reader.messages, 3)
        self.assertEqual(reader.records, 3)
        self.assertEqual(reader.errors, 1)
        self.assertEqual(reader.skipped, 1)


class CaptureTests(unittest.TestCase):
    """The capture with the session start: the stream as the controller sent
    it, split into random pieces, gives the same messages."""

    @classmethod
    def setUpClass(cls):
        cls.data, cls.handshake, cls.messages = load_capture(HANDSHAKE_CAPTURE)

    def test_stream_in_random_pieces(self):
        for direction in (wire.FROM_RDC, wire.FROM_CLOUD):
            frames = [m[2] for m in self.messages if m[1] == direction]
            stream = b"".join(frames)
            rng = random.Random(1161)
            reader = wire.MessageReader(direction)
            decoded = []
            position = 0
            while position < len(stream):
                size = rng.randint(1, 3000)
                decoded += reader.feed(stream[position:position + size])
                position += size
            self.assertEqual([m.raw for m in decoded], frames)
            self.assertEqual(reader.errors, 0)
            self.assertEqual(reader.skipped, 0)

    def test_contents(self):
        kinds = {}
        values = {}
        acks = []
        writes = []
        for _, direction, frame in self.messages:
            message = wire.decode_message(frame, direction)
            kinds[(direction, message.kind)] = kinds.get((direction, message.kind), 0) + 1
            if message.kind == wire.MSG_ACK:
                acks.append(message.sequence)
            if message.kind == wire.MSG_WRITE:
                writes.append(message.sequence)
            for record in message.records:
                if direction == wire.FROM_RDC:
                    values.setdefault(record.param_id, []).append(record)
        self.assertEqual(kinds, {(wire.FROM_RDC, wire.MSG_TELEMETRY): 1521,
                                 (wire.FROM_RDC, wire.MSG_ACK): 16,
                                 (wire.FROM_CLOUD, wire.MSG_WRITE): 16})
        # every write is acknowledged, in order
        self.assertEqual(writes, list(range(3, 19)))
        self.assertEqual(acks, writes)
        self.assertEqual(len(values), 415)
        self.assertEqual(values[0x058D][0].value, "123XXXXX4567")  # made up serial
        self.assertEqual(values[0x05AD][0].value, "CH-1000")
        self.assertEqual(values[0x0453][0].value, 134)  # battery 13.4 V
        self.assertEqual(values[0x0656][0].value, -20)  # engine temperature, null
        self.assertEqual(len(values[0x2715][0].raw), 50004)  # the event log
        # the exercise duration changes the app made (0x0E11)
        self.assertEqual([r.value for r in values[0x0E11]], [20, 21, 20, 19, 21])
        clock = wire.ticks_to_datetime(values[0x05DC][0].value)
        self.assertEqual((clock.year, clock.month), (2025, 2))

    def test_standby_capture(self):
        data, handshake, messages = load_capture(STANDBY_CAPTURE)
        self.assertIsNone(handshake)
        params = set()
        for _, direction, frame in messages:
            message = wire.decode_message(frame, direction)
            self.assertEqual(message.kind, wire.MSG_TELEMETRY)
            params.update(r.param_id for r in message.records)
        self.assertEqual(params, {0x0453, 0x045B, 0x05DC, 0x09E6, 0x09EC, 0x09FE})

    def test_capture_files_have_no_private_data(self):
        for path in (HANDSHAKE_CAPTURE, STANDBY_CAPTURE):
            data, handshake, messages = load_capture(path)
            self.assertEqual(sorted(data.keys()),
                             ["Comment", "Format", "Handshake", "Messages", "Version"])
            if handshake:
                self.assertEqual(handshake["cloud_greeting"][:8], rdc_capture.FAKE_TOKEN)
                self.assertEqual(handshake["rdc_response"][0x40:0x54],
                                 rdc_capture.FAKE_CREDENTIAL)
            for _, direction, frame in messages:
                for record in wire.decode_message(frame, direction).records:
                    if record.param_id in rdc_capture.PRIVATE_TEXT_PARAMS:
                        text = record.value
                        self.assertEqual(text, rdc_capture.fake_text(text), path)
            # nor a MAC address, network address or controller number:
            # replacing them again changes nothing
            for _, direction, frame in messages:
                message = wire.decode_message(frame, direction)
                self.assertTrue(capture_module.replace_numbers(frame, message) == frame, path)


class CaptureToolTests(unittest.TestCase):
    """rdc_capture.py without tshark: made up TCP segments."""

    def segments(self):
        token = b"REALTOK!"
        greeting = wire.build_greeting(token)
        response = wire.build_rdc_response(b"RDCTOKEN", b"C" * 20)
        identity = wire.build_telemetry([(0x058D, b"339ABCDE1554"), (0x05B1, b"5225900000"),
                                         (0x05AD, b"CH-1000")])
        event = wire.build_telemetry([(0x2715, b"\x01\x02" + b"339ABCDE1554" + b"\x03")])
        clock = wire.build_telemetry([(0x05DC, wire.encode_int64(638745648320000000))])
        rdc = response + identity + event + clock
        cloud = greeting + CONFIG + WRITE
        segments = [
            (0.0, "1", wire.FROM_CLOUD, 1, cloud[:576]),
            (0.1, "1", wire.FROM_RDC, 1, rdc[:300]),
            (0.15, "1", wire.FROM_RDC, 1, rdc[:300]),  # retransmitted
            (0.2, "1", wire.FROM_CLOUD, 577, cloud[576:]),
            (0.4, "1", wire.FROM_RDC, 301 + 400, rdc[300 + 400:]),  # out of order
            (0.3, "1", wire.FROM_RDC, 301, rdc[300:300 + 400]),
        ]
        return segments

    def test_reassemble(self):
        chunks = rdc_capture.reassemble([(0.0, 1, b"abc"), (0.1, 1, b"abc"),
                                         (0.3, 6, b"fg"), (0.2, 3, b"cde")])
        self.assertEqual(b"".join(c for _, c in chunks), b"abcdefg")
        # a gap ends the stream
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            chunks = rdc_capture.reassemble([(0.0, 1, b"abc"), (0.1, 10, b"xyz")])
        self.assertEqual(b"".join(c for _, c in chunks), b"abc")
        self.assertIn("6 bytes missing", output.getvalue())

    def test_take_bytes(self):
        chunks = [(1.0, b"abc"), (2.0, b"defg")]
        self.assertEqual(rdc_capture.take_bytes(chunks, 5), (b"abcde", 2.0))
        self.assertEqual(chunks, [(2.0, b"fg")])
        self.assertEqual(rdc_capture.take_bytes(chunks, 5), (None, None))

    def test_build_and_anonymize(self):
        capture = rdc_capture.build_capture(self.segments(), comment="test")
        self.assertIsNotNone(capture["Handshake"])
        self.assertEqual(capture["Handshake"]["config"], CONFIG)
        kinds = [wire.decode_message(f, d).kind for _, d, f in capture["Messages"]]
        self.assertEqual(kinds.count(wire.MSG_TELEMETRY), 3)
        self.assertEqual(kinds.count(wire.MSG_WRITE), 1)

        replaced = rdc_capture.anonymize(capture)
        self.assertEqual(sorted(w for _, _, w in replaced),
                         ["account id", "device credential", "device token",
                          "device token (response)", "serial number"])
        everything = b"".join(f for _, _, f in capture["Messages"])
        everything += b"".join(capture["Handshake"].values())
        for private in (b"REALTOK!", b"RDCTOKEN", b"C" * 20, b"339ABCDE1554", b"5225900000"):
            self.assertNotIn(private, everything)
        # also replaced inside the binary event record
        self.assertIn(b"\x01\x02123XXXXX4567\x03", everything)
        self.assertEqual(rdc_capture.readable_text(capture)[0x05AD], {"CH-1000"})

        output = rdc_capture.to_json(capture)
        self.assertEqual(output["Handshake"]["cloud_greeting"][:16],
                         binascii.hexlify(rdc_capture.FAKE_TOKEN).decode())


if __name__ == "__main__":
    unittest.main()
