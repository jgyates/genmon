#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: test_kohler_rdcsim.py
# PURPOSE: Tests for tests/sim/rdcsim.py, the Kohler RDC2 controller and cloud
#          simulator, run against each other on this computer:
#
#            - the handshake and all the capture telemetry arrive
#            - writes from the cloud are acknowledged and the new value is
#              reported, as the controller does
#            - the session is kept alive with the clock after the capture
#            - the controller connects again when the session ends
#            - a capture without a handshake, and a wrong greeting
#
#   USAGE: from the root of the repository:
#              python3 -m unittest discover -s tests
#          or only these tests:
#              python3 -m unittest tests.test_kohler_rdcsim
#
# -------------------------------------------------------------------------------

import os
import socket
import sys
import time
import unittest

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_DIR)
sys.path.insert(0, os.path.join(REPO_DIR, "tests", "sim"))

from genmonlib import kohler_rdc_wire as wire  # noqa: E402
import rdcsim  # noqa: E402

CAPTURES = os.path.join(REPO_DIR, "tests", "sim", "captures")


def wait_for(condition, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.02)
    return condition()


def quiet(text):
    pass


class SimulatorTests(unittest.TestCase):

    def start_pair(self, capture_name="kohler_rdc_handshake.json", **rdc_options):
        capture = rdcsim.Capture.load(os.path.join(CAPTURES, capture_name))
        cloud = rdcsim.CloudSimulator(capture, port=0, log=quiet).start()
        self.addCleanup(cloud.stop)
        self.assertTrue(cloud.listening.wait(5))
        options = {"speed": 0, "retry_delay": 0.2, "log": quiet}
        options.update(rdc_options)
        rdc = rdcsim.RDCSimulator(capture, port=cloud.port, **options).start()
        self.addCleanup(rdc.stop)
        return capture, cloud, rdc

    def test_capture_arrives(self):
        capture, cloud, rdc = self.start_pair()
        sent = len(capture.telemetry())
        self.assertEqual(sent, 1521)  # the acks of the capture are not sent
        self.assertTrue(wait_for(lambda: cloud.stats["received"] >= sent))
        self.assertTrue(rdc.replay_done.is_set())
        self.assertEqual(len(cloud.values), 415)
        self.assertEqual(cloud.values[0x058D].value, "123XXXXX4567")
        self.assertEqual(cloud.responses, [capture.response()])
        self.assertEqual(cloud.stats["errors"], 0)
        self.assertEqual(rdc.stats["errors"], 0)

    def test_write_is_acknowledged(self):
        capture, cloud, rdc = self.start_pair()
        self.assertTrue(wait_for(lambda: rdc.replay_done.is_set()))
        records = [(0x0E11, wire.encode_int32(30))]
        sequence = cloud.send_write(records)
        self.assertIsNotNone(sequence)
        self.assertTrue(wait_for(lambda: sequence in cloud.acks))
        self.assertTrue(wait_for(lambda: cloud.values[0x0E11].value == 30))
        self.assertEqual(rdc.values[0x0E11].value, 30)
        self.assertEqual(rdc.stats["writes"], 1)

        ticks = wire.datetime_to_ticks(wire.ticks_to_datetime(638749548000000000))
        sequence = cloud.send_write([(0x0E14, wire.encode_int64(ticks))])
        self.assertEqual(sequence, 4)  # numbered from 3, as in the capture
        self.assertTrue(wait_for(lambda: cloud.values[0x0E14].value == ticks))

    def test_writes_from_the_command_line(self):
        self.assertEqual(rdcsim.parse_write("0x0E11=20"), (0x0E11, wire.encode_int32(20)))
        self.assertEqual(rdcsim.parse_write("3601=-1"), (3601, wire.encode_int32(-1)))
        self.assertEqual(rdcsim.parse_write("0x0E14=t:5"), (0x0E14, wire.encode_int64(5)))
        self.assertEqual(rdcsim.parse_write("0x05AD=s:CH"), (0x05AD, b"CH"))

        capture = rdcsim.Capture.load(os.path.join(CAPTURES, "kohler_rdc_standby.json"))
        cloud = rdcsim.CloudSimulator(capture, port=0, log=quiet, write_delay=0.1,
                                      writes=[[rdcsim.parse_write("0x0E10=6")]]).start()
        self.addCleanup(cloud.stop)
        self.assertTrue(cloud.listening.wait(5))
        rdc = rdcsim.RDCSimulator(capture, port=cloud.port, speed=0, log=quiet).start()
        self.addCleanup(rdc.stop)
        self.assertTrue(wait_for(lambda: cloud.acks == [3]))
        self.assertTrue(wait_for(lambda: 0x0E10 in cloud.values))
        self.assertEqual(cloud.values[0x0E10].value, 6)

    def test_clock_after_the_capture(self):
        capture, cloud, rdc = self.start_pair("kohler_rdc_standby.json")
        self.assertTrue(wait_for(lambda: rdc.replay_done.is_set()))
        last = rdc.values[rdcsim.CLOCK_PARAM].value
        self.assertTrue(wait_for(lambda: cloud.values[rdcsim.CLOCK_PARAM].value > last, 5))
        self.assertEqual(cloud.values[rdcsim.CLOCK_PARAM].value - last, wire.TICKS_PER_SECOND)

    def test_capture_without_handshake(self):
        capture, cloud, rdc = self.start_pair("kohler_rdc_standby.json")
        self.assertIsNone(capture.handshake)
        self.assertTrue(wait_for(lambda: cloud.stats["received"] >= 196))
        # the made up handshake of the simulator
        self.assertEqual(cloud.responses[0], capture.response())
        self.assertTrue(wire.handshake_is_valid(capture.greeting()))
        self.assertEqual(capture.config(), wire.build_config())

    def test_loop(self):
        capture, cloud, rdc = self.start_pair("kohler_rdc_standby.json", loop=True)
        self.assertTrue(wait_for(lambda: cloud.stats["received"] >= 2 * 196))

    def test_connects_again(self):
        capture, cloud, rdc = self.start_pair("kohler_rdc_standby.json")
        self.assertTrue(wait_for(lambda: cloud.streaming.is_set()))
        cloud.connection.shutdown(socket.SHUT_RDWR)  # the cloud drops the session
        self.assertTrue(wait_for(lambda: rdc.stats["sessions"] == 2))
        self.assertTrue(wait_for(lambda: cloud.stats["sessions"] == 2))
        self.assertTrue(wait_for(lambda: cloud.streaming.is_set()))

    def test_wrong_greeting(self):
        # a server that sends something else: the controller sends nothing
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(server.close)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        capture = rdcsim.Capture.load(os.path.join(CAPTURES, "kohler_rdc_standby.json"))
        rdc = rdcsim.RDCSimulator(capture, port=server.getsockname()[1], speed=0,
                                  retry_delay=10, log=quiet).start()
        self.addCleanup(rdc.stop)
        connection, _ = server.accept()
        self.addCleanup(connection.close)
        connection.sendall(bytes(wire.HANDSHAKE_SIZE))
        self.assertTrue(wait_for(lambda: rdc.stats["errors"] == 1))
        connection.settimeout(1)
        self.assertEqual(connection.recv(100), b"")  # closed, nothing sent
        self.assertFalse(rdc.streaming.is_set())

    def test_load_rejects_other_files(self):
        with self.assertRaises(ValueError):
            rdcsim.Capture.load(os.path.join(CAPTURES, "captures.json"))


if __name__ == "__main__":
    unittest.main()
