#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: test_kohler_rdc.py
# PURPOSE: Tests for the Kohler RDC2 controller support:
#
#          genmonlib/kohler_rdc_protocol.py, run on this computer with the
#          controller and cloud simulators of tests/sim/rdcsim.py:
#            - proxy: the session is relayed to the cloud, the values are
#              read on the way, writes from the cloud reach the controller,
#              the handshake is saved (only readable by its owner)
#            - the session is recorded to a capture file when asked
#            - local: genmon stands in for the cloud with the saved handshake
#            - auto: relays while the cloud can be reached, else local
#            - the cloud mode chosen for each state
#            - simulation from a register file and from a capture
#            - the DNS reply parser
#
#          genmonlib/kohler_rdc.py with data/kohler_rdc/Kohler_RDC2.json:
#            - the status, maintenance and outage pages and the base status
#              from the values of a capture
#            - the account id and large values are not kept
#            - the import file: every value shown is listed
#
#   USAGE: from the root of the repository:
#              python3 -m unittest discover -s tests
#          or only these tests:
#              python3 -m unittest tests.test_kohler_rdc
#
# -------------------------------------------------------------------------------

import binascii
import datetime
import glob
import json
import logging
import os
import re
import shutil
import socket
import stat
import struct
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from unittest import mock

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(TESTS_DIR)
sys.path.insert(0, REPO_DIR)
sys.path.insert(0, TESTS_DIR)
sys.path.insert(0, os.path.join(TESTS_DIR, "sim"))

from addon_fixture import FakeThread  # noqa: E402

import genmonlib.controller  # noqa: E402
import genmonlib.kohler_rdc_protocol as protocol_module  # noqa: E402
import rdcsim  # noqa: E402
from genmonlib import kohler_rdc_wire as wire  # noqa: E402
from genmonlib.kohler_rdc import KohlerRDC  # noqa: E402
from genmonlib.kohler_rdc_capture import CaptureRecorder  # noqa: E402
from genmonlib.kohler_rdc_protocol import KohlerRDCProtocol  # noqa: E402
from genmonlib.myconfig import MyConfig  # noqa: E402

CAPTURES = os.path.join(TESTS_DIR, "sim", "captures")
HANDSHAKE_CAPTURE = os.path.join(CAPTURES, "kohler_rdc_handshake.json")
STANDBY_CAPTURE = os.path.join(CAPTURES, "kohler_rdc_standby.json")
IMPORT_FILE = os.path.join(REPO_DIR, "data", "kohler_rdc", "Kohler_RDC2.json")


def wait_for(condition, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.02)
    return condition()


def quiet(text):
    pass


class Collect(logging.Handler):
    def __init__(self):
        super(Collect, self).__init__()
        self.messages = []

    def emit(self, record):
        self.messages.append(record.getMessage())


def close_logs():
    for name in ["kohler_rdc", "kohler_rdc_console"]:
        logger = logging.getLogger(name)
        for handler in list(logger.handlers):
            handler.close()
            logger.removeHandler(handler)


def rdc_messages(path):
    """The messages from the controller in a capture, decoded."""
    with open(path) as f:
        data = json.load(f)
    return [wire.decode_message(binascii.unhexlify(h), wire.FROM_RDC)
            for t, d, h in data["Messages"] if d == wire.FROM_RDC]


class ConfigMixin(object):

    def make_config(self, **settings):
        self.folder = tempfile.mkdtemp(prefix="kohler_rdc_")
        self.addCleanup(shutil.rmtree, self.folder)
        shutil.copy(os.path.join(REPO_DIR, "conf", "genmon.conf"), self.folder)
        config = MyConfig(filename=os.path.join(self.folder, "genmon.conf"), section="GenMon")
        values = {"controllertype": "kohler_rdc", "loglocation": self.folder}
        values.update(settings)
        for key, value in values.items():
            config.WriteValue(key, str(value))
        self.addCleanup(close_logs)
        return config


