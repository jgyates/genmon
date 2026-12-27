#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: test_lang_files.py
# PURPOSE: Checks of the web interface translation:
#
#          - every static/lang/<code>.json passes tests/check_lang.py: valid
#            format, plural forms and placeholders. Stale keys (a key whose
#            English text is found nowhere in the genmon sources) are printed,
#            not failed: rewording a label or a tooltip in English must not
#            fail the tests; translators clear them when they next update the
#            file (python3 tests/check_lang.py <code> --strict);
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
                if stale:
                    print("\n%s: %d stale keys (English text no longer in the sources; "
                          "see tests/check_lang.py): %s" % (name, len(stale), ", ".join(map(repr, stale))))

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
            "forms without {n}": {"strings": {"Off": {"one": "a", "other": "b"}}},
            "forms without other": {"strings": {"{n} entries": {"one": "{n} запись", "many": "{n} записей"}}},
            "new placeholder": {"strings": {"Off": "{x} выкл"}},
            "placeholder left out": {"strings": {"In {d} days": "Через несколько дней"}},
            "unknown context": {"strings": {"valve|Off": "Выключен"}},
        }
        for what, data in cases.items():
            with self.subTest(case=what):
                errors, _stale, _count = self._check(data)
                self.assertTrue(errors)

    def test_good_file(self):
        errors, stale, count = self._check({"strings": {
            "Off": "Выкл",
            "value|Off": "Выключен",
            "{n} entries": {"one": "{n} запись", "few": "{n} записи", "many": "{n} записей", "other": "{n} записи"},
        }})
        self.assertEqual((errors, stale, count), ([], [], 3))

    def test_short_key_whole(self):
        # a short key must be found as a whole string, not inside a longer one
        self.assertTrue(check_lang.in_sources("Tuesday", self.sources))
        self.assertFalse(check_lang.in_sources("Tue", self.sources))
        # the start of a sentence ('This will <strong>overwrite</strong> ...')
        self.assertFalse(check_lang.in_sources("This will", self.sources))
        # a padded value and a quoted word in a JS string are found
        self.assertTrue(check_lang.in_sources("Stopped", self.sources))
        self.assertTrue(check_lang.in_sources("Older", self.sources))
        # the name in the ComAp alarm "Batt volt Level 1 :", not a part of it
        self.assertTrue(check_lang.in_sources("Batt volt", self.sources))
        self.assertFalse(check_lang.in_sources("Batt vol", self.sources))

    def test_python_literals_joined(self):
        # a text written over several lines of Python ("Minimum interval ... Zero to "
        # "disable, ...") is found whole
        self.assertEqual(check_lang.joined_literals('x = ("one "\n        "two")'), 'x = ("one two")')
        self.assertEqual(check_lang.joined_literals("f('a',\n  'b')"), "f('a',\n  'b')")
        self.assertTrue(check_lang.in_sources(
            "Minimum interval in milliseconds between valid input changes. Zero to disable, "
            "or positive whole number.", self.sources))

    def test_stale_key(self):
        errors, stale, _count = self._check({"strings": {"No such text in genmon 7c1f": "x"}})
        self.assertEqual((errors, stale), ([], ["No such text in genmon 7c1f"]))
        # reported, an error only with --strict
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "xx.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"strings": {"No such text in genmon 7c1f": "x"}}, f)
            old = check_lang.LANG_DIR
            check_lang.LANG_DIR = d
            try:
                with open(os.devnull, "w") as null:
                    stdout, sys.stdout = sys.stdout, null
                    try:
                        plain, strict = check_lang.main(["xx"]), check_lang.main(["xx", "--strict"])
                    finally:
                        sys.stdout = stdout
            finally:
                check_lang.LANG_DIR = old
        self.assertEqual((plain, strict), (0, 1))

    def test_missing_mode(self):
        literals = check_lang.t_literals()
        # genmon.js: plural forms (the key is "other"); genserv.py; not a comment
        self.assertIn("{n} entries", literals)
        self.assertNotIn("{n} entry", literals)
        self.assertIn("Email is not configured", literals)
        self.assertNotIn("Next service in {days} days", literals)
        strings = {"Off": "Apagado", "label|Status": "Estado"}
        others = ["Off", "value|Off", "unit|V", "Battery Voltage", "Save", "wind|N"]
        self.assertEqual(check_lang.missing_keys(strings, ["Off", "Status", "Save"], others),
                         (["Save"], ["unit|V", "Battery Voltage", "wind|N"]))

    def test_used_mode(self):
        used = check_lang.read_used_sources()
        # given to T() in genmon.js (the Logs entry count)
        self.assertTrue(check_lang.in_sources("{n} entries", used))
        # sent by the controllers
        self.assertTrue(check_lang.in_sources("Battery Voltage", used))
        # a settings label and an inverted toggle label (formField)
        self.assertTrue(check_lang.in_sources("Port for Serial Communication", used))
        self.assertTrue(check_lang.in_sources("Enable Weather", used))
        # the Settings page: a tab, and a text given to T() in a list of sections
        self.assertTrue(check_lang.in_sources("System Actions", used))
        self.assertTrue(check_lang.in_sources("Passkeys", used))
        # the certificate import guide: a sentence given to TH()
        self.assertTrue(check_lang.in_sources("Then go to {path}.", used))
        # given to T() in a template and to self.T() in genserv.py
        self.assertTrue(check_lang.in_sources("Toggle theme", used))
        self.assertTrue(check_lang.in_sources("Email is not configured", used))
        # a text in templates/command_template.html: in the sources, not given to T()
        self.assertTrue(check_lang.in_sources("Unknown Command", self.sources))
        self.assertFalse(check_lang.in_sources("Unknown Command", used))

    @unittest.skipUnless(shutil.which("node"), "Node is not installed")
    def test_translate_function(self):
        r = subprocess.run(["node", os.path.join(TESTS_DIR, "test_translate.js"),
                            os.path.join(REPO_DIR, "static", "js", "genmon.js")],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
