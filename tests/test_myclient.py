#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: test_myclient.py
# PURPOSE: Tests for genmonlib/myclient.py, the connection genserv and the
#          add-ons use to talk to genmon: waiting for genmon to be ready and
#          receiving answers (in parts, or cut off by genmon closing the
#          connection).
#
#   USAGE: from the root of the repository:
#              python3 -m unittest discover -s tests
#          or only these tests:
#              python3 -m unittest tests.test_myclient
#
# -------------------------------------------------------------------------------

import logging
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from genmonlib import myclient  # noqa: E402
from genmonlib.myclient import ClientInterface  # noqa: E402


class WaitForReadyTests(unittest.TestCase):

    def client(self, answers):
        """A ClientInterface without a connection; genmon answers each
        start_info_json request with the next of answers."""
        client = ClientInterface.__new__(ClientInterface)
        client.log = logging.getLogger("myclient_test")
        client.log.handlers, client.log.propagate = [logging.NullHandler()], False
        client.console = client.log
        self.requests = []

        def ask(command):
            self.requests.append(command)
            answer = answers.pop(0) if answers else "Retry, genmon is starting"
            if isinstance(answer, Exception):
                raise answer
            return answer

        client.ProcessMonitorCommand = ask
        return client

    def test_ready(self):
        client = self.client(['{"version": "2.0.3"}'])
        with mock.patch.object(myclient.time, "sleep") as sleep:
            self.assertTrue(client.WaitForReady(timeout=5))
        sleep.assert_not_called()
        self.assertEqual(self.requests, ["generator: start_info_json"])

    def test_waits_between_requests(self):
        # a pause before asking again (it asked in a tight loop, logging an
        # error each time, while genmon was starting)
        client = self.client(["Retry", OSError("not connected"), '{"version": "2.0.3"}'])
        with mock.patch.object(myclient.time, "sleep") as sleep:
            self.assertTrue(client.WaitForReady(timeout=5))
        self.assertEqual(len(self.requests), 3)
        self.assertEqual(sleep.call_args_list, [mock.call(1), mock.call(1)])

    def test_timeout(self):
        client = self.client([])
        real_sleep = time.sleep
        with mock.patch.object(myclient.time, "sleep", side_effect=lambda s: real_sleep(0.02)):
            self.assertFalse(client.WaitForReady(timeout=0.1))
        self.assertLess(len(self.requests), 10)


class FakeSocket(object):
    """A connected socket: recv returns the next of chunks, then b"" (the
    connection closed) as a real socket does."""

    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.sent, self.closed, self.empty_reads = [], False, 0

    def recv(self, size):
        if self.chunks:
            return self.chunks.pop(0)
        self.empty_reads += 1
        if self.empty_reads > 5:
            # stop a loop that keeps reading a closed connection
            raise AssertionError("recv called again after the connection closed")
        return b""

    def sendall(self, data):
        self.sent.append(data.decode("utf-8"))

    def close(self):
        self.closed = True


class ReceiveTests(unittest.TestCase):

    def client(self, *sockets):
        """A ClientInterface on the first of sockets; each Connect takes the
        next one."""
        client = ClientInterface.__new__(ClientInterface)
        client.log = logging.getLogger("myclient_test")
        client.log.handlers, client.log.propagate = [logging.NullHandler()], False
        client.console = client.log
        client.AccessLock = threading.RLock()
        client.EndOfMessage = "EndOfMessage"
        client.rxdatasize = 2098152
        pending = list(sockets)
        client.Socket = pending.pop(0)
        self.connects = 0

        def connect():
            self.connects += 1
            client.Socket = pending.pop(0)

        client.Connect = connect
        return client

    def test_answer_in_parts(self):
        sock = FakeSocket([b'{"a": ', b'1}EndOfMessage'])
        client = self.client(sock)
        self.assertEqual(client.Receive(), (True, '{"a": 1}'))
        self.assertEqual(self.connects, 0)

    def test_closed_in_the_middle_of_an_answer(self):
        # recv returns b"" once the connection is closed: it waited for the
        # end of the answer forever, at full CPU
        first, second = FakeSocket([b'{"a": ']), FakeSocket([])
        client = self.client(first, second)
        self.assertEqual(client.Receive(), (False, "Retry"))
        self.assertEqual(first.empty_reads, 1)
        self.assertTrue(first.closed)
        self.assertEqual(self.connects, 1)
        self.assertIs(client.Socket, second)

    def test_command_sent_again_after_the_connection_closed(self):
        first = FakeSocket([b'{"a": '])
        second = FakeSocket([b'{"a": 1}EndOfMessage'])
        client = self.client(first, second)
        self.assertEqual(client.ProcessMonitorCommand("generator: test_json"), '{"a": 1}')
        self.assertEqual(first.sent, ["generator: test_json"])
        self.assertEqual(second.sent, ["generator: test_json"])

    def test_closed_before_an_answer(self):
        first, second = FakeSocket([]), FakeSocket([])
        client = self.client(first, second)
        self.assertEqual(client.Receive(), (False, ""))
        self.assertTrue(first.closed)
        self.assertEqual(self.connects, 1)


if __name__ == "__main__":
    unittest.main()
