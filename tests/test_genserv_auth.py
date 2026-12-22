#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: test_genserv_auth.py
# PURPOSE: Tests for the genserv.py login: admin and read only users, the
#          login lockout, multi-factor authentication (MFA) and the local CA
#          certificate downloads.
#
#          genserv runs with a fake genmon connection and fake email, see
#          genserv_fixture.py.
#
#   USAGE: from the root of the repository:
#              python3 -m unittest discover -s tests
#          or only these tests:
#              python3 -m unittest tests.test_genserv_auth
#
# -------------------------------------------------------------------------------

import base64
import glob
import hashlib
import hmac
import json
import os
import sys
import re
import struct
import tempfile
import time
import unittest
from unittest import mock

import pyotp

try:
    import webauthn
except ImportError:  # passkeys need it; installed with genmon when MFA is used
    webauthn = None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from genserv_fixture import (
    ADMIN_PASS, ADMIN_USER, MFA_SECRET, RO_PASS, RO_USER, GenServFixture,
)

# write commands and the data a browser sends with them
WRITE_COMMANDS = [
    ("setquiet", {"setquiet": "off"}),
    ("setremote", {"setremote": "stop"}),
    ("setexercise", {"setexercise": "Monday,13:00,Weekly"}),
    ("settime", {}),
    ("power_log_clear", {}),
    ("setsettings", {"setsettings": "sitename=ReadOnlySite"}),
    ("set_advanced_settings", {"set_advanced_settings": "address=99"}),
    ("set_add_on_settings", {"set_add_on_settings": json.dumps(
        {"genlog": {"enable": "true", "parameters": {"filename": "/tmp/ro.csv"}}})}),
    ("setnotifications", {"setnotifications": "ro@example.com=outage"}),
    ("set_ui_prefs", {"set_ui_prefs": json.dumps({"theme": "light"})}),
    ("test_email", {"test_email": "{}"}),
    ("backup", {}),
    ("get_logs", {}),
    ("updatesoftware", {}),
    ("restart", {}),
    ("stop", {}),
    ("shutdown", {}),
    ("reboot", {}),
    ("notify_message", {"notify_message": json.dumps({"title": "t", "body": "b", "type": "info"})}),
]

# how genserv refuses a write command for a read only user (the web UI shows
# "Write access required" for both)
DENIED_REPLIES = ["Read Only Mode", "Access denied"]


def otp_code():
    return pyotp.TOTP(MFA_SECRET, interval=30).now()


def reply_text(response):
    return response.get_data(as_text=True).strip().strip('"')


