#!/usr/bin/env python
# -------------------------------------------------------------------------------
#    FILE: genmqtt.py
# PURPOSE: genmqtt.py is a client interface for a MQTT server / broker
#
#  AUTHOR: jgyates
#    DATE: 08-10-2018
#
# MODIFICATIONS:
# -------------------------------------------------------------------------------


import json
import os
import signal
import sys
import threading
import time

# The following is need to install the mqtt module: pip install paho-mqtt

try:
    import paho.mqtt.client as mqtt
except Exception as e1:
    print(
        "\n\nThe program requires the paho-mqtt module to be installed. Please use 'sudo pip install paho-mqtt' to install.\n"
    )
    print("Error: " + str(e1))
    sys.exit(2)
try:
    # this will add the parent of the genmonlib folder to the path
    # if we are one level below the genmonlib parent (e.g. in the addon folder)
    file_root = os.path.dirname(os.path.realpath(__file__))
    parent_root = os.path.abspath(os.path.join(file_root, os.pardir))
    if os.path.isdir(os.path.join(parent_root, "genmonlib")):
        sys.path.insert(1, parent_root)

    from genmonlib.myclient import ClientInterface
    from genmonlib.mycommon import MyCommon
    from genmonlib.myconfig import MyConfig
    from genmonlib.mylog import SetupLogger
    from genmonlib.mysupport import MySupport
    from genmonlib.mythread import MyThread
    from genmonlib.mytls import TLSClientContext
    from genmonlib.program_defaults import ProgramDefaults

except Exception as e1:
    print(
        "\n\nThis program requires the modules located in the genmonlib directory in the github repository.\n"
    )
    print(
        "Please see the project documentation at https://github.com/jgyates/genmon.\n"
    )
    print("Error: " + str(e1))
    sys.exit(2)

