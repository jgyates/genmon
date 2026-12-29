#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: test_feedback.py
# PURPOSE: Tests for Automated Feedback in genmon.py (Monitor): the report of
#          unknown values is sent if the setting is on and outbound email is
#          set up, else it is kept in feedback.json.
#
#   USAGE: from the root of the repository:
#              python3 -m unittest tests.test_feedback
#
# -------------------------------------------------------------------------------

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_DIR)

import genmon  # noqa: E402


class TestFeedback(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="genmon feedback ")
        self.addCleanup(shutil.rmtree, self.folder)
        self.path = os.path.join(self.folder, "feedback.json")

    def monitor(self, enabled, email, saved=None):
        monitor = mock.Mock()
        monitor.FeedbackLogFile = self.path
        monitor.FeedbackEnabled = enabled
        monitor.FeedbackMessages = dict(saved or {})
        monitor.Threads = {"SendMailThread": mock.Mock()} if email else {}
        monitor.EmailSendIsEnabled = lambda: genmon.Monitor.EmailSendIsEnabled(monitor)
        monitor.printToString.return_value = ""
        monitor.GetSupportData.return_value = "{}"
        if saved:
            with open(self.path, "w") as outfile:
                json.dump(saved, outfile)
        return monitor

    def test_saved_report_at_start(self):
        for enabled, email, sent in [(False, False, False), (False, True, False),
                                     (True, False, False), (True, True, True)]:
            with self.subTest(enabled=enabled, email=email):
                monitor = self.monitor(enabled, email, {"Base State": "the report"})
                genmon.Monitor.ProcessFeedbackInfo(monitor)
                monitor.LogErrorLine.assert_not_called()
                self.assertEqual(monitor.MessagePipe.SendMessage.called, sent)
                self.assertEqual(os.path.isfile(self.path), not sent)
                # the log says why it was not sent
                self.assertEqual(monitor.LogError.called, enabled and not email)

    def test_new_report(self):
        for enabled, email, sent in [(False, True, False), (True, False, False), (True, True, True)]:
            with self.subTest(enabled=enabled, email=email):
                if os.path.isfile(self.path):
                    os.remove(self.path)
                monitor = self.monitor(enabled, email)
                genmon.Monitor.SendFeedbackInfo(monitor, "Base State", Always=True, Message="new state")
                monitor.LogErrorLine.assert_not_called()
                self.assertEqual(monitor.MessagePipe.SendMessage.called, sent)
                self.assertEqual(os.path.isfile(self.path), not sent)
                if not sent:
                    with open(self.path) as infile:
                        self.assertIn("new state", json.load(infile)["Base State"])


if __name__ == "__main__":
    unittest.main()
