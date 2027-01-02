#!/usr/bin/env python
# -------------------------------------------------------------------------------
#    FILE: kohler_rdc_protocol.py
# PURPOSE: The communication with a Kohler (Rehlko) RDC2 residential
#          controller. The controller does not answer requests: it connects to
#          the Kohler cloud (devices.kohler.com, or devices.rehlko.com with
#          newer firmware; TCP port 5253) and streams its values. genmon
#          takes the place of the cloud: the controller's connection is sent
#          to genmon (a DNS entry that points the cloud name at genmon, a
#          firewall port forward, or a network bridge) and genmon reads the
#          values from it. genmon looks up both cloud names; once the
#          controller has reported the name it uses (0x2717), that one first.
#
#          The cloud setting (kohler_rdc_cloud_mode):
#            auto   relay the session to the Kohler cloud while the internet
#                   works (the Kohler app keeps working); without internet,
#                   stand in for the cloud with the handshake saved from an
#                   earlier session
#            proxy  always relay to the cloud
#            local  stand in for the cloud, once a handshake has been saved
#                   (the first session is relayed to save it)
#
#          genmon also sends the exercise commands of the Kohler app to the
#          controller when asked (WriteValues, SendCommand; the
#          kohler_rdc_exercise_commands setting), between the cloud's messages.
#          The controller's answers to them are not passed on to the cloud.
#
#          Each value the controller sends is passed to the controller class as
#          a register: the parameter id as 4 hex digits ("044c"), the value as
#          hex (see kohler_rdc_wire.value_to_hex).
#
#          Based on the protocol research by Andrew Shayes
#          (https://github.com/andrewroydshayes/rdc-protocol-research,
#          https://github.com/andrewroydshayes/rdc-proxy).
#
#  AUTHOR: Jason G Yates
#    DATE: 20-Dec-2026
#
# MODIFICATIONS:
# -------------------------------------------------------------------------------

import binascii
import collections
import datetime
import json
import os
import random
import select
import socket
import struct
import threading
import time

from urllib.parse import urlencode
from urllib.request import Request, urlopen

from genmonlib import kohler_rdc_wire as wire
from genmonlib.kohler_rdc_capture import (CaptureRecorder, add_unique, handshake_layout_known,
                                          handshake_private_values, message_private_values,
                                          replace_private)
from genmonlib.mylog import SetupLogger
from genmonlib.mythread import MyThread
from genmonlib.program_defaults import ProgramDefaults
from genmonlib.protocolbase import ProtocolBase

MODE_PROXY = "proxy"
MODE_LOCAL = "local"
MODE_WAITING = "waiting"
MODE_NONE = "not connected"
CLOUD_MODES = ["auto", "proxy", "local"]

SO_ORIGINAL_DST = 80  # Linux: where a redirected connection was going
HANDSHAKE_TIMEOUT = 30.0  # seconds for each step of the handshake
SOCKET_TIMEOUT = 1.0
HANDSHAKE_FILE = "kohler_rdc_handshake.json"
CLOUD_HOST_PARAM = 0x2717  # the cloud name the controller is set up with
ADDRESSES_PER_HOST = 3  # cloud addresses tried for each name
# at startup, how long a controller session waits for the first internet
# check (the controller waits 60 seconds and more for the greeting)
FIRST_CHECK_WAIT_SECONDS = 30.0
CAPTURE_FOLDER = "kohler_rdc_captures"  # in the log folder
# commands from the cloud genmon does not read yet are logged in kohler_rdc.log
# (their first bytes) the first few times after genmon starts
CLOUD_COMMANDS_LOGGED = 20
CLOUD_COMMAND_LOG_BYTES = 64
# DNS over HTTPS (JSON), asked when the DNS answer for the cloud is genmon
# itself: a router that answers all DNS queries (for example with ad blocking)
# also answers the ones sent to the Kohler Cloud DNS Server. The servers are
# given by address, so no DNS look up is needed to reach them (their
# certificates hold these addresses).
DOH_SERVERS = ["https://8.8.8.8/resolve", "https://1.1.1.1/dns-query"]
DOH_CACHE_SECONDS = 600  # how long an answer is used before asking again
# writes and commands genmon sends to the controller (the exercise commands,
# kohler_rdc_exercise_commands): how long the controller has to answer one,
# and how long a request waits to be sent and answered
REPLY_TIMEOUT = 10.0
SEND_TIMEOUT = 20.0
REPLY_ACK = "ack"  # a write, answered with an ack
REPLY_COMMAND = "command"  # a command, answered with wire.COMMAND_REPLY
# the error of a request the controller answered but refused
REFUSED = "The controller did not accept it"


# ---------- start_exercise_type -------------------------------------------------
# the exercise type of a start exercise command (wire.build_command), "Unknown
# (0x..)" for a code not known; None if frame is not one
def start_exercise_type(frame):
    if len(frame) != wire.COMMAND_SIZE:
        return None
    marker, command, _, argument = struct.unpack_from("<HHHH", frame, 4)
    if marker != wire.COMMAND_MARKER or command != wire.COMMAND_START_EXERCISE:
        return None
    for name, code in wire.EXERCISE_START_CODES.items():
        if code == argument:
            return name
    return "Unknown (0x%02x)" % argument


# ------------ ControllerRequest ------------------------------------------------
# a write or a command genmon sends to the controller. The session thread
# sends it (SendRequests) and sets done when the controller answers; error is
# None if it was accepted, else why not.
class ControllerRequest(object):

    def __init__(self, frame, reply, description):
        self.frame = bytes(frame)
        self.reply = reply  # REPLY_ACK or REPLY_COMMAND
        self.description = description
        self.done = threading.Event()
        self.sent = False
        self.cancelled = False
        self.error = None

    # ---------- ControllerRequest::finish --------------------------------------
    def finish(self, error=None):
        if not self.done.is_set():
            self.error = error
            self.done.set()


# ---------- resolve_with_server -------------------------------------------------
# the IPv4 addresses of name from the DNS server at server (UDP port 53). Used
# when devices.kohler.com is pointed at genmon in the local DNS: genmon then
# asks another server for the real address. Returns a list (empty on failure).
def resolve_with_server(name, server, timeout=3.0):
    query_id = random.randint(0, 0xFFFF)
    query = struct.pack(">HHHHHH", query_id, 0x0100, 1, 0, 0, 0)
    for label in name.strip(".").split("."):
        query += struct.pack("B", len(label)) + label.encode("ascii")
    query += b"\x00" + struct.pack(">HH", 1, 1)  # type A, class IN

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.settimeout(timeout)
        sock.sendto(query, (server, 53))
        reply, _ = sock.recvfrom(2048)
    except (OSError, socket.timeout):
        return []
    finally:
        sock.close()
    return parse_dns_reply(reply, query_id)


