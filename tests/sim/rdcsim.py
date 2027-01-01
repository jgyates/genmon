#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: rdcsim.py
# PURPOSE: Simulator for the Kohler RDC2 controller and the Kohler cloud, for
#          testing genmon's Kohler RDC support without a generator. Two roles:
#
#          rdc    acts as the controller: connects to genmon (or anything that
#                 answers like the Kohler cloud) on TCP port 5253, does the
#                 handshake and sends the telemetry of a capture file (made
#                 with tests/sim/rdc_capture.py) with its timing. When the
#                 capture ends it keeps the session alive with the controller
#                 clock (param 0x05DC) every second, as the controller does, or
#                 starts again with --loop. Writes it receives are answered
#                 with an ack and the new value, as the controller does.
#
#          cloud  acts as the Kohler cloud: accepts the controller connection,
#                 sends the greeting and the config message, receives the
#                 telemetry, and sends writes given with --write.
#
#          The two roles can be run against each other, and genmon between
#          them when it relays the session to the cloud.
#
#   USAGE: from the root of the repository:
#              python3 tests/sim/rdcsim.py rdc --capture <file> [--host <genmon>]
#                  [--port 5253] [--speed 1] [--loop]
#              python3 tests/sim/rdcsim.py cloud [--capture <file>] [--port 5253]
#                  [--write 0x0E11=20 ...] [--write-delay 5]
#
#  AUTHOR: Jason G Yates
#    DATE: 20-Dec-2026
#
# MODIFICATIONS:
# -------------------------------------------------------------------------------

import argparse
import binascii
import datetime
import json
import os
import signal
import socket
import struct
import sys
import threading
import time

REPO_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO_DIR)

from genmonlib import kohler_rdc_wire as wire  # noqa: E402

CLOCK_PARAM = 0x05DC  # controller clock (.NET ticks), sent every second
CAPTURE_FORMAT = "kohler_rdc_capture"
# used when a capture has no handshake
DEFAULT_TOKEN = bytes(range(0x11, 0x11 + wire.TOKEN_SIZE))
DEFAULT_CREDENTIAL = bytes(range(0x21, 0x21 + wire.CREDENTIAL_SIZE))
SOCKET_TIMEOUT = 0.25  # seconds, how often the threads check for stop


# ------------ Capture ----------------------------------------------------------
# a capture file (tests/sim/rdc_capture.py): handshake (dict of bytes, or
# None) and messages (list of (seconds, direction, bytes))
class Capture(object):

    def __init__(self, handshake=None, messages=None, comment=""):
        self.handshake = handshake
        self.messages = messages if messages is not None else []
        self.comment = comment

    # ---------- Capture::load --------------------------------------------------
    @classmethod
    def load(cls, path):
        with open(path) as f:
            data = json.load(f)
        if data.get("Format") != CAPTURE_FORMAT:
            raise ValueError("%s is not a Kohler RDC capture file" % path)
        handshake = None
        if data.get("Handshake"):
            handshake = {k: binascii.unhexlify(v) for k, v in data["Handshake"].items()}
        messages = [(float(t), d, binascii.unhexlify(h)) for t, d, h in data["Messages"]]
        return cls(handshake, messages, data.get("Comment", ""))

    # ---------- Capture::greeting / response / config --------------------------
    def greeting(self):
        if self.handshake:
            return self.handshake["cloud_greeting"]
        return wire.build_greeting(DEFAULT_TOKEN)

    def response(self):
        if self.handshake:
            return self.handshake["rdc_response"]
        return wire.build_rdc_response(DEFAULT_TOKEN[::-1], DEFAULT_CREDENTIAL)

    def config(self):
        if self.handshake:
            return self.handshake["config"]
        return wire.build_config()

    # ---------- Capture::telemetry ---------------------------------------------
    # the telemetry the controller sent: list of (seconds, bytes). The acks and
    # answers to commands are left out: the simulator sends its own.
    def telemetry(self):
        result = []
        for t, direction, frame in self.messages:
            if direction != wire.FROM_RDC:
                continue
            if wire.decode_message(frame, direction).kind in (wire.MSG_ACK, wire.MSG_OTHER):
                continue  # acks and answers to commands
            result.append((t, frame))
        return result


# ---------- recv_exactly --------------------------------------------------------
# read count bytes from sock (a socket with a timeout); None if the connection
# closed, timeout seconds went by or stop was set
def recv_exactly(sock, count, timeout, stop):
    data = bytearray()
    end = time.time() + timeout
    while len(data) < count:
        if stop.is_set() or time.time() > end:
            return None
        try:
            chunk = sock.recv(count - len(data))
        except socket.timeout:
            continue
        except OSError:
            return None
        if not chunk:
            return None
        data += chunk
    return bytes(data)


