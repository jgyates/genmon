#!/usr/bin/env python
# -------------------------------------------------------------------------------
#    FILE: mywebserver.py
# PURPOSE: The web server genserv.py runs its Flask app in: cheroot
#          (https://github.com/cherrypy/cheroot), a WSGI server made for
#          production use, in place of Flask's built-in development server.
#
#          cheroot serves requests from a fixed pool of worker threads. Out of
#          the box it has two problems for genserv, both handled here:
#
#          - It does the TLS handshake of each new connection in the thread
#            that accepts connections, with a 10 second timeout, so a client
#            that never finishes the handshake stops everyone else from
#            connecting for 10 seconds at a time, as often as it likes (the
#            Flask server had the same problem, without the timeout; see
#            tests/test_web_stall.py). Here the handshake is done by the
#            worker threads, a step at a time and without waiting: while the
#            client has sent nothing, its connection waits in cheroot's list
#            of idle connections, not in a worker.
#          - A new connection, with or without TLS, goes straight to a worker,
#            which waits up to 10 seconds for the request. Here it waits in
#            the idle list until the client sends something.
#
#          The request body size is limited (cheroot has no limit by default).
#
#  AUTHOR: Jason G Yates
#    DATE: 13-Dec-2026
#
# MODIFICATIONS:
# -------------------------------------------------------------------------------

import errno
import logging
import os
import select
import socket
import ssl
import time

try:
    from cheroot import server as cheroot_server
    from cheroot import wsgi as cheroot_wsgi
    from cheroot.ssl.builtin import BuiltinSSLAdapter

    CHEROOT_IMPORT_ERROR = None
except Exception as e1:  # not installed (genloader installs it), or broken
    cheroot_server = cheroot_wsgi = BuiltinSSLAdapter = None
    CHEROOT_IMPORT_ERROR = e1

# Worker threads. Each request in progress uses one; an idle connection, or one
# waiting for its client during the TLS handshake, uses none. genmon.conf
# web_threads changes it.
WEB_THREADS = 20

# Seconds a worker waits on a client that stops in the middle of a request, and
# that an idle connection is kept open. genmon.conf web_timeout changes it.
SOCKET_TIMEOUT = 10

# Connections waiting to be accepted (cheroot's default is 5)
LISTEN_BACKLOG = 64

# Largest request body, in bytes. The largest request genserv takes is a backup
# upload of at most 10 MB, plus the form around it.
MAX_REQUEST_BODY = 11 * 1024 * 1024

# Reply to a client that sends plain HTTP to the HTTPS port
PLAIN_HTTP_REPLY = (
    b"HTTP/1.1 400 Bad Request\r\n"
    b"Content-Type: text/plain\r\n"
    b"Content-Length: 66\r\n"
    b"Connection: close\r\n\r\n"
    b"This port only takes HTTPS, use an address that starts with https:"
)


# -------------------------------------------------------------------------------
def Available():
    """True if cheroot can be used"""
    return CHEROOT_IMPORT_ERROR is None


# -------------------------------------------------------------------------------
def PackageVersion(name):
    """Installed version of a Python package, for the log"""
    try:
        from importlib import metadata

        return metadata.version(name)
    except Exception:
        return "unknown version"


# -------------------------------------------------------------------------------
def AddressInUse(error):
    """True if error (from WebServer.run) says the port is in use. cheroot
    sometimes keeps only the text of the error, not its number."""
    in_use = os.strerror(errno.EADDRINUSE)
    while error is not None:
        if getattr(error, "errno", None) == errno.EADDRINUSE or in_use in str(error):
            return True
        error = error.__cause__ or error.__context__
    return False