# -------------------------------------------------------------------------------
class ProtocolTests(ConfigMixin, unittest.TestCase):

    def setUp(self):
        # no internet checks from the tests: each test sets the state
        self.internet = False
        self.cloud_reachable = None
        self.doh = {}  # name: addresses from DNS over HTTPS
        self.doh_asked = []
        patches = [
            mock.patch.object(KohlerRDCProtocol, "InternetActive", lambda s: self.internet),
            mock.patch.object(protocol_module, "resolve_with_doh", self.fake_doh),
            mock.patch.object(KohlerRDCProtocol, "CheckCloudReachable", lambda s: self.cloud_reachable),
            mock.patch.object(KohlerRDCProtocol, "InternetCheckSeconds", 0.1),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.values = {}

    def update(self, register, value):
        self.values[register] = value

    def fake_doh(self, name, servers=None, timeout=5.0):
        self.doh_asked.append(name)
        return list(self.doh.get(name, []))

    def start_protocol(self, cloud=None, handshake_file=True, saved_handshake=None, **settings):
        options = {"kohler_rdc_port": 0, "kohler_rdc_listen_address": "127.0.0.1",
                   "kohler_rdc_cloud_address": "127.0.0.1", "kohler_rdc_dns_server": ""}
        if cloud is not None:
            options["kohler_rdc_cloud_port"] = cloud.port
        options.update(settings)
        config = self.make_config(**options)
        if saved_handshake is not None:
            self.save_handshake(saved_handshake)
        if handshake_file is True:
            handshake_file = os.path.join(self.folder, protocol_module.HANDSHAKE_FILE)
        protocol = KohlerRDCProtocol(self.update, config=config, handshake_file=handshake_file)
        self.addCleanup(protocol.Close)
        self.assertTrue(wait_for(lambda: protocol.ServerSocket is not None))
        return protocol

    def start_cloud(self, capture_path=HANDSHAKE_CAPTURE, **options):
        capture = rdcsim.Capture.load(capture_path)
        cloud = rdcsim.CloudSimulator(capture, port=0, log=quiet, **options).start()
        self.addCleanup(cloud.stop)
        self.assertTrue(cloud.listening.wait(5))
        return capture, cloud

    def start_rdc(self, protocol, capture_path=HANDSHAKE_CAPTURE, **options):
        capture = rdcsim.Capture.load(capture_path)
        settings = {"speed": 0, "retry_delay": 0.2, "log": quiet}
        settings.update(options)
        rdc = rdcsim.RDCSimulator(capture, port=protocol.Port, **settings).start()
        self.addCleanup(rdc.stop)
        return rdc

    def save_handshake(self, capture_path=HANDSHAKE_CAPTURE):
        """A saved handshake, as an earlier proxy session leaves it."""
        capture = rdcsim.Capture.load(capture_path)
        path = os.path.join(self.folder, protocol_module.HANDSHAKE_FILE)
        with open(path, "w") as f:
            json.dump({"cloud_greeting": binascii.hexlify(capture.greeting()).decode(),
                       "rdc_response": binascii.hexlify(capture.response()).decode(),
                       "config": binascii.hexlify(capture.config()).decode(),
                       "saved": "2026-12-20 12:00:00"}, f)
        return capture

    def test_proxy(self):
        capture, cloud = self.start_cloud()
        protocol = self.start_protocol(cloud, kohler_rdc_cloud_mode="proxy")
        rdc = self.start_rdc(protocol)
        sent = len(capture.telemetry())
        self.assertTrue(wait_for(lambda: cloud.stats["received"] >= sent))
        self.assertTrue(wait_for(lambda: protocol.RxPacketCount >= sent))
        self.assertEqual(protocol.Mode, protocol_module.MODE_PROXY)
        self.assertEqual(protocol.CloudConnectedTo, "127.0.0.1")
        self.assertEqual(cloud.responses, [capture.response()])

        # the values, as the controller class gets them
        self.assertEqual(self.values["044c"], "00000000")
        self.assertEqual(self.values["0453"], "%08x" % 133)
        self.assertEqual(binascii.unhexlify(self.values["05ad"]), b"CH-1000")
        self.assertEqual(protocol.Stats["Decode Errors"], 0)

        # a write from the cloud reaches the controller, its ack the cloud
        sequence = cloud.send_write([(0x0E11, wire.encode_int32(30))])
        self.assertTrue(wait_for(lambda: sequence in cloud.acks))
        self.assertTrue(wait_for(lambda: self.values.get("0e11") == "%08x" % 30))
        self.assertEqual(rdc.values[0x0E11].value, 30)
        self.assertEqual(protocol.Stats["Cloud Writes"], 1)

        # the handshake is saved, only readable by genmon's user
        path = os.path.join(self.folder, protocol_module.HANDSHAKE_FILE)
        self.assertTrue(wait_for(lambda: os.path.isfile(path)))
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path) as f:
            saved = json.load(f)
        self.assertEqual(binascii.unhexlify(saved["cloud_greeting"]), capture.greeting())
        self.assertEqual(binascii.unhexlify(saved["rdc_response"]), capture.response())
        self.assertEqual(binascii.unhexlify(saved["config"]), capture.config())
        # the cloud name the controller reported is kept, and used after a restart
        self.assertEqual(protocol.ReportedCloudHost, "devices.kohler.com")
        self.assertEqual(saved["cloud_host"], "devices.kohler.com")
        self.assertEqual(protocol.CloudHostNames()[0], "devices.kohler.com")

        # the handshake is never written to the log
        with open(os.path.join(self.folder, "kohler_rdc.log")) as f:
            log = f.read()
        self.assertNotIn(saved["rdc_response"][:40], log)

        stats = {k: v for entry in protocol.GetCommStats() for k, v in entry.items()}
        self.assertEqual(stats["Connection Mode"], "proxy")
        self.assertEqual(stats["Kohler Cloud"], "127.0.0.1")
        # named for the controller and the cloud, not modbus master / slave
        self.assertRegex(stats["Packet Count"], r"^Controller: [1-9][0-9]*, Cloud: [0-9]+$")

    def test_proxy_recorded(self):
        # the kohler_rdc_capture setting (see also test_kohler_rdc_capture.py)
        capture, cloud = self.start_cloud()
        protocol = self.start_protocol(cloud, kohler_rdc_cloud_mode="proxy", kohler_rdc_capture=True)
        self.start_rdc(protocol)
        sent = len(capture.telemetry())
        self.assertTrue(wait_for(lambda: cloud.stats["received"] >= sent))
        self.assertIsNotNone(protocol.Recorder)
        self.assertTrue(wait_for(lambda: protocol.Recorder.messages >= sent))
        stats = {k: v for entry in protocol.GetCommStats() for k, v in entry.items()}
        self.assertIn("Capture", stats)
        protocol.Close()
        files = glob.glob(os.path.join(self.folder, protocol_module.CAPTURE_FOLDER, "kohler_rdc_*.json"))
        self.assertEqual(len(files), 1)
        recorded = rdcsim.Capture.load(files[0])
        self.assertEqual(recorded.greeting(), capture.greeting())
        self.assertEqual(len(recorded.telemetry()), sent)

    def test_proxy_cloud_data_not_read(self):
        # data from the cloud genmon does not read as messages (Rehlko cloud,
        # commands from the Kohler app, discussion #1161): passed on, counted,
        # logged once and recorded (the private values replaced in it: see
        # test_kohler_rdc_capture.py)
        capture, cloud = self.start_cloud()
        protocol = self.start_protocol(cloud, kohler_rdc_cloud_mode="proxy", kohler_rdc_capture=True)
        self.start_rdc(protocol)
        self.assertTrue(wait_for(lambda: cloud.streaming.is_set() and protocol.Recorder.messages > 0))
        data = b"\xee" * 20
        self.assertTrue(cloud.send_raw(data))
        self.assertTrue(cloud.send_raw(b"\xdd" * 20))
        self.assertTrue(wait_for(lambda: protocol.Stats["Cloud Bytes Skipped"] >= len(data) + 12))
        self.assertEqual(protocol.Stats["Bytes Skipped"], 0)
        stats = {k: v for entry in protocol.GetCommStats() for k, v in entry.items()}
        self.assertIn("Cloud Bytes Skipped", stats)
        protocol.Close()

        with open(os.path.join(self.folder, "kohler_rdc.log")) as f:
            log = f.read()
        self.assertEqual(log.count("The Kohler cloud sent data genmon does not read as messages"), 1)
        files = glob.glob(os.path.join(self.folder, protocol_module.CAPTURE_FOLDER, "kohler_rdc_*.json"))
        recorded = rdcsim.Capture.load(files[0])
        skipped = b"".join(f for _, d, f in recorded.messages if d == "cloud_skipped")
        self.assertTrue(skipped.startswith(data), skipped)
        self.assertGreater(len(recorded.telemetry()), 0)  # the messages still recorded

    def test_proxy_cloud_command(self):
        # a command from the Kohler app through the Rehlko cloud (#1161): read
        # whole, passed on, answered by the controller, counted, logged and
        # recorded; nothing skipped
        command = bytes.fromhex("0c000000fe") + bytes(range(1, 8))
        capture, cloud = self.start_cloud()
        protocol = self.start_protocol(cloud, kohler_rdc_cloud_mode="proxy", kohler_rdc_capture=True)
        rdc = self.start_rdc(protocol)
        self.assertTrue(wait_for(lambda: cloud.streaming.is_set() and protocol.Recorder.messages > 0))
        self.assertTrue(cloud.send_raw(command))
        self.assertTrue(wait_for(lambda: protocol.Stats["Command Replies"] == 1))
        self.assertEqual(rdc.stats["commands"], 1)
        # genmon counts the reply before it passes it on: give the cloud
        # simulator time to read it
        self.assertTrue(wait_for(lambda: len(cloud.replies) > 0))
        self.assertEqual(cloud.replies, [rdcsim.command_reply(command)])
        self.assertEqual(protocol.Stats["Cloud Commands"], 1)
        self.assertEqual(protocol.Stats["Cloud Bytes Skipped"], 0)
        self.assertEqual(protocol.Stats["Bytes Skipped"], 0)
        self.assertEqual(protocol.Stats["Decode Errors"], 0)
        stats = {k: v for entry in protocol.GetCommStats() for k, v in entry.items()}
        self.assertEqual((stats["Cloud Commands"], stats["Command Replies"]), ("1", "1"))
        protocol.Close()

        with open(os.path.join(self.folder, "kohler_rdc.log")) as f:
            log = f.read()
        self.assertIn("The Kohler cloud sent a command genmon does not read yet (12 bytes): "
                      + command.hex(), log)
        self.assertNotIn("does not read as messages", log)
        files = glob.glob(os.path.join(self.folder, protocol_module.CAPTURE_FOLDER, "kohler_rdc_*.json"))
        recorded = rdcsim.Capture.load(files[0])
        self.assertIn([wire.FROM_CLOUD, command], [[d, f] for _, d, f in recorded.messages])
        self.assertIn([wire.FROM_RDC, rdcsim.command_reply(command)],
                      [[d, f] for _, d, f in recorded.messages])

    def start_streaming(self, mode="proxy", **settings):
        """A session with the controller simulator, relayed (proxy) or with
        genmon standing in for the cloud (local)."""
        if mode == "local":
            cloud = None
            protocol = self.start_protocol(None, saved_handshake=HANDSHAKE_CAPTURE,
                                           kohler_rdc_cloud_mode="local", **settings)
        else:
            _, cloud = self.start_cloud()
            protocol = self.start_protocol(cloud, kohler_rdc_cloud_mode="proxy", **settings)
        rdc = self.start_rdc(protocol)
        self.assertTrue(wait_for(lambda: rdc.replay_done.is_set() and protocol.RxPacketCount > 0))
        self.assertEqual(protocol.Mode, mode)
        return protocol, rdc, cloud

    def test_genmon_write(self):
        # an exercise setting written by genmon (kohler_rdc_exercise_commands):
        # the controller takes it and reports the new value; its ack is
        # genmon's, not passed on to the cloud (which sent no write)
        protocol, rdc, cloud = self.start_streaming()
        error = protocol.WriteValues([(wire.EXERCISE_MODE_PARAM, wire.encode_int32(2))], "exercise mode 2")
        self.assertIsNone(error)
        self.assertEqual(rdc.values[wire.EXERCISE_MODE_PARAM].value, 2)
        self.assertTrue(wait_for(lambda: self.values.get("0e12") == "%08x" % 2))
        # the cloud gets the new value (it has the one from before already)
        self.assertTrue(wait_for(lambda: cloud.values[wire.EXERCISE_MODE_PARAM].value == 2))
        self.assertEqual(cloud.acks, [])
        self.assertEqual(protocol.Stats["Sent by genmon"], 1)
        self.assertEqual(protocol.Stats["Bytes Skipped"], 0)
        # written as the Rehlko cloud writes: sequence 0x00fe
        self.assertEqual(protocol.CloudSequence, wire.COMMAND_MARKER)

        # the cloud's writes and their acks still pass, and the data from the
        # controller is passed on as it comes again
        sequence = cloud.send_write([(0x0E11, wire.encode_int32(25))])
        self.assertTrue(wait_for(lambda: sequence in cloud.acks))
        self.assertEqual(cloud.acks, [sequence])
        self.assertFalse(protocol.AwaitingGenmon())
        # genmon's next write uses the cloud's sequence
        self.assertIsNone(protocol.WriteValues([(0x0E11, wire.encode_int32(20))], "duration"))
        self.assertEqual(protocol.CloudSequence, sequence)
        self.assertEqual(rdc.values[0x0E11].value, 20)
        self.assertEqual(cloud.acks, [sequence])
        protocol.Close()
        with open(os.path.join(self.folder, "kohler_rdc.log")) as f:
            log = f.read()
        self.assertIn("Sent to the controller: exercise mode 2 (", log)
        self.assertIn("The controller answered: exercise mode 2: OK", log)

    def test_genmon_command(self):
        # Start an Exercise from genmon: the controller's answer is not passed
        # on to the cloud
        protocol, rdc, cloud = self.start_streaming()
        error = protocol.SendCommand(wire.COMMAND_START_EXERCISE, 0x13, "start an exercise, Unloaded Cycle")
        self.assertIsNone(error)
        self.assertEqual(rdc.commands, [bytes.fromhex("0c000000fe00050000001300")])
        sequence = cloud.send_write([(0x0E11, wire.encode_int32(25))])
        self.assertTrue(wait_for(lambda: sequence in cloud.acks))
        self.assertEqual(cloud.replies, [])
        self.assertEqual(protocol.Stats["Cloud Commands"], 0)

    def test_genmon_request_refused(self):
        # the controller answers but refuses: an error, not OK, and the value
        # stays as it was
        protocol, rdc, cloud = self.start_streaming()
        before = rdc.values[wire.EXERCISE_MODE_PARAM].value
        rdc.refuse = True
        self.assertEqual(protocol.WriteValues([(wire.EXERCISE_MODE_PARAM, wire.encode_int32(4))], "mode 4"),
                         protocol_module.REFUSED)
        self.assertEqual(protocol.SendCommand(wire.COMMAND_START_EXERCISE, 0x27, "start eco"),
                         protocol_module.REFUSED)
        self.assertEqual(rdc.values[wire.EXERCISE_MODE_PARAM].value, before)
        rdc.refuse = False
        self.assertIsNone(protocol.WriteValues([(wire.EXERCISE_MODE_PARAM, wire.encode_int32(2))], "mode 2"))
        self.assertEqual((cloud.acks, cloud.replies), ([], []))
        protocol.Close()
        with open(os.path.join(self.folder, "kohler_rdc.log")) as f:
            log = f.read()
        self.assertIn("The controller answered: mode 4: refused (status 1, result -1)", log)
        self.assertIn("The controller answered: start eco: refused (result -21)", log)
        self.assertIn("The controller answered: mode 2: OK", log)

    def test_genmon_and_cloud_writes_together(self):
        # a write from the cloud and one from genmon at the same time: each
        # gets its own answer
        protocol, rdc, cloud = self.start_streaming()
        results = []
        for _ in range(5):
            sender = threading.Thread(target=lambda: results.append(
                protocol.WriteValues([(0x0E12, wire.encode_int32(4))], "mode 4")))
            sequence = cloud.send_write([(0x0E11, wire.encode_int32(25))])
            sender.start()
            sender.join(15)
            self.assertTrue(wait_for(lambda: sequence in cloud.acks))
        self.assertEqual(results, [None] * 5)
        self.assertEqual(len(cloud.acks), 5)
        self.assertEqual(protocol.Stats["Sent by genmon"], 5)

    def test_relay_split_messages(self):
        # what the cloud gets from the controller is the controller's data, in
        # any pieces, without genmon's answers only
        class Sink(object):
            def __init__(self):
                self.data = bytearray()

            def sendall(self, data):
                self.data += data

        protocol = self.start_protocol(None, kohler_rdc_cloud_mode="proxy")
        telemetry = wire.build_telemetry([(0x0453, wire.encode_int32(134)), (0x2715, bytes(300))])
        ack = wire.build_ack(wire.COMMAND_MARKER)
        reply = wire.COMMAND_REPLY
        for genmon in (False, True):
            for size in (1, 5, 7, 64, 1000):
                with self.subTest(genmon=genmon, size=size):
                    # the cloud's write and genmon's write answered, in order,
                    # then genmon's command (after a cloud command)
                    stream = telemetry + ack + telemetry + ack + telemetry + reply + reply + telemetry
                    expected = telemetry + ack + telemetry + (b"" if genmon else ack) + telemetry + reply + (
                        b"" if genmon else reply) + telemetry
                    requests = []
                    with protocol.Lock:
                        protocol.Awaiting[protocol_module.REPLY_ACK].append((None, time.time()))
                        protocol.Awaiting[protocol_module.REPLY_COMMAND].append((None, time.time()))
                        for reply_kind in (protocol_module.REPLY_ACK, protocol_module.REPLY_COMMAND):
                            request = protocol_module.ControllerRequest(b"", reply_kind, "test")
                            requests.append(request)
                            protocol.Awaiting[reply_kind].append((request if genmon else None, time.time()))
                    sink = Sink()
                    reader = wire.MessageReader(wire.FROM_RDC)
                    by_message = False
                    for start in range(0, len(stream), size):
                        by_message = protocol.RelayFromRDC(stream[start:start + size], sink, reader, by_message)
                    self.assertEqual(bytes(sink.data), expected)
                    self.assertFalse(by_message)
                    self.assertEqual([r.done.is_set() for r in requests], [genmon, genmon])
                    self.assertFalse(any(protocol.Awaiting.values()))

    def test_genmon_write_local(self):
        # standing in for the cloud, genmon's writes and commands work the same
        protocol, rdc, _ = self.start_streaming("local")
        self.assertIsNone(protocol.WriteValues([(0x0E12, wire.encode_int32(3))], "mode 3"))
        self.assertEqual(rdc.values[0x0E12].value, 3)
        self.assertIsNone(protocol.SendCommand(wire.COMMAND_START_EXERCISE, 0x27, "eco"))
        self.assertEqual(rdc.commands, [wire.build_command(wire.COMMAND_START_EXERCISE, 0x27)])

    def test_genmon_write_not_connected(self):
        protocol = self.start_protocol(None, kohler_rdc_cloud_mode="proxy")
        self.assertEqual(protocol.WriteValues([(0x0E12, wire.encode_int32(3))], "mode 3"),
                         "The controller is not connected to genmon")
        self.assertEqual(list(protocol.Outbox), [])

    def test_genmon_request_not_answered(self):
        # no answer in REPLY_TIMEOUT: the request fails and is no longer waited for
        protocol = self.start_protocol(None, kohler_rdc_cloud_mode="proxy")
        request = protocol_module.ControllerRequest(b"", protocol_module.REPLY_ACK, "mode 3")
        with protocol.Lock:
            protocol.Awaiting[protocol_module.REPLY_ACK].append(
                (request, time.time() - protocol_module.REPLY_TIMEOUT - 1))
            protocol.Awaiting[protocol_module.REPLY_COMMAND].append((None, time.time()))
            protocol.ExpireReplies()
        self.assertEqual(request.error, "No answer from the controller")
        self.assertEqual(len(protocol.Awaiting[protocol_module.REPLY_ACK]), 0)
        self.assertEqual(len(protocol.Awaiting[protocol_module.REPLY_COMMAND]), 1)
        # an ack that is not accepted
        request = protocol_module.ControllerRequest(b"", protocol_module.REPLY_ACK, "mode 3")
        protocol.Awaiting[protocol_module.REPLY_ACK].append((request, time.time()))
        ack = wire.decode_message(wire.build_ack(0xFE, status=0), wire.FROM_RDC)
        self.assertTrue(protocol.MatchReply(ack))
        self.assertEqual(request.error, protocol_module.REFUSED)
        # the session ends: what waits fails
        request = protocol_module.ControllerRequest(b"", protocol_module.REPLY_ACK, "mode 3")
        protocol.Outbox.append(request)
        protocol.ResetRequests("ended")
        self.assertEqual(request.error, "ended")
        self.assertEqual(list(protocol.Outbox), [])

    def test_app_start_exercise_logged(self):
        # Start an Exercise in the Kohler app is logged by its type
        protocol, rdc, cloud = self.start_streaming()
        self.assertTrue(cloud.send_raw(wire.build_command(wire.COMMAND_START_EXERCISE, 0x12)))
        self.assertTrue(wait_for(lambda: len(cloud.replies) == 1))
        self.assertEqual(cloud.replies, [wire.COMMAND_REPLY])
        protocol.Close()
        with open(os.path.join(self.folder, "kohler_rdc.log")) as f:
            log = f.read()
        self.assertIn("The Kohler app started an exercise: Unloaded Full Speed", log)
        self.assertEqual(protocol_module.start_exercise_type(wire.build_command(5, 0x55)), "Unknown (0x55)")
        self.assertIsNone(protocol_module.start_exercise_type(wire.build_command(6, 0x11)))

    def test_command_log_private(self):
        # the device keys and the texts that identify the generator are
        # replaced in the logged commands; not shown if they are not known
        token, credential = b"\x11" * wire.TOKEN_SIZE, b"\x22" * wire.CREDENTIAL_SIZE
        protocol = self.start_protocol()
        command = struct.pack("<I", 12 + len(token)) + bytes(8) + token
        self.assertIn("not shown", protocol.LoggableHex(command))
        protocol.SetSessionPrivate({"cloud_greeting": wire.build_greeting(token),
                                    "rdc_response": wire.build_rdc_response(token, credential),
                                    "config": wire.build_config()})
        text = protocol.LoggableHex(command + credential)
        self.assertNotIn(token.hex(), text)
        self.assertNotIn(credential.hex(), text)
        self.assertTrue(text.startswith(command[:12].hex()), text)
        long_text = protocol.LoggableHex(bytes(protocol_module.CLOUD_COMMAND_LOG_BYTES + 1))
        self.assertTrue(long_text.endswith("..."), long_text)
        protocol.SetSessionPrivate({"cloud_greeting": b"\x00" * 10, "rdc_response": b"", "config": b""})
        self.assertIn("not shown", protocol.LoggableHex(command))

    def test_local(self):
        protocol = self.start_protocol(saved_handshake=HANDSHAKE_CAPTURE,
                                       kohler_rdc_cloud_mode="local", kohler_rdc_cloud_port=1)
        self.assertIsNotNone(protocol.Handshake)
        rdc = self.start_rdc(protocol, STANDBY_CAPTURE)
        self.assertTrue(wait_for(lambda: rdc.replay_done.is_set()))
        self.assertTrue(wait_for(lambda: "09e6" in self.values))
        self.assertEqual(protocol.Mode, protocol_module.MODE_LOCAL)
        self.assertIsNone(protocol.CloudConnectedTo)
        # the clock keeps coming after the capture
        clock = self.values["05dc"]
        self.assertTrue(wait_for(lambda: self.values["05dc"] != clock, 5))
        self.assertEqual(rdc.stats["errors"], 0)

    def test_auto_without_internet_is_local(self):
        protocol = self.start_protocol(saved_handshake=HANDSHAKE_CAPTURE,
                                       kohler_rdc_cloud_mode="auto", kohler_rdc_cloud_port=1)
        self.start_rdc(protocol, STANDBY_CAPTURE)
        self.assertTrue(wait_for(lambda: "09e6" in self.values))
        self.assertEqual(protocol.Mode, protocol_module.MODE_LOCAL)

    def test_auto_relays_at_startup(self):
        # the internet works when genmon starts: the controller's first
        # session is relayed to the cloud, without waiting for the internet
        # to be stable (it was standing in for the cloud for 5 minutes)
        self.internet = True
        self.cloud_reachable = "127.0.0.1"
        capture, cloud = self.start_cloud(STANDBY_CAPTURE)
        protocol = self.start_protocol(cloud, saved_handshake=STANDBY_CAPTURE,
                                       kohler_rdc_cloud_mode="auto")
        self.assertEqual(protocol.StableSeconds, 300)
        self.start_rdc(protocol, STANDBY_CAPTURE)
        self.assertTrue(wait_for(lambda: cloud.stats["received"] > 0))
        self.assertEqual(protocol.Mode, protocol_module.MODE_PROXY)
        self.assertEqual(protocol.Stats["Sessions"], 1)

    def test_auto_waits_after_an_outage(self):
        # after an outage, the internet must be up StableSeconds again
        self.internet = True
        protocol = self.start_protocol(kohler_rdc_cloud_mode="auto")
        self.assertTrue(wait_for(protocol.InternetStable))
        self.internet = False
        self.assertTrue(wait_for(lambda: not protocol.InternetUp))
        self.internet = True
        self.assertTrue(wait_for(lambda: protocol.InternetUp))
        self.assertFalse(protocol.InternetStable())

    def test_auto_down_at_startup_waits(self):
        # no internet when genmon starts: when it comes, it must be stable
        protocol = self.start_protocol(kohler_rdc_cloud_mode="auto")
        self.assertTrue(protocol.InternetChecked.wait(5))
        self.internet = True
        self.assertTrue(wait_for(lambda: protocol.InternetUp))
        self.assertFalse(protocol.InternetStable())

    def test_auto_goes_back_to_the_cloud(self):
        capture, cloud = self.start_cloud(STANDBY_CAPTURE)
        protocol = self.start_protocol(cloud, saved_handshake=STANDBY_CAPTURE,
                                       kohler_rdc_cloud_mode="auto",
                                       kohler_rdc_internet_stable_seconds=0)
        self.start_rdc(protocol, STANDBY_CAPTURE, loop=True)
        self.assertTrue(wait_for(lambda: protocol.Mode == protocol_module.MODE_LOCAL))
        # the internet comes back: the local session is ended, the
        # controller connects again and is relayed to the cloud
        self.cloud_reachable = "127.0.0.1"
        self.internet = True
        self.assertTrue(wait_for(lambda: protocol.Mode == protocol_module.MODE_PROXY))
        self.assertTrue(wait_for(lambda: cloud.stats["received"] > 0))
        self.assertEqual(protocol.Stats["Sessions"], 2)

    def test_proxy_cloud_unreachable(self):
        # proxy mode and no cloud: the controller's connection is closed
        protocol = self.start_protocol(kohler_rdc_cloud_mode="proxy", kohler_rdc_cloud_port=1)
        connection = socket.create_connection(("127.0.0.1", protocol.Port), timeout=5)
        self.addCleanup(connection.close)
        self.assertEqual(connection.recv(100), b"")
        self.assertIsNone(protocol.Handshake)

    def test_choose_mode(self):
        protocol = self.start_protocol(handshake_file=None)
        saved = {"cloud_greeting": b"", "rdc_response": b"", "config": b""}
        cases = [
            # cloud mode, internet stable, cloud reachable, handshake saved -> mode
            ("proxy", False, False, False, protocol_module.MODE_PROXY),
            ("local", False, False, True, protocol_module.MODE_LOCAL),
            ("local", True, True, True, protocol_module.MODE_LOCAL),
            ("local", True, True, False, protocol_module.MODE_PROXY),  # to save the handshake
            ("local", False, False, False, protocol_module.MODE_WAITING),
            ("auto", True, True, True, protocol_module.MODE_PROXY),
            ("auto", True, True, False, protocol_module.MODE_PROXY),
            ("auto", False, True, True, protocol_module.MODE_LOCAL),
            ("auto", True, False, True, protocol_module.MODE_LOCAL),
            ("auto", False, False, False, protocol_module.MODE_WAITING),
        ]
        protocol.Threads["KohlerRDCInternetThread"].Stop()
        self.assertTrue(wait_for(lambda: not protocol.Threads["KohlerRDCInternetThread"].IsAlive()))
        for mode, stable, reachable, handshake, expected in cases:
            with self.subTest(mode=mode, stable=stable, reachable=reachable, handshake=handshake):
                protocol.CloudMode = mode
                protocol.InternetUp = stable
                protocol.InternetUpSince = 0 if stable else None
                protocol.CloudReachable = "127.0.0.1" if reachable else None
                protocol.Handshake = saved if handshake else None
                self.assertEqual(protocol.ChooseMode(), expected)

    def test_cloud_names(self):
        protocol = self.start_protocol(handshake_file=None, kohler_rdc_cloud_address="")
        resolved = {"devices.kohler.com": ["10.1.0.1", "10.1.0.2", "10.1.0.3", "10.1.0.4"],
                    "devices.rehlko.com": ["10.2.0.1", "10.1.0.1", "127.0.0.1"]}
        with mock.patch.object(protocol, "ResolveHost", lambda name: resolved.get(name, [])):
            self.assertEqual(protocol.CloudHostNames(), ["devices.kohler.com", "devices.rehlko.com"])
            # 3 a name, no repeats, not genmon's own addresses
            self.assertEqual(protocol.CloudAddresses(),
                             ["10.1.0.1", "10.1.0.2", "10.1.0.3", "10.2.0.1"])
            # the controller reports the name it uses: that one first
            protocol.CheckCloudHost(wire.Record(protocol_module.CLOUD_HOST_PARAM,
                                                b"devices.rehlko.com"))
            self.assertEqual(protocol.CloudHostNames(), ["devices.rehlko.com", "devices.kohler.com"])
            self.assertEqual(protocol.CloudAddresses()[0], "10.2.0.1")
            # not a name: ignored
            protocol.CheckCloudHost(wire.Record(protocol_module.CLOUD_HOST_PARAM, b"x"))
            self.assertEqual(protocol.ReportedCloudHost, "devices.rehlko.com")

    def test_dns_answer_is_genmon(self):
        # a router that answers all DNS queries (ad blocking) gives genmon's
        # own address even from the Kohler Cloud DNS Server: DNS over HTTPS
        protocol = self.start_protocol(handshake_file=None, kohler_rdc_cloud_address="")
        own = "127.0.0.1"
        resolved = {"devices.kohler.com": [own], "devices.rehlko.com": [own]}
        self.doh = {"devices.kohler.com": ["10.3.0.1", own], "devices.rehlko.com": ["10.3.0.2"]}
        logged = []
        with mock.patch.object(protocol, "ResolveHost", lambda name: resolved.get(name, [])), \
                mock.patch.object(protocol, "LogError", logged.append):
            self.assertEqual(protocol.CloudAddresses(), ["10.3.0.1", "10.3.0.2"])
            self.assertEqual(len(logged), 2)  # once for each name
            self.assertIn("devices.kohler.com is this computer", logged[0])
            self.assertIn("ad blocking", logged[0])
            self.assertIn("Using the address from DNS over HTTPS", logged[0])
            # the answer is kept: no new request, nothing logged again
            self.assertEqual(protocol.CloudAddresses(), ["10.3.0.1", "10.3.0.2"])
            self.assertEqual(self.doh_asked, ["devices.kohler.com", "devices.rehlko.com"])
            self.assertEqual(len(logged), 2)

            # DNS over HTTPS does not answer either: say what to do, once
            protocol.DoHCache.clear()
            self.doh = {}
            self.assertEqual(protocol.CloudAddresses(), [])
            self.assertEqual(len(logged), 4)
            self.assertIn("set Kohler Cloud Address", logged[2])
            self.assertEqual(protocol.CloudAddresses(), [])
            self.assertEqual(len(logged), 4)

            # a normal DNS answer: DNS over HTTPS is not asked
            self.doh_asked = []
            resolved = {"devices.kohler.com": ["10.1.0.1"], "devices.rehlko.com": ["10.1.0.2"]}
            self.assertEqual(protocol.CloudAddresses(), ["10.1.0.1", "10.1.0.2"])
            self.assertEqual(self.doh_asked, [])

    def test_no_dns_answer(self):
        # no answer at all (DNS blocked): DNS over HTTPS, nothing logged
        protocol = self.start_protocol(handshake_file=None, kohler_rdc_cloud_address="")
        self.doh = {"devices.kohler.com": ["10.3.0.1"]}
        logged = []
        with mock.patch.object(protocol, "ResolveHost", lambda name: []), \
                mock.patch.object(protocol, "LogError", logged.append):
            self.assertEqual(protocol.CloudAddresses(), ["10.3.0.1"])
        self.assertEqual(logged, [])

    def test_fixed_cloud_address(self):
        protocol = self.start_protocol(handshake_file=None, kohler_rdc_cloud_address=" 10.4.0.1 ")
        self.assertEqual(protocol.CloudAddresses(), ["10.4.0.1"])
        self.assertEqual(self.doh_asked, [])

    def test_cloud_names_setting(self):
        protocol = self.start_protocol(handshake_file=None,
                                       kohler_rdc_cloud_host=" Devices.Example.com , not a name ")
        self.assertEqual(protocol.CloudHosts, ["devices.example.com"])

    def test_is_host_name(self):
        for text in ["devices.kohler.com", "devices.rehlko.com", "a-b.example.org"]:
            self.assertTrue(protocol_module.is_host_name(text), text)
        for text in ["", "localhost", ".kohler.com", "-x.com", "dev ices.com", None, 5, "x" * 254 + ".com"]:
            self.assertFalse(protocol_module.is_host_name(text), text)

    def test_bad_saved_handshake(self):
        path = os.path.join(tempfile.mkdtemp(prefix="kohler_rdc_"), protocol_module.HANDSHAKE_FILE)
        self.addCleanup(shutil.rmtree, os.path.dirname(path))
        with open(path, "w") as f:
            f.write("not json")
        protocol = self.start_protocol(handshake_file=path)
        self.assertIsNone(protocol.Handshake)


