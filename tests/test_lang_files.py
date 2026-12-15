#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: test_lang_files.py
# PURPOSE: Checks of the web interface translation:
#
#          - every static/lang/<code>.json passes tests/check_lang.py: valid
#            format, plural forms and placeholders, and no stale keys (a key
#            whose English text is found nowhere in the genmon sources);
#          - the --used mode of check_lang.py finds the literals given to T()
#            in genmon.js;
#          - T() and the Genmon.i18n helpers behave as documented in genmon.js
#            (tests/test_translate.js, run with Node when Node is installed).
#
#   USAGE: from the root of the repository:
#              python3 -m unittest tests.test_lang_files
# -------------------------------------------------------------------------------

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(TESTS_DIR)
sys.path.insert(0, TESTS_DIR)
import check_lang  # noqa: E402


class LangFileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = check_lang.read_sources()

    def test_language_files(self):
        names = sorted(n for n in os.listdir(check_lang.LANG_DIR) if n.endswith(".json"))
        self.assertTrue(names)
        for name in names:
            with self.subTest(file=name):
                errors, stale, count = check_lang.check_file(os.path.join(check_lang.LANG_DIR, name), self.sources)
                self.assertGreater(count, 0)
                self.assertEqual(errors, [])
                self.assertEqual(stale, [], "keys whose English text is no longer in the sources")

    def _check(self, data):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "xx.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write(data if isinstance(data, str) else json.dumps(data))
            return check_lang.check_file(path, self.sources)

    def test_errors_found(self):
        cases = {
            "not JSON": "{",
            "no strings": {"meta": {}},
            "extra block": {"strings": {}, "meta": {}},
            "number": {"strings": {"Off": 1}},
            "unknown form": {"strings": {"{n} entries": {"one": "{n}", "several": "{n}"}}},
            "forms without {n}": {"strings": {"Off": {"one": "a", "many": "b"}}},
            "new placeholder": {"strings": {"Off": "{x} выкл"}},
        }
        for what, data in cases.items():
            with self.subTest(case=what):
                errors, _stale, _count = self._check(data)
                self.assertTrue(errors)

    def test_good_file(self):
        errors, stale, count = self._check({"strings": {
            "Off": "Выкл",
            "value|Off": "Выключен",
            "{n} entries": {"one": "{n} запись", "few": "{n} записи", "many": "{n} записей"},
        }})
        self.assertEqual((errors, stale, count), ([], [], 3))

    def test_stale_key(self):
        _errors, stale, _count = self._check({"strings": {"No such text in genmon 7c1f": "x"}})
        self.assertEqual(stale, ["No such text in genmon 7c1f"])

    def test_used_mode(self):
        used = check_lang.read_used_sources()
        # given to T() in genmon.js (the Logs entry count)
        self.assertTrue(check_lang.in_sources("{n} entries", used))
        # sent by the controllers
        self.assertTrue(check_lang.in_sources("Battery Voltage", used))
        # a settings label: in the sources, not yet given to T()
        self.assertTrue(check_lang.in_sources("Port for Serial Communication", self.sources))
        self.assertFalse(check_lang.in_sources("Port for Serial Communication", used))

    @unittest.skipUnless(shutil.which("node"), "Node is not installed")
    def test_translate_function(self):
        r = subprocess.run(["node", os.path.join(TESTS_DIR, "test_translate.js"),
                            os.path.join(REPO_DIR, "static", "js", "genmon.js")],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
