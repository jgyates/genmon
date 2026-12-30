#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: test_genserv_web.py
# PURPOSE: Tests for the genserv.py web server without a login: pages, the
#          /cmd/ commands passed to genmon, the POST / CSRF / cross origin
#          checks, security headers, and genservext.py extensions.
#
#          genserv runs with a fake genmon connection, see genserv_fixture.py.
#
#   USAGE: from the root of the repository:
#              python3 -m unittest discover -s tests
#          or only these tests:
#              python3 -m unittest tests.test_genserv_web
#
# -------------------------------------------------------------------------------

import json
import os
import sys
import shutil
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from genserv_fixture import ADMIN_PASS, ADMIN_USER, GenServFixture

# /cmd/ commands a browser reads with GET
GET_COMMANDS = [
    "status_json", "start_info_json", "csrf_token", "getfavicon", "settings",
    "notifications", "get_add_on_settings", "get_advanced_settings", "get_ui_prefs",
    "getreglabels", "getbase", "gui_status_json", "monitor_json", "getsitename",
]

# an extension like the example in the wiki (Appendix C)
EXTENSION_SOURCE = '''
from __main__ import app, ServePage

@app.route("/testit")
def testit():
    return ServePage("manifest.webmanifest")
'''


# -------------------------------------------------------------------------------
class GenServOpenTests(unittest.TestCase):
    """genserv with no login (the default install)."""

    @classmethod
    def setUpClass(cls):
        cls.fixture = GenServFixture("open").start()

    @classmethod
    def tearDownClass(cls):
        cls.fixture.stop()

    def setUp(self):
        self.fixture.new_session()

    def new_calls(self, before):
        return self.fixture.calls[before:]

    def test_main_page(self):
        r = self.fixture.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("<title>Genmon</title>", r.get_data(as_text=True))

    def test_register_labels_genmon_not_ready(self):
        # genmon not ready when genserv starts: the register labels come from
        # data/tooltips.txt, which has no section for some controller types
        # (kohler_rdc): no labels and no error in the log
        fixture = GenServFixture("open", settings={"controllertype": "kohler_rdc"}).start()
        try:
            self.assertEqual(fixture.get_json("/cmd/getreglabels"), {"Holding": {}})
            with open(os.path.join(fixture.log_dir, "genserv.log")) as f:
                log = f.read()
            self.assertNotIn("Error", log)

            # genmon has the labels once it has read the registers: asked
            # again after REG_LABELS_RETRY_SECONDS, then no more
            labels = {"Holding": {"05bf": "Engine State"}}
            fixture.reg_labels = labels
            asked = lambda: sum("reglabels" in c for c in fixture.calls)  # noqa: E731
            before = asked()
            self.assertEqual(fixture.get_json("/cmd/getreglabels"), {"Holding": {}})
            self.assertEqual(asked(), before)  # not yet
            fixture.instance.RegLabelsChecked -= fixture.module_globals["REG_LABELS_RETRY_SECONDS"]
            self.assertEqual(fixture.get_json("/cmd/getreglabels"), labels)
            self.assertEqual(fixture.get_json("/cmd/getreglabels"), labels)
            self.assertEqual(asked(), before + 1)
        finally:
            fixture.stop()

    def test_main_page_language(self):
        # English unless the language setting names a file in static/lang
        self.assertIn('<html lang="en"', self.fixture.get("/").get_data(as_text=True))
        self.assertIn("language", self.fixture.get_json("/cmd/settings"))
        for language, expected in [("ru", "ru"), ("no_such_language", "en"), ("../conf", "en")]:
            with self.subTest(language=language):
                fixture = GenServFixture("open", settings={"language": language}).start()
                try:
                    self.assertIn('<html lang="%s"' % expected, fixture.get("/").get_data(as_text=True))
                finally:
                    fixture.stop()

    def test_language_files(self):
        # static/lang/<language>.json: {"strings": {"English text": "translation"}}
        lang_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "static", "lang")
        names = sorted(n for n in os.listdir(lang_dir) if n.endswith(".json"))
        self.assertIn("ru.json", names)
        for name in names:
            with self.subTest(file=name):
                with open(os.path.join(lang_dir, name), encoding="utf-8") as f:
                    strings = json.load(f)["strings"]
                self.assertTrue(strings)
                for text, translation in strings.items():
                    # a text, or plural forms {"one": ..., "few": ..., "many": ...}
                    self.assertTrue(text and isinstance(translation, (str, dict)) and translation, text)
                r = self.fixture.get("/lang/" + name + "?v=1")
                self.assertEqual(r.status_code, 200)
                self.assertIn("max-age=31536000", r.headers["Cache-Control"])

    def test_static_files(self):
        for path in ["/favicon.ico", "/sw.js", "/manifest.webmanifest"]:
            with self.subTest(path=path):
                self.assertEqual(self.fixture.get(path).status_code, 200)

    def test_unknown_page(self):
        self.assertEqual(self.fixture.get("/nonexistent_page").status_code, 404)

    def test_security_headers(self):
        r = self.fixture.get("/")
        self.assertEqual(r.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("frame-ancestors 'none'", r.headers.get("Content-Security-Policy", ""))

    def test_command_passed_to_genmon(self):
        r = self.fixture.get("/cmd/status_json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(json.loads(r.get_data(as_text=True)),
                         {"fake_response_for": "generator: status_json"})

    def test_csrf_token_command(self):
        token = self.fixture.get_json("/cmd/csrf_token")["csrf_token"]
        self.assertEqual({"X-CSRFToken": token}, self.fixture.csrf_headers())

    def test_get_commands_answer(self):
        for command in GET_COMMANDS:
            with self.subTest(command=command):
                r = self.fixture.get("/cmd/" + command)
                self.assertEqual(r.status_code, 200)
                self.assertTrue(r.get_data())

    def test_unknown_command_does_not_fail(self):
        self.assertLess(self.fixture.get("/cmd/bogus_command").status_code, 500)

    def test_post_only_commands_reject_get(self):
        for command in sorted(self.fixture.instance.POST_ONLY_COMMANDS):
            with self.subTest(command=command):
                before = len(self.fixture.calls)
                r = self.fixture.get("/cmd/" + command)
                self.assertEqual(r.status_code, 405)
                self.assertEqual(self.new_calls(before), [])

    def test_get_with_csrf_token_in_url(self):
        # for tools that can only call a URL; the token is not passed to genmon
        token = self.fixture.get_json("/cmd/csrf_token")["csrf_token"]
        before = len(self.fixture.calls)
        r = self.fixture.get("/cmd/setremote?setremote=start&csrf_token=" + token)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.new_calls(before), ["generator: setremote=start"])

    def test_get_with_wrong_csrf_token_in_url_is_refused(self):
        for token in ["not-the-token", ""]:
            with self.subTest(token=token):
                before = len(self.fixture.calls)
                r = self.fixture.get("/cmd/setremote?setremote=start&csrf_token=" + token)
                self.assertEqual(r.status_code, 405)
                self.assertIn("csrf_token", r.get_json()["error"])
                self.assertEqual(self.new_calls(before), [])

    def test_post_without_csrf_token_is_refused(self):
        before = len(self.fixture.calls)
        r = self.fixture.post_cmd("setquiet", {"setquiet": "off"}, csrf=False)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.new_calls(before), [])

    def test_post_with_wrong_csrf_token_is_refused(self):
        before = len(self.fixture.calls)
        r = self.fixture.post_cmd("setquiet", {"setquiet": "off"}, csrf=False,
                                  headers={"X-CSRFToken": "not-the-token"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.new_calls(before), [])

    def test_cross_origin_post_is_refused(self):
        before = len(self.fixture.calls)
        r = self.fixture.post_cmd("setquiet", {"setquiet": "off"},
                                  headers={"Origin": "https://evil.example"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.new_calls(before), [])

    def test_command_table(self):
        instance = self.fixture.instance
        for name, cmd in instance.COMMANDS.items():
            with self.subTest(command=name):
                if cmd.handler is not None:
                    self.assertTrue(callable(getattr(instance, cmd.handler, None)),
                                    "no method " + cmd.handler)
                if cmd.maxlen is not None:
                    self.assertIsNotNone(cmd.param)
                # a command that changes something must be POST only
                if cmd.write and name not in ["settings", "get_advanced_settings",
                                              "get_add_on_settings", "notifications"]:
                    self.assertTrue(cmd.post)

    def test_command_parameter_passed_to_genmon(self):
        message = json.dumps({"title": "t", "body": "line1\nline2", "type": "info"})
        self.fixture.post_cmd("notify_message", {"notify_message": message})
        self.assertIn("generator: notify_message=" + message, self.fixture.calls)
        self.fixture.post_cmd("add_maint_log", {"add_maint_log": "a\x00b\nc" + "x" * 3000})
        sent = [c for c in self.fixture.calls if c.startswith("generator: add_maint_log=")][-1]
        self.assertEqual(sent, "generator: add_maint_log=" + ("ab c" + "x" * 3000)[:2048])

    def test_missing_required_parameter(self):
        r = self.fixture.post_cmd("add_maint_log", {})
        self.assertEqual(json.loads(r.get_data(as_text=True)), "Retry")

    def test_start_info_code_hash(self):
        # the code hash comes from genmon's start info; genserv no longer runs
        # genmonmaint.sh (git) for every page load
        before = len(self.fixture.calls)
        info = self.fixture.get_json("/cmd/start_info_json")
        self.assertEqual(info["code_hash"], "abc1234")
        self.assertEqual([c for c in self.new_calls(before) if "genmonmaint" in c], [])

    def test_submit_result_passed_to_page(self):
        # sendregisters / sendlogfiles: genmon's "OK: ..." or "Error: ..." reaches
        # the About page unchanged (it shows the error, e.g. email not set up)
        client = self.fixture.instance.MyClientInterface
        for command in ["sendregisters", "sendlogfiles"]:
            for answer in ["OK: Register data queued for sending to the developer.",
                           "Error: Outbound email is not set up."]:
                with self.subTest(command=command, answer=answer), \
                        mock.patch.object(client, "ProcessMonitorCommand", return_value=answer) as pmc:
                    r = self.fixture.post_cmd(command)
                    self.assertEqual(r.status_code, 200)
                    self.assertEqual(json.loads(r.get_data(as_text=True)), answer)
                    pmc.assert_called_with("generator: " + command)

    def test_post_command_passed_to_genmon(self):
        r = self.fixture.post_cmd("setquiet", {"setquiet": "off"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("generator: setquiet=off", self.fixture.calls)


# -------------------------------------------------------------------------------
class GenServExtensionTests(unittest.TestCase):
    """A genservext.py extension using "from __main__ import app, ServePage"."""

    @classmethod
    def setUpClass(cls):
        cls.ext_dir = tempfile.mkdtemp(prefix="genservext_")
        ext_file = os.path.join(cls.ext_dir, "genservext.py")
        with open(ext_file, "w") as f:
            f.write(EXTENSION_SOURCE)
        cls.fixture = GenServFixture("auth", extension_file=ext_file).start()

    @classmethod
    def tearDownClass(cls):
        cls.fixture.stop()
        shutil.rmtree(cls.ext_dir, ignore_errors=True)

    def setUp(self):
        self.fixture.new_session()

    def test_extension_page_needs_login(self):
        r = self.fixture.get("/testit")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Login", r.get_data(as_text=True))

    def test_extension_page_after_login(self):
        self.fixture.login(ADMIN_USER, ADMIN_PASS)
        r = self.fixture.get("/testit")
        self.assertEqual(r.status_code, 200)
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "static", "manifest.webmanifest"), "rb") as f:
            self.assertEqual(r.get_data(), f.read())


if __name__ == "__main__":
    unittest.main()