# -------------------------------------------------------------------------------
class LoginTests(unittest.TestCase):
    """Admin and read only users, password only."""

    @classmethod
    def setUpClass(cls):
        cls.fixture = GenServFixture("auth").start()

    @classmethod
    def tearDownClass(cls):
        cls.fixture.stop()

    def setUp(self):
        self.fixture.new_session()

    def conf_files(self):
        files = {}
        for path in sorted(glob.glob(os.path.join(self.fixture.conf_dir, "*"))):
            with open(path, "rb") as f:
                files[os.path.basename(path)] = f.read()
        return files

    def test_redirect_server_requested(self):
        self.assertIn("REDIRECT SERVER", self.fixture.calls)

    def test_login_page_before_login(self):
        before = len(self.fixture.calls)
        for path in ["/", "/cmd/status_json"]:
            with self.subTest(path=path):
                r = self.fixture.get(path)
                self.assertEqual(r.status_code, 200)
                self.assertIn("Genmon &mdash; Login", r.get_data(as_text=True))
        self.assertEqual(self.fixture.calls[before:], [])

    def test_wrong_password(self):
        r = self.fixture.login(ADMIN_USER, "wrong")
        self.assertIn("Genmon &mdash; Login", r.get_data(as_text=True))
        self.assertFalse(self.fixture.is_logged_in())

    def test_admin_login_and_write(self):
        r = self.fixture.login(ADMIN_USER, ADMIN_PASS)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(self.fixture.is_logged_in())
        self.fixture.post_cmd("setquiet", {"setquiet": "off"})
        self.assertIn("generator: setquiet=off", self.fixture.calls)

    def test_logout(self):
        self.fixture.login(ADMIN_USER, ADMIN_PASS)
        self.fixture.logout()
        self.assertFalse(self.fixture.is_logged_in())

    def test_read_only_user_can_read(self):
        r = self.fixture.login(RO_USER, RO_PASS)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(self.fixture.is_logged_in())

    def test_read_only_user_pages(self):
        # the web UI hides the pages a read only user can not use
        self.fixture.login(RO_USER, RO_PASS)
        pages = self.fixture.get_json("/cmd/start_info_json")["pages"]
        for page in ["settings", "notifications", "addons"]:
            with self.subTest(page=page):
                self.assertIs(pages.get(page), False)

    def test_read_only_user_does_not_get_settings(self):
        self.fixture.login(RO_USER, RO_PASS)
        for command in ["settings", "get_advanced_settings", "get_add_on_settings", "notifications"]:
            with self.subTest(command=command):
                self.assertEqual(reply_text(self.fixture.get("/cmd/" + command)), "Access denied")

    def test_read_only_user_cannot_write(self):
        self.fixture.login(RO_USER, RO_PASS)
        conf_before = self.conf_files()
        for command, data in WRITE_COMMANDS:
            with self.subTest(command=command):
                before = len(self.fixture.calls)
                try:
                    r = self.fixture.post_cmd(command, data)
                except SystemExit:
                    self.fail("read only user stopped genserv with " + command)
                self.assertLess(r.status_code, 500)
                self.assertIn(reply_text(r), DENIED_REPLIES)
                new_calls = self.fixture.calls[before:]
                self.assertEqual([c for c in new_calls if c.startswith(("SHELL", "RUN"))], [])
                self.assertEqual([c for c in new_calls if command in c], [])
                self.assertNotIn("TestSendSettings", " ".join(new_calls))
        self.assertEqual(self.conf_files(), conf_before)
        self.assertFalse(self.fixture.instance.Closing)

    def test_csrf_token_in_url_needs_login(self):
        token = self.fixture.instance.CSRFToken()
        url = "/cmd/setremote?setremote=start&csrf_token=" + token
        before = len(self.fixture.calls)
        # not logged in: the login page
        self.assertIn("Genmon &mdash; Login", self.fixture.get(url).get_data(as_text=True))
        # read only: refused
        self.fixture.login(RO_USER, RO_PASS)
        self.assertIn(reply_text(self.fixture.get(url)), DENIED_REPLIES)
        self.assertEqual(self.fixture.calls[before:], [])
        # admin: runs
        self.fixture.new_session()
        self.fixture.login(ADMIN_USER, ADMIN_PASS)
        self.fixture.get(url)
        self.assertEqual(self.fixture.calls[before:], ["generator: setremote=start"])

    def test_read_only_user_refused_every_write_command(self):
        # every command marked write in the command table, so a new one is covered too
        self.fixture.login(RO_USER, RO_PASS)
        conf_before = self.conf_files()
        commands = sorted(n for n, c in self.fixture.instance.COMMANDS.items() if c.write)
        self.assertTrue(commands)
        for command in commands:
            with self.subTest(command=command):
                before = len(self.fixture.calls)
                if command in self.fixture.instance.POST_ONLY_COMMANDS:
                    r = self.fixture.post_cmd(command, {command: "1"})
                else:
                    r = self.fixture.get("/cmd/" + command)
                self.assertIn(reply_text(r), DENIED_REPLIES)
                self.assertEqual(self.fixture.calls[before:], [])
        self.assertEqual(self.conf_files(), conf_before)