# -------------------------------------------------------------------------------
class SimulationTests(ConfigMixin, unittest.TestCase):

    def run_simulation(self, path):
        values = {}
        config = self.make_config()
        protocol = KohlerRDCProtocol(lambda r, v: values.__setitem__(r, v), config=config,
                                     inputfile=path)
        self.addCleanup(protocol.Close)
        return protocol, values

    def test_register_file(self):
        path = os.path.join(tempfile.mkdtemp(prefix="kohler_rdc_"), "registers.json")
        self.addCleanup(shutil.rmtree, os.path.dirname(path))
        with open(path, "w") as f:
            json.dump({"Holding": {"044C": "00000e10", "0453": "00000085"}}, f)
        protocol, values = self.run_simulation(path)
        self.assertTrue(wait_for(lambda: len(values) == 2))
        self.assertEqual(values, {"044c": "00000e10", "0453": "00000085"})
        self.assertEqual(protocol.Mode, "simulation")
        self.assertGreater(protocol.RxPacketCount, 0)

    def test_capture_file(self):
        protocol, values = self.run_simulation(STANDBY_CAPTURE)
        # replayed with its timing: the first messages come at once
        self.assertTrue(wait_for(lambda: "09e6" in values))
        self.assertEqual(protocol.Stats["Decode Errors"], 0)


