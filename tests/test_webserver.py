#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: test_webserver.py
# PURPOSE: Tests for genmonlib/mywebserver.py, the cheroot web server genserv
#          runs in. The server runs for real on a local port, with a small
#          Flask app, and the tests connect to it: normal requests, clients
#          that stall (connect and send nothing, or stop in the middle of the
#          TLS handshake, more of them than the server has worker threads),
#          plain HTTP sent to the HTTPS port, a request that is too large, and
#          stopping the server.
#
#   USAGE: from the root of the repository:
#              python3 -m unittest discover -s tests
#          or only these tests:
#              python3 -m unittest tests.test_webserver
#
# -------------------------------------------------------------------------------

import http.client
import os
import socket
import ssl
import sys
import threading
import time
import unittest
import warnings
from unittest import mock

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_DIR)

from genmonlib import mywebserver  # noqa: E402

try:
    import flask
    from werkzeug.serving import generate_adhoc_ssl_context
except ImportError:
    flask = None

# The start of a TLS 1.x ClientHello record; the rest is never sent.
PARTIAL_CLIENT_HELLO = bytes(bytearray.fromhex("16030100c8010000c40303"))

# more stalled clients than the server has worker threads
STALLED_CLIENTS = mywebserver.WEB_THREADS + 5


def make_app():
    app = flask.Flask(__name__)

    @app.route("/")
    def root():
        return "scheme=" + flask.request.scheme

    @app.route("/upload", methods=["POST"])
    def upload():
        return "read %d bytes" % len(flask.request.get_data())

    return app


@unittest.skipUnless(mywebserver.Available() and flask is not None, "needs cheroot and flask")
class WebServerTests(unittest.TestCase):

    tls = False

    def setUp(self):
        self.errors = []
        self.debug = []
        context = generate_adhoc_ssl_context() if self.tls else None
        self.server = mywebserver.WebServer(
            make_app(), "127.0.0.1", 0, ssl_context=context,
            log_error=self.errors.append, log_debug=self.debug.append,
            handshake_timeout=30,
        )
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.time() + 10
        while not self.server.ready:
            self.assertLess(time.time(), deadline, "the server did not start")
            time.sleep(0.05)
        self.port = self.server.bind_addr[1]
        self.sockets = []

    def tearDown(self):
        for s in self.sockets:
            s.close()
        self.server.stop()
        self.thread.join(10)
        self.assertFalse(self.thread.is_alive(), "the server did not stop")

    def connect(self):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        self.sockets.append(s)
        return s

    def request(self, method="GET", path="/", body=None, headers=None, timeout=3):
        if self.tls:
            context = ssl.create_default_context()
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            conn = http.client.HTTPSConnection("127.0.0.1", self.port, timeout=timeout, context=context)
        else:
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            return response.status, response.read().decode()
        finally:
            conn.close()

    def assertAnswersQuickly(self):
        start = time.time()
        status, body = self.request()
        self.assertEqual(status, 200)
        self.assertLess(time.time() - start, 2, "the server was slow to answer")
        return body

    # ---------------------------------------------------------------------------
    def test_request(self):
        self.assertEqual(self.assertAnswersQuickly(), "scheme=" + ("https" if self.tls else "http"))

    def test_clients_that_send_nothing_hold_no_worker(self):
        for _ in range(STALLED_CLIENTS):
            self.connect()
        time.sleep(0.5)  # let the server pick them up first
        self.assertAnswersQuickly()

    def test_request_body_too_large(self):
        status, _ = self.request("POST", "/upload", body=b"x",
                                 headers={"Content-Length": str(mywebserver.MAX_REQUEST_BODY + 1)})
        self.assertEqual(status, 413)
        status, body = self.request("POST", "/upload", body=b"x" * 1000)
        self.assertEqual((status, body), (200, "read 1000 bytes"))

    def test_idle_connection_closed(self):
        self.server.timeout = 1
        s = self.connect()
        s.settimeout(10)
        start = time.time()
        self.assertEqual(s.recv(100), b"")  # closed by the server
        self.assertLess(time.time() - start, 5)