# ------------ Simulator --------------------------------------------------------
# what the two roles share: a thread, stop, logging, statistics
class Simulator(object):

    def __init__(self, log=None):
        self.log_function = log
        self.stop_event = threading.Event()
        self.thread = None
        self.lock = threading.Lock()
        self.stats = {"sessions": 0, "sent": 0, "received": 0, "writes": 0,
                      "acks": 0, "commands": 0, "replies": 0, "errors": 0}

    def log(self, text):
        if self.log_function:
            self.log_function(text)
        else:
            print("[%s] %s" % (self.__class__.__name__, text), flush=True)

    def count(self, name, amount=1):
        with self.lock:
            self.stats[name] += amount

    def start(self):
        self.thread = threading.Thread(target=self.run, name=self.__class__.__name__)
        self.thread.daemon = True
        self.thread.start()
        return self

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)

    def run(self):
        raise NotImplementedError


# ------------ RDCSimulator -----------------------------------------------------
# the controller: connects to host:port and sends the capture telemetry
class RDCSimulator(Simulator):

    def __init__(self, capture, host="127.0.0.1", port=wire.RDC_PORT, speed=1.0,
                 loop=False, retry_delay=5.0, handshake_timeout=60.0, log=None):
        super(RDCSimulator, self).__init__(log)
        self.capture = capture
        self.host = host
        self.port = port
        self.speed = speed  # 1 = the capture timing, 0 = as fast as possible
        self.loop = loop
        self.retry_delay = retry_delay
        self.handshake_timeout = handshake_timeout
        self.values = {}  # param id -> Record, what the controller has reported
        self.commands = []  # the commands received (bytes)
        self.refuse = False  # True: refuse writes and commands, as a 48RCLC answered (#1161)
        self.streaming = threading.Event()  # set while a session is streaming
        self.replay_done = threading.Event()  # set when the capture has been sent
        self.socket = None
        self.send_lock = threading.Lock()

    # ---------- RDCSimulator::run ----------------------------------------------
    def run(self):
        while not self.stop_event.is_set():
            try:
                self.socket = socket.create_connection((self.host, self.port), timeout=5)
            except OSError as e1:
                self.log("connect to %s:%d failed: %s" % (self.host, self.port, e1))
                self.stop_event.wait(self.retry_delay)
                continue
            self.socket.settimeout(SOCKET_TIMEOUT)
            self.count("sessions")
            self.log("connected to %s:%d" % (self.host, self.port))
            try:
                self.session()
            finally:
                self.streaming.clear()
                try:
                    self.socket.close()
                except OSError:
                    pass
            if not self.stop_event.is_set():
                self.log("session ended, connecting again in %.1f s" % self.retry_delay)
                self.stop_event.wait(self.retry_delay)

    # ---------- RDCSimulator::session ------------------------------------------
    def session(self):
        greeting = recv_exactly(self.socket, wire.HANDSHAKE_SIZE, self.handshake_timeout,
                                self.stop_event)
        if greeting is None:
            self.log("no greeting received")
            return
        if not wire.handshake_is_valid(greeting):
            self.log("the greeting is not valid")
            self.count("errors")
            return
        if greeting[:wire.TOKEN_SIZE] != self.capture.greeting()[:wire.TOKEN_SIZE]:
            self.log("note: the greeting has a different device token than the capture")
        self.socket.sendall(self.capture.response())
        config = recv_exactly(self.socket, wire.CONFIG_SIZE, self.handshake_timeout,
                              self.stop_event)
        if config is None:
            self.log("no config message received")
            return
        self.log("handshake done, sending telemetry")
        self.streaming.set()

        reader = threading.Thread(target=self.read_cloud, name="RDCSimulatorReader")
        reader.daemon = True
        reader.start()
        try:
            self.send_telemetry(reader)
        except OSError as e1:
            self.log("send failed: %s" % e1)
        reader.join(timeout=2)

    # ---------- RDCSimulator::send_telemetry -----------------------------------
    def send_telemetry(self, reader):
        while not self.stop_event.is_set() and reader.is_alive():
            start = time.time()
            for t, frame in self.capture.telemetry():
                if self.speed > 0:
                    wait = start + t / self.speed - time.time()
                    if wait > 0 and self.stop_event.wait(wait):
                        return
                if not reader.is_alive():
                    return
                self.send(frame)
            self.replay_done.set()
            if not self.loop:
                break
        # keep the session alive with the clock, as the controller does
        while not self.stop_event.is_set() and reader.is_alive():
            if self.stop_event.wait(1.0):
                return
            clock = self.values.get(CLOCK_PARAM)
            ticks = clock.value if clock else wire.datetime_to_ticks(datetime.datetime.now())
            self.send(wire.build_telemetry([(CLOCK_PARAM, wire.encode_int64(
                ticks + wire.TICKS_PER_SECOND))]))

    # ---------- RDCSimulator::send ---------------------------------------------
    def send(self, frame):
        message = wire.decode_message(frame, wire.FROM_RDC)
        with self.send_lock:
            for record in message.records:
                self.values[record.param_id] = record
            self.socket.sendall(frame)
        self.count("sent")

    # ---------- RDCSimulator::read_cloud ---------------------------------------
    # reads the messages from the cloud side; answers writes. Ends when the
    # connection closes.
    def read_cloud(self):
        reader = wire.MessageReader(wire.FROM_CLOUD)
        while not self.stop_event.is_set():
            try:
                data = self.socket.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                return
            if not data:
                return
            for message in reader.feed(data):
                self.count("received")
                if message.kind == wire.MSG_WRITE:
                    self.count("writes")
                    self.log("write %d: %s" % (message.sequence, message.records))
                    try:
                        with self.send_lock:
                            # taken before it is answered: a test can read
                            # the value as soon as it has the answer
                            if not self.refuse:
                                for record in message.records:
                                    self.values[record.param_id] = record
                            self.socket.sendall(wire.build_ack(message.sequence, result=-1 if self.refuse else 0))
                        self.count("acks")
                        if self.refuse:
                            continue
                        # the controller reports the new values
                        self.send(wire.build_telemetry(message.records))
                    except OSError:
                        return
                elif message.kind == wire.MSG_OTHER:
                    # a command from the app (Rehlko cloud): answered as the
                    # controller in discussion #1161 answered one (0c000000fe...
                    # -> 08000000 fe000000)
                    self.count("commands")
                    self.commands.append(message.raw)
                    self.log("command: %s" % binascii.hexlify(message.raw).decode())
                    try:
                        with self.send_lock:
                            self.socket.sendall(command_reply(message.raw, -21 if self.refuse else 0))
                    except OSError:
                        return
                elif message.kind == wire.MSG_UNKNOWN:
                    self.count("errors")
                    self.log("message not decoded: %s" % message.error)


