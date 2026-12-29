#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: test_genmon_sim.py
# PURPOSE: End to end tests of genmon.py and the controller code: genmon runs
#          against tests/sim/gensim.py, a generator simulator that answers
#          genmon's Modbus requests from a register file (a genmon register
#          dump, e.g. from "send registers").
#
#          These tests run when GENMON_CAPTURES is set to a folder with a
#          captures.json file. tests/sim/captures has anonymized captures of
#          real generators (made with tests/sim/anonymize_capture.py: only the
#          register data, serial numbers replaced) and their snapshots; the
#          GitHub CI runs them. Other captures (e.g. the originals, which are
#          not in the repository) can be kept in a folder of their own.
#          captures.json:
#
#            {
#              "captures": [
#                {
#                  "name": "evo_ac",
#                  "file": "EvoAC/EvoAC_11kw_NG.txt",
#                  "controllertype": "generac_evo_nexus",
#                  "address": "9d",
#                  "model": "G0070330",
#                  "nominalkw": "11",
#                  "controller": "Evolution, Air Cooled"
#                }
#              ]
#            }
#
#          file          the register file, relative to the captures.json folder
#                        (or a full path)
#          controllertype, address
#                        genmon.conf settings for this controller
#          model, nominalkw
#                        genmon.conf settings. These must be set: without them
#                        genmon looks up the serial number on the internet
#          controller    expected start of the controller genmon detects
#          fueltype      optional genmon.conf setting
#          settings      optional, other genmon.conf settings, e.g.
#                        {"import_config_file": "Kohler_APM603.json"} for a
#                        custom controller
#          log_errors_allowed
#                        optional list of texts; genmon.log lines with "error"
#                        or "unable" that contain one of them are not reported
#                        (for a known problem; "note" can say why)
#
#          For each capture the test starts gensim and genmon (each on a free
#          port, with temporary config, log and data folders), and checks that
#          genmon starts, detects the controller, answers the read commands, and
#          logs no errors. If the captures.json folder has a "snapshots" folder,
#          the answers are also compared with snapshots/<name>.json (times are
#          masked). Snapshots of captures that are not anonymized show decoded
#          data such as the serial number, so keep them with those captures,
#          not in the repository. Make new snapshots with:
#              GENMON_SIM_UPDATE=1 GENMON_CAPTURES=<folder> python3 -m unittest tests.test_genmon_sim
#
#          If genmon does not answer a command in ANSWER_TIMEOUT seconds, the
#          test of that capture fails with genmon's log (genmon's own client
#          would wait forever). SimClientTests (always run, quick) check this.
#
#          RepositoryCaptureTests (always run, quick) check that each capture
#          in tests/sim/captures is anonymized.
#
#   USAGE: from the root of the repository:
#              GENMON_CAPTURES=tests/sim/captures python3 -m unittest tests.test_genmon_sim
#          or another folder of captures:
#              GENMON_CAPTURES=<folder> python3 -m unittest tests.test_genmon_sim
#
# -------------------------------------------------------------------------------

import contextlib
import glob
import io
import json
import logging
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_DIR)

from genmonlib.myclient import ClientInterface

CAPTURES_DIR = os.environ.get("GENMON_CAPTURES")
if CAPTURES_DIR:
    # gensim and genmon run in other folders
    CAPTURES_DIR = os.path.abspath(CAPTURES_DIR)
GENSIM = os.path.join(REPO_DIR, "tests", "sim", "gensim.py")
RUN_GENMON = os.path.join(REPO_DIR, "tests", "sim", "run_genmon.py")
REPO_CAPTURES = os.path.join(REPO_DIR, "tests", "sim", "captures")
SIM_TIMEZONE = "America/New_York"  # gensim and genmon run in this time zone
START_TIMEOUT = 90  # seconds for genmon to connect and read the controller
ANSWER_TIMEOUT = 30  # seconds for genmon to answer one command (normally well under one)

