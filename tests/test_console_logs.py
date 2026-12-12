#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: test_console_logs.py
# PURPOSE: Tests for the console logs genloader makes for each program it
#          starts (genmonlib/mylog.py): the file name, keeping the last run's
#          output, and genmon keeping the files small (Monitor.TrimConsoleLogs).
#
#   USAGE: from the root of the repository:
#              python3 -m unittest discover -s tests
#          or only these tests:
#              python3 -m unittest tests.test_console_logs
#
# -------------------------------------------------------------------------------

import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_DIR)

from genmonlib import mylog  # noqa: E402


class ConsoleLogTests(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="genmon console logs ")
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.path = os.path.join(self.folder, "genserv_console.log")

    def write(self, path, text):
        with open(path, "w") as f:
            f.write(text)

    def read(self, path):
        with open(path) as f:
            return f.read()

    def test_console_log_path(self):
        for program in ["genserv.py", "/home/pi/genmon/addon/genslack.py", "genlog"]:
            with self.subTest(program=program):
                name = os.path.splitext(os.path.basename(program))[0]
                self.assertEqual(mylog.ConsoleLogPath(self.folder, program),
                                 os.path.join(self.folder, name + "_console.log"))

    def test_open_keeps_the_last_run(self):
        self.write(self.path, "last run\n")
        self.write(self.path + ".1", "the run before\n")
        with mylog.OpenConsoleLog(self.path) as f:
            f.write(b"this run\n")
        self.assertEqual(self.read(self.path), "this run\n")
        self.assertEqual(self.read(self.path + ".1"), "last run\n")

    def test_open_after_an_empty_run(self):
        # an empty file does not replace the output of the run before it
        self.write(self.path, "")
        self.write(self.path + ".1", "a crash\n")
        mylog.OpenConsoleLog(self.path).close()
        self.assertEqual(self.read(self.path + ".1"), "a crash\n")

    def test_trim(self):
        self.write(self.path, "x" * 100)
        self.assertFalse(mylog.TrimConsoleLog(self.path, max_bytes=100))
        self.assertEqual(os.path.getsize(self.path), 100)
        self.assertFalse(os.path.exists(self.path + ".1"))
        self.write(self.path, "x" * 101)
        self.assertTrue(mylog.TrimConsoleLog(self.path, max_bytes=100))
        self.assertEqual(os.path.getsize(self.path), 0)
        self.assertEqual(self.read(self.path + ".1"), "x" * 101)
        # no file
        self.assertFalse(mylog.TrimConsoleLog(os.path.join(self.folder, "none_console.log")))

    def test_writer_carries_on_after_trim(self):
        # the program writes in append mode, so after the file is emptied its
        # next line goes at the start, not after a gap
        with mylog.OpenConsoleLog(self.path) as f:
            f.write(b"y" * 200)
            f.flush()
            self.assertTrue(mylog.TrimConsoleLog(self.path, max_bytes=100))
            f.write(b"after\n")
            f.flush()
        self.assertEqual(self.read(self.path), "after\n")

    def test_genmon_trims_the_console_logs(self):
        import genmon

        big = os.path.join(self.folder, "genslack_console.log")
        self.write(big, "z" * (mylog.CONSOLE_LOG_MAX_BYTES + 1))
        self.write(self.path, "small\n")
        self.write(os.path.join(self.folder, "genmon.log"), "z" * (mylog.CONSOLE_LOG_MAX_BYTES + 1))
        monitor = types.SimpleNamespace(LogLocation=self.folder, LogError=mock.Mock(),
                                        LogErrorLine=mock.Mock())
        genmon.Monitor.TrimConsoleLogs(monitor)
        self.assertEqual(os.path.getsize(big), 0)
        self.assertEqual(self.read(self.path), "small\n")
        # only the console logs
        self.assertEqual(os.path.getsize(os.path.join(self.folder, "genmon.log")),
                         mylog.CONSOLE_LOG_MAX_BYTES + 1)
        monitor.LogError.assert_called_once()
        self.assertIn("genslack_console.log was larger than 256 KB", monitor.LogError.call_args[0][0])
        # checked every 10 minutes, not on every pass of the watchdog loop
        self.write(big, "z" * (mylog.CONSOLE_LOG_MAX_BYTES + 1))
        genmon.Monitor.TrimConsoleLogs(monitor)
        self.assertEqual(os.path.getsize(big), mylog.CONSOLE_LOG_MAX_BYTES + 1)
        monitor.LastConsoleLogCheck -= 601
        genmon.Monitor.TrimConsoleLogs(monitor)
        self.assertEqual(os.path.getsize(big), 0)
        monitor.LogErrorLine.assert_not_called()


if __name__ == "__main__":
    unittest.main()
