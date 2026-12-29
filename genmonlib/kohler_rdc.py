#!/usr/bin/env python
# -------------------------------------------------------------------------------
#    FILE: kohler_rdc.py
# PURPOSE: Controller module for the Kohler (Rehlko) RDC2 residential
#          generator controller. The communication is in kohler_rdc_protocol.py
#          (the controller streams its values to the Kohler cloud, genmon reads
#          them on the way). What the values mean, and how they are shown, is
#          in a JSON file in data/kohler_rdc, in the format of the custom
#          controller files (data/controller): each value is a "register", its
#          parameter id as 4 hex digits.
#
#          The controller can only be read: genmon can not start, stop or
#          set up the generator.
#
#  AUTHOR: Jason G Yates
#    DATE: 20-Dec-2026
#
# MODIFICATIONS:
# -------------------------------------------------------------------------------

import os

from genmonlib.custom_controller import CustomController
from genmonlib.kohler_rdc_capture import SUPPORT_ZIP_NAME
from genmonlib.kohler_rdc_protocol import HANDSHAKE_FILE, KohlerRDCProtocol

# values longer than this (the controller's event log, up to 50 KB) are not
# kept: they would make the register display and support data large, and
# they are not decoded yet
MAX_VALUE_SIZE = 256

# never kept: the Kohler account the controller is registered to
PRIVATE_PARAMETERS = ["05b1"]