# ---------- parse_dns_reply -----------------------------------------------------
def parse_dns_reply(reply, query_id):

    def skip_name(offset):
        while offset < len(reply):
            length = reply[offset]
            if length == 0:
                return offset + 1
            if length & 0xC0 == 0xC0:  # compressed: a pointer ends the name
                return offset + 2
            offset += length + 1
        raise ValueError("name past the end")

    try:
        reply_id, flags, questions, answers = struct.unpack_from(">HHHH", reply, 0)
        if reply_id != query_id or flags & 0x000F:  # wrong reply or an error
            return []
        offset = 12
        for _ in range(questions):
            offset = skip_name(offset) + 4
        addresses = []
        for _ in range(answers):
            offset = skip_name(offset)
            rtype, rclass, _, length = struct.unpack_from(">HHIH", reply, offset)
            offset += 10
            if rtype == 1 and rclass == 1 and length == 4:
                addresses.append(socket.inet_ntoa(reply[offset:offset + 4]))
            offset += length
        return addresses
    except (struct.error, ValueError, IndexError):
        return []


# ---------- resolve_with_doh ----------------------------------------------------
# the IPv4 addresses of name from DNS over HTTPS (the JSON form that Google and
# Cloudflare answer). The servers are tried in order. Returns a list (empty on
# failure).
def resolve_with_doh(name, servers=None, timeout=5.0):
    for server in servers if servers is not None else DOH_SERVERS:
        url = server + "?" + urlencode({"name": name, "type": "A"})
        try:
            request = Request(url, headers={"Accept": "application/dns-json"})
            with urlopen(request, timeout=timeout) as reply:
                data = json.loads(reply.read(65536).decode("utf-8"))
        except Exception:  # no connection, certificate, HTTP error or not JSON
            continue
        addresses = parse_doh_reply(data)
        if addresses:
            return addresses
    return []


# ---------- parse_doh_reply -----------------------------------------------------
def parse_doh_reply(data):
    if not isinstance(data, dict) or data.get("Status") != 0:
        return []
    addresses = []
    for answer in data.get("Answer") or []:
        if not isinstance(answer, dict) or answer.get("type") != 1:
            continue  # a CNAME on the way
        address = answer.get("data")
        if is_ipv4_address(address) and address not in addresses:
            addresses.append(address)
    return addresses


# ---------- is_ipv4_address -----------------------------------------------------
def is_ipv4_address(text):
    if not isinstance(text, str) or text.count(".") != 3:
        return False
    try:
        return socket.inet_ntoa(socket.inet_aton(text)) == text
    except (OSError, ValueError):
        return False


# ---------- is_host_name --------------------------------------------------------
def is_host_name(text):
    if not isinstance(text, str) or not 3 <= len(text) <= 253 or "." not in text:
        return False
    return all(c.isalnum() or c in "-." for c in text) and not text.startswith(("-", "."))


# ---------- recv_exactly --------------------------------------------------------
# count bytes from sock (which has a timeout); None if the connection closed,
# timeout seconds passed or stop() returned True
def recv_exactly(sock, count, timeout, stop=None):
    data = bytearray()
    end = time.time() + timeout
    while len(data) < count:
        if (stop is not None and stop()) or time.time() > end:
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