# -------------------------------------------------------------------------------
class LockoutTests(unittest.TestCase):
    """Too many wrong passwords lock the login."""

    def setUp(self):
        self.fixture = GenServFixture("auth").start()

    def tearDown(self):
        self.fixture.stop()

    def lock(self):
        r = None
        for _ in range(self.fixture.instance.MaxLoginAttempts + 1):
            r = self.fixture.login(ADMIN_USER, "wrong")
        return r

    def countdown_seconds(self, response):
        match = re.search(r'id="countdown" data-seconds="(\d*)"', response.get_data(as_text=True))
        self.assertIsNotNone(match, "countdown not found on the locked page")
        return int(match.group(1))

    def test_locked_page_counts_down(self):
        r = self.lock()
        self.assertIn("Genmon &mdash; Locked", r.get_data(as_text=True))
        seconds = self.countdown_seconds(r)
        self.assertGreater(seconds, 0)
        self.assertLessEqual(seconds, self.fixture.instance.LockOutDuration)

    def test_right_password_refused_while_locked(self):
        self.lock()
        self.fixture.login(ADMIN_USER, ADMIN_PASS)
        self.assertFalse(self.fixture.is_logged_in())

    def test_locked_route(self):
        self.lock()
        r = self.fixture.get("/locked")
        # this page does not know the time left, so it shows no countdown
        self.assertIn("Genmon &mdash; Locked", r.get_data(as_text=True))
        self.assertIn('data-seconds=""', r.get_data(as_text=True))


# -------------------------------------------------------------------------------
class LoginLanguageTests(unittest.TestCase):
    """The login, MFA and locked pages in the language of the web interface.
    They do not load genmon.js, so genserv translates them (GenServ.T)."""

    def page(self, mode, language, steps):
        fixture = GenServFixture(mode, settings={"language": language}).start()
        try:
            return steps(fixture).get_data(as_text=True)
        finally:
            fixture.stop()

    def test_login_page(self):
        text = self.page("auth", "ru", lambda f: f.get("/"))
        self.assertIn('<html lang="ru"', text)
        self.assertIn("<h2>Вход</h2>", text)
        self.assertIn(">Войти</button>", text)
        text = self.page("auth", "en", lambda f: f.get("/"))
        self.assertIn('<html lang="en"', text)
        self.assertIn("<h2>Sign In</h2>", text)
        self.assertIn(">Log In</button>", text)

    def test_mfa_page(self):
        text = self.page("auth_mfa", "ru", lambda f: f.login(ADMIN_USER, ADMIN_PASS))
        self.assertIn("<h2>Многофакторная аутентификация</h2>", text)
        text = self.page("auth_mfa", "en", lambda f: f.login(ADMIN_USER, ADMIN_PASS))
        self.assertIn("<h2>Multi-Factor Authentication</h2>", text)

    def test_locked_page(self):
        text = self.page("auth", "ru", lambda f: f.get("/locked"))
        self.assertIn("<h2>Вход заблокирован</h2>", text)

    def test_damaged_language_file(self):
        # the page is shown in English, and the error is logged once, not for every text
        for content in ['{"strings": []}', '{"strings": null}', "[]", "{"]:
            with self.subTest(content=content), tempfile.TemporaryDirectory() as folder:
                fixture = GenServFixture("auth", settings={"language": "ru"}).start()
                try:
                    os.mkdir(os.path.join(folder, "lang"))
                    with open(os.path.join(folder, "lang", "ru.json"), "w") as f:
                        f.write(content)
                    fixture.app.static_folder = folder
                    for _ in range(2):
                        response = fixture.get("/")
                        self.assertEqual(response.status_code, 200)
                        self.assertIn("<h2>Sign In</h2>", response.get_data(as_text=True))
                    with open(os.path.join(fixture.log_dir, "genserv.log")) as f:
                        self.assertEqual(f.read().count("Error in GetTranslations"), 1)
                finally:
                    fixture.stop()

    def test_send_code_answer(self):
        def msg(language):
            fixture = GenServFixture("auth_mfa", settings={"language": language}).start()
            try:
                return fixture.post("/send_otp", headers=fixture.csrf_headers()).get_json()["msg"]
            finally:
                fixture.stop()
        self.assertEqual(msg("en"), "Not authorized")
        self.assertEqual(msg("ru"), "Нет доступа")