class TLSWebServerTests(WebServerTests):

    tls = True

    def test_clients_stalled_in_the_handshake_hold_no_worker(self):
        for _ in range(STALLED_CLIENTS):
            self.connect().sendall(PARTIAL_CLIENT_HELLO)
        time.sleep(0.5)
        self.assertAnswersQuickly()

    def test_handshake_deadline(self):
        # a client that keeps sending a little, never finishing the handshake,
        # is dropped after handshake_timeout seconds
        self.server.handshake_timeout = 1
        s = self.connect()
        s.settimeout(10)
        start = time.time()
        closed = False
        for b in PARTIAL_CLIENT_HELLO + b"\x00" * 20:
            try:
                s.sendall(bytes([b]))
            except OSError:
                closed = True
                break
            time.sleep(0.2)
            if time.time() - start > 3:
                break
        if not closed:
            try:
                closed = s.recv(100) == b""
            except OSError:
                closed = True
        self.assertTrue(closed, "the connection was not dropped")
        self.assertTrue(any("did not finish within 1 seconds" in e for e in self.errors), self.errors)
        self.assertAnswersQuickly()

    def test_plain_http_to_https_port(self):
        s = self.connect()
        s.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n")
        reply = b""
        while True:
            data = s.recv(1000)
            if not data:
                break
            reply += data
        self.assertTrue(reply.startswith(b"HTTP/1.1 400 Bad Request"), reply)
        self.assertIn(b"only takes HTTPS", reply)
        self.assertAnswersQuickly()


@unittest.skipUnless(mywebserver.Available() and flask is not None, "needs cheroot and flask")
class WebServerStartStopTests(unittest.TestCase):

    def test_port_in_use(self):
        taken = socket.socket()
        taken.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        taken.bind(("127.0.0.1", 0))
        taken.listen(1)
        try:
            server = mywebserver.WebServer(make_app(), "127.0.0.1", taken.getsockname()[1])
            with self.assertRaises(OSError) as raised, warnings.catch_warnings():
                # cheroot leaves its socket for the garbage collector
                warnings.simplefilter("ignore", ResourceWarning)
                server.run()
            self.assertTrue(mywebserver.AddressInUse(raised.exception), raised.exception)
        finally:
            taken.close()
        self.assertFalse(mywebserver.AddressInUse(ValueError("no")))

    def test_stopped_on_exit(self):
        # genserv's signal handler exits with sys.exit(0) while the server runs
        server = mywebserver.WebServer(make_app(), "127.0.0.1", 0)
        with mock.patch.object(server, "start", side_effect=SystemExit(0)), \
                mock.patch.object(server, "stop") as stop:
            with self.assertRaises(SystemExit):
                server.run()
        stop.assert_called_once_with()

    def test_errors_go_to_the_log(self):
        errors, debug = [], []
        server = mywebserver.WebServer(make_app(), "127.0.0.1", 0, log_error=errors.append,
                                       log_debug=debug.append)
        server.error_log("client went away", level=20)
        server.error_log("something broke", level=40)
        self.assertEqual(debug, ["Web server: client went away"])
        self.assertEqual(errors, ["Web server: something broke"])


