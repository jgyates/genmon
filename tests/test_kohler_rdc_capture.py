#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: test_kohler_rdc_capture.py
# PURPOSE: Tests for genmonlib/kohler_rdc_capture.py, the Kohler RDC2 capture
#          files genmon records (the kohler_rdc_capture setting):
#
#            - the private data (device token and credential, serial number,
#              account and controller ids, MAC and network addresses) is never
#              written, also in the files after the first of a session
#            - the files load in the simulator (tests/sim/rdcsim.py)
#            - a new file for each session and at the size limit, the oldest
#              removed past the file limit
#            - a file left open (genmon stopped, power failure) is completed
#            - a session replaced by a newer one does not close its file
#            - a handshake not laid out as genmon knows it is left out (its
#              private values can not be found), and an all-zero value is
#              not treated as private
#
#          The recording of a relayed session by genmon's protocol is tested
#          in test_kohler_rdc.py.
#
#   USAGE: from the root of the repository:
#              python3 -m unittest discover -s tests
#          or only these tests:
#              python3 -m unittest tests.test_kohler_rdc_capture
#
# -------------------------------------------------------------------------------

import glob
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest
import zipfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))
sys.path.insert(0, TESTS_DIR)
sys.path.insert(0, os.path.join(TESTS_DIR, "sim"))

import rdcsim  # noqa: E402
from genmonlib import kohler_rdc_capture as capture_module  # noqa: E402
from genmonlib import kohler_rdc_wire as wire  # noqa: E402
from genmonlib.kohler_rdc_capture import CaptureRecorder  # noqa: E402

# made up "real" private values (the capture files in the repository already
# have the fake ones)
TOKEN = b"\xa1\xb2\xc3\xd4\xe5\xf6\x07\x18"
CREDENTIAL = bytes(range(0x80, 0x80 + wire.CREDENTIAL_SIZE))
SERIAL = b"GS9876ABCD21"
ACCOUNT = b"5550001234"
CONTROLLER_ID = b"AB998877-1"
CONTROLLER_NUMBER = b"\xa7\x31\x5c\x99"  # 0x05A1
MAC = b"\x00\x14\x6f\xde\xad\x42"
ADDRESS = bytes([10, 77, 88, 99])
PRIVATE = [TOKEN, TOKEN[::-1], CREDENTIAL, SERIAL, ACCOUNT, CONTROLLER_ID, CONTROLLER_NUMBER,
           MAC, ADDRESS]


def handshake():
    return {"cloud_greeting": wire.build_greeting(TOKEN),
            "rdc_response": wire.build_rdc_response(TOKEN[::-1], CREDENTIAL),
            "config": wire.build_config()}


def unknown_handshake():
    # another layout: zeros where the token is expected, the token and
    # credential elsewhere
    greeting = bytearray(wire.HANDSHAKE_SIZE)
    greeting[11] = 1
    greeting[32:32 + wire.TOKEN_SIZE] = TOKEN
    response = bytearray(wire.HANDSHAKE_SIZE)
    response[11] = 1
    response[32:32 + wire.TOKEN_SIZE] = TOKEN[::-1]
    response[0x100:0x100 + wire.CREDENTIAL_SIZE] = CREDENTIAL
    return {"cloud_greeting": bytes(greeting), "rdc_response": bytes(response),
            "config": wire.build_config()}


def identity_message():
    return wire.build_telemetry([(0x058D, SERIAL), (0x05B1, ACCOUNT), (0x0597, CONTROLLER_ID),
                                 (0x05AD, b"CH-1000")])


def value_message(volts=2400):
    return wire.build_telemetry([(0x09E6, wire.encode_int32(volts))])


def json_capture(data):
    # a capture file as kohler_rdc_capture's functions take it (bytes frames)
    return {"Messages": [(t, d, bytes.fromhex(h)) for t, d, h in data["Messages"]]}