# -------------------------------------------------------------------------------
class DNSTests(unittest.TestCase):

    def reply(self, query_id=0x1234, flags=0x8180, answers=None):
        answers = answers if answers is not None else [(1, b"\x0a\x00\x00\x05"), (1, b"\x0a\x00\x00\x06")]
        name = b"\x07devices\x06kohler\x03com\x00"
        data = struct.pack(">HHHHHH", query_id, flags, 1, len(answers), 0, 0) + name + struct.pack(">HH", 1, 1)
        for rtype, rdata in answers:
            # the name as a pointer to the question
            data += b"\xc0\x0c" + struct.pack(">HHIH", rtype, 1, 60, len(rdata)) + rdata
        return data

    def test_addresses(self):
        self.assertEqual(protocol_module.parse_dns_reply(self.reply(), 0x1234), ["10.0.0.5", "10.0.0.6"])

    def test_cname_skipped(self):
        reply = self.reply(answers=[(5, b"\x03foo\xc0\x0c"), (1, b"\x0a\x00\x00\x07")])
        self.assertEqual(protocol_module.parse_dns_reply(reply, 0x1234), ["10.0.0.7"])

    def test_doh_reply(self):
        reply = {"Status": 0, "Answer": [
            {"name": "devices.kohler.com.", "type": 5, "data": "kohler.example.net."},
            {"name": "kohler.example.net.", "type": 1, "data": "10.0.0.8"},
            {"name": "kohler.example.net.", "type": 1, "data": "10.0.0.9"},
            {"name": "kohler.example.net.", "type": 1, "data": "10.0.0.8"}]}
        self.assertEqual(protocol_module.parse_doh_reply(reply), ["10.0.0.8", "10.0.0.9"])
        for bad in [None, [], {}, {"Status": 3, "Answer": reply["Answer"]}, {"Status": 0},
                    {"Status": 0, "Answer": [{"type": 1, "data": "10.0.0"}, {"type": 1, "data": 5},
                                             {"type": 1, "data": "1.2.3.4.5"}, "x"]}]:
            self.assertEqual(protocol_module.parse_doh_reply(bad), [], bad)

    def test_resolve_with_doh(self):
        asked = []

        class Reply(object):
            def __init__(self, body):
                self.body = body

            def read(self, size=-1):
                return self.body

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(request, timeout=None):
            asked.append((request.full_url, request.get_header("Accept"), timeout))
            if request.full_url.startswith("https://first"):
                raise OSError("no connection")
            if request.full_url.startswith("https://second"):
                return Reply(b"not json")
            return Reply(json.dumps({"Status": 0, "Answer": [{"type": 1, "data": "10.0.0.8"}]}).encode())

        with mock.patch.object(protocol_module, "urlopen", fake_urlopen):
            servers = ["https://first/resolve", "https://second/resolve", "https://third/dns-query"]
            self.assertEqual(protocol_module.resolve_with_doh("devices.kohler.com", servers, timeout=2), ["10.0.0.8"])
            self.assertEqual(asked[2], ("https://third/dns-query?name=devices.kohler.com&type=A",
                                        "application/dns-json", 2))
            self.assertEqual(len(asked), 3)
            self.assertEqual(protocol_module.resolve_with_doh("devices.kohler.com", servers[:2]), [])
        # the servers are given by address: no DNS look up to reach them
        for server in protocol_module.DOH_SERVERS:
            host = server.split("/")[2]
            self.assertTrue(server.startswith("https://") and protocol_module.is_ipv4_address(host), server)

    def test_wrong_reply(self):
        self.assertEqual(protocol_module.parse_dns_reply(self.reply(), 0x9999), [])
        self.assertEqual(protocol_module.parse_dns_reply(self.reply(flags=0x8183), 0x1234), [])  # NXDOMAIN
        self.assertEqual(protocol_module.parse_dns_reply(self.reply()[:30], 0x1234), [])
        self.assertEqual(protocol_module.parse_dns_reply(b"", 0x1234), [])