# read commands a client (genserv, add-ons) uses, and whether the answer is JSON
READ_COMMANDS = {
    "gethealth": False, "getsitename": False, "getbase": False,
    "status": False, "maint": False, "outage": False, "monitor": False, "logs": False,
    "registers": False, "start_info_json": True, "status_json": True,
    "status_num_json": True, "maint_json": True, "maint_num_json": True,
    "outage_json": True, "outage_num_json": True, "monitor_json": True,
    "monitor_num_json": True, "logs_json": True, "registers_json": True,
    "allregs_json": True, "gui_status_json": True, "power_log_json": True,
    "get_maint_log_json": True, "getreglabels_json": True, "sensor_names_json": True,
}
# answers compared with the snapshots
SNAPSHOT_COMMANDS = ["status_json", "maint_json", "outage_json", "logs_json", "registers_json"]


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def close_client_logs():
    for name in ["client", "client_console"]:
        logger = logging.getLogger(name)
        for handler in list(logger.handlers):
            handler.close()
            logger.removeHandler(handler)


def load_captures():
    if not CAPTURES_DIR:
        return []
    with open(os.path.join(CAPTURES_DIR, "captures.json")) as f:
        return json.load(f)["captures"]


# times and dates change with every run
MASKS = [
    # this computer's date and time (the date changes from one day to the next)
    (re.compile(r'("Monitor Time": ")[^"]*"'), r'\1<NOW>"'),
    (re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(\.\d+)?"), "<DATETIME>"),
    (re.compile(r"\b\d{1,2}:\d{2}:\d{2}\b"), "<TIME>"),
]


def mask(text):
    for pattern, replacement in MASKS:
        text = pattern.sub(replacement, text)
    return text


def normalize(command, answer):
    # an answer as it is compared with the snapshot
    answer = json.loads(mask(json.dumps(answer)))
    if command == "registers_json":
        # the counters change with every read, and the list is in read order
        registers = {}
        for name, value in answer.get("Registers", {}).items():
            if isinstance(value, list):
                merged = {}
                for item in value:
                    merged.update(item)
                registers[name] = dict(sorted(merged.items()))
        answer = {"Registers": registers}
    return answer


# -------------------------------------------------------------------------------
class NoAnswer(BaseException):
    """genmon did not answer in time. Not an Exception: ClientInterface catches
    those, and would connect again and send the command again."""


class DeadlineSocket(object):
    """The client's socket, with a time limit for the whole answer."""

    def __init__(self, sock, client):
        self.sock = sock
        self.client = client

    def recv(self, size):
        remaining = self.client.deadline - time.monotonic()
        if remaining <= 0:
            raise NoAnswer()
        self.sock.settimeout(remaining)
        try:
            return self.sock.recv(size)
        except socket.timeout:
            raise NoAnswer() from None

    def __getattr__(self, name):
        return getattr(self.sock, name)


class SimClient(ClientInterface):
    """ClientInterface waits for an answer without a time limit. Here a missing
    answer raises NoAnswer, so a test fails instead of waiting forever."""

    def __init__(self, timeout=ANSWER_TIMEOUT, **kwargs):
        self.timeout = timeout
        self.deadline = time.monotonic() + timeout  # for genmon's greeting
        super(SimClient, self).__init__(**kwargs)

    def Receive(self, noeom=False):
        # Connect makes a new socket each time
        if not isinstance(self.Socket, DeadlineSocket):
            self.Socket = DeadlineSocket(self.Socket, self)
        return super(SimClient, self).Receive(noeom=noeom)

    def ProcessMonitorCommand(self, cmd):
        self.deadline = time.monotonic() + self.timeout
        return super(SimClient, self).ProcessMonitorCommand(cmd)


# -------------------------------------------------------------------------------
class SimulatedGenerator(object):
    """gensim and genmon for one capture, in temporary folders."""

    def __init__(self, capture):
        self.capture = capture
        self.folder = tempfile.mkdtemp(prefix="genmon_sim_")
        self.conf = os.path.join(self.folder, "conf") + os.sep
        self.logs = os.path.join(self.folder, "log") + os.sep
        self.data = os.path.join(self.folder, "data") + os.sep
        self.sim = os.path.join(self.folder, "sim") + os.sep
        for path in [self.conf, self.logs, self.data, self.sim]:
            os.mkdir(path)
        self.processes = []
        self.consoles = []
        self.client = None

    def register_file(self):
        path = self.capture["file"]
        if not os.path.isabs(path):
            path = os.path.join(CAPTURES_DIR, path)
        return path

    def start(self):
        from genmonlib.myconfig import MyConfig

        sim_port, genmon_port = free_port(), free_port()
        self.genmon_port = genmon_port
        with open(os.path.join(self.sim, "gensim.conf"), "w") as f:
            f.write("[gensim]\naddress = %s\nregister_file = %s\nserver_socket = %d\n"
                    "bind_address = 127.0.0.1\nlog_location = %s\n"
                    % (self.capture["address"], self.register_file(), sim_port, self.sim))

        for path in glob.glob(os.path.join(REPO_DIR, "conf", "*.conf")):
            shutil.copy(path, self.conf)
        settings = {
            "sitename": "SimTest",
            "use_serial_tcp": "True",
            "serial_tcp_address": "127.0.0.1",
            "serial_tcp_port": str(sim_port),
            "modbus_tcp": "False",
            "server_port": str(genmon_port),
            "address": self.capture["address"],
            "controllertype": self.capture["controllertype"],
            # a known model and kW, so genmon does not look up the serial
            # number on the internet
            "model": self.capture["model"],
            "nominalkw": self.capture["nominalkw"],
            "loglocation": self.logs,
            "userdatalocation": self.data,
            "update_check": "False",
            "autofeedback": "False",
            "disableweather": "True",
            # another genmon may be running on this computer (e.g. a Pi with
            # genmon installed): this one has its own folders and ports
            "multi_instance": "True",
        }
        if "fueltype" in self.capture:
            settings["fueltype"] = self.capture["fueltype"]
        settings.update(self.capture.get("settings", {}))
        config = MyConfig(filename=os.path.join(self.conf, "genmon.conf"), section="GenMon")
        for key, value in settings.items():
            config.WriteValue(key, value)
        mail = MyConfig(filename=os.path.join(self.conf, "mymail.conf"), section="MyMail")
        for key in ["disableemail", "disablesmtp", "disableimap"]:
            mail.WriteValue(key, "True")

        self.processes.append(self.run([sys.executable, GENSIM, self.sim], "gensim_console.txt"))
        self.wait_for_port(sim_port, 15, "gensim")
        # run_genmon.py: genmon.py without its root check (genmon needs root
        # on Linux; the tests run as a normal user, e.g. on GitHub)
        self.processes.append(self.run(
            [sys.executable, RUN_GENMON, "-c", self.conf], "genmon_console.txt"))
        self.wait_for_genmon()
        return self

    def run(self, command, console_file):
        console = open(os.path.join(self.folder, console_file), "w")
        self.consoles.append(console)
        # a fixed time zone, so the answers do not depend on this computer's
        # (the snapshots were made in this one)
        env = dict(os.environ, TZ=SIM_TIMEZONE)
        return subprocess.Popen(command, cwd=self.folder, stdout=console, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, env=env)

    def check_running(self):
        for process in self.processes:
            if process.poll() is not None:
                raise RuntimeError("%s stopped:\n%s" % (process.args[1], self.console_text()))

    def wait_for_port(self, port, timeout, name):
        end = time.time() + timeout
        while time.time() < end:
            self.check_running()
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1):
                    return
            except OSError:
                time.sleep(0.2)
        raise RuntimeError(name + " did not start:\n" + self.console_text())

    def wait_for_genmon(self):
        self.wait_for_port(self.genmon_port, 30, "genmon")
        # the client prints genmon's greeting (e.g. "CRITICAL: System in alarm!")
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            try:
                self.client = SimClient(host="127.0.0.1", port=self.genmon_port,
                                        loglocation=self.logs)
            except NoAnswer:
                raise self.no_answer("a new connection") from None
        self.client.console = logging.getLogger("genmon_sim_quiet")
        self.client.console.addHandler(logging.NullHandler())
        self.client.console.propagate = False
        # "OK" once the controller is initialized and data is coming in
        end = time.time() + START_TIMEOUT
        health = ""
        while time.time() < end:
            self.check_running()
            health = self.command("gethealth")
            if health.strip() == "OK":
                return
            time.sleep(1)
        raise RuntimeError("genmon did not get ready (" + health + "):\n" + self.genmon_log())

    def command(self, name):
        try:
            return self.client.ProcessMonitorCommand("generator: " + name)
        except NoAnswer:
            raise self.no_answer(name) from None

    def no_answer(self, name):
        return RuntimeError("genmon did not answer %s in %d seconds:\n%s--- genmon.log\n%s" % (
            name, ANSWER_TIMEOUT, self.console_text(), self.genmon_log()[-3000:]))

    def wait_until_steady(self, commands, timeout=60):
        # genmon keeps reading (e.g. the logs) after it is ready; wait until the
        # answers stop changing
        previous = None
        end = time.time() + timeout
        while time.time() < end:
            self.check_running()
            current = {c: normalize(c, json.loads(self.command(c))) for c in commands}
            if current == previous:
                return current
            previous = current
            time.sleep(3)
        raise RuntimeError("genmon's answers did not settle in %d seconds" % timeout)

    def genmon_log(self):
        path = os.path.join(self.logs, "genmon.log")
        if not os.path.isfile(path):
            return ""
        with open(path) as f:
            return f.read()

    def console_text(self):
        text = ""
        for name in ["gensim_console.txt", "genmon_console.txt"]:
            path = os.path.join(self.folder, name)
            if os.path.isfile(path):
                with open(path) as f:
                    text += "--- " + name + "\n" + f.read()[-3000:]
        return text

    def stop(self):
        if self.client is not None:
            try:
                self.client.Close()
            except Exception:
                pass
        for process in reversed(self.processes):
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
                try:
                    process.wait(10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(5)
        for console in self.consoles:
            console.close()
        close_client_logs()
        shutil.rmtree(self.folder, ignore_errors=True)


# -------------------------------------------------------------------------------
@unittest.skipUnless(CAPTURES_DIR, "set GENMON_CAPTURES to a folder with captures.json")
class GenmonSimulatorTests(unittest.TestCase):

    def test_captures(self):
        captures = load_captures()
        self.assertTrue(captures, "captures.json lists no captures")
        snapshots = os.path.join(CAPTURES_DIR, "snapshots")
        for capture in captures:
            with self.subTest(capture=capture["name"]):
                sim = SimulatedGenerator(capture)
                try:
                    sim.start()
                    self.check_capture(sim, capture, snapshots)
                finally:
                    sim.stop()

    def check_capture(self, sim, capture, snapshots):
        info = json.loads(sim.command("start_info_json"))
        self.assertTrue(info["Controller"].startswith(capture["controller"]), info["Controller"])

        answers = {}
        for name, is_json in READ_COMMANDS.items():
            answer = sim.command(name)
            self.assertTrue(answer, name + ": no answer")
            if is_json:
                try:
                    answers[name] = json.loads(answer)
                except ValueError:
                    self.fail(name + ": not JSON: " + answer[:200])

        log = sim.genmon_log()
        # never send a serial number to the internet from a test
        self.assertNotIn("Looking up model info on internet", log)
        # genmon's data files go to its config folder (genmon.py -c)
        self.assertNotIn("/etc/genmon/", log)
        allowed = capture.get("log_errors_allowed", [])
        errors = [line for line in log.splitlines()
                  if ("error" in line.lower() or "unable" in line.lower())
                  and not any(a in line for a in allowed)]
        self.assertEqual(errors, [], "errors in genmon.log")

        # after the log check: the commands below may log validation errors
        self.check_one_command_per_request(sim)

        if os.path.isdir(snapshots):
            self.check_snapshot(capture["name"], sim, snapshots)

    def check_one_command_per_request(self, sim):
        # a socket request runs one command: a JSON value with spaces reaches
        # its handler whole, and text added to a value (genserv passes web UI
        # parameters on, e.g. /cmd/power_log_json?power_log_json=1%20clear_maint_log)
        # does not run a second command
        entry = {"date": "11/02/2026 14:30", "type": "Repair", "hours": 120.5,
                 "comment": "New battery clear_maint_log settime"}
        self.assertEqual(sim.command("add_maint_log=" + json.dumps(entry)).strip(), "OK")
        self.assertIn(entry["comment"], sim.command("get_maint_log_json"))
        sim.command("power_log_json=1 clear_maint_log")
        self.assertIn(entry["comment"], sim.command("get_maint_log_json"),
                      "a second command in one socket request was run")

    def check_snapshot(self, name, sim, snapshots):
        current = sim.wait_until_steady(SNAPSHOT_COMMANDS)
        path = os.path.join(snapshots, name + ".json")
        if os.environ.get("GENMON_SIM_UPDATE") or not os.path.isfile(path):
            with open(path, "w") as f:
                json.dump(current, f, indent=1, sort_keys=True)
            return
        with open(path) as f:
            saved = json.load(f)
        # masked again: snapshots made before a mask was added still match
        expected_all = {c: (json.loads(mask(json.dumps(saved[c]))) if saved.get(c) is not None else None)
                        for c in SNAPSHOT_COMMANDS}
        # on a slow computer genmon can pause for more than one check while it
        # reads the logs, so answers that seem steady may not be complete yet:
        # if they differ, wait for them to settle again before comparing
        for _ in range(2):
            if all(current[c] == expected_all[c] for c in SNAPSHOT_COMMANDS):
                break
            time.sleep(5)
            current = sim.wait_until_steady(SNAPSHOT_COMMANDS)
        for command in SNAPSHOT_COMMANDS:
            with self.subTest(snapshot=name, command=command):
                self.assertEqual(current[command], expected_all[command])


# -------------------------------------------------------------------------------
class SimClientTests(unittest.TestCase):
    """The tests' client gives up when genmon does not answer."""

    def check_no_answer(self, reply):
        # a server that greets, reads the command and sends only the reply
        received = []

        def serve():
            conn, _ = server.accept()
            with conn:
                conn.sendall(b"OK")
                received.append(conn.recv(1000))
                conn.sendall(reply)
                received.append(conn.recv(1000))  # b"" when the client closes

        with tempfile.TemporaryDirectory() as folder, \
                socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
            server.bind(("127.0.0.1", 0))
            server.listen(5)
            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                client = SimClient(timeout=1, host="127.0.0.1", port=server.getsockname()[1],
                                   loglocation=folder)
            try:
                with self.assertRaises(NoAnswer):
                    client.ProcessMonitorCommand("generator: status")
            finally:
                client.Close()
                close_client_logs()
            thread.join(5)
        # sent once, not again
        self.assertEqual(received, [b"generator: status", b""])

    def test_no_answer(self):
        self.check_no_answer(b"")

    def test_answer_without_end(self):
        self.check_no_answer(b"part of an answer")


# -------------------------------------------------------------------------------
class RepositoryCaptureTests(unittest.TestCase):
    """The captures in the repository (tests/sim/captures) are anonymized:
    only the register data, serial numbers replaced."""

    def test_captures_are_anonymized(self):
        sys.path.insert(0, os.path.join(REPO_DIR, "tests", "sim"))
        import anonymize_capture

        with open(os.path.join(REPO_CAPTURES, "captures.json")) as f:
            captures = json.load(f)["captures"]
        self.assertTrue(captures)
        for capture in captures:
            with self.subTest(capture=capture["name"]):
                with open(os.path.join(REPO_CAPTURES, capture["file"])) as f:
                    data = json.load(f)
                extra = [key for key in data if key not in anonymize_capture.ALLOWED_KEYS]
                self.assertEqual(extra, [], "not register data (site name, settings, ...)")
                # anonymizing again changes nothing: the serial numbers are
                # the made up ones
                again, _ = anonymize_capture.anonymize(
                    data, capture["controllertype"],
                    capture.get("settings", {}).get("import_config_file"), data.get("Comment"))
                self.assertEqual(json.loads(json.dumps(again)), data)
                self.assertTrue(os.path.isfile(os.path.join(REPO_CAPTURES, "snapshots",
                                                            capture["name"] + ".json")))

    def test_anonymize(self):
        sys.path.insert(0, os.path.join(REPO_DIR, "tests", "sim"))
        import anonymize_capture

        capture = {"StartInfo": {"sitename": "Home"}, "PlatformStats": [],
                   "Registers": {"01f4": "33303030373839363736", "0001": "0000"},
                   "Strings": {}, "FileData": {}}
        out, replaced = anonymize_capture.anonymize(capture, "generac_evo_nexus")
        self.assertEqual(list(out), ["Registers", "Strings", "FileData"])
        self.assertEqual(out["Registers"]["01f4"], "31323334353637383930")  # 1234567890
        self.assertEqual(out["Registers"]["0001"], "0000")
        self.assertEqual(len(replaced), 1)
        self.assertEqual(anonymize_capture.fake_text("SN-3001 2A"), "XX-1234 5X")

    def test_anonymize_holding(self):
        # newer genmon dumps call the holding registers "Holding" (e.g. Power
        # Zone 200): the serial number there is replaced too
        sys.path.insert(0, os.path.join(REPO_DIR, "tests", "sim"))
        import anonymize_capture

        capture = {"Holding": {"01f4": "33303138353533323730", "0001": "0000"}}
        out, replaced = anonymize_capture.anonymize(capture, "generac_evo_nexus")
        self.assertEqual(out["Holding"]["01f4"], "31323334353637383930")  # 1234567890
        self.assertEqual(len(replaced), 1)


if __name__ == "__main__":
    unittest.main()