class RecorderTests(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="kohler_rdc_capture_")
        self.addCleanup(shutil.rmtree, self.folder)
        self.logged = []

    def recorder(self, **options):
        recorder = CaptureRecorder(self.folder, log=self.logged.append, **options)
        self.addCleanup(recorder.close)
        return recorder

    def files(self):
        return sorted(glob.glob(os.path.join(self.folder, "kohler_rdc_*.json")))

    def assert_private_data_absent(self):
        for path in self.files():
            with open(path, "rb") as f:
                data = f.read()
            for value in PRIVATE:
                self.assertNotIn(value.hex().encode(), data, path)
                self.assertNotIn(value, data, path)

    def test_session(self):
        recorder = self.recorder()
        recorder.start_session(handshake(), "test")
        recorder.add(wire.FROM_RDC, identity_message())
        recorder.add(wire.FROM_RDC, value_message())
        recorder.add(wire.FROM_CLOUD, wire.build_write(3, [(0x0E11, wire.encode_int32(20))]))
        recorder.end_session()

        files = self.files()
        self.assertEqual(len(files), 1)
        self.assert_private_data_absent()
        capture = rdcsim.Capture.load(files[0])
        self.assertEqual(capture.greeting()[:wire.TOKEN_SIZE], capture_module.FAKE_TOKEN)
        self.assertEqual(capture.response()[wire.CREDENTIAL_OFFSET:wire.CREDENTIAL_OFFSET + wire.CREDENTIAL_SIZE],
                         capture_module.FAKE_CREDENTIAL)
        self.assertEqual(capture.config(), wire.build_config())
        self.assertEqual([d for _, d, _ in capture.messages], ["rdc", "rdc", "cloud"])
        records = {r.param_id: r.value for r in wire.decode_message(capture.messages[0][2], "rdc").records}
        self.assertEqual(records[0x058D], "XX1234XXXX56")
        self.assertEqual(records[0x05AD], "CH-1000")  # not private
        self.assertIn("test", capture.comment)
        self.assertEqual(recorder.messages, 3)

    def test_new_file_at_size_limit(self):
        recorder = self.recorder(max_file_bytes=2000)
        recorder.start_session(handshake())
        recorder.add(wire.FROM_RDC, identity_message())
        for volts in range(60):
            # each message carries the serial too, as the event log can
            recorder.add(wire.FROM_RDC, wire.build_telemetry([(0x09E6, wire.encode_int32(volts)),
                                                               (0x2715, b"\x00" + SERIAL)]))
        recorder.end_session()
        files = self.files()
        self.assertGreater(len(files), 2)
        self.assert_private_data_absent()
        count = 0
        for path in files:
            capture = rdcsim.Capture.load(path)  # every file is complete
            count += len(capture.messages)
        self.assertEqual(count, 61)
        self.assertIsNone(rdcsim.Capture.load(files[-1]).handshake)  # only in the first

    def test_old_files_removed(self):
        recorder = self.recorder(max_files=3)
        for _ in range(5):
            recorder.start_session(handshake())
            recorder.add(wire.FROM_RDC, value_message())
        recorder.end_session()
        self.assertEqual(len(self.files()), 3)
        self.assertEqual(recorder.files, 5)

    def test_open_file_completed(self):
        recorder = CaptureRecorder(self.folder, flush_seconds=0)
        recorder.start_session(handshake())
        recorder.add(wire.FROM_RDC, identity_message())
        recorder.add(wire.FROM_RDC, value_message())
        recorder.file.flush()
        path = recorder.path
        # genmon stopped: the file is not completed, the last line half written
        recorder.file.close()
        recorder.file = None
        with open(path) as f:
            data = f.read()
        with open(path, "w") as f:
            f.write(data[:-20])

        self.recorder()  # the next start
        capture = rdcsim.Capture.load(path)
        self.assertEqual(len(capture.messages), 1)
        self.assertTrue(any("completed" in m for m in self.logged))

        # nothing after the header
        recorder = CaptureRecorder(self.folder)
        recorder.start_session(handshake())
        recorder.file.close()
        recorder.file = None
        self.recorder()
        self.assertEqual(rdcsim.Capture.load(recorder.path).messages, [])

    def unzip(self, zip_path):
        # the zip's files, extracted: {name: Capture}
        out = tempfile.mkdtemp(prefix="kohler_rdc_zip_")
        self.addCleanup(shutil.rmtree, out)
        with zipfile.ZipFile(zip_path) as zip_file:
            zip_file.extractall(out)
            names = zip_file.namelist()
        for name in names:
            with open(os.path.join(out, name), "rb") as f:
                data = f.read()
            for value in PRIVATE:
                self.assertNotIn(value.hex().encode(), data, name)
        return {name: rdcsim.Capture.load(os.path.join(out, name)) for name in names}

    def test_zip_files(self):
        # Send Logs: the capture files as one zip, the one being recorded
        # completed in the zip and still recorded after
        recorder = self.recorder(max_file_bytes=1500, flush_seconds=3600)
        recorder.start_session(handshake())
        recorder.add(wire.FROM_RDC, identity_message())
        for volts in range(30):
            recorder.add(wire.FROM_RDC, value_message(volts))
        files = self.files()
        self.assertGreater(len(files), 1)
        zip_path = os.path.join(self.folder, "captures.zip")
        self.assertEqual(recorder.zip_files(zip_path), zip_path)

        captures = self.unzip(zip_path)
        self.assertEqual(sorted(captures), [os.path.basename(f) for f in files])
        self.assertEqual(sum(len(c.messages) for c in captures.values()), 31)
        self.assertIsNotNone(recorder.file)  # still recording
        recorder.add(wire.FROM_RDC, value_message())
        recorder.end_session()
        self.assertEqual(len(rdcsim.Capture.load(self.files()[-1]).messages),
                         len(captures[os.path.basename(files[-1])].messages) + 1)
        self.assertFalse(os.path.exists(zip_path + ".tmp"))

    def test_zip_newest_files_within_size(self):
        recorder = self.recorder()
        for count in range(5):
            recorder.start_session(handshake())
            for volts in range(200):
                recorder.add(wire.FROM_RDC, value_message(volts * count))
            recorder.end_session()
        files = self.files()
        self.assertEqual(len(files), 5)
        zip_path = os.path.join(self.folder, "captures.zip")

        # room for about two files: the two newest
        with open(files[-1], "rb") as f:
            one_file = len(capture_module.zlib.compress(f.read()))
        recorder.zip_files(zip_path, max_bytes=int(one_file * 2.5))
        self.assertEqual(sorted(self.unzip(zip_path)), [os.path.basename(f) for f in files[-2:]])

        # the newest always, even if it is larger
        recorder.zip_files(zip_path, max_bytes=10)
        self.assertEqual(sorted(self.unzip(zip_path)), [os.path.basename(files[-1])])

    def test_zip_no_files(self):
        recorder = self.recorder()
        zip_path = os.path.join(self.folder, "captures.zip")
        self.assertIsNone(recorder.zip_files(zip_path))
        self.assertFalse(os.path.exists(zip_path))

    def test_complete_capture(self):
        recorder = self.recorder()
        recorder.start_session(handshake())
        recorder.add(wire.FROM_RDC, value_message())
        recorder.end_session()
        with open(self.files()[0], "rb") as f:
            data = f.read()
        self.assertEqual(capture_module.complete_capture(data), data)  # already complete
        for cut in [5, 20]:
            with self.subTest(cut=cut):
                # the footer and part of the last line missing
                completed = capture_module.complete_capture(data[:-cut])
                self.assertTrue(completed.endswith(capture_module.FOOTER.encode()))
                json.loads(completed)

    def test_skipped_bytes(self):
        # bytes not read as messages: recorded with the private values
        # replaced, only when the handshake gave them
        recorder = self.recorder()
        recorder.start_session(handshake())
        recorder.add(wire.FROM_RDC, identity_message())
        recorder.add_skipped(wire.FROM_CLOUD, b"\x01\x02" + TOKEN + b"\x03" + SERIAL)
        recorder.add_skipped(wire.FROM_RDC, b"\x04\x05")
        recorder.add_skipped(wire.FROM_CLOUD, b"")
        recorder.end_session()
        self.assert_private_data_absent()
        capture = rdcsim.Capture.load(self.files()[0])
        self.assertEqual([d for _, d, _ in capture.messages], ["rdc", "cloud_skipped", "rdc_skipped"])
        self.assertEqual(capture.messages[1][2],
                         b"\x01\x02" + capture_module.FAKE_TOKEN + b"\x03" + b"XX1234XXXX56")
        self.assertEqual(len(capture.telemetry()), 1)  # the simulator replays messages only
        with open(self.files()[0]) as f:
            self.assertEqual(capture_module.readable_text(json_capture(json.load(f))),
                             {0x05AD: {"CH-1000"}, 0x058D: {"XX1234XXXX56"},
                              0x05B1: {"1234567890"}, 0x0597: {"XX123456-7"}})

        # not when the private values are not known
        for unknown in [None, unknown_handshake()]:
            with self.subTest(handshake=unknown):
                recorder.start_session(unknown)
                recorder.add_skipped(wire.FROM_CLOUD, b"\x01" + TOKEN)
                recorder.end_session()
                self.assertEqual(rdcsim.Capture.load(self.files()[-1]).messages, [])
        self.assert_private_data_absent()

    def test_other_messages(self):
        # messages of a layout genmon does not know (commands from the app and
        # the controller's answers): like skipped bytes, recorded with the
        # private values replaced, only when the handshake gave them
        command = struct.pack("<I", 16) + b"\xfe\x00\x00\x00" + TOKEN
        reply = bytes.fromhex("08000000fe000000")
        recorder = self.recorder()
        recorder.start_session(handshake())
        recorder.add(wire.FROM_RDC, identity_message())
        recorder.add(wire.FROM_CLOUD, command)
        recorder.add(wire.FROM_RDC, reply)
        recorder.end_session()
        self.assert_private_data_absent()
        capture = rdcsim.Capture.load(self.files()[0])
        self.assertEqual([d for _, d, _ in capture.messages], ["rdc", "cloud", "rdc"])
        self.assertEqual(capture.messages[1][2], command[:8] + capture_module.FAKE_TOKEN)
        self.assertEqual(capture.messages[2][2], reply)
        self.assertEqual(len(capture.telemetry()), 1)  # the answer is not replayed

        for unknown in [None, unknown_handshake()]:
            with self.subTest(handshake=unknown):
                recorder.start_session(unknown)
                recorder.add(wire.FROM_CLOUD, command)
                recorder.add(wire.FROM_RDC, reply)
                recorder.end_session()
                self.assertEqual(rdcsim.Capture.load(self.files()[-1]).messages, [])
        self.assert_private_data_absent()

    def test_replaced_session(self):
        recorder = self.recorder()
        first = recorder.start_session(handshake())
        second = recorder.start_session(handshake())
        recorder.end_session(first)  # the old session ends after the new one started
        self.assertIsNotNone(recorder.file)
        recorder.add(wire.FROM_RDC, value_message())
        recorder.end_session(second)
        self.assertIsNone(recorder.file)
        self.assertEqual(len(rdcsim.Capture.load(self.files()[-1]).messages), 1)

    def test_nothing_recorded_outside_a_session(self):
        recorder = self.recorder()
        recorder.add(wire.FROM_RDC, value_message())
        self.assertEqual(self.files(), [])

    def test_unknown_handshake_not_recorded(self):
        self.assertFalse(capture_module.handshake_layout_known(unknown_handshake()))
        self.assertTrue(capture_module.handshake_layout_known(handshake()))
        recorder = self.recorder()
        recorder.start_session(unknown_handshake(), "test")
        recorder.add(wire.FROM_RDC, identity_message())
        recorder.add(wire.FROM_RDC, value_message())
        recorder.end_session()
        files = self.files()
        self.assertEqual(len(files), 1)
        self.assert_private_data_absent()
        capture = rdcsim.Capture.load(files[0])
        self.assertIsNone(capture.handshake)
        self.assertIn("handshake not recorded", capture.comment)
        self.assertNotIn("continued", capture.comment)
        self.assertEqual(len(capture.messages), 2)  # the messages are still recorded
        records = {r.param_id: r.value for r in wire.decode_message(capture.messages[0][2], "rdc").records}
        self.assertEqual(records[0x058D], "XX1234XXXX56")
        self.assertTrue(any("not laid out as genmon knows it" in text for text in self.logged))

    def test_zero_values_not_private(self):
        # a token of zeros: not replaced, and the zeros in the messages stay
        zeros = {"cloud_greeting": wire.build_greeting(bytes(wire.TOKEN_SIZE)),
                 "rdc_response": wire.build_rdc_response(bytes(wire.TOKEN_SIZE), CREDENTIAL),
                 "config": wire.build_config()}
        recorder = self.recorder()
        recorder.start_session(zeros)
        message = wire.build_telemetry([(0x09E6, wire.encode_int32(0)), (0x09E7, bytes(16))])
        recorder.add(wire.FROM_RDC, message)
        recorder.end_session()
        self.assert_private_data_absent()  # the credential is replaced
        capture = rdcsim.Capture.load(self.files()[0])
        self.assertEqual(capture.messages[0][2], message)
        self.assertEqual(capture.greeting()[:wire.TOKEN_SIZE], bytes(wire.TOKEN_SIZE))


    def network_message(self):
        return wire.build_telemetry([(0x05A1, CONTROLLER_NUMBER), (0x0FA0, ADDRESS),
                                     (0x0FA2, bytes([255, 255, 255, 0])),
                                     (0x0FA6, bytes([1, 1, 1, 1])), (0x0FA8, bytes(4)),
                                     (0x0FAA, MAC + bytes(2)), (0x0FAE, ADDRESS)])

    def test_network_values_replaced(self):
        recorder = self.recorder()
        recorder.start_session(handshake())
        recorder.add(wire.FROM_RDC, self.network_message())
        # the MAC address and the controller number inside another value
        recorder.add(wire.FROM_RDC, wire.build_telemetry([(0x2715, b"\x07" + MAC + CONTROLLER_NUMBER)]))
        # the bytes of the name server's address in other values are kept
        other = wire.build_telemetry([(0x2716, bytes([1] * 9)), (0x09E6, bytes([1, 1, 1, 1]))])
        recorder.add(wire.FROM_RDC, other)
        recorder.add(wire.FROM_CLOUD, wire.build_write(3, [(0x0E11, wire.encode_int32(20)),
                                                           (0x0F3D, ADDRESS)]))
        recorder.end_session()
        self.assert_private_data_absent()
        messages = rdcsim.Capture.load(self.files()[0]).messages
        self.assertEqual(len(messages), 4)
        records = {r.param_id: r.raw for r in wire.decode_message(messages[0][2], "rdc").records}
        self.assertEqual(records, {
            0x05A1: bytes([0x12, 0x34, 0x56, 0x78]), 0x0FA0: bytes([192, 0, 2, 10]),
            0x0FA2: bytes([255, 255, 255, 0]), 0x0FA6: bytes([192, 0, 2, 2]), 0x0FA8: bytes(4),
            0x0FAA: bytes([0x00, 0x14, 0x6F, 0x12, 0x34, 0x56, 0, 0]),
            0x0FAE: bytes([192, 0, 2, 20])})
        self.assertEqual(messages[2][2], other)
        records = {r.param_id: r.raw for r in wire.decode_message(messages[3][2], "cloud").records}
        self.assertEqual(records, {0x0E11: wire.encode_int32(20), 0x0F3D: bytes([192, 0, 2, 10])})

    def test_short_texts_replaced(self):
        # texts of 4 and 8 characters, which are decoded as numbers
        recorder = self.recorder()
        recorder.start_session(handshake())
        recorder.add(wire.FROM_RDC, wire.build_telemetry([(0x058D, b"GM775533"), (0x0597, b"AB98")]))
        recorder.end_session()
        message = wire.decode_message(rdcsim.Capture.load(self.files()[0]).messages[0][2], "rdc")
        self.assertEqual([r.raw for r in message.records], [b"XX123456", b"XX12"])