class KohlerRDC(CustomController):

    # ---------------------KohlerRDC::__init__-----------------------------------
    def __init__(
        self,
        log,
        newinstall=False,
        simulation=False,
        simulationfile=None,
        message=None,
        feedback=None,
        config=None,
        ConfigFilePath=None,
    ):
        super(KohlerRDC, self).__init__(
            log,
            newinstall=newinstall,
            simulation=simulation,
            simulationfile=simulationfile,
            message=message,
            feedback=feedback,
            config=config,
            ConfigFilePath=ConfigFilePath,
        )

    # -------------KohlerRDC:SetupClass------------------------------------------
    def SetupClass(self):

        try:
            if not self.GetConfig():
                self.FatalError("Failure in Controller GetConfig")
                return None
        except Exception as e1:
            self.FatalError("Error reading config file: " + str(e1))
            return None

        try:
            self.CreateProtocol(
                KohlerRDCProtocol,
                handshake_file=os.path.join(self.ConfigFilePath, HANDSHAKE_FILE),
            )
            self.StartCommonThreads()
        except Exception as e1:
            self.FatalError("Error starting the Kohler RDC communication: " + str(e1))
            return None

    # -------------KohlerRDC:CreateProtocol--------------------------------------
    # in simulation the protocol reads the simulation file itself (a register
    # file or an RDC capture), so ModbusFile is not used
    def CreateProtocol(self, protocol_class=KohlerRDCProtocol, **kwargs):

        if self.Simulation:
            kwargs["inputfile"] = self.SimulationFile
        self.Protocol = protocol_class(self.UpdateRegisterList, config=self.config, **kwargs)
        self.Threads = self.MergeDicts(self.Threads, self.Protocol.Threads)
        return self.Protocol

    # ---------------------KohlerRDC::GetConfig----------------------------------
    def GetConfig(self):

        try:
            self.ignore_alarms = []
            ignore_alarms = self.config.ReadValue("ignore_alarms", default=None)
            if ignore_alarms is not None and len(ignore_alarms.strip()):
                self.ignore_alarms = [item.strip() for item in ignore_alarms.split(",")]

            self.ConfigImportFile = self.config.ReadValue(
                "kohler_rdc_import_file", default="Kohler_RDC2.json"
            )
            self.ConfigFileName = os.path.join(
                os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
                "data",
                "kohler_rdc",
                os.path.basename(self.ConfigImportFile),
            )
            self.LogError("Using config import: " + self.ConfigFileName)
            if not self.ReadImportConfig():
                self.FatalError("Unable to read import config: " + self.ConfigFileName)
                return False
        except Exception as e1:
            self.LogErrorLine("Error in GetConfig: " + str(e1))
            self.FatalError("Missing config file or config file entries (KohlerRDC): " + str(e1))
            return False
        return True

    # -------------KohlerRDC:ValidateConfig--------------------------------------
    # the values are not modbus registers: no register length checks
    def ValidateConfig(self):

        try:
            if self.ControllerDetected:
                return True
            if not self.ValidateImportEntries():
                return False
            self.LogDebug("Configuration Validated!")
            self.ConfigValidated = True
            return True
        except Exception as e1:
            self.LogErrorLine("Error in ValidateConfig: " + str(e1))
            return False

    # -------------KohlerRDC:MasterEmulation-------------------------------------
    # nothing to request: the values arrive from the protocol threads. Called
    # in a loop by ProcessThread, so wait a second each time.
    def MasterEmulation(self):

        try:
            if self.WaitForExit("ProcessThread", 1, ignoreerror=True):
                return
            if not self.ConfigValidated:
                self.ValidateConfig()
                if not self.ConfigValidated:
                    return
            if not self.ControllerDetected:
                self.IdentifyController()
            elif self.RatedValuesPending and self.ReadRatedValues():
                self.RatedValuesPending = False
                self.LogDebug("Rated values read from the controller")
                if self.InitComplete:
                    self.SetupTiles()
            self.CheckForAlarmEvent.set()
        except Exception as e1:
            self.LogErrorLine("Error in MasterEmulation: " + str(e1))

    # ------------ KohlerRDC:UpdateRegisterList ---------------------------------
    # called by the protocol for each value: Register is the parameter id
    # ("044c"), Value its hex string (kohler_rdc_wire.value_to_hex). All
    # values are kept, also those not in the import file, for the register
    # display.
    def UpdateRegisterList(self, Register, Value, IsString=False, IsFile=False, IsCoil=False, IsInput=False):

        try:
            Register = Register.lower()
            if len(Register) != 4 or not self.StringIsHex(Register):
                self.LogError("Validation Error: Invalid parameter in UpdateRegisterList: %s" % Register)
                return False
            if Register in PRIVATE_PARAMETERS:
                return True
            if len(Value) > MAX_VALUE_SIZE * 2:
                self.Holding.pop(Register, None)
                return True
            self.Holding[Register] = Value
            return True
        except Exception as e1:
            self.LogErrorLine("Error in UpdateRegisterList: " + str(e1))
            return False

    # ------------ KohlerRDC:GetDateTime ----------------------------------------
    def GetDateTime(self):

        try:
            ReturnValue, DateTime = self.GetSingleEntry("datetime")
            if ReturnValue and DateTime is not None:
                return str(DateTime)
        except Exception as e1:
            self.LogErrorLine("Error in GetDateTime: " + str(e1))
        return "Unknown"

    # ----------  KohlerRDC::DebugThread ----------------------------------------
    # the register debug thread requests modbus registers: not for this
    # controller, every value the controller sends is already kept
    def DebugThread(self):
        return

    # ----------  KohlerRDC::GetSupportFiles ------------------------------------
    # Send Logs attaches the newest capture files as one zip, if captures are
    # recorded (the kohler_rdc_capture setting). The private data in them is
    # already replaced.
    def GetSupportFiles(self):
        try:
            recorder = getattr(self.Protocol, "Recorder", None)
            if recorder is None:
                return []
            zip_path = recorder.zip_files(os.path.join(self.LogLocation, SUPPORT_ZIP_NAME))
            return [zip_path] if zip_path else []
        except Exception as e1:
            self.LogErrorLine("Error in GetSupportFiles: " + str(e1))
            return []

    # ----------  KohlerRDC::ReadRegValue ---------------------------------------
    def ReadRegValue(self, CmdString):

        try:
            CmdList = CmdString.split("=")
            if len(CmdList) != 2:
                return "Invalid command syntax for command readregvalue"
            Register = CmdList[1].strip().lower()
            return self.Holding.get(Register, "Unknown")
        except Exception as e1:
            self.LogErrorLine("Error in ReadRegValue: " + str(e1))
            return "Error in ReadRegValue"

    # ----------  KohlerRDC::WriteRegValue --------------------------------------
    def WriteRegValue(self, CmdString):
        return "Not supported"
