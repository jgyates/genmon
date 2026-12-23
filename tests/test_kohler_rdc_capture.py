#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: test_kohler_rdc_capture.py
# PURPOSE: Tests for genmonlib/kohler_rdc_capture.py, the Kohler RDC2 capture
#          files genmon records (the kohler_rdc_capture setting):
#
#            - the private data (device token and credential, serial number,
#              account and controller ids) is never written, also in the
#              files after the first of a session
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
import os
import shutil
import sys
import tempfile
import unittest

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
PRIVATE = [TOKEN, TOKEN[::-1], CREDENTIAL, SERIAL, ACCOUNT, CONTROLLER_ID]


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


class AnonymizeTests(unittest.TestCase):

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
