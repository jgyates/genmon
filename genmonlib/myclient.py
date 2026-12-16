#!/usr/bin/env python
# -------------------------------------------------------------------------------
#    FILE: myclient.py
# PURPOSE:
#
#  AUTHOR: Jason G Yates
#    DATE: 5-Apr-2017
# MODIFICATIONS:
# -------------------------------------------------------------------------------
import os
import socket
import sys
import threading
import time

from genmonlib.mycommon import MyCommon
from genmonlib.mylog import SetupLogger
from genmonlib.program_defaults import ProgramDefaults


# ----------  ClientInterface::init--- ------------------------------------------
class ClientInterface(MyCommon):
    def __init__(
        self,
        host=ProgramDefaults.LocalHost,
        port=ProgramDefaults.ServerPort,
        log=None,
        loglocation=ProgramDefaults.LogPath,
        wait_for_ready = None
    ):
        super(ClientInterface, self).__init__()
        if log != None:
            self.log = log
        else:
            # log errors in this module to a file
            self.log = SetupLogger("client", os.path.join(loglocation, "myclient.log"))

        self.console = SetupLogger("client_console", log_file="", stream=True)

        self.AccessLock = threading.RLock()
        self.EndOfMessage = "EndOfMessage"
        self.rxdatasize = 2098152  # max json string size plus 1000
        self.host = host
        self.port = port
        self.max_reties = 10
        self.Connect()
        if wait_for_ready != None:
            self.WaitForReady(timeout=wait_for_ready)

    # ----------  ClientInterface::Connect --------------------------------------
    def Connect(self):

        retries = 0
        while True:

            try:
                # create an INET, STREAMing socket
                self.Socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)

                # now connect to the server on our port
                self.Socket.connect((self.host, self.port))
                sRetData, data = self.Receive(
                    noeom=True
                )  # Get initial status before commands are sent
                self.console.info(data)
                return
            except Exception as e1:
                retries += 1
                if retries >= self.max_reties:
                    # name the address: a refused connection usually means the
                    # add on's monitor_address or port does not match where
                    # genmon listens (only 127.0.0.1 with HTTPS, unless
                    # allow_local_access is enabled)
                    self.LogErrorLine(
                        "Error: Connect to genmon at "
                        + str(self.host) + ":" + str(self.port)
                        + " : " + str(e1)
                    )
                    self.console.error("Genmon not loaded.")
                    sys.exit(1)
                else:
                    time.sleep(1)
                    continue

    # ----------  ClientInterface::SendCommand ----------------------------------
    def SendCommand(self, cmd):

        try:
            self.Socket.sendall(cmd.encode("utf-8"))
        except Exception as e1:
            self.LogErrorLine("Error: TX: " + str(e1))
            self.Close()
            self.Connect()

    # ----------  ClientInterface::Receive --------------------------------------
    def Receive(self, noeom=False):

        with self.AccessLock:
            RetStatus = True
            try:
                bytedata = self.Socket.recv(self.rxdatasize)
                data = bytedata.decode("utf-8")
                if len(data):
                    if not self.CheckForStarupMessage(data) or not noeom:
                        while not self.EndOfMessage in data:
                            morebytes = self.Socket.recv(self.rxdatasize)
                            if not morebytes:
                                # genmon closed the connection in the middle of
                                # an answer (e.g. it was restarted). recv only
                                # returns nothing from now on, so this loop
                                # would never end: connect again and let the
                                # caller send the command again.
                                self.LogError(
                                    "Error: RX: genmon closed the connection before the end of the answer"
                                )
                                self.Close()
                                self.Connect()
                                return False, "Retry"
                            more = morebytes.decode("utf-8")
                            if len(more):
                                if self.CheckForStarupMessage(more):
                                    data = ""
                                    RetStatus = False
                                    break
                                data += more

                        if data.endswith(self.EndOfMessage):
                            data = data[: -len(self.EndOfMessage)]
                            RetStatus = True
                else:
                    # genmon closed the connection: close this socket too
                    self.Close()
                    self.Connect()
                    return False, data
            except Exception as e1:
                self.LogErrorLine("Error: RX:" + str(e1))
                self.Close()
                self.Connect()
                RetStatus = False
                data = "Retry"

            return RetStatus, data

    # ----------  ClientInterface::CheckForStarupMessage ------------------------
    def CheckForStarupMessage(self, data):

        # check for initial status response from monitor
        if (
            data.startswith("OK")
            or data.startswith("CRITICAL:")
            or data.startswith("WARNING:")
        ):
            return True
        else:
            return False

    # ----------  ClientInterface::Close ----------------------------------------
    def Close(self):
        self.Socket.close()

    # ----------  ClientInterface::ProcessMonitorCommand -----------------------
    def ProcessMonitorCommand(self, cmd):

        data = ""
        try:
            with self.AccessLock:
                RetStatus = False
                while RetStatus == False:
                    self.SendCommand(cmd)
                    RetStatus, data = self.Receive()
        except Exception as e1:
            self.LogErrorLine("Error in ProcessMonitorCommand:" + str(e1))
        return data

    # ----------  ClientInterface::WaitForReady --------------------------------
    def WaitForReady(self, timeout = 15):

        import datetime
        Start = datetime.datetime.now()
        
        while (datetime.datetime.now() - Start).total_seconds() < timeout:
            if self.AcceptingCommands():
                return True
            # wait before asking again (it asked in a tight loop, logging an
            # error each time, while genmon was starting)
            time.sleep(1)
        return False

    # ----------  ClientInterface::AcceptingCommands ---------------------------
    def AcceptingCommands(self, command_override = "generator: start_info_json"):

        try:
            import json
            data = self.ProcessMonitorCommand(command_override)
            if command_override.endswith("_json"):
                json.loads(data)
            elif "retry" in data.lower():
                raise ValueError("Retry detected")
            return True
        except Exception as e1:
            self.LogErrorLine(f"Error in AcceptingCommands: {e1}")
            return False