if CHEROOT_IMPORT_ERROR is None:

    # ---------------------------------------------------------------------------
    class DeferredHandshakeSSLAdapter(BuiltinSSLAdapter):
        """cheroot's TLS adapter, using an ssl.SSLContext genserv made, and
        leaving the handshake to HandshakeConnection"""

        def __init__(self, context):
            # BuiltinSSLAdapter.__init__ wants certificate files; genserv's
            # context may be built in memory (a self-signed certificate)
            self.certificate = None
            self.private_key = None
            self.certificate_chain = None
            self.ciphers = None
            self.private_key_password = None
            self._server_env = {}
            self.context = context

        def wrap(self, sock):
            # called in the thread that accepts connections: must not wait
            sock = self.context.wrap_socket(
                sock, server_side=True, do_handshake_on_connect=False
            )
            return sock, {}

    # ---------------------------------------------------------------------------
    class HandshakeConnection(cheroot_server.HTTPConnection):
        """A connection that only takes a worker while the client is sending.

        communicate() is called by a worker. Returning True puts the connection
        back with the idle ones, where cheroot waits for it to have something
        to read, and closes it after SOCKET_TIMEOUT seconds without."""

        def __init__(self, server, sock, makefile=None):
            if makefile is None:
                cheroot_server.HTTPConnection.__init__(self, server, sock)
            else:
                cheroot_server.HTTPConnection.__init__(self, server, sock, makefile)
            self.handshake_done = not isinstance(sock, ssl.SSLSocket)
            self.handshake_deadline = time.time() + server.handshake_timeout

        def communicate(self):
            if not self.handshake_done:
                result = self.ContinueHandshake()
                if result is not None:
                    return result
            if self.WaitingForClient():
                return True
            return cheroot_server.HTTPConnection.communicate(self)

        def WaitingForClient(self):
            """True if nothing has arrived from the client yet"""
            try:
                if self.rfile.has_data():
                    return False
                if isinstance(self.socket, ssl.SSLSocket) and self.socket.pending():
                    return False
                readable, _, _ = select.select([self.socket], [], [], 0)
                return not readable
            except Exception:
                return False  # let cheroot read it and handle the error

        def ContinueHandshake(self):
            """The next step of the TLS handshake. Returns None when it is done,
            True to wait for the client, False to drop the connection."""
            sock = self.socket
            peer = str(self.remote_addr)
            if time.time() > self.handshake_deadline:
                self.server.log_error(
                    "TLS handshake from %s did not finish within %d seconds, connection dropped"
                    % (peer, self.server.handshake_timeout)
                )
                return False
            try:
                sock.settimeout(0)
                try:
                    sock.do_handshake()
                except ssl.SSLWantWriteError:
                    # our side of the handshake did not fit in the socket buffer
                    # (rare): finish it, waiting for the client to read
                    sock.settimeout(max(0.1, self.handshake_deadline - time.time()))
                    sock.do_handshake()
            except ssl.SSLWantReadError:
                return True
            except ssl.SSLError as e1:
                if "http request" in str(e1).lower():
                    self.ReplyPlainHTTP()
                else:
                    self.server.log_debug("TLS handshake from %s failed: %s" % (peer, e1))
                return False
            except (OSError, ValueError) as e1:
                self.server.log_debug("TLS handshake from %s failed: %s" % (peer, e1))
                return False
            finally:
                try:
                    sock.settimeout(self.server.timeout)
                except Exception:
                    pass
            self.handshake_done = True
            try:
                self.ssl_env = self.server.ssl_adapter.get_environ(sock)
            except Exception:
                self.ssl_env = {"wsgi.url_scheme": "https", "HTTPS": "on"}
            return None

        def ReplyPlainHTTP(self):
            # the TLS layer failed, write to the socket under it
            try:
                socket.socket.sendall(self.socket, PLAIN_HTTP_REPLY)
            except Exception:
                pass

    # ---------------------------------------------------------------------------
    class WebServer(cheroot_wsgi.Server):
        """cheroot's WSGI server with the changes above, logging to genserv's log"""

        ConnectionClass = HandshakeConnection

        def __init__(self, app, host, port, ssl_context=None, log_error=None,
                     log_debug=None, handshake_timeout=30, threads=WEB_THREADS,
                     timeout=SOCKET_TIMEOUT):
            cheroot_wsgi.Server.__init__(
                self,
                (host, port),
                app,
                numthreads=threads,
                request_queue_size=LISTEN_BACKLOG,
                timeout=timeout,
            )
            self.max_request_body_size = MAX_REQUEST_BODY
            self.handshake_timeout = handshake_timeout
            self._log_error = log_error
            self._log_debug = log_debug
            if ssl_context is not None:
                self.ssl_adapter = DeferredHandshakeSSLAdapter(ssl_context)

        def log_error(self, msg):
            if self._log_error is not None:
                self._log_error(msg)

        def log_debug(self, msg):
            if self._log_debug is not None:
                self._log_debug(msg)

        def error_log(self, msg="", level=20, traceback=False):
            # cheroot writes these to the console. Its messages below warning
            # level are about single connections (a client that went away)
            if traceback:
                import traceback as tb

                msg = msg + "\n" + tb.format_exc()
            if level >= logging.WARNING:
                self.log_error("Web server: " + str(msg))
            else:
                self.log_debug("Web server: " + str(msg))

        def run(self):
            """Serve until the program exits (SystemExit from genserv's signal
            handler) or the server stops"""
            try:
                self.start()
            finally:
                self.stop()