# -------------------------------------------------------------------------------
class LDAPTests(unittest.TestCase):
    """LDAP login with an admin group, a read only group, or only one of them.
    The LDAP server is replaced by a mock that lists the user's groups."""

    GROUPS = ["CN=GenAdmins,OU=Groups,DC=example,DC=com",
              "CN=GenViewers,OU=Groups,DC=example,DC=com"]

    @classmethod
    def setUpClass(cls):
        cls.fixture = GenServFixture("auth").start()

    @classmethod
    def tearDownClass(cls):
        cls.fixture.stop()

    def setUp(self):
        self.fixture.new_session()
        instance = self.fixture.instance
        self.saved = (instance.LdapServer, instance.LdapBase, instance.DomainNetbios,
                      instance.LdapAdminGroup, instance.LdapReadOnlyGroup)
        instance.LdapServer = "ldap.example.com"
        instance.LdapBase = "DC=example,DC=com"
        instance.DomainNetbios = "EXAMPLE"

    def tearDown(self):
        instance = self.fixture.instance
        (instance.LdapServer, instance.LdapBase, instance.DomainNetbios,
         instance.LdapAdminGroup, instance.LdapReadOnlyGroup) = self.saved

    def ldap_login(self, admin_group, readonly_group, member_of):
        self.fixture.instance.LdapAdminGroup = admin_group
        self.fixture.instance.LdapReadOnlyGroup = readonly_group
        conn = mock.MagicMock()
        conn.entries = [mock.MagicMock(memberOf=member_of)]
        with mock.patch("ldap3.Server"), mock.patch("ldap3.Connection", return_value=conn):
            self.fixture.login("EXAMPLE\\ldapuser", "ldappw")

    def can_write(self):
        before = len(self.fixture.calls)
        self.fixture.post_cmd("setquiet", {"setquiet": "off"})
        return "generator: setquiet=off" in self.fixture.calls[before:]

    def test_admin_group(self):
        self.ldap_login("GenAdmins", "GenViewers", [self.GROUPS[0]])
        self.assertTrue(self.fixture.is_logged_in())
        self.assertTrue(self.can_write())

    def test_read_only_group(self):
        self.ldap_login("GenAdmins", "GenViewers", [self.GROUPS[1]])
        self.assertTrue(self.fixture.is_logged_in())
        self.assertFalse(self.can_write())

    def test_only_read_only_group_set(self):
        # the admin group not set used to make every LDAP login fail
        self.ldap_login(None, "GenViewers", self.GROUPS)
        self.assertTrue(self.fixture.is_logged_in())
        self.assertFalse(self.can_write())

    def test_only_admin_group_set(self):
        self.ldap_login("GenAdmins", None, self.GROUPS)
        self.assertTrue(self.fixture.is_logged_in())
        self.assertTrue(self.can_write())

    def test_no_matching_group(self):
        self.ldap_login(None, "GenViewers", [self.GROUPS[0]])
        self.assertFalse(self.fixture.is_logged_in())