# ------------ MyGenPush class --------------------------------------------------
class MyGenPush(MySupport):

    # ------------ MyGenPush::init-----------------------------------------------
    def __init__(
        self,
        host=ProgramDefaults.LocalHost,
        port=ProgramDefaults.ServerPort,
        log=None,
        callback=None,
        polltime=None,
        blacklist=None,
        flush_interval=float("inf"),
        use_numeric=False,
        use_numeric_object=False,
        strlist_json = False,
        debug=False,
        loglocation=ProgramDefaults.LogPath,
        console=None,
    ):

        super(MyGenPush, self).__init__()
        self.Callback = callback

        self.UseNumeric = use_numeric
        self.UseNumericObject = use_numeric_object
        self.StrListJson = strlist_json
        self.debug = debug
        self.Exiting = False

        if polltime == None:
            self.PollTime = 3
        else:
            self.PollTime = float(polltime)

        if log != None:
            self.log = log
        else:
            # log errors in this module to a file
            self.log = SetupLogger("client", os.path.join(loglocation, "mygenpush.log"))

        self.console = console

        self.AccessLock = threading.Lock()
        self.BlackList = blacklist
        self.LastValues = {}
        self.FlushInterval = flush_interval
        self.LastChange = {}
        # set (by the MQTT thread) to publish every value again
        self.Republish = threading.Event()

        try:
            self.Generator = ClientInterface(host=host, port=port, log=log)

            self.GetGeneratorStartInfo()
            # start thread to accept incoming sockets for nagios heartbeat
            self.Threads["MainPollingThread"] = MyThread(
                self.MainPollingThread, Name="MainPollingThread", start=False
            )
            self.Threads["MainPollingThread"].Start()

        except Exception as e1:
            self.LogErrorLine("Error in mygenpush init: " + str(e1))

    # ----------  MyGenPush::ControllerIsEvolution2 -----------------------------
    def ControllerIsEvolution2(self):
        try:
            if "evolution 2.0" in self.StartInfo["Controller"].lower():
                return True
            return False
        except Exception as e1:
            self.LogErrorLine("Error in ControllerIsEvolution2: " + str(e1))
            return False

    # ----------  MyGenPush::ControllerIsEvolutionNexus -------------------------
    def ControllerIsEvolutionNexus(self):
        try:
            if self.ControllerIsEvolution() or self.ControllerIsNexus:
                return True
            return False
        except Exception as e1:
            self.LogErrorLine("Error in ControllerIsEvolutionNexus: " + str(e1))
            return False

    # ----------  MyGenPush::ControllerIsEvolution ------------------------------
    def ControllerIsEvolution(self):
        try:
            if "evolution" in self.StartInfo["Controller"].lower():
                return True
            return False
        except Exception as e1:
            self.LogErrorLine("Error in ControllerIsEvolution: " + str(e1))
            return False

    # ----------  MyGenPush::ControllerIsNexius ---------------------------------
    def ControllerIsNexius(self):
        try:
            if "nexus" in self.StartInfo["Controller"].lower():
                return True
            return False
        except Exception as e1:
            self.LogErrorLine("Error in ControllerIsNexius: " + str(e1))
            return False

    # ----------  MyGenPush::ControllerIsGeneracH100 ----------------------------
    def ControllerIsGeneracH100(self):
        try:
            if (
                "h-100" in self.StartInfo["Controller"].lower()
                or "g-panel" in self.StartInfo["Controller"].lower()
            ):
                return True
            return False
        except Exception as e1:
            self.LogErrorLine("Error in ControllerIsGeneracH100: " + str(e1))
            return False

    # ----------  MyGenPush::ControllerIsGeneracPowerZone -----------------------
    def ControllerIsGeneracPowerZone(self):
        try:
            if "powerzone" in self.StartInfo["Controller"].lower():
                return True
            return False
        except Exception as e1:
            self.LogErrorLine("Error in ControllerIsGeneracPowerZone: " + str(e1))
            return False

    # ----------  MyGenPush::GetGeneratorStartInfo ------------------------------
    def GetGeneratorStartInfo(self):

        try:
            data = self.SendCommand("generator: start_info_json")
            self.StartInfo = {}
            self.StartInfo = json.loads(data)

            return True
        except Exception as e1:
            self.LogErrorLine("Error in GetGeneratorStartInfo: " + str(e1))
            return False

    # ----------  MyGenPush::SendCommand ----------------------------------------
    def SendCommand(self, Command):

        if len(Command) == 0:
            return "Invalid Command"

        try:
            with self.AccessLock:
                data = self.Generator.ProcessMonitorCommand(Command)
        except Exception:
            self.LogErrorLine("Error calling  ProcessMonitorCommand: " + str(Command))
            data = ""

        return data

    # ---------- MyGenPush::MainPollingThread-----------------------------------
    def MainPollingThread(self):

        while True:
            try:
                if self.Republish.is_set():
                    self.Republish.clear()
                    self.LastValues.clear()
                    self.LastChange.clear()

                if not self.UseNumeric and not self.UseNumericObject:
                    statusdata = self.SendCommand("generator: status_json")
                    maintdata = self.SendCommand("generator: maint_json")
                    outagedata = self.SendCommand("generator: outage_json")
                    monitordata = self.SendCommand("generator: monitor_json")
                else:
                    statusdata = self.SendCommand("generator: status_num_json")
                    maintdata = self.SendCommand("generator: maint_num_json")
                    outagedata = self.SendCommand("generator: outage_num_json")
                    monitordata = self.SendCommand("generator: monitor_num_json")

                try:
                    GenmonDict = {}
                    TempDict = {}
                    TempDict = json.loads(statusdata)
                    GenmonDict["Status"] = TempDict["Status"]
                    TempDict = json.loads(maintdata)
                    GenmonDict["Maintenance"] = TempDict["Maintenance"]
                    TempDict = json.loads(outagedata)
                    GenmonDict["Outage"] = TempDict["Outage"]
                    TempDict = json.loads(monitordata)
                    GenmonDict["Monitor"] = TempDict["Monitor"]
                    self.CheckDictForChanges(GenmonDict, "generator")

                except Exception as e1:
                    self.LogErrorLine("Unable to get status: " + str(e1))

                if self.WaitForExit("MainPollingThread", float(self.PollTime)):
                    return
            except Exception as e1:
                self.LogErrorLine("Error in mynotify:MainPollingThread: " + str(e1))
                if self.WaitForExit("MainPollingThread", float(self.PollTime)):
                    return

    # ------------ MyGenPush::CheckDictForChanges -------------------------------
    # This function is recursive, it will turn a nested dict into a flat dict keys
    # that have a directory structure with corrposonding values and determine if
    # anything changed. If it has then call our callback function
    def CheckDictForChanges(self, node, PathPrefix):

        CurrentPath = PathPrefix
        if not isinstance(PathPrefix, str):
            return ""

        if isinstance(node, dict):
            for key, item in node.items():
                if isinstance(item, dict):
                    CurrentPath = PathPrefix + "/" + str(key)
                    if self.UseNumericObject and self.DictIsTopicJSON(item):
                        self.CheckForChanges(CurrentPath, json.dumps(item, sort_keys=False))
                    else:
                        self.CheckDictForChanges(item, CurrentPath)
                elif isinstance(item, list):
                    CurrentPath = PathPrefix + "/" + str(key)
                    if self.ListIsStrings(item):
                        if self.StrListJson:
                            self.CheckForChanges(CurrentPath, json.dumps(item, sort_keys=False))
                        else:
                            # if this is a list of strings, the join the list to one comma separated string
                            self.CheckForChanges(CurrentPath, ", ".join(item))
                    else:
                        for listitem in item:
                            if isinstance(listitem, dict):
                                if self.UseNumericObject and self.DictIsTopicJSON(listitem):
                                    self.CheckForChanges(CurrentPath, json.dumps(listitem, sort_keys=False))
                                else:
                                    self.CheckDictForChanges(listitem, CurrentPath)
                            else:
                                self.LogError(
                                    "Invalid type in CheckDictForChanges: %s %s (2)"
                                    % (key, str(type(listitem)))
                                )
                else:
                    CurrentPath = PathPrefix + "/" + str(key)
                    self.CheckForChanges(CurrentPath, item)
        else:
            self.LogError("Invalid type in CheckDictForChanges %s " % str(type(node)))

    # ---------- MyGenPush::DictIsTopicJSON-------------------------------------
    def DictIsTopicJSON(self, entry):
        try:
            if not isinstance(entry, dict):
                return False
            if "type" in entry.keys() and "value" in entry.keys() and "unit" in entry.keys():
                return True
            return False
        except Exception as e1:
            self.LogErrorLine("Error in DictIsTopicJSON: " + str(e1))
            return False
    # ---------- MyGenPush::ListIsStrings---------------------------------------
    # return true if every element of list is a string
    def ListIsStrings(self, listinput):

        try:
            if not isinstance(listinput, list):
                return False
            for item in listinput:
                if not (isinstance(item, str) or isinstance(item, bytes)):
                    return False
            return True
        except Exception as e1:
            self.LogErrorLine("Error in ListIsStrings: " + str(e1))
            return False

    # ---------- MyGenPush::CheckForChanges-------------------------------------
    def CheckForChanges(self, Path, Value):

        try:

            if self.BlackList != None:
                for BlackItem in self.BlackList:
                    if BlackItem.lower() in Path.lower():
                        return
            LastValue = self.LastValues.get(str(Path), None)
            LastChange = self.LastChange.get(str(Path), 0)

            if (
                LastValue == None
                or LastValue != Value
                or (time.time() - LastChange) > self.FlushInterval
            ):
                if self.Callback != None:
                    # False: not sent, so try again on the next poll
                    if self.Callback(str(Path), Value) is False:
                        return
                self.LastValues[str(Path)] = Value
                self.LastChange[str(Path)] = time.time()

        except Exception as e1:
            self.LogErrorLine("Error in mygenpush:CheckForChanges: " + str(e1))

    # ---------- MyGenPush::Close-----------------------------------------------
    def Close(self):
        self.Exiting = True
        self.KillThread("MainPollingThread")
        self.Generator.Close()