# ------------ CloudSimulator ---------------------------------------------------
# the Kohler cloud: accepts the controller, does the handshake, receives the
# telemetry and sends writes
class CloudSimulator(Simulator):

    def __init__(self, capture=None, host="127.0.0.1", port=wire.RDC_PORT, writes=None,
                 write_delay=5.0, log=None):
        super(CloudSimulator, self).__init__(log)
        self.capture = capture if capture is not None else Capture()
        self.host = host
        self.port = port
        self.writes = writes if writes is not None else []  # lists of (param, raw)
        self.write_delay = write_delay
        self.values = {}  # param id -> Record, what the controller has reported
        self.acks = []  # sequence numbers acknowledged
        self.replies = []  # the controller's answers to commands (send_raw)
        self.responses = []  # the RDC handshake responses received
        self.listening = threading.Event()
        self.streaming = threading.Event()  # set while a session is streaming
        self.connection = None
        self.sequence = 2  # writes in captures start at 3
        self.send_lock = threading.Lock()
        self.server = None

    # ---------- CloudSimulator::run --------------------------------------------
    def run(self):
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind((self.host, self.port))
        self.port = self.server.getsockname()[1]  # when started on port 0
        self.server.listen(1)
        self.server.settimeout(SOCKET_TIMEOUT)
        self.listening.set()
        self.log("listening on %s:%d" % (self.host, self.port))
        try:
            while not self.stop_event.is_set():
                try:
                    connection, address = self.server.accept()
                except socket.timeout:
                    continue
                connection.settimeout(SOCKET_TIMEOUT)
                self.count("sessions")
                self.log("controller connected from %s:%d" % address)
                self.connection = connection
                try:
                    self.session()
                except OSError as e1:
                    self.log("session error: %s" % e1)
                finally:
                    self.streaming.clear()
                    self.connection = None
                    connection.close()
        finally:
            self.server.close()

    # ---------- CloudSimulator::session ----------------------------------------
    def session(self):
        self.connection.sendall(self.capture.greeting())
        response = recv_exactly(self.connection, wire.HANDSHAKE_SIZE, 60, self.stop_event)
        if response is None:
            self.log("no handshake response")
            return
        self.responses.append(response)
        self.connection.sendall(self.capture.config())
        self.streaming.set()
        self.log("handshake done")

        if self.writes:
            sender = threading.Thread(target=self.send_writes, name="CloudSimulatorWrites")
            sender.daemon = True
            sender.start()

        reader = wire.MessageReader(wire.FROM_RDC)
        while not self.stop_event.is_set():
            try:
                data = self.connection.recv(65536)
            except socket.timeout:
                continue
            if not data:
                self.log("controller disconnected")
                return
            for message in reader.feed(data):
                self.count("received")
                if message.kind == wire.MSG_TELEMETRY:
                    for record in message.records:
                        self.values[record.param_id] = record
                elif message.kind == wire.MSG_ACK:
                    self.count("acks")
                    self.acks.append(message.sequence)
                elif message.kind == wire.MSG_OTHER:
                    self.count("replies")
                    self.replies.append(message.raw)
                else:
                    self.count("errors")
                    self.log("message not decoded: %s" % message.error)

    # ---------- CloudSimulator::send_writes ------------------------------------
    def send_writes(self):
        if self.stop_event.wait(self.write_delay):
            return
        for records in self.writes:
            if self.send_write(records) is None:
                return

    # ---------- CloudSimulator::send_write -------------------------------------
    # send a write (records: list of (param id, raw)); returns its sequence
    # number, or None if there is no session
    def send_write(self, records):
        connection = self.connection
        if connection is None or not self.streaming.is_set():
            return None
        with self.send_lock:
            self.sequence += 1
            sequence = self.sequence
            try:
                connection.sendall(wire.build_write(sequence, records))
            except OSError:
                return None
        self.count("writes")
        self.log("write %d: %s" % (sequence, [wire.Record(*r) if not isinstance(r, wire.Record)
                                              else r for r in records]))
        return sequence

    # ---------- CloudSimulator::send_raw ---------------------------------------
    # send bytes as they are (data genmon does not read as messages); False if
    # there is no session
    def send_raw(self, data):
        connection = self.connection
        if connection is None or not self.streaming.is_set():
            return False
        with self.send_lock:
            try:
                connection.sendall(data)
            except OSError:
                return False
        return True