# -------------------------------------------------------------------------------
class MFATests(unittest.TestCase):
    """Password, then a code from an authenticator app or an email."""

    @classmethod
    def setUpClass(cls):
        cls.fixture = GenServFixture("auth_mfa").start()

    @classmethod
    def tearDownClass(cls):
        cls.fixture.stop()

    def setUp(self):
        self.fixture.new_session()

    def emails_sent(self):
        return self.fixture.calls.count("sendEmailDirectMIME")

    def mfa(self, code, **extra):
        data = {"code": code}
        data.update(extra)
        return self.fixture.post("/mfa", data=data)

    def test_password_alone_is_not_enough(self):
        r = self.fixture.login(ADMIN_USER, ADMIN_PASS)
        page = self.fixture.get("/").get_data(as_text=True) if r.status_code == 302 else r.get_data(as_text=True)
        self.assertIn("Multi-Factor Authentication", page)
        self.assertFalse(self.fixture.is_logged_in())

    def test_password_and_code(self):
        self.fixture.login(ADMIN_USER, ADMIN_PASS)
        self.mfa(otp_code())
        self.assertTrue(self.fixture.is_logged_in())
        self.fixture.post_cmd("setquiet", {"setquiet": "off"})
        self.assertIn("generator: setquiet=off", self.fixture.calls)

    def test_email_code_during_mfa_step(self):
        self.fixture.login(ADMIN_USER, ADMIN_PASS)
        before = self.emails_sent()
        self.fixture.post("/send_otp", headers=self.fixture.csrf_headers())
        self.assertEqual(self.emails_sent(), before + 1)

    def test_no_email_code_without_password(self):
        before = self.emails_sent()
        self.fixture.post("/send_otp", headers=self.fixture.csrf_headers())
        self.assertEqual(self.emails_sent(), before)

    def test_code_without_password(self):
        self.mfa(otp_code())
        self.assertFalse(self.fixture.is_logged_in())

    def test_code_after_logout(self):
        self.fixture.login(ADMIN_USER, ADMIN_PASS)
        self.mfa(otp_code())
        self.fixture.logout()
        self.mfa(otp_code())
        self.assertFalse(self.fixture.is_logged_in())

    def test_wrong_code_then_right_code(self):
        self.fixture.login(RO_USER, RO_PASS)
        self.mfa("000000")
        self.assertFalse(self.fixture.is_logged_in())
        # the wrong code ended the login, so the password is needed again
        self.mfa(otp_code())
        self.assertFalse(self.fixture.is_logged_in())

    def new_browser(self):
        # no cookies, but unlike new_session the failed login count is kept
        self.fixture.client = self.fixture.app.test_client()

    def test_wrong_codes_lock_the_login(self):
        # a right password must not reset the count of failed logins, or codes
        # could be guessed forever by entering the password before each one
        instance = self.fixture.instance
        try:
            for _ in range(instance.MaxLoginAttempts):
                self.new_browser()
                self.fixture.login(ADMIN_USER, ADMIN_PASS)
                self.mfa("000000")
            self.new_browser()
            r = self.fixture.login(ADMIN_USER, ADMIN_PASS)
            self.assertIn("Genmon &mdash; Locked", r.get_data(as_text=True))
            self.mfa(otp_code())
            self.assertFalse(self.fixture.is_logged_in())
        finally:
            # the fixture is shared by the tests in this class
            instance.LoginAttempts = 0
            instance.WebUILocked = False

    def test_right_code_resets_failed_logins(self):
        instance = self.fixture.instance
        self.fixture.login(ADMIN_USER, ADMIN_PASS)
        self.mfa("000000")
        self.assertEqual(instance.LoginAttempts, 1)
        self.new_browser()
        self.fixture.login(ADMIN_USER, ADMIN_PASS)
        self.assertEqual(instance.LoginAttempts, 1)  # not reset by the password
        self.mfa(otp_code())
        self.assertTrue(self.fixture.is_logged_in())
        self.assertEqual(instance.LoginAttempts, 0)

    def test_trust_this_browser(self):
        self.fixture.login(ADMIN_USER, ADMIN_PASS)
        self.mfa(otp_code(), trust_browser="on")
        self.assertTrue(self.fixture.is_logged_in())
        self.fixture.logout()
        self.assertFalse(self.fixture.is_logged_in())
        # the same browser now only needs the password
        self.fixture.login(ADMIN_USER, ADMIN_PASS)
        self.assertTrue(self.fixture.is_logged_in())

    def test_read_only_user_stays_read_only(self):
        self.fixture.login(RO_USER, RO_PASS)
        self.mfa(otp_code())
        self.assertTrue(self.fixture.is_logged_in())
        r = self.fixture.post_cmd("setquiet", {"setquiet": "off"})
        self.assertIn(reply_text(r), DENIED_REPLIES)

    def test_ldap_login_needs_code(self):
        from flask import session

        def fake_ldap_login(username, password):
            # sets the session like the real doLdapLogin does
            if username == "ldapuser" and password == "ldappw":
                session["logged_in"] = True
                session["write_access"] = True
                return True
            return False

        instance = self.fixture.instance
        original = instance.__dict__.get("doLdapLogin")
        instance.doLdapLogin = fake_ldap_login
        try:
            self.fixture.login("ldapuser", "ldappw")
            self.assertFalse(self.fixture.is_logged_in())
            self.mfa(otp_code())
            self.assertTrue(self.fixture.is_logged_in())
            self.fixture.post_cmd("setquiet", {"setquiet": "off"})
            self.assertIn("generator: setquiet=off", self.fixture.calls)
        finally:
            if original is None:
                del instance.doLdapLogin
            else:
                instance.doLdapLogin = original