# ------------ MyMQTT class -----------------------------------------------------
class MyMQTT(MyCommon):

    # ------------ MyMQTT::init--------------------------------------------------
    def __init__(
        self,
        log=None,
        loglocation=ProgramDefaults.LogPath,
        host=ProgramDefaults.LocalHost,
        port=ProgramDefaults.ServerPort,
        configfilepath=ProgramDefaults.ConfPath,
        console=None,
    ):

        super(MyMQTT, self).__init__()

        self.log = log
        self.console = console

        self.Exiting = False
        self.Username = None
        self.Password = None

        self.MQTTAddress = None
        self.MonitorAddress = host
        self.MQTTPort = 1883
        self.TopicRoot = None
        self.BlackList = None
        self.UseNumeric = False
        self.StringListJson = False
        self.RemoveSpaces = False
        self.Retain = False
        self.PollTime = 2
        self.FlushInterval = float(
            "inf"
        )  # default to infinite flush interval (e.g., never)
        self.debug = False
        self.ConnectFailLogged = False

        try:
            config = MyConfig(
                filename=os.path.join(configfilepath, "genmqtt.conf"),
                section="genmqtt",
                log=log,
            )

            self.Username = config.ReadValue("username")

            self.Password = config.ReadValue("password")

            self.ClientID = config.ReadValue("client_id", default="genmon")

            self.MQTTAddress = config.ReadValue("mqtt_address")

            if self.MQTTAddress == None or not len(self.MQTTAddress):
                log.error("Error: invalid MQTT server address")
                console.error("Error: invalid MQTT server address")
                sys.exit(1)

            self.MonitorAddress = config.ReadValue(
                "monitor_address", default=self.MonitorAddress
            )
            if self.MonitorAddress != None:
                self.MonitorAddress = self.MonitorAddress.strip()
            if self.MonitorAddress == None or not len(self.MonitorAddress):
                self.MonitorAddress = ProgramDefaults.LocalHost

            self.MQTTPort = config.ReadValue("mqtt_port", return_type=int, default=1883)
            self.PollTime = config.ReadValue(
                "poll_interval", return_type=float, default=2.0
            )
            self.UseNumeric = config.ReadValue(
                "numeric_json", return_type=bool, default=False
            )
            self.UseNumericObject = config.ReadValue(
                "numeric_json_object", return_type=bool, default=False
            )
            self.StringListJson = config.ReadValue(
                "strlist_json", return_type=bool, default=False
            )
            self.RemoveSpaces = config.ReadValue(
                "remove_spaces", return_type=bool, default=False
            )
            self.TopicRoot = config.ReadValue("root_topic")

            self.Retain = config.ReadValue(
                "retain", return_type=bool, default=False
            )

            if self.TopicRoot != None:
                self.TopicRoot = self.TopicRoot.strip()
                self.LogDebug("Root Topic : " + self.TopicRoot)

            if self.TopicRoot == None or not len(self.TopicRoot):
                self.TopicRoot = None

            # http://www.steves-internet-guide.com/mosquitto-tls/
            self.CertificateAuthorityPath = config.ReadValue(
                "cert_authority_path", default=""
            )
            self.TLSVersion = config.ReadValue(
                "tls_version", return_type=str, default="Auto"
            )
            self.CertReqs = config.ReadValue(
                "cert_reqs", return_type=str, default="Required"
            )
            self.ClientCertificatePath = config.ReadValue(
                "client_cert_path", default=""
            )
            self.ClientKeyPath = config.ReadValue(
                "client_key_path", default=""
            )
            BlackList = config.ReadValue("blacklist")

            if BlackList != None:
                if len(BlackList):
                    BList = BlackList.strip().split(",")
                    if len(BList):
                        self.BlackList = []
                        for Items in BList:
                            self.BlackList.append(Items.strip())

            self.debug = config.ReadValue("debug", return_type=bool, default=False)

            if config.HasOption("flush_interval"):
                self.FlushInterval = config.ReadValue(
                    "flush_interval", return_type=float, default=float("inf")
                )
                if self.FlushInterval == 0:
                    self.FlushInterval = float("inf")
            else:
                self.FlushInterval = float("inf")
        except Exception as e1:
            self.LogErrorLine(
                "Error reading "
                + os.path.join(configfilepath, "genmqtt.conf")
                + " : "
                + str(e1)
            )
            self.console.error(
                "Error reading "
                + os.path.join(configfilepath, "genmqtt.conf")
                + " : "
                + str(e1)
            )
            sys.exit(1)

        try:
            try:
                self.MQTTclient = mqtt.Client(callback_api_version = mqtt.CallbackAPIVersion.VERSION1,client_id=self.ClientID)
                self.LogDebug("Using API Version 1")
            except:
                self.MQTTclient = mqtt.Client(client_id=self.ClientID)
                self.LogDebug("Using legacy API")

            self.MQTTclient.reconnect_delay_set(min_delay=1, max_delay=120)
            
            if self.Username != None and len(self.Username) and self.Password != None:
                self.MQTTclient.username_pw_set(self.Username, password=self.Password)

            self.MQTTclient.on_connect = self.on_connect
            self.MQTTclient.on_connect_fail = self.on_connect_fail
            self.MQTTclient.on_message = self.on_message
            self.MQTTclient.on_disconnect = self.on_disconnect

            if len(self.CertificateAuthorityPath):
                if os.path.isfile(self.CertificateAuthorityPath):
                    certfile = None
                    keyfile = None
                    # strip off any whitespace
                    self.ClientCertificatePath = self.ClientCertificatePath.strip()
                    self.ClientKeyPath = self.ClientKeyPath.strip()
                    # if nothing is there then use None
                    if len(self.ClientCertificatePath):
                        certfile = self.ClientCertificatePath
                    if len(self.ClientKeyPath):
                        keyfile = self.ClientKeyPath

                    self.MQTTclient.tls_set_context(
                        TLSClientContext(
                            self.CertificateAuthorityPath,
                            cert_file=certfile,
                            key_file=keyfile,
                            cert_reqs=self.CertReqs,
                            tls_version=self.TLSVersion,
                            log=self.log,
                        )
                    )
                    # the MQTT port for TLS, unless another port was set
                    if self.MQTTPort == 1883:
                        self.MQTTPort = 8883
                else:
                    self.LogError(
                        "Error: Unable to  find CA cert file: "
                        + self.CertificateAuthorityPath
                    )

            # setup last will and testament
            self.LastWillTopic = self.AppendRoot("generator/client_status")
            self.MQTTclient.will_set(
                self.LastWillTopic, payload="Offline", qos=0, retain=True
            )
            # connect
            self.LogDebug(
                "Connecting to " + self.MQTTAddress + ":" + str(self.MQTTPort)
            )
            # the connection is made by the thread loop_start starts, which
            # keeps trying if the broker is not available yet
            self.MQTTclient.connect_async(self.MQTTAddress, self.MQTTPort, 60)

            self.Push = MyGenPush(
                host=self.MonitorAddress,
                log=self.log,
                callback=self.PublishCallback,
                polltime=self.PollTime,
                blacklist=self.BlackList,
                flush_interval=self.FlushInterval,
                use_numeric=self.UseNumeric,
                use_numeric_object=self.UseNumericObject,
                strlist_json = self.StringListJson,
                debug=self.debug,
                port=port,
                loglocation=loglocation,
            )

            signal.signal(signal.SIGTERM, self.SignalClose)
            signal.signal(signal.SIGINT, self.SignalClose)

            self.MQTTclient.loop_start()
        except Exception as e1:
            self.LogErrorLine("Error in MyMQTT init: " + str(e1))
            self.console.error("Error in MyMQTT init: " + str(e1))
            sys.exit(1)

    # ------------ MyMQTT::AppendRoot---------------------------------------
    def AppendRoot(self, name):

        if self.TopicRoot != None and len(self.TopicRoot):
            ReturnPath = self.TopicRoot + "/" + str(name)
        else:
            ReturnPath = str(name)
        return ReturnPath

    # ------------ MyMQTT::PublishCallback---------------------------------------
    # Callback to publish data via MQTT. Returns False if the value was not sent
    # because the broker is not connected or paho did not accept it. An error in
    # the value itself does not return False: sending it again would not help.
    def PublishCallback(self, name, value):

        try:
            if not self.MQTTclient.is_connected():
                return False

            FullPath = self.AppendRoot(name)

            if self.RemoveSpaces:
                FullPath = FullPath.replace(" ", "_")

            if self.debug:
                self.LogDebug(
                    "Publish:  "
                    + FullPath
                    + ": "
                    + str(value)
                    + ": "
                    + str(type(value))
                )

            result = self.MQTTclient.publish(FullPath, value, retain=self.Retain)

            if result.rc != mqtt.MQTT_ERR_SUCCESS:
                self.LogDebug("ERROR: MQTT publish failed in PublishCallback")
                return False

        except Exception as e1:
            self.LogErrorLine("Error in MyMQTT:PublishCallback: " + str(e1))

        return True

    # ------------ MyMQTT::LogConnectFail----------------------------------------
    # paho keeps trying to connect: log the first failure, and the next ones only
    # if debug is on, so a broker that is down does not fill the log
    def LogConnectFail(self, reason):

        message = "Unable to connect to %s:%s, will keep trying: %s" % (
            self.MQTTAddress, str(self.MQTTPort), str(reason))
        if self.ConnectFailLogged:
            self.LogDebug(message)
        else:
            self.ConnectFailLogged = True
            self.LogError(message)

    # ------------ MyMQTT::on_connect_fail---------------------------------------
    # The callback for when the broker can not be reached. paho calls it while it
    # handles the exception, so the reason is available here.
    def on_connect_fail(self, client, userdata):

        self.LogConnectFail(sys.exc_info()[1] or "connection failed")

    # ------------ MyMQTT::on_disconnect-----------------------------------------
    def on_disconnect(self, client, userdata, rc=0):

        message = "Disconnected from " + self.MQTTAddress + " result code: " + str(rc)
        if self.ConnectFailLogged:
            # the broker refused the connection, on_connect logged it
            self.LogDebug(message)
        else:
            self.LogInfo(message)
        # not needed
        #self.MQTTclient.publish(self.LastWillTopic, payload="Offline", retain=True) 

    # ------------ MyMQTT::on_connect--------------------------------------------
    # The callback for when the client receives a CONNACK response from the server.
    def on_connect(self, client, userdata, flags, rc):

        try:
            if rc != 0:
                self.LogConnectFail("return code: " + str(rc))
                return
            self.ConnectFailLogged = False
            self.LogInfo(
                "Connected to " + self.MQTTAddress + " result code: " + str(rc)
            )

            # Subscribing in on_connect() means that if we lose the connection and
            # reconnect then subscriptions will be renewed.
            if self.TopicRoot != None and len(self.TopicRoot):
                FullPath = self.TopicRoot + "/generator"
            else:
                FullPath = "generator"
            if self.debug:
                # everything under the root: the debug log shows what the
                # broker received (on_message logs each message)
                self.MQTTclient.subscribe(FullPath + "/#")
            else:
                # only commands (not every value this add-on publishes)
                self.MQTTclient.subscribe(FullPath + "/command")

            # values that changed while disconnected were not sent
            self.Push.Republish.set()

            # Setup Last Will value
            result = self.MQTTclient.publish(self.LastWillTopic, payload="Online", retain=True)
            if result.rc != mqtt.MQTT_ERR_SUCCESS:
                self.LogDebug("ERROR: MQTT publish failed in on_connect")


        except Exception as e1:
            self.LogErrorLine("Error in MyMQTT:on_connect: " + str(e1))

    # ------------ MyMQTT::on_message--------------------------------------------
    # The callback for when a PUBLISH message is received from the server.
    def on_message(self, client, userdata, message):

        try:
            if self.debug:
                self.LogDebug(
                    "Confirmed: " + message.topic + ": " + str(message.payload)
                )
            # parse topic
            command = str(message.payload.decode("utf-8"))
            if self.TopicRoot != None and len(self.TopicRoot):
                FullPath = self.TopicRoot + "/generator/command"
            else:
                FullPath = "generator/command"

            if message.topic.lower() != (FullPath.lower()):
                return

            # A retained command is replayed by the broker on every reconnect,
            # so acting on it repeats the command (e.g. a remote start) each
            # time genmon restarts: ignore it and clear it. Clearing sends an
            # empty command, which is ignored below.
            if message.retain:
                if len(command.strip()):
                    self.LogError("Ignoring retained command, clearing it: " + message.topic + " = " + command)
                    self.MQTTclient.publish(message.topic, payload="", retain=True)
                return

            # write command
            if command != None and len(command):
                self.Push.SendCommand("generator: " + command)
                self.LogDebug("Command Sent: " + command)
        except Exception as e1:
            self.LogErrorLine("Error in MyMQTT:on_message: " + str(e1))

    # ----------MyMQTT::SignalClose---------------------------------------------
    def SignalClose(self, signum, frame):

        self.Close()
        sys.exit(1)

    # ---------- MyMQTT::Close--------------------------------------------------
    def Close(self):
        self.LogDebug("Exiting MyMQTT")
        self.Exiting = True
        self.Push.Close()
        self.MQTTclient.loop_stop(force=True)


# -------------------------------------------------------------------------------
if __name__ == "__main__":

    (
        console,
        ConfigFilePath,
        address,
        port,
        loglocation,
        log,
    ) = MySupport.SetupAddOnProgram("genmqtt")

    InstanceMQTT = MyMQTT(
        host=address,
        port=port,
        log=log,
        loglocation=loglocation,
        configfilepath=ConfigFilePath,
        console=console,
    )

    while not InstanceMQTT.Exiting:
        time.sleep(0.5)

    sys.exit(1)