# -------------------------------------------------------------------------------
class ControllerTests(ConfigMixin, unittest.TestCase):

    def controller(self, capture_path=HANDSHAKE_CAPTURE, **settings):
        """A KohlerRDC controller with the values of a capture (genmon's
        simulation mode; threads are not started)."""
        config = self.make_config(**settings)
        self.log = logging.getLogger("kohler_rdc_test")
        self.log.handlers, self.log.propagate = [], False
        self.errors = Collect()
        self.log.addHandler(self.errors)
        self.addCleanup(self.check_errors)
        patches = [mock.patch.object(genmonlib.controller, "MyThread", FakeThread),
                   mock.patch.object(protocol_module, "MyThread", FakeThread)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        controller = KohlerRDC(self.log, simulation=True, simulationfile=capture_path,
                               config=config, ConfigFilePath=self.folder)
        for message in rdc_messages(capture_path):
            controller.Protocol.ProcessRDCMessage(message)
        controller.InitDevice()
        return controller

    def check_errors(self):
        # errors in the code (not a value that is not there yet)
        errors = [m for m in self.errors.messages if m.startswith("Error in")]
        self.assertEqual(errors, [])

    @staticmethod
    def flatten(entries, out=None):
        out = {} if out is None else out
        for entry in entries:
            for key, value in entry.items():
                if isinstance(value, list):
                    ControllerTests.flatten(value, out)
                else:
                    out[key] = value
        return out

    def test_status(self):
        controller = self.controller(UseMetric="False")
        self.assertTrue(controller.ControllerDetected)
        status = self.flatten(controller.DisplayStatus(DictOut=True)["Status"])
        self.assertEqual(status["Engine State"], "Standby")
        self.assertEqual(status["Generator Status"], "Normal")
        self.assertEqual(status["Battery Voltage"], "13.30 V")
        self.assertEqual(status["Utility Voltage"], "251.00 V")
        self.assertEqual(status["Utility Frequency"], "60.00 Hz")
        self.assertEqual(status["RPM"], 0)
        self.assertEqual(status["HVAC A"], "Connected")
        self.assertEqual(status["Generator Time"], "Friday February 07, 2025 22:57:08")
        self.assertNotIn("Switch State", status)  # not known
        self.assertNotIn("Engine Temperature", status)
        self.assertEqual(controller.GetBaseStatus(), "READY")
        self.assertEqual(controller.GetDateTime(), "Friday February 07, 2025 22:57:08")
        self.assertFalse(controller.SystemInAlarm())

    def test_no_engine_temperature(self):
        # 0656 is -20 when stopped and was 365 nine seconds into an exercise on
        # an air-cooled 26 RCA-A, which has no coolant sensor (the Kohler app
        # shows none): it is not shown as Engine Temperature (discussion #1161)
        controller = self.controller()
        for value in [-20, 0, 365]:
            with self.subTest(value=value):
                controller.UpdateRegisterList("0656", "%08x" % (value & 0xFFFFFFFF))
                status = self.flatten(controller.DisplayStatus(DictOut=True)["Status"])
                self.assertNotIn("Engine Temperature", status)
                self.assertIn("Lube Oil Temperature", status)
        self.assertIn("0656", controller.Holding)  # still on the register page

    def test_temperatures_below_zero(self):
        # signed 32 bit values in degrees C (issue #1647)
        for metric, expected in [("False", {-40: "-40 F", -7: "19 F", 0: "32 F", 35: "95 F"}),
                                 ("True", {-40: "-40 C", -7: "-7 C", 0: "0 C", 35: "35 C"})]:
            controller = self.controller(metricweather=metric)
            for celsius, text in expected.items():
                with self.subTest(metric=metric, celsius=celsius):
                    for register in ["045b", "045d"]:
                        controller.UpdateRegisterList(register, "%08x" % (celsius & 0xFFFFFFFF))
                    status = self.flatten(controller.DisplayStatus(DictOut=True)["Status"])
                    self.assertEqual(status["Lube Oil Temperature"], text)
                    self.assertEqual(status["Controller Temperature"], text)

    def test_liquid_cooled_values(self):
        # a liquid-cooled 48RCLC sends coolant temperature (C x 10) and oil
        # pressure (kPa x 10) while the engine runs, and the engine
        # compartment temperature (C); air-cooled sets send 0 for all three,
        # so 0 is not shown (discussion #1161)
        names = ["Coolant Temperature", "Oil Pressure", "Engine Compartment Temperature"]
        for metric, expected in [("False", ["98.60 F", "60.30 psi", "53 F"]),
                                 ("True", ["37.00 C", "60.30 psi", "12 C"])]:
            controller = self.controller(metricweather=metric)
            status = self.flatten(controller.DisplayStatus(DictOut=True)["Status"])
            for name in names:
                self.assertNotIn(name, status)  # not sent by this capture
            with self.subTest(metric=metric):
                for register, value in [("044f", 370), ("046e", 4160), ("0469", 12)]:
                    controller.UpdateRegisterList(register, "%08x" % value)
                status = self.flatten(controller.DisplayStatus(DictOut=True)["Status"])
                self.assertEqual([status.get(name) for name in names], expected)
                # below zero: a cold engine compartment
                controller.UpdateRegisterList("0469", "%08x" % (-5 & 0xFFFFFFFF))
                status = self.flatten(controller.DisplayStatus(DictOut=True)["Status"])
                self.assertEqual(status["Engine Compartment Temperature"],
                                 "-5 C" if metric == "True" else "23 F")
                # air-cooled, or the engine stopped: 0, not shown
                for register in ["044f", "046e", "0469"]:
                    controller.UpdateRegisterList(register, "00000000")
                status = self.flatten(controller.DisplayStatus(DictOut=True)["Status"])
                for name in names:
                    self.assertNotIn(name, status)

    def test_nominal_rpm_setting(self):
        # the controller does not send its rated speed: the Nominal RPM
        # setting sets the RPM gauge (1800 on a liquid-cooled 48RCLC,
        # discussion #1161); not set, 3600
        for setting, nominal in [("1800", 1800), ("3600", 3600), (None, 3600)]:
            with self.subTest(setting=setting):
                settings = {} if setting is None else {"nominalRPM": setting}
                controller = self.controller(**settings)
                self.assertEqual(int(controller.NominalRPM), nominal)
                gauge = [tile for tile in controller.TileList if tile.Title == "RPM"]
                self.assertEqual(len(gauge), 1)
                self.assertEqual(gauge[0].Nominal, nominal)
                self.assertEqual(gauge[0].Maximum, nominal * 1.25)

    def test_maintenance(self):
        controller = self.controller()
        maintenance = self.flatten(controller.DisplayMaintenance(DictOut=True)["Maintenance"])
        self.assertEqual(maintenance["Model"], "Kohler RDC2")
        self.assertEqual(maintenance["Engine Model"], "CH-1000")
        self.assertNotIn("Generator Model", maintenance)
        self.assertEqual(maintenance["Firmware Version"], "3.1.1")
        self.assertEqual(maintenance["Serial Number"], "123XXXXX4567")
        self.assertEqual(str(maintenance["Controller Serial Number"]), "2018915346")
        self.assertEqual(maintenance["Exercise Frequency"], "Weekly")
        self.assertEqual(maintenance["Exercise Duration"], "21 min")
        self.assertEqual(maintenance["Next Exercise"], "February 12, 2025 11:00")
        self.assertEqual(maintenance["Maintenance Period"], "365 days")
        self.assertEqual(maintenance["Total Operation Hours"], "20050.60 h")
        self.assertEqual(maintenance["Total Run Hours"], "278.10 h")
        self.assertEqual(str(maintenance["Engine Starts"]), "143")
        self.assertEqual(maintenance["Nominal Frequency"], "60 Hz")

    def test_firmware_version(self):
        # one byte for each number, the first one lowest (discussion #1161)
        controller = self.controller()
        self.assertEqual(controller.GetStartInfo()["Firmware"], "3.1.1")
        self.assertNotIn("Hardware", controller.GetStartInfo())
        for value, expected in [("00050403", "3.4.5"), ("00030004", "4.0.3"), ("000c0a04", "4.10.12")]:
            with self.subTest(value=value):
                controller.UpdateRegisterList("03ea", value)
                self.assertEqual(controller.GetStartInfo()["Firmware"], expected)
                maintenance = self.flatten(controller.DisplayMaintenance(DictOut=True)["Maintenance"])
                self.assertEqual(maintenance["Firmware Version"], expected)
        # not sent yet, or 0: no firmware on the About page
        controller.UpdateRegisterList("03ea", "00000000")
        self.assertNotIn("Firmware", controller.GetStartInfo())
        del controller.Holding["03ea"]
        self.assertNotIn("Firmware", controller.GetStartInfo())

    def test_text_of_number_size(self):
        # a model code of 8 characters is not a number: it was shown reversed
        controller = self.controller()
        for param, title, text in [(0x05A3, "Model Code", "AB123456"), (0x05AD, "Engine Model", "AB12")]:
            with self.subTest(title=title):
                controller.Protocol.ProcessRDCMessage(wire.Message(
                    wire.MSG_TELEMETRY, b"", records=[wire.Record(param, text.encode())]))
                maintenance = self.flatten(controller.DisplayMaintenance(DictOut=True)["Maintenance"])
                self.assertEqual(maintenance[title], text)

    def test_base_status(self):
        controller = self.controller()
        for state, expected in [(0, "OFF"), (1, "RUNNING"), (4, "RUNNING"), (10, "EXERCISING"),
                                (15, "READY"), (17, "EXERCISING"), (18, "EXERCISING"),
                                (23, "RUNNING")]:
            with self.subTest(state=state):
                controller.UpdateRegisterList("05bf", "%08x" % state)
                self.assertEqual(controller.GetBaseStatus(), expected)

    def test_starting(self):
        # 23: about a second before cranking, at the start of a test started
        # from the Kohler app (discussion #1161): not an unknown base state
        controller = self.controller()
        controller.InitComplete = True
        controller.FeedbackPipe = mock.Mock()
        controller.UpdateRegisterList("05bf", "%08x" % 23)
        self.assertEqual(controller.GetEngineState(), "Starting")
        self.assertEqual(controller.GetBaseStatus(), "RUNNING")
        controller.FeedbackPipe.SendFeedback.assert_not_called()

    def test_unknown_state_reports_register_values(self):
        # the feedback message (also in genmon.log) has the raw engine state,
        # so a new value can be added from the log alone (discussion #1161)
        controller = self.controller()
        controller.InitComplete = True
        controller.FeedbackPipe = mock.Mock()
        controller.UpdateRegisterList("05bf", "%08x" % 19)
        with mock.patch.object(controller, "Protocol", mock.Mock(RxPacketCount=1)):
            self.assertEqual(controller.GetBaseStatus(), "UNKNOWN")
        controller.FeedbackPipe.SendFeedback.assert_called_once()
        message = controller.FeedbackPipe.SendFeedback.call_args[1]["Message"]
        self.assertTrue(message.startswith("Unknown Base State: unknown: normal: unknown ("), message)
        self.assertIn("05bf = 00000013", message)
        self.assertNotIn("05dc", message)  # the switch state is a fixed text

    def test_controller_serial_number(self):
        # unsigned, and not shown if the controller does not have one (0)
        controller = self.controller()
        for value, expected in [("f0000001", "4026531841"), ("00000000", None)]:
            with self.subTest(value=value):
                controller.UpdateRegisterList("05a1", value)
                maintenance = self.flatten(controller.DisplayMaintenance(DictOut=True)["Maintenance"])
                shown = maintenance.get("Controller Serial Number")
                self.assertEqual(shown if shown is None else str(shown), expected)

    def test_exercise_frequency(self):
        controller = self.controller()
        for value, expected in [(5, "Weekly"), (6, "Every Two Weeks"), (7, "Monthly")]:
            with self.subTest(value=value):
                controller.UpdateRegisterList("0e10", "%08x" % value)
                maintenance = self.flatten(controller.DisplayMaintenance(DictOut=True)["Maintenance"])
                self.assertEqual(maintenance["Exercise Frequency"], expected)

    def test_run_hours(self):
        # 05e2 is the engine runtime in the Kohler app (two testers' apps,
        # discussion #1161). The app shows no runtime since maintenance, and
        # 05f6 has not been seen from any controller: the Engine tile showed 0
        controller = self.controller()
        self.assertNotIn("05f6", controller.Holding)
        self.assertEqual(controller.GetRunHours(), "278.1")
        maintenance = self.flatten(controller.DisplayMaintenance(DictOut=True)["Maintenance"])
        self.assertNotIn("Run Hours Since Maintenance", maintenance)
        controller.UpdateRegisterList("05e2", "%08x" % 840)
        self.assertEqual(controller.GetRunHours(), "84.0")

    def test_missing_register_logged_once(self):
        # a value the controller does not send (here the maintenance period)
        # and the switch state, which is not known: with debug on, each is
        # logged the first time only, not every time a page is built (that
        # filled the log and the system health said "Log file is reporting
        # errors")
        controller = self.controller()
        del controller.Holding["0606"]
        controller.debug = True
        for _ in range(3):
            controller.DisplayStatus(DictOut=True)
            controller.DisplayMaintenance(DictOut=True)
        messages = self.errors.messages
        self.assertEqual(len([m for m in messages if m.startswith("Holding Register not found: 0606")]), 1)
        self.assertEqual(len([m for m in messages if m.startswith("Switch State: Unknown")]), 1)

    def test_missing_register_not_logged_without_debug(self):
        controller = self.controller()
        controller.debug = False
        controller.DisplayStatus(DictOut=True)
        controller.DisplayMaintenance(DictOut=True)
        self.assertEqual([m for m in self.errors.messages
                          if "Register not found" in m or m.startswith("Switch State")], [])

    def test_support_files(self):
        # Send Logs attaches the newest captures as one zip in the log folder,
        # only if captures are recorded
        controller = self.controller()
        self.assertIsNone(controller.Protocol.Recorder)  # captures off
        self.assertEqual(controller.GetSupportFiles(), [])

        controller.Protocol.Recorder = CaptureRecorder(
            os.path.join(self.folder, protocol_module.CAPTURE_FOLDER))
        self.addCleanup(controller.Protocol.Recorder.close)
        self.assertEqual(controller.GetSupportFiles(), [])  # nothing recorded yet
        controller.Protocol.Recorder.start_session(None)
        for message in rdc_messages(STANDBY_CAPTURE)[:5]:
            controller.Protocol.Recorder.add(wire.FROM_RDC, message.raw, message)
        files = controller.GetSupportFiles()
        self.assertEqual(files, [os.path.join(self.folder, "kohler_rdc_captures.zip")])
        with zipfile.ZipFile(files[0]) as zip_file:
            self.assertEqual(len(zip_file.namelist()), 1)

    def test_unloaded_full_speed_exercise(self):
        # values a 26 RCA-A sent during its scheduled exercise
        controller = self.controller()
        for register, value in [("044c", 3602), ("05bf", 17), ("0961", 3), ("3750", 1)]:
            controller.UpdateRegisterList(register, "%08x" % value)
        self.assertEqual(controller.GetEngineState(), "Exercising (Unloaded Full Speed)")
        self.assertEqual(controller.GetGeneratorStatus(), "Full Speed")
        self.assertEqual(controller.GetBaseStatus(), "EXERCISING")
        self.assertTrue(controller.GeneratorIsRunning())

    def test_loaded_full_speed_exercise(self):
        # values a 26 RCA-A sent 8 s after a Loaded Full Speed exercise was
        # started from the Kohler app
        controller = self.controller()
        for register, value in [("044c", 3601), ("05bf", 11), ("0960", 1), ("0961", 3), ("3750", 1)]:
            controller.UpdateRegisterList(register, "%08x" % value)
        self.assertEqual(controller.GetEngineState(), "Exercising (Loaded Full Speed)")
        self.assertEqual(controller.GetBaseStatus(), "EXERCISING")
        self.assertTrue(controller.GeneratorIsRunning())

    def test_exercise_commands_off(self):
        # off by default: no buttons, and the commands are refused
        controller = self.controller()
        self.assertEqual(controller.GetButtons(), [])
        self.assertEqual(controller.GetStartInfo()["buttons"], [])
        self.assertIsNone(controller.GetButtons(singlebuttonname="set_exercise_mode"))
        command = json.dumps([{"onewordcommand": "start_exercise_eco",
                               "command_sequence": [{"reg": "command", "value": "0027"}]}])
        self.assertEqual(controller.SetCommandButton("set_button_command=" + command),
                         "Exercise commands are off (the Kohler Exercise Commands setting)")
        self.assertEqual(controller.SetGeneratorRemoteCommand("setremote=start_exercise_eco"),
                         "Exercise commands are off (the Kohler Exercise Commands setting)")

    def test_exercise_commands(self):
        controller = self.controller(kohler_rdc_exercise_commands="True")
        buttons = controller.GetStartInfo()["buttons"]
        self.assertEqual([b["onewordcommand"] for b in buttons],
                         ["start_exercise_unloaded_cycle", "start_exercise_unloaded_full_speed",
                          "start_exercise_loaded_full_speed", "start_exercise_eco",
                          "set_exercise_mode", "set_exercise_duration", "set_next_exercise"])
        # valid for the web page's button checks
        self.assertEqual(controller.GetButtonsCommon(buttons), buttons)
        # the web page shows the modes as a list, each value the one sent
        mode_input = buttons[4]["command_sequence"][0]
        self.assertEqual(mode_input["options"], {"1": "Unloaded Full Speed", "2": "Unloaded Cycle",
                                                 "3": "Loaded Full Speed", "4": "Eco Exercise Cycle"})
        for value in mode_input["options"]:
            self.assertRegex(value, mode_input["bounds_regex"])
        duration = buttons[5]["command_sequence"][0]
        self.assertEqual([n for n in range(0, 200) if re.match(duration["bounds_regex"], str(n))],
                         list(range(10, 31)))
        self.assertEqual(buttons[6]["command_sequence"][0]["type"], "datetime")
        self.assertIn("moves the house load", buttons[2]["tooltip"])

        protocol = controller.Protocol
        sent = []
        with mock.patch.object(protocol, "SendCommand", lambda *a: sent.append(a)), \
                mock.patch.object(protocol, "WriteValues", lambda *a: sent.append(a)):
            # the web page's buttons
            for button, value in [("start_exercise_loaded_full_speed", 0x11), ("start_exercise_eco", 0x27)]:
                command = [{"onewordcommand": button,
                            "command_sequence": [{"reg": "command", "value": "%04x" % value}]}]
                self.assertEqual(controller.SetCommandButton("set_button_command=" + json.dumps(command)), "OK")
            command = [{"onewordcommand": "set_exercise_mode",
                        "command_sequence": [{"reg": "0e12", "input_title": "Mode (1 to 4)", "type": "int",
                                              "value": 2}]}]
            self.assertEqual(controller.SetCommandButton("set_button_command=" + json.dumps(command)), "OK")
            command = [{"onewordcommand": "set_exercise_duration",
                        "command_sequence": [{"reg": "0e11", "input_title": "Minutes", "type": "int",
                                              "value": 10}]}]
            self.assertEqual(controller.SetCommandButton("set_button_command=" + json.dumps(command)), "OK")
            next_exercise = (datetime.datetime.now() + datetime.timedelta(days=3)).replace(
                hour=12, minute=30, second=0, microsecond=0)
            command = [{"onewordcommand": "set_next_exercise",
                        "command_sequence": [{"reg": "0e14", "value": next_exercise.strftime("%Y-%m-%d %H:%M")}]}]
            self.assertEqual(controller.SetCommandButton("set_button_command=" + json.dumps(command)), "OK")
            # setremote (MQTT, Home Assistant): the commands without a value
            self.assertEqual(controller.SetGeneratorRemoteCommand("setremote=start_exercise_unloaded_cycle"), "OK")
            self.assertEqual(controller.SetGeneratorRemoteCommand("setremote=set_exercise_mode"),
                             "This command needs a value: use the Maintenance page")
            # values that are not sent
            self.assertEqual(controller.RunExerciseCommand("set_exercise_mode", 5), "The exercise mode must be 1 to 4")
            self.assertEqual(controller.RunExerciseCommand("set_exercise_mode", "x"), "The exercise mode must be 1 to 4")
            for value in (9, 31, "", None, "x"):
                self.assertEqual(controller.RunExerciseCommand("set_exercise_duration", value),
                                 "The exercise duration must be 10 to 30 minutes")
            self.assertEqual(controller.RunExerciseCommand("set_next_exercise", "2020-01-01 12:00"),
                             "The next exercise must be in the future")
            self.assertEqual(controller.RunExerciseCommand("set_next_exercise", "next week"),
                             "The next exercise must be given as YYYY-MM-DD HH:MM")
            self.assertEqual(controller.RunExerciseCommand("start_engine"), "Command not found.")
        self.assertEqual(sent, [
            (wire.COMMAND_START_EXERCISE, 0x11, "start an exercise, Loaded Full Speed"),
            (wire.COMMAND_START_EXERCISE, 0x27, "start an exercise, Eco Exercise Cycle"),
            ([(0x0E12, wire.encode_int32(2))], "exercise mode 2, Unloaded Cycle"),
            ([(0x0E11, wire.encode_int32(10))], "exercise duration 10 minutes"),
            ([(0x0E14, wire.encode_int64(wire.datetime_to_ticks(next_exercise)))],
             "next exercise " + next_exercise.strftime("%Y-%m-%d %H:%M")),
            (wire.COMMAND_START_EXERCISE, 0x13, "start an exercise, Unloaded Cycle"),
        ])
        # the controller's answer is passed back
        with mock.patch.object(protocol, "SendCommand", lambda *a: "No answer from the controller"):
            self.assertEqual(controller.RunExerciseCommand("start_exercise_eco"), "No answer from the controller")
        # refused: a start says what to check
        with mock.patch.object(protocol, "SendCommand", lambda *a: protocol_module.REFUSED), \
                mock.patch.object(protocol, "WriteValues", lambda *a: protocol_module.REFUSED):
            self.assertIn("Standby", controller.RunExerciseCommand("start_exercise_eco"))
            self.assertEqual(controller.RunExerciseCommand("set_exercise_mode", 4), "The controller did not accept it")
        # genmon's simulation sends nothing
        self.assertEqual(controller.RunExerciseCommand("start_exercise_eco"), "Not available in simulation")

    def test_transfer_switch(self):
        # a 20 kW set in a utility outage: 0960 is 2 from transfer to
        # retransfer, 1 otherwise (also in exercises without load)
        controller = self.controller()
        for value, expected in [(1, "Utility"), (2, "Generator"), (7, "Unknown")]:
            controller.UpdateRegisterList("0960", "%08x" % value)
            status = self.flatten(controller.DisplayStatus(DictOut=True)["Status"])
            self.assertEqual(status["Transfer Switch"], expected)

    def test_outage(self):
        controller = self.controller()
        self.assertTrue(controller.OutageSupported())
        outage = self.flatten(controller.DisplayOutage(DictOut=True)["Outage"])
        self.assertEqual(outage["Utility Voltage"], "251.00 V")
        # the controller file has no threshold and pickup voltages (0): the
        # values the outage check uses are shown, from the nominal 240 V
        self.assertEqual(controller.GetOutageVoltages(), (144, 192))
        self.assertEqual(outage["Utility Threshold Voltage"], "144 V")
        self.assertEqual(outage["Utility Pickup Voltage"], "192 V")

    def test_values_not_kept(self):
        controller = self.controller()
        self.assertNotIn("05b1", controller.Holding)  # the Kohler account
        self.assertIn("058d", controller.Holding)
        controller.UpdateRegisterList("2715", "00" * 1000)
        self.assertNotIn("2715", controller.Holding)
        self.assertFalse(controller.UpdateRegisterList("12345", "00"))

    def test_read_registers(self):
        controller = self.controller()
        self.assertEqual(controller.ReadRegValue("readregvalue=0453"), "%08x" % 133)
        self.assertEqual(controller.WriteRegValue("writeregvalue=0453,0"), "Not supported")
        registers = controller.DisplayRegisters(DictOut=True)["Registers"]
        self.assertGreater(len(registers["Holding"]), 400)
        labels = json.loads(controller.GetRegisterLabels())["Holding"]
        self.assertEqual(labels["044c"], "Engine Speed, RPM")

    def test_start_info(self):
        controller = self.controller()
        info = controller.GetStartInfo()
        self.assertEqual(info["Controller"], "Kohler RDC2")
        self.assertFalse(info["RemoteCommands"])
        self.assertFalse(info["PowerGraph"])
        # the gauges of the import file (genmon adds its own on Linux, e.g. CPU Temp)
        titles = [tile.Title for tile in controller.TileList]
        for title in ["Battery Voltage", "Utility Voltage", "Output Voltage", "Frequency", "RPM"]:
            self.assertIn(title, titles)


# -------------------------------------------------------------------------------
class ImportFileTests(unittest.TestCase):

    def test_every_value_is_listed(self):
        with open(IMPORT_FILE) as f:
            imported = json.load(f)
        listed = set(imported["holding_registers"])

        def regs(entry):
            if isinstance(entry, list):
                for item in entry:
                    yield from regs(item)
            elif isinstance(entry, dict):
                if "reg" in entry:
                    yield entry["reg"]
                for value in entry.values():
                    if isinstance(value, (list, dict)):
                        yield from regs(value)

        for key in ["status", "maintenance", "engine_state", "generator_status", "basestatus",
                    "gauges", "datetime", "linevoltage", "outputvoltage", "run_hours", "switch_state",
                    "firmware"]:
            for reg in regs(imported[key]):
                with self.subTest(key=key, reg=reg):
                    self.assertEqual(reg, reg.lower())
                    self.assertIn(reg, listed)
        # never shown: the Kohler account
        self.assertNotIn("05b1", set(regs(imported)))


if __name__ == "__main__":
    unittest.main()