class AnonymizeTests(unittest.TestCase):

    def test_network_values_replaced(self):
        message = wire.build_telemetry([(0x0FA0, ADDRESS), (0x0FAA, MAC + bytes(2)),
                                        (0x05A1, CONTROLLER_NUMBER)])
        capture = {"Handshake": None, "Messages": [[0.0, "rdc", message]]}
        capture_module.anonymize(capture)
        for value in (ADDRESS, MAC, CONTROLLER_NUMBER):
            self.assertNotIn(value, capture["Messages"][0][2])
        once = [list(m) for m in capture["Messages"]]
        capture_module.anonymize(capture)  # again changes nothing
        self.assertEqual(capture["Messages"], once)

    def test_unknown_handshake_left_out(self):
        capture = {"Handshake": unknown_handshake(), "Messages": [[0.0, "rdc", identity_message()]]}
        capture_module.anonymize(capture)
        self.assertIsNone(capture["Handshake"])
        self.assertNotIn(SERIAL, capture["Messages"][0][2])

    def test_known_handshake_kept(self):
        capture = {"Handshake": handshake(), "Messages": [[0.0, "rdc", identity_message()]]}
        capture_module.anonymize(capture)
        self.assertEqual(capture["Handshake"]["cloud_greeting"][:wire.TOKEN_SIZE], capture_module.FAKE_TOKEN)


if __name__ == "__main__":
    unittest.main()