# -------------------------------------------------------------------------------
@unittest.skipIf(webauthn is None, "webauthn is not installed")
class PasskeyLoginTests(unittest.TestCase):
    """Passkey login from the login page, and Remember me. The passkey check
    itself (webauthn's verify_authentication_response) is faked."""

    CREDENTIAL_ID = base64.urlsafe_b64encode(b"test-credential").decode().rstrip("=")

    @classmethod
    def setUpClass(cls):
        cls.fixture = GenServFixture("auth_mfa", settings={"remember_me_days": "30"}).start()
        passkeys = {ADMIN_USER: [{
            "credential_id": cls.CREDENTIAL_ID,
            "public_key": base64.urlsafe_b64encode(b"not a real key").decode().rstrip("="),
            "sign_count": 0,
            "name": "Passkey 1",
        }]}
        with open(cls.fixture.conf_path("passkeys.json"), "w") as f:
            json.dump(passkeys, f)

    @classmethod
    def tearDownClass(cls):
        cls.fixture.stop()

    def setUp(self):
        self.fixture.new_session()
        self.verified = []

    def fake_verify(self, **kwargs):
        self.verified.append(kwargs["credential"])
        return mock.Mock(new_sign_count=1)

    def passkey_login(self, **extra):
        r = self.fixture.post("/passkey/login/begin")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        body = {
            "id": self.CREDENTIAL_ID,
            "rawId": self.CREDENTIAL_ID,
            "response": {"authenticatorData": "", "clientDataJSON": "", "signature": "", "userHandle": None},
            "type": "public-key",
        }
        body.update(extra)
        with mock.patch("webauthn.verify_authentication_response", self.fake_verify):
            r = self.fixture.post("/passkey/login/complete", json=body)
        self.assertEqual(r.get_json(), {"status": "ok"})
        return r

    def session_cookie(self, response):
        cookies = [c for c in response.headers.getlist("Set-Cookie") if c.startswith("session=")]
        self.assertEqual(len(cookies), 1, response.headers.getlist("Set-Cookie"))
        return cookies[0]

    def test_login(self):
        self.passkey_login()
        self.assertTrue(self.fixture.is_logged_in())

    def test_remember_me(self):
        r = self.passkey_login(remember_me=True)
        self.assertIn("Expires=", self.session_cookie(r))
        self.assertTrue(self.fixture.is_logged_in())

    def test_without_remember_me(self):
        # a browser session cookie, as for a password login without the box
        r = self.passkey_login(remember_me=False)
        self.assertNotIn("Expires=", self.session_cookie(r))

    def test_remember_me_off_in_settings(self):
        instance = self.fixture.instance
        days = instance.RememberMeDays
        instance.RememberMeDays = 0
        try:
            r = self.passkey_login(remember_me=True)
        finally:
            instance.RememberMeDays = days
        self.assertNotIn("Expires=", self.session_cookie(r))

    def test_remember_me_not_given_to_webauthn(self):
        self.passkey_login(remember_me=True)
        self.assertNotIn("remember_me", self.verified[-1])

    def test_password_login_remember_me(self):
        # the same result as a password login with the box ticked
        r = self.fixture.post("/", data={"username": ADMIN_USER, "password": ADMIN_PASS, "remember_me": "1"})
        self.assertIn("Expires=", self.session_cookie(r))

    def test_login_page_offers_remember_me(self):
        page = self.fixture.get("/").get_data(as_text=True)
        self.assertIn('id="remember_me"', page)
        self.assertIn("Sign in with Passkey", page)