@unittest.skipUnless(mywebserver.Available() and flask is not None, "needs cheroot and flask")
class GenServWebSettingsTests(unittest.TestCase):
    """web_threads, web_timeout and web_handshake_timeout in genmon.conf"""

    def start(self, settings):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from genserv_fixture import GenServFixture

        fixture = GenServFixture("auth", settings=settings).start()
        self.addCleanup(fixture.stop)
        self.fixture = fixture
        with open(os.path.join(fixture.log_dir, "genserv.log")) as f:
            return fixture.instance.WebServer, f.read()

    def test_defaults(self):
        server, _ = self.start({})
        self.assertEqual(server.requests.min, mywebserver.WEB_THREADS)
        self.assertEqual(server.timeout, mywebserver.SOCKET_TIMEOUT)
        self.assertEqual(server.handshake_timeout, 30)

    def test_settings(self):
        server, log = self.start({"web_threads": "40", "web_timeout": "5", "web_handshake_timeout": "15"})
        self.assertEqual(server.requests.min, 40)
        self.assertEqual(server.timeout, 5)
        self.assertEqual(server.handshake_timeout, 15)
        self.assertNotIn("Invalid value", log)

    def test_invalid_values(self):
        server, log = self.start({"web_threads": "1", "web_timeout": "ten", "web_handshake_timeout": "301"})
        self.assertEqual(server.requests.min, mywebserver.WEB_THREADS)
        self.assertEqual(server.timeout, mywebserver.SOCKET_TIMEOUT)
        self.assertEqual(server.handshake_timeout, 30)
        self.assertIn("Invalid value for web_threads in genmon.conf: 1 (a number from 2 to 200), using 20", log)
        self.assertIn("Invalid value for web_timeout in genmon.conf: ten", log)
        self.assertIn("Invalid value for web_handshake_timeout in genmon.conf: 301", log)

    def test_use_flask(self):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from genserv_fixture import GenServFixture

        fixture = GenServFixture("auth", settings={"web_use_flask": "True"}).start()
        self.addCleanup(fixture.stop)
        self.assertIsNone(fixture.instance.WebServer)
        self.assertEqual(len(fixture.flask_run_calls), 1)
        self.assertEqual(fixture.flask_run_calls[0]["port"], fixture.instance.HTTPPort)
        self.assertIsInstance(fixture.flask_run_calls[0]["ssl_context"], ssl.SSLContext)
        with open(os.path.join(fixture.log_dir, "genserv.log")) as f:
            log = f.read()
        self.assertIn("web_use_flask is set in genmon.conf, using the Flask web server", log)
        self.assertIn("Web server: Flask (Werkzeug " + mywebserver.PackageVersion("werkzeug") + "), port "
                      + str(fixture.instance.HTTPPort) + " (HTTPS)", log)
        self.assertNotIn("Web server: cheroot", log)

    def test_cheroot_by_default(self):
        _, log = self.start({})
        self.assertEqual(self.fixture.flask_run_calls, [])
        self.assertIn("Web server: cheroot " + mywebserver.PackageVersion("cheroot") + ", 20 threads, timeout 10 seconds, port "
                      + str(self.fixture.instance.HTTPPort) + " (HTTPS)", log)
        self.assertNotIn("Web server: Flask", log)

    def proxy_test_route(self, fixture):
        def where():
            return flask.request.host_url + " " + flask.request.remote_addr

        fixture.app.add_url_rule("/proxy_test_where", "proxy_test_where", where)
        headers = {"X-Forwarded-For": "203.0.113.7", "X-Forwarded-Proto": "https",
                   "X-Forwarded-Host": "genmon.example.com"}
        return fixture.client.get("/proxy_test_where", headers=headers).get_data(as_text=True)

    def test_behind_proxy(self):
        _, log = self.start({"web_behind_proxy": "True"})
        self.assertIn("web_behind_proxy is set in genmon.conf, using the X-Forwarded headers from the reverse proxy", log)
        self.assertEqual(self.proxy_test_route(self.fixture), "https://genmon.example.com/ 203.0.113.7")

    def test_not_behind_proxy_by_default(self):
        _, log = self.start({})
        self.assertNotIn("web_behind_proxy", log)
        # the headers are ignored: anyone could send them
        self.assertEqual(self.proxy_test_route(self.fixture), "http://localhost/ 127.0.0.1")

    def test_package_version(self):
        self.assertRegex(mywebserver.PackageVersion("cheroot"), r"^\d+\.")
        self.assertEqual(mywebserver.PackageVersion("no-such-package-genmon"), "unknown version")

    def test_not_in_the_web_interface(self):
        from genmonlib import genservsettings

        names = set()
        for value in vars(genservsettings).values():
            if isinstance(value, (list, tuple)):
                names.update(getattr(item, "key", None) for item in value)
        # the settings tables were found
        self.assertIn("http_port", names)
        self.assertIn("wait_for_init_seconds", names)
        for name in ("web_threads", "web_timeout", "web_use_flask"):
            self.assertNotIn(name, names)

    def test_handshake_timeout_in_advanced_settings(self):
        from genmonlib import genservsettings

        setting = [s for s in genservsettings.ADVANCED_SETTINGS if s.key == "web_handshake_timeout"]
        self.assertEqual(len(setting), 1)
        self.assertEqual((setting[0].type, setting[0].default, setting[0].bounds),
                         ("int", 30, "digits range:1:300"))

    def test_behind_proxy_in_advanced_settings(self):
        from genmonlib import genservsettings

        setting = [s for s in genservsettings.ADVANCED_SETTINGS if s.key == "web_behind_proxy"]
        self.assertEqual(len(setting), 1)
        self.assertEqual((setting[0].type, setting[0].default), ("boolean", False))


if __name__ == "__main__":
    unittest.main()