# ---------- command_reply -------------------------------------------------------
# the controller's answer to a command from the app: 8 bytes, the length and
# the command's fifth byte (0xfe in every command seen: 08000000 fe000000), and
# the result (-21 if refused: 08000000 fe00ebff)
def command_reply(command, result=0):
    return struct.pack("<IHh", 8, command[4] if len(command) > 4 else 0, result)


# ---------- parse_write ---------------------------------------------------------
# "0x0E11=20" or "3601=20" (int32), "0x0E14=t:<ticks>" (int64) or
# "0x058D=s:<text>" -> (param id, raw)
def parse_write(text):
    name, _, value = text.partition("=")
    param_id = int(name, 0)
    if value.startswith("t:"):
        return param_id, wire.encode_int64(int(value[2:], 0))
    if value.startswith("s:"):
        return param_id, wire.encode_text(value[2:])
    return param_id, wire.encode_int32(int(value, 0))


# ---------- main ----------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="Kohler RDC2 controller and cloud simulator")
    sub = parser.add_subparsers(dest="role")
    rdc = sub.add_parser("rdc", help="act as the controller")
    rdc.add_argument("--capture", required=True, help="capture file (tests/sim/rdc_capture.py)")
    rdc.add_argument("--host", default="127.0.0.1", help="where to connect (genmon)")
    rdc.add_argument("--port", type=int, default=wire.RDC_PORT)
    rdc.add_argument("--speed", type=float, default=1.0,
                     help="1 = capture timing, 2 = twice as fast, 0 = no waiting")
    rdc.add_argument("--loop", action="store_true", help="send the capture again when it ends")
    rdc.add_argument("--retry", type=float, default=5.0, help="seconds between connections")
    cloud = sub.add_parser("cloud", help="act as the Kohler cloud")
    cloud.add_argument("--capture", help="capture file for the greeting and config message")
    cloud.add_argument("--host", default="0.0.0.0", help="address to listen on")
    cloud.add_argument("--port", type=int, default=wire.RDC_PORT)
    cloud.add_argument("--write", action="append", default=[],
                       help="a write to send, e.g. 0x0E11=20 (repeat for more)")
    cloud.add_argument("--write-delay", type=float, default=5.0,
                       help="seconds after the handshake before the writes")
    args = parser.parse_args()

    if args.role == "rdc":
        simulator = RDCSimulator(Capture.load(args.capture), host=args.host, port=args.port,
                                 speed=args.speed, loop=args.loop, retry_delay=args.retry)
    elif args.role == "cloud":
        capture = Capture.load(args.capture) if args.capture else Capture()
        writes = [[parse_write(w)] for w in args.write]
        simulator = CloudSimulator(capture, host=args.host, port=args.port, writes=writes,
                                   write_delay=args.write_delay)
    else:
        parser.print_help()
        return 2

    signal.signal(signal.SIGTERM, lambda signum, frame: simulator.stop_event.set())
    simulator.start()
    last = None
    try:
        while simulator.thread.is_alive():
            time.sleep(1)
            with simulator.lock:
                stats = dict(simulator.stats)
            if stats != last:
                print("stats: %s, values: %d" % (stats, len(simulator.values)), flush=True)
                last = stats
    except KeyboardInterrupt:
        pass
    simulator.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