# -------------------------------------------------------------------------------
class ShortMFASecretTests(unittest.TestCase):
    """An 80 bit MFA secret made by an older genmon (pyotp 2.12 refuses
    secrets under 112 bits)"""

    SHORT_SECRET = "JBSWY3DPEHPK3PXP"

    @staticmethod
    def rfc6238_code(secret, when=None):
        # worked out here, not with pyotp, which refuses the short secret
        key = base64.b32decode(secret + "=" * (-len(secret) % 8))
        counter = struct.pack(">Q", int((time.time() if when is None else when) // 30))
        digest = hmac.new(key, counter, hashlib.sha1).digest()
        offset = digest[-1] & 0x0F
        return "%06d" % ((struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1000000)

    def start(self, mode):
        fixture = GenServFixture(mode, settings={"secretmfa": self.SHORT_SECRET}).start()
        self.addCleanup(fixture.stop)
        with open(os.path.join(fixture.log_dir, "genserv.log")) as f:
            return fixture, f.read()

    def test_replaced_when_mfa_is_not_set_up(self):
        fixture, log = self.start("auth")
        secret = fixture.conf_value("genmon.conf", "secretmfa", "GenMon")
        self.assertNotEqual(secret, self.SHORT_SECRET)
        self.assertEqual(len(base64.b32decode(secret + "=" * (-len(secret) % 8))) * 8, 160)
        self.assertIn("Replaced the 80 bit MFA secret made by an older version of genmon with a 160 bit one", log)
        self.assertNotIn("Error setting up 2FA", log)

    def test_kept_and_accepted_when_mfa_is_in_use(self):
        fixture, log = self.start("auth_mfa")
        self.assertEqual(fixture.conf_value("genmon.conf", "secretmfa", "GenMon"), self.SHORT_SECRET)
        self.assertIn("The MFA secret is 80 bits, made by an older version of genmon. It still works", log)
        self.assertNotIn("Error setting up 2FA", log)
        fixture.login(ADMIN_USER, ADMIN_PASS)
        fixture.post("/mfa", data={"code": self.rfc6238_code(self.SHORT_SECRET)})
        self.assertTrue(fixture.is_logged_in())

    def test_wrong_code_refused(self):
        fixture, _ = self.start("auth_mfa")
        fixture.login(ADMIN_USER, ADMIN_PASS)
        fixture.post("/mfa", data={"code": self.rfc6238_code(self.SHORT_SECRET, time.time() - 3600)})
        self.assertFalse(fixture.is_logged_in())


# -------------------------------------------------------------------------------
class LocalCATests(unittest.TestCase):
    """HTTPS with a certificate from genmon's own local CA."""

    @classmethod
    def setUpClass(cls):
        cls.fixture = GenServFixture("auth_localca").start()

    @classmethod
    def tearDownClass(cls):
        cls.fixture.stop()

    def test_ca_certificate_downloads(self):
        from OpenSSL import crypto

        # served without a login, so a browser can import it first
        der = self.fixture.get("/download/ca.crt")
        pem = self.fixture.get("/download/ca.pem")
        imported = self.fixture.get("/import/ca.crt")
        for r in [der, pem, imported]:
            self.assertEqual(r.status_code, 200)
        der_cert = crypto.load_certificate(crypto.FILETYPE_ASN1, der.get_data())
        pem_cert = crypto.load_certificate(crypto.FILETYPE_PEM, pem.get_data())
        self.assertEqual(der_cert.digest("sha256"), pem_cert.digest("sha256"))
        self.assertEqual(imported.get_data(), der.get_data())


if __name__ == "__main__":
    unittest.main()