# ------------ KohlerRDCProtocol class ------------------------------------------
class KohlerRDCProtocol(ProtocolBase):

    InternetCheckSeconds = 30  # seconds between internet and cloud checks

    # -------------------------__init__------------------------------------------
    # updatecallback(register, value) is called for each value received.
    # handshake_file: where the handshake is saved. inputfile: simulation, the
    # values come from a file (a genmon register file or a capture made with
    # tests/sim/rdc_capture.py) instead of the network.
    def __init__(self, updatecallback, config=None, handshake_file=None, inputfile=None):

        super(KohlerRDCProtocol, self).__init__(config=config)
        self.UpdateRegisterList = updatecallback
        self.InputFile = inputfile
        self.debug = False
        self.loglocation = ProgramDefaults.LogPath
        self.ListenAddress = "0.0.0.0"
        self.Port = wire.RDC_PORT
        self.CloudMode = "auto"
        # the cloud names to look up, in order; the name the controller
        # reports (ReportedCloudHost) is tried first
        self.CloudHosts = list(wire.CLOUD_HOSTS)
        self.ReportedCloudHost = None
        self.CloudAddress = None  # a fixed cloud address instead of a DNS look up
        self.CloudPort = wire.RDC_PORT
        self.DNSServer = "8.8.8.8"
        self.DoHCache = {}  # name: (time, addresses) from DNS over HTTPS
        self.OwnAddressReported = {}  # name: whether DNS over HTTPS found the cloud
        self.StableSeconds = 300  # internet up this long before relaying again
        self.HandshakeFile = handshake_file
        self.CaptureEnabled = False
        if config is not None:
            self.debug = config.ReadValue("debug", return_type=bool, default=False)
            self.loglocation = config.ReadValue("loglocation", default=ProgramDefaults.LogPath)
            self.ListenAddress = config.ReadValue("kohler_rdc_listen_address", default="0.0.0.0")
            self.Port = config.ReadValue("kohler_rdc_port", return_type=int, default=wire.RDC_PORT)
            self.CloudMode = config.ReadValue("kohler_rdc_cloud_mode", default="auto").strip().lower()
            hosts = config.ReadValue("kohler_rdc_cloud_host", default=",".join(wire.CLOUD_HOSTS))
            hosts = [h.strip().lower() for h in hosts.split(",") if is_host_name(h.strip())]
            if hosts:
                self.CloudHosts = hosts
            self.CloudAddress = config.ReadValue("kohler_rdc_cloud_address", default=None)
            self.CloudPort = config.ReadValue("kohler_rdc_cloud_port", return_type=int,
                                              default=wire.RDC_PORT)
            self.DNSServer = config.ReadValue("kohler_rdc_dns_server", default="8.8.8.8").strip()
            self.StableSeconds = config.ReadValue(
                "kohler_rdc_internet_stable_seconds", return_type=int, default=300)
            self.CaptureEnabled = config.ReadValue("kohler_rdc_capture", return_type=bool, default=False)
        if self.CloudMode not in CLOUD_MODES:
            self.CloudMode = "auto"
        if self.CloudAddress is not None and not len(self.CloudAddress.strip()):
            self.CloudAddress = None

        self.log = SetupLogger("kohler_rdc", os.path.join(self.loglocation, "kohler_rdc.log"))
        self.console = SetupLogger("kohler_rdc_console", log_file="", stream=True)

        self.Lock = threading.RLock()
        self.Handshake = None  # {"cloud_greeting", "rdc_response", "config"}: bytes
        self.HandshakeSaved = None  # when it was saved (text)
        self.ServerSocket = None
        self.Sockets = set()  # open connections, closed by Close
        self.Session = None  # the connection being served
        self.Mode = MODE_NONE
        self.RDCAddress = None
        self.CloudConnectedTo = None
        self.InternetUp = False
        self.InternetUpSince = None
        self.InternetChecked = threading.Event()  # set after the first check
        self.CloudReachable = None  # address of the cloud, if it answered
        self.LastMessageTime = None
        self.Stats = collections.OrderedDict(
            [("Sessions", 0), ("Messages", 0), ("Values", 0), ("Cloud Writes", 0),
             ("Acks", 0), ("Cloud Commands", 0), ("Command Replies", 0),
             ("Sent by genmon", 0),
             ("Decode Errors", 0), ("Bytes Skipped", 0), ("Cloud Bytes Skipped", 0)])
        self.LastError = None
        self.CloudSkippedLogged = False
        self.CloudCommandsLogged = 0
        # the private values of the session (handshake keys, serial number...)
        # as (original, fake, what), replaced in what is logged; None if the
        # handshake is not laid out as genmon knows it
        self.SessionPrivate = None

        # requests genmon sends to the controller (SendToController): waiting
        # to be sent, and the answers the controller owes, in order, for
        # writes (acks) and commands, each (request, time sent); request is
        # None for a write or command the cloud sent. The Rehlko cloud gives
        # every write the same sequence number, so the answers are matched by
        # their order.
        self.Outbox = collections.deque()
        self.Awaiting = {REPLY_ACK: collections.deque(), REPLY_COMMAND: collections.deque()}
        self.CloudSequence = wire.COMMAND_MARKER  # the sequence of the cloud's last write

        self.LoadHandshake()

        # record the sessions to capture files (for the developers, private
        # data replaced, see kohler_rdc_capture.py)
        self.Recorder = None
        if self.CaptureEnabled and self.InputFile is None:
            try:
                self.Recorder = CaptureRecorder(
                    os.path.join(self.loglocation, CAPTURE_FOLDER),
                    comment="genmon " + ProgramDefaults.GENMON_VERSION,
                    log=self.LogError)
                self.LogError("Recording Kohler RDC captures to " + self.Recorder.folder)
            except Exception as e1:
                self.LogErrorLine("Unable to record captures: " + str(e1))

        if self.InputFile is not None:
            self.Threads["KohlerRDCSimulationThread"] = MyThread(
                self.SimulationThread, Name="KohlerRDCSimulationThread", start=False)
            self.Threads["KohlerRDCSimulationThread"].Start()
        else:
            self.Threads["KohlerRDCServerThread"] = MyThread(
                self.ServerThread, Name="KohlerRDCServerThread", start=False)
            self.Threads["KohlerRDCServerThread"].Start()
            self.Threads["KohlerRDCInternetThread"] = MyThread(
                self.InternetThread, Name="KohlerRDCInternetThread", start=False)
            self.Threads["KohlerRDCInternetThread"].Start()
        self.InitComplete = True

    # ---------- KohlerRDCProtocol::GetWatchdogPollTime--------------------------
    # the controller sends its clock every second; allow for a few missing
    def GetWatchdogPollTime(self):
        return 10.0

    # ---------- KohlerRDCProtocol::Count-----------------------------------------
    def Count(self, name, amount=1):
        with self.Lock:
            self.Stats[name] += amount

    # ---------- KohlerRDCProtocol::LoadHandshake--------------------------------
    def LoadHandshake(self):
        try:
            if self.HandshakeFile is None or not os.path.isfile(self.HandshakeFile):
                return False
            with open(self.HandshakeFile) as f:
                data = json.load(f)
            handshake = {}
            for key in ("cloud_greeting", "rdc_response", "config"):
                handshake[key] = binascii.unhexlify(data[key])
            if (not wire.handshake_is_valid(handshake["cloud_greeting"])
                    or len(handshake["config"]) != wire.CONFIG_SIZE):
                self.LogError("Saved handshake is not valid: " + self.HandshakeFile)
                return False
            self.Handshake = handshake
            self.HandshakeSaved = data.get("saved", "")
            if is_host_name(data.get("cloud_host")):
                self.ReportedCloudHost = data["cloud_host"]
            self.LogDebug("Handshake loaded from " + self.HandshakeFile)
            return True
        except Exception as e1:
            self.LogErrorLine("Error in LoadHandshake: " + str(e1))
            return False

    # ---------- KohlerRDCProtocol::SaveHandshake--------------------------------
    # the file has the device token and credential: only genmon's user can
    # read it, and it is never logged
    def SaveHandshake(self, greeting, response, config):
        try:
            handshake = {"cloud_greeting": greeting, "rdc_response": response, "config": config}
            if handshake == self.Handshake:
                return True
            self.Handshake = handshake
            self.HandshakeSaved = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if self.WriteHandshakeFile():
                self.LogError("Kohler RDC handshake saved, genmon can now stand in for the Kohler cloud")
            return True
        except Exception as e1:
            self.LogErrorLine("Error in SaveHandshake: " + str(e1))
            return False

    # ---------- KohlerRDCProtocol::WriteHandshakeFile---------------------------
    # the handshake and the cloud name the controller uses
    def WriteHandshakeFile(self):
        try:
            if self.HandshakeFile is None or self.Handshake is None:
                return False
            data = {k: binascii.hexlify(v).decode() for k, v in self.Handshake.items()}
            data["saved"] = self.HandshakeSaved
            if self.ReportedCloudHost:
                data["cloud_host"] = self.ReportedCloudHost
            temp = self.HandshakeFile + ".tmp"
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(data, f, indent=2)
            os.chmod(temp, 0o600)
            os.replace(temp, self.HandshakeFile)
            return True
        except Exception as e1:
            self.LogErrorLine("Error in WriteHandshakeFile: " + str(e1))
            return False

    # ---------- KohlerRDCProtocol::CheckCloudHost-------------------------------
    # the controller reports the cloud name it is set up with: look that one
    # up first from now on
    def CheckCloudHost(self, record):
        host = record.value
        if not is_host_name(host):
            return
        host = host.lower()
        if host == self.ReportedCloudHost:
            return
        self.ReportedCloudHost = host
        self.LogError("The controller uses the Kohler cloud name " + host)
        self.WriteHandshakeFile()

    # ---------- KohlerRDCProtocol::ProcessRDCMessage----------------------------
    # a message from the controller: pass its values on
    def ProcessRDCMessage(self, message):
        self.RxPacketCount += 1
        self.Count("Messages")
        self.LastMessageTime = datetime.datetime.now()
        if message.kind == wire.MSG_TELEMETRY:
            if self.SessionPrivate is not None:
                add_unique(self.SessionPrivate, message_private_values(message))
            for record in message.records:
                self.Count("Values")
                if record.param_id == CLOUD_HOST_PARAM:
                    self.CheckCloudHost(record)
                if self.UpdateRegisterList is not None:
                    self.UpdateRegisterList("%04x" % record.param_id,
                                            wire.value_to_hex(record.raw, record.param_id))
        elif message.kind == wire.MSG_ACK:
            self.Count("Acks")
        elif message.kind == wire.MSG_OTHER:
            # the controller's answer to a command from the Kohler app
            self.Count("Command Replies")
            self.LogDebug("The controller sent a message genmon does not know yet: "
                          + self.LoggableHex(message.raw))
        else:
            self.Count("Decode Errors")
            self.LogDebug("Message from the controller not decoded: " + str(message.error))

    # ---------- KohlerRDCProtocol::ProcessCloudMessage--------------------------
    def ProcessCloudMessage(self, message):
        self.TxPacketCount += 1
        self.NoteCloudRequest(message)
        if message.kind == wire.MSG_WRITE:
            self.Count("Cloud Writes")
            for record in message.records:
                self.LogDebug("The Kohler cloud set 0x%04X to %s" % (record.param_id, record.value))
        elif message.kind == wire.MSG_OTHER:
            # a command from the Kohler app (Rehlko cloud): logged in
            # kohler_rdc.log (sent with Submit Logs) for the first few each
            # time genmon starts
            self.Count("Cloud Commands")
            exercise = start_exercise_type(message.raw)
            if exercise is not None:
                text = "The Kohler app started an exercise: " + exercise
            else:
                text = ("The Kohler cloud sent a command genmon does not read yet (%d bytes): %s"
                        % (len(message.raw), self.LoggableHex(message.raw)))
            if self.CloudCommandsLogged < CLOUD_COMMANDS_LOGGED:
                self.CloudCommandsLogged += 1
                self.LogError(text)
            else:
                self.LogDebug(text)

    # ---------- KohlerRDCProtocol::LoggableHex----------------------------------
    # the first bytes of a message as hex, with the session's private values
    # replaced (not shown if they are not known)
    def LoggableHex(self, data):
        if self.SessionPrivate is None:
            return "not shown (the session's private values are not known)"
        data = replace_private(bytes(data), self.SessionPrivate)
        text = binascii.hexlify(data[:CLOUD_COMMAND_LOG_BYTES]).decode()
        return text + ("..." if len(data) > CLOUD_COMMAND_LOG_BYTES else "")

    # ---------- KohlerRDCProtocol::SetSessionPrivate----------------------------
    def SetSessionPrivate(self, handshake):
        if handshake_layout_known(handshake):
            self.SessionPrivate = add_unique([], handshake_private_values(handshake))
        else:
            self.SessionPrivate = None

    # ---------- KohlerRDCProtocol::InternetThread-------------------------------
    # checks the internet and the cloud every InternetCheckSeconds
    def InternetThread(self):
        while True:
            try:
                up = self.InternetActive()
                if up:
                    if self.InternetUpSince is None:
                        self.InternetUpSince = time.time()
                        if not self.InternetChecked.is_set():
                            # up at startup: no outage was seen, so relay
                            # to the cloud now, not after StableSeconds
                            self.InternetUpSince -= self.StableSeconds
                    if self.Mode == MODE_PROXY and self.CloudConnectedTo:
                        self.CloudReachable = self.CloudConnectedTo
                    elif self.CloudMode == "auto" or self.Handshake is None:
                        # only needed to choose between relaying and standing
                        # in for the cloud
                        self.CloudReachable = self.CheckCloudReachable()
                else:
                    if self.InternetUp:
                        self.LogDebug("Internet connection lost")
                    self.InternetUpSince = None
                    self.CloudReachable = None
                self.InternetUp = up
            except Exception as e1:
                self.LogErrorLine("Error in InternetThread: " + str(e1))
            self.InternetChecked.set()
            if self.WaitForExit("KohlerRDCInternetThread", self.InternetCheckSeconds):
                return

    # ---------- KohlerRDCProtocol::InternetStable-------------------------------
    def InternetStable(self):
        return (self.InternetUp and self.InternetUpSince is not None
                and time.time() - self.InternetUpSince >= self.StableSeconds)

    # ---------- KohlerRDCProtocol::CloudHostNames-------------------------------
    def CloudHostNames(self):
        names = []
        for name in [self.ReportedCloudHost] + self.CloudHosts:
            if name and name not in names:
                names.append(name)
        return names

    # ---------- KohlerRDCProtocol::ResolveHost----------------------------------
    def ResolveHost(self, name):
        addresses = []
        if self.DNSServer:
            addresses = resolve_with_server(name, self.DNSServer)
        if not addresses:
            try:
                results = socket.getaddrinfo(name, wire.RDC_PORT, socket.AF_INET, socket.SOCK_STREAM)
                addresses = [r[4][0] for r in results]
            except OSError:
                addresses = []
        return addresses

    # ---------- KohlerRDCProtocol::CloudAddresses-------------------------------
    # the addresses of the Kohler cloud, without genmon's own addresses (when
    # the local DNS points the cloud name at genmon)
    def CloudAddresses(self):
        if self.CloudAddress:
            return [self.CloudAddress.strip()]
        own = self.LocalAddresses()
        unique = []
        for name in self.CloudHostNames():
            resolved = self.ResolveHost(name)
            cloud = [a for a in resolved if a not in own]
            if not cloud:
                cloud = [a for a in self.ResolveHostOverHTTPS(name) if a not in own]
                if resolved:  # the DNS answer was genmon itself
                    self.ReportOwnAddress(name, len(cloud) > 0)
            count = 0
            for address in cloud:
                if address not in unique and count < ADDRESSES_PER_HOST:
                    unique.append(address)
                    count += 1
        return unique

    # ---------- KohlerRDCProtocol::ResolveHostOverHTTPS-------------------------
    # DNS over HTTPS, for when the DNS answer is genmon itself or there is no
    # answer. An answer is kept for DOH_CACHE_SECONDS.
    def ResolveHostOverHTTPS(self, name):
        cached = self.DoHCache.get(name)
        if cached is not None and time.time() - cached[0] < DOH_CACHE_SECONDS:
            return cached[1]
        addresses = resolve_with_doh(name)
        if addresses:
            self.DoHCache[name] = (time.time(), addresses)
        return addresses

    # ---------- KohlerRDCProtocol::ReportOwnAddress-----------------------------
    # the DNS answer for the cloud name is genmon itself, even from the Kohler
    # Cloud DNS Server: logged once (again if the outcome changes)
    def ReportOwnAddress(self, name, found):
        if self.OwnAddressReported.get(name) == found:
            return
        self.OwnAddressReported[name] = found
        message = ("The DNS answer for %s is this computer, even from the Kohler Cloud DNS Server (%s). "
                   "The router probably answers all DNS queries itself (for example with ad blocking). "
                   % (name, self.DNSServer or "the system's DNS server"))
        if found:
            self.LogError(message + "Using the address from DNS over HTTPS instead.")
        else:
            self.LogError(message + "DNS over HTTPS did not answer either: set Kohler Cloud Address, "
                          "or see Appendix W in the genmon wiki.")

    # ---------- KohlerRDCProtocol::LocalAddresses-------------------------------
    def LocalAddresses(self):
        addresses = {"0.0.0.0", "127.0.0.1", self.GetNetworkIp()}
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None):
                addresses.add(info[4][0])
        except OSError:
            pass
        return addresses

    # ---------- KohlerRDCProtocol::CheckCloudReachable--------------------------
    def CheckCloudReachable(self):
        for address in self.CloudAddresses():
            try:
                socket.create_connection((address, self.CloudPort), timeout=5).close()
                return address
            except OSError:
                continue
        return None

    # ---------- KohlerRDCProtocol::OriginalDestination--------------------------
    # where the controller was connecting to, when the connection was
    # redirected to genmon on this computer (Linux REDIRECT); else None
    def OriginalDestination(self, conn):
        try:
            data = conn.getsockopt(socket.SOL_IP, SO_ORIGINAL_DST, 16)
            port, address = struct.unpack_from("!2xH4s", data)
            address = socket.inet_ntoa(address)
            if address in self.LocalAddresses() or address == conn.getsockname()[0]:
                return None
            return address, port
        except (OSError, AttributeError, struct.error):
            return None

    # ---------- KohlerRDCProtocol::ServerThread---------------------------------
    def ServerThread(self):
        while True:
            try:
                if self.ServerSocket is None and not self.SetupServer():
                    if self.WaitForExit("KohlerRDCServerThread", 10):
                        return
                    continue
                try:
                    conn, address = self.ServerSocket.accept()
                except socket.timeout:
                    if self.IsStopSignaled("KohlerRDCServerThread"):
                        return
                    continue
                if self.IsStopping:
                    conn.close()
                    return
                thread = threading.Thread(target=self.SessionThread, args=(conn, address),
                                          name="KohlerRDCSession")
                thread.daemon = True
                thread.start()
            except Exception as e1:
                if self.IsStopping:
                    return
                self.LogErrorLine("Error in ServerThread: " + str(e1))
                self.CloseServer()
                if self.WaitForExit("KohlerRDCServerThread", 5):
                    return

    # ---------- KohlerRDCProtocol::SetupServer----------------------------------
    def SetupServer(self):
        try:
            server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind((self.ListenAddress, self.Port))
            server.listen(5)
            server.settimeout(SOCKET_TIMEOUT)
            # the port first: ServerSocket set means listening on Port
            self.Port = server.getsockname()[1]  # when the port is 0 (tests)
            self.ServerSocket = server
            self.LastError = None
            self.LogDebug("Listening for the Kohler RDC on %s:%d" % (self.ListenAddress, self.Port))
            return True
        except Exception as e1:
            message = "Unable to listen on %s port %d: %s" % (self.ListenAddress, self.Port, str(e1))
            if self.LastError != message:
                self.LogError(message)
            self.LastError = message
            return False

    # ---------- KohlerRDCProtocol::CloseServer----------------------------------
    def CloseServer(self):
        try:
            if self.ServerSocket is not None:
                self.ServerSocket.close()
        except Exception:
            pass
        self.ServerSocket = None

    # ---------- KohlerRDCProtocol::SessionThread--------------------------------
    # one connection from the controller
    def SessionThread(self, conn, address):
        conn.settimeout(SOCKET_TIMEOUT)
        with self.Lock:
            previous = self.Session
            self.Session = conn
            self.Sockets.add(conn)
            self.Stats["Sessions"] += 1
        if previous is not None:
            # the controller connected again: the old session is dead
            self.CloseSocket(previous)
        self.RDCAddress = address[0]
        self.LogDebug("Controller connected from %s:%d" % address)
        try:
            self.ServeSession(conn)
        except Exception as e1:
            if not self.IsStopping:
                self.LogErrorLine("Error in SessionThread: " + str(e1))
        finally:
            self.CloseSocket(conn)
            with self.Lock:
                if self.Session is conn:
                    self.Session = None
                    self.Mode = MODE_NONE
                    self.CloudConnectedTo = None
                    self.ResetRequests("The connection to the controller ended")
            self.LogDebug("Controller session ended")

    # ---------- KohlerRDCProtocol::ChooseMode-----------------------------------
    def ChooseMode(self):
        if self.CloudMode == "proxy":
            return MODE_PROXY
        if self.CloudMode == "local" and self.Handshake is not None:
            return MODE_LOCAL
        # auto, or local before a handshake has been saved
        if self.CloudMode == "auto" or self.Handshake is None:
            if self.InternetStable() and self.CloudReachable:
                return MODE_PROXY
        if self.Handshake is not None:
            return MODE_LOCAL
        return MODE_WAITING

    # ---------- KohlerRDCProtocol::ServeSession---------------------------------
    def ServeSession(self, conn):
        destination = self.OriginalDestination(conn)
        if self.CloudMode == "auto" or self.Handshake is None:
            # just after startup: the mode depends on the first internet check
            self.InternetChecked.wait(FIRST_CHECK_WAIT_SECONDS)
        mode = self.ChooseMode()
        if mode == MODE_WAITING:
            self.Mode = MODE_WAITING
            self.LogDebug("No saved handshake and no internet: waiting for the internet")
            # the controller waits for the greeting (60 seconds and more)
            while not (self.InternetUp and self.CloudReachable):
                if self.IsStopping or self.ConnectionClosed(conn):
                    return
                time.sleep(1)
            mode = MODE_PROXY
        if mode == MODE_PROXY:
            if self.ProxySession(conn, destination):
                return
            if self.Handshake is None or self.CloudMode == "proxy":
                return
        self.LocalSession(conn)

    # ---------- KohlerRDCProtocol::ConnectionClosed-----------------------------
    # True if the other end closed conn (nothing is expected from it now)
    def ConnectionClosed(self, conn):
        try:
            readable, _, _ = select.select([conn], [], [], 0)
            if readable:
                return not conn.recv(1, socket.MSG_PEEK)
            return False
        except (OSError, ValueError):
            return True

    # ---------- KohlerRDCProtocol::ProxySession---------------------------------
    # relay the session to the cloud and read the values on the way. Returns
    # False if the cloud could not be reached before anything was sent to the
    # controller (so the caller can serve it locally instead)
    def ProxySession(self, conn, destination=None):
        addresses = []
        if destination is not None:
            addresses.append(destination)
        addresses += [(a, self.CloudPort) for a in self.CloudAddresses()]
        cloud = None
        for address in addresses:
            try:
                cloud = socket.create_connection(address, timeout=10)
                self.CloudConnectedTo = address[0]
                break
            except OSError as e1:
                self.LogDebug("Cloud connect to %s failed: %s" % (address[0], str(e1)))
        if cloud is None:
            self.LogDebug("The Kohler cloud is not reachable")
            return False

        self.Mode = MODE_PROXY
        with self.Lock:
            self.Sockets.add(cloud)
        cloud.settimeout(SOCKET_TIMEOUT)
        stop = lambda: self.IsStopping  # noqa: E731
        try:
            greeting = recv_exactly(cloud, wire.HANDSHAKE_SIZE, HANDSHAKE_TIMEOUT, stop)
            if greeting is None:
                self.LogDebug("No greeting from the cloud")
                return True
            conn.sendall(greeting)
            response = recv_exactly(conn, wire.HANDSHAKE_SIZE, HANDSHAKE_TIMEOUT, stop)
            if response is None:
                self.LogDebug("No handshake response from the controller")
                return True
            cloud.sendall(response)
            config = recv_exactly(cloud, wire.CONFIG_SIZE, HANDSHAKE_TIMEOUT, stop)
            if config is None:
                self.LogDebug("No config message from the cloud")
                return True
            conn.sendall(config)
            if wire.handshake_is_valid(greeting) and wire.handshake_is_valid(response):
                self.SaveHandshake(greeting, response, config)
            else:
                self.LogError("Unexpected handshake from the Kohler cloud or the controller, not saved")
            self.LogDebug("Relaying the session to the Kohler cloud (%s)" % self.CloudConnectedTo)
            handshake = {"cloud_greeting": greeting, "rdc_response": response, "config": config}
            self.SetSessionPrivate(handshake)
            capture = self.StartCapture(handshake, "relayed to the Kohler cloud")
            try:
                self.Relay(conn, cloud)
            finally:
                self.EndCapture(capture)
            return True
        finally:
            self.CloseSocket(cloud)
            self.CloudConnectedTo = None

    # ---------- KohlerRDCProtocol::Relay----------------------------------------
    # copy each side to the other, reading the messages, until one side closes.
    # The controller's data is passed on as it comes, except while it owes
    # genmon an answer: then message by message, without genmon's answers
    # (the cloud did not send what they answer).
    def Relay(self, conn, cloud):
        from_rdc = wire.MessageReader(wire.FROM_RDC)
        from_cloud = wire.MessageReader(wire.FROM_CLOUD)
        self.ResetRequests("The connection to the controller started again", outbox=False)
        by_message = False
        while not self.IsStopping:
            if not self.SendRequests(conn, from_rdc, from_cloud):
                return
            readable, _, _ = select.select([conn, cloud], [], [], SOCKET_TIMEOUT)
            for sock in readable:
                try:
                    data = sock.recv(65536)
                except socket.timeout:
                    continue
                except OSError:
                    return
                if not data:
                    return
                try:
                    if sock is conn:
                        by_message = self.RelayFromRDC(data, cloud, from_rdc, by_message)
                    else:
                        conn.sendall(data)
                        for message in from_cloud.feed(data):
                            self.Capture(wire.FROM_CLOUD, message)
                            self.ProcessCloudMessage(message)
                        self.UpdateSkipped(from_cloud)
                except OSError:
                    return

    # ---------- KohlerRDCProtocol::RelayFromRDC---------------------------------
    # pass data from the controller on to the cloud and read its messages.
    # by_message: data is being passed on message by message. Returns whether
    # the next data must be.
    def RelayFromRDC(self, data, cloud, reader, by_message):
        by_message = by_message or self.AwaitingGenmon()
        if not by_message:
            cloud.sendall(data)
            for message in reader.feed(data):
                self.Capture(wire.FROM_RDC, message)
                self.MatchReply(message)
                self.ProcessRDCMessage(message)
        else:
            out = bytearray()
            for message, chunk in reader.feed_items(data):
                if message is not None:
                    self.Capture(wire.FROM_RDC, message)
                    ours = self.MatchReply(message)
                    self.ProcessRDCMessage(message)
                    if ours:
                        continue
                out += chunk
            if out:
                cloud.sendall(bytes(out))
        self.UpdateSkipped(reader)
        # message by message until genmon is owed nothing and no message is
        # part read (its first bytes are held, not passed on yet). Passed on
        # as it came, a part read message has been passed on already: it
        # must not be passed on again. genmon only sends a request when no
        # message is part read (SendRequests), so this never starts in one.
        return self.AwaitingGenmon() or (by_message and reader.pending() > 0)

    # ---------- KohlerRDCProtocol::SendToController-----------------------------
    # send a write or command to the controller and wait for its answer.
    # Returns None if the controller accepted it, else why not.
    def SendToController(self, frame, reply, description, timeout=SEND_TIMEOUT):
        if self.InputFile is not None:
            return "Not available in simulation"
        with self.Lock:
            if self.Session is None or self.Mode not in (MODE_PROXY, MODE_LOCAL):
                return "The controller is not connected to genmon"
            request = ControllerRequest(frame, reply, description)
            self.Outbox.append(request)
        if request.done.wait(timeout):
            return request.error
        with self.Lock:
            request.cancelled = True
            if request in self.Outbox:
                self.Outbox.remove(request)
        if request.done.is_set():
            return request.error
        return ("No answer from the controller" if request.sent
                else "Not sent: the connection with the controller was busy")

    # ---------- KohlerRDCProtocol::WriteValues----------------------------------
    # write values to the controller as the cloud does: records are
    # (parameter id, value bytes)
    def WriteValues(self, records, description):
        frame = wire.build_write(self.CloudSequence, records)
        return self.SendToController(frame, REPLY_ACK, description)

    # ---------- KohlerRDCProtocol::SendCommand----------------------------------
    def SendCommand(self, command, argument, description):
        frame = wire.build_command(command, argument)
        return self.SendToController(frame, REPLY_COMMAND, description)

    # ---------- KohlerRDCProtocol::SendRequests---------------------------------
    # called by the session thread: send the next request, once the
    # controller owes nothing and no message is part read in either
    # direction (so the request goes between two messages). Returns False if
    # the connection failed.
    def SendRequests(self, conn, from_rdc, from_cloud=None):
        with self.Lock:
            self.ExpireReplies()
            while self.Outbox and self.Outbox[0].cancelled:
                self.Outbox.popleft()
            if not self.Outbox or any(self.Awaiting.values()):
                return True
            if from_rdc.pending() or (from_cloud is not None and from_cloud.pending()):
                return True
            request = self.Outbox.popleft()
            try:
                conn.sendall(request.frame)
            except OSError as e1:
                request.finish("Unable to send to the controller: " + str(e1))
                return False
            request.sent = True
            self.Awaiting[request.reply].append((request, time.time()))
            self.Stats["Sent by genmon"] += 1
        self.LogError("Sent to the controller: %s (%s)"
                      % (request.description, binascii.hexlify(request.frame).decode()))
        return True

    # ---------- KohlerRDCProtocol::NoteCloudRequest-----------------------------
    # a write or command from the cloud went to the controller: it owes the
    # cloud an answer
    def NoteCloudRequest(self, message):
        if message.kind == wire.MSG_WRITE:
            reply = REPLY_ACK
            self.CloudSequence = message.sequence
        elif message.kind == wire.MSG_OTHER and len(message.raw) == wire.COMMAND_SIZE:
            reply = REPLY_COMMAND
        else:
            return
        with self.Lock:
            self.Awaiting[reply].append((None, time.time()))

    # ---------- KohlerRDCProtocol::MatchReply-----------------------------------
    # an answer from the controller: True if it answers genmon's request (it
    # is then not passed on to the cloud)
    def MatchReply(self, message):
        if message.kind == wire.MSG_ACK:
            reply = REPLY_ACK
        elif message.kind == wire.MSG_OTHER and wire.is_command_reply(message.raw):
            reply = REPLY_COMMAND
        else:
            return False
        with self.Lock:
            if not self.Awaiting[reply]:
                return False
            request, _ = self.Awaiting[reply].popleft()
        if request is None:
            return False
        if reply == REPLY_ACK:
            refused = message.status != wire.ACK_OK or message.result != wire.RESULT_OK
            detail = "status %d, result %d" % (message.status, message.result)
        else:
            result = wire.command_result(message.raw)
            refused = result != wire.RESULT_OK
            detail = "result %d" % result
        request.finish(REFUSED if refused else None)
        self.LogError("The controller answered: %s: %s" % (
            request.description, "refused (%s)" % detail if refused else "OK"))
        return True

    # ---------- KohlerRDCProtocol::AwaitingGenmon-------------------------------
    # True if the controller owes genmon an answer
    def AwaitingGenmon(self):
        with self.Lock:
            return any(request is not None
                       for queue in self.Awaiting.values() for request, _ in queue)

    # ---------- KohlerRDCProtocol::ExpireReplies--------------------------------
    # answers not given in REPLY_TIMEOUT are no longer expected (call with
    # Lock held)
    def ExpireReplies(self):
        now = time.time()
        for queue in self.Awaiting.values():
            while queue and now - queue[0][1] > REPLY_TIMEOUT:
                request, _ = queue.popleft()
                if request is not None:
                    request.finish("No answer from the controller")
                    self.LogError("No answer from the controller: " + request.description)

    # ---------- KohlerRDCProtocol::ResetRequests--------------------------------
    # a session starts or ends: no answers are owed (the requests that wait
    # for one fail with error); outbox: the requests not sent fail too
    def ResetRequests(self, error, outbox=True):
        with self.Lock:
            for queue in self.Awaiting.values():
                for request, _ in queue:
                    if request is not None:
                        request.finish(error)
                queue.clear()
            if outbox:
                for request in self.Outbox:
                    request.finish(error)
                self.Outbox.clear()
            self.CloudSequence = wire.COMMAND_MARKER

    # ---------- KohlerRDCProtocol::UpdateSkipped--------------------------------
    # the bytes reader skipped (not read as messages): counted, and recorded
    # in the capture. They are still passed on to the other side.
    def UpdateSkipped(self, reader):
        name = "Cloud Bytes Skipped" if reader.direction == wire.FROM_CLOUD else "Bytes Skipped"
        with self.Lock:
            self.Stats[name] += reader.skipped - getattr(reader, "counted", 0)
        reader.counted = reader.skipped
        data = reader.take_skipped()
        if not data:
            return
        if reader.direction == wire.FROM_CLOUD and not self.CloudSkippedLogged:
            # once: the cloud sends data genmon does not know the layout of
            # (for example commands from the Kohler app)
            self.CloudSkippedLogged = True
            self.LogError("The Kohler cloud sent data genmon does not read as messages (%d bytes). "
                          "It is passed on to the controller; Cloud Bytes Skipped counts it%s"
                          % (len(data), " and the captures record it" if self.Recorder else ""))
        if self.Recorder is not None:
            try:
                self.Recorder.add_skipped(reader.direction, data)
            except Exception as e1:
                self.LogErrorLine("Error recording skipped bytes: " + str(e1))

    # ---------- KohlerRDCProtocol::LocalSession---------------------------------
    # stand in for the cloud with the saved handshake
    def LocalSession(self, conn):
        if self.Handshake is None:
            return
        self.Mode = MODE_LOCAL
        stop = lambda: self.IsStopping  # noqa: E731
        conn.sendall(self.Handshake["cloud_greeting"])
        response = recv_exactly(conn, wire.HANDSHAKE_SIZE, HANDSHAKE_TIMEOUT, stop)
        if response is None:
            self.LogDebug("No handshake response from the controller")
            return
        if response != self.Handshake["rdc_response"]:
            self.LogDebug("The controller's handshake response is not the saved one")
        conn.sendall(self.Handshake["config"])
        self.LogDebug("Standing in for the Kohler cloud")
        handshake = {"cloud_greeting": self.Handshake["cloud_greeting"],
                     "rdc_response": response, "config": self.Handshake["config"]}
        self.SetSessionPrivate(handshake)
        capture = self.StartCapture(handshake, "genmon stood in for the Kohler cloud")
        try:
            self.ReadLocalSession(conn)
        finally:
            self.EndCapture(capture)

    # ---------- KohlerRDCProtocol::ReadLocalSession-----------------------------
    def ReadLocalSession(self, conn):

        reader = wire.MessageReader(wire.FROM_RDC)
        self.ResetRequests("The connection to the controller started again", outbox=False)
        while not self.IsStopping:
            if not self.SendRequests(conn, reader):
                return
            try:
                data = conn.recv(65536)
            except socket.timeout:
                data = None
            except OSError:
                return
            if data is not None:
                if not data:
                    return
                for message in reader.feed(data):
                    self.Capture(wire.FROM_RDC, message)
                    self.MatchReply(message)
                    self.ProcessRDCMessage(message)
                self.UpdateSkipped(reader)
            if self.CloudMode == "auto" and self.InternetStable() and self.CloudReachable:
                # end the session: the controller connects again and the
                # session is relayed to the cloud
                self.LogDebug("Internet is back, ending the local session to relay to the cloud")
                return

    # ---------- KohlerRDCProtocol::StartCapture---------------------------------
    # returns the capture's session number for EndCapture (None if not recording)
    def StartCapture(self, handshake, comment):
        if self.Recorder is None:
            return None
        try:
            return self.Recorder.start_session(handshake, comment)
        except Exception as e1:
            self.LogErrorLine("Error starting the capture, capture stopped: " + str(e1))
            self.Recorder = None
            return None

    # ---------- KohlerRDCProtocol::Capture--------------------------------------
    def Capture(self, direction, message):
        if self.Recorder is None:
            return
        try:
            self.Recorder.add(direction, message.raw, message)
        except Exception as e1:
            self.LogErrorLine("Error recording the capture, capture stopped: " + str(e1))
            self.Recorder = None

    # ---------- KohlerRDCProtocol::EndCapture-----------------------------------
    # session: StartCapture's number, None to end any capture
    def EndCapture(self, session=None, all_sessions=False):
        if self.Recorder is None or (session is None and not all_sessions):
            return
        try:
            self.Recorder.end_session(session)
        except Exception as e1:
            self.LogErrorLine("Error ending the capture: " + str(e1))

    # ---------- KohlerRDCProtocol::CloseSocket----------------------------------
    def CloseSocket(self, sock):
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass
        try:
            sock.close()
        except Exception:
            pass
        with self.Lock:
            self.Sockets.discard(sock)

    # ---------- KohlerRDCProtocol::SimulationThread-----------------------------
    # genmon's simulation: values from a genmon register file ("Holding" or
    # "Registers": register -> hex value, sent every 2 seconds) or from an RDC
    # capture (tests/sim/rdc_capture.py, replayed with its timing, then again)
    def SimulationThread(self):
        try:
            with open(self.InputFile) as f:
                data = json.load(f, object_pairs_hook=collections.OrderedDict)
        except Exception as e1:
            self.LogErrorLine("Error reading the simulation file %s: %s" % (self.InputFile, str(e1)))
            return
        self.Mode = "simulation"
        self.Count("Sessions")
        if data.get("Format") == "kohler_rdc_capture":
            messages = [(float(t), binascii.unhexlify(h)) for t, d, h in data["Messages"]
                        if d == wire.FROM_RDC]
            while True:
                start = time.time()
                for when, frame in messages:
                    wait = start + when - time.time()
                    if wait > 0 and self.WaitForExit("KohlerRDCSimulationThread", wait):
                        return
                    if self.IsStopping:
                        return
                    self.ProcessRDCMessage(wire.decode_message(frame, wire.FROM_RDC))
                if self.WaitForExit("KohlerRDCSimulationThread", 1):
                    return
        registers = data.get("Holding", data.get("Registers", {}))
        while True:
            for register, value in registers.items():
                if self.IsStopping:
                    return
                if self.UpdateRegisterList is not None:
                    self.UpdateRegisterList(register.lower(), value)
            self.RxPacketCount += 1
            self.Count("Messages")
            self.LastMessageTime = datetime.datetime.now()
            if self.WaitForExit("KohlerRDCSimulationThread", 2):
                return

    # ---------- KohlerRDCProtocol::GetCommStats---------------------------------
    def GetCommStats(self):
        stats = super(KohlerRDCProtocol, self).GetCommStats()
        try:
            # the base class's "M: x, S: y" is modbus master / slave: here the
            # messages from the controller and from the Kohler cloud (keep the
            # name, the Home Assistant add-on reads Packet Count)
            stats[0] = {"Packet Count": "Controller: %d, Cloud: %d"
                        % (self.RxPacketCount, self.TxPacketCount)}
            stats.append({"Connection Mode": self.Mode})
            stats.append({"Cloud Setting": self.CloudMode})
            if self.InputFile is None:
                stats.append({"Listening Port": str(self.Port)})
                if self.LastError:
                    stats.append({"Error": self.LastError})
                stats.append({"Controller Address": self.RDCAddress or "Unknown"})
                stats.append({"Kohler Cloud": self.CloudConnectedTo or "Not Connected"})
                stats.append({"Kohler Cloud Name": self.ReportedCloudHost or "Not Reported Yet"})
                stats.append({"Internet": "Active" if self.InternetUp else "Not Active"})
                stats.append({"Handshake Saved": self.HandshakeSaved if self.Handshake else "No"})
            with self.Lock:
                for name, value in self.Stats.items():
                    stats.append({name: str(value)})
            recorder = self.Recorder
            if recorder is not None:
                stats.append({"Capture": "%d messages, %d files (%s)"
                              % (recorder.messages, recorder.files, recorder.folder)})
            if self.LastMessageTime is not None:
                stats.append({"Last Message": self.LastMessageTime.strftime("%Y-%m-%d %H:%M:%S")})
        except Exception as e1:
            self.LogErrorLine("Error in GetCommStats: " + str(e1))
        return stats

    # ---------- KohlerRDCProtocol::ResetCommStats-------------------------------
    def ResetCommStats(self):
        super(KohlerRDCProtocol, self).ResetCommStats()
        with self.Lock:
            for name in self.Stats:
                self.Stats[name] = 0

    # ---------- KohlerRDCProtocol::Close----------------------------------------
    def Close(self):
        self.IsStopping = True
        self.CloseServer()
        self.EndCapture(all_sessions=True)
        with self.Lock:
            sockets = list(self.Sockets)
        for sock in sockets:
            self.CloseSocket(sock)
        for name in list(self.Threads.keys()):
            try:
                self.KillThread(name)
            except Exception:
                pass
