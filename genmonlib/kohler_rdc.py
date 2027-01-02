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
#          genmon can not start or stop the generator. With the
#          kohler_rdc_exercise_commands setting on, the Maintenance page has
#          the exercise commands of the Kohler app: start an exercise, set the
#          exercise mode, the duration and the next exercise (sent to the
#          controller as the Kohler cloud sends them).
#
#  AUTHOR: Jason G Yates
#    DATE: 20-Dec-2026
#
# MODIFICATIONS:
# -------------------------------------------------------------------------------

import datetime
import os
import re

from genmonlib import kohler_rdc_wire as wire
from genmonlib.custom_controller import CustomController
from genmonlib.kohler_rdc_capture import SUPPORT_ZIP_NAME
from genmonlib.kohler_rdc_protocol import HANDSHAKE_FILE, REFUSED, KohlerRDCProtocol

# values longer than this (the controller's event log, up to 50 KB) are not
# kept: they would make the register display and support data large, and
# they are not decoded yet
MAX_VALUE_SIZE = 256

# never kept: the Kohler account the controller is registered to
PRIVATE_PARAMETERS = ["05b1"]

# the exercise commands (Maintenance page buttons, kohler_rdc_exercise_commands)
# (command, exercise type as in wire.EXERCISE_START_CODES, button title)
START_EXERCISE_COMMANDS = [
    ("start_exercise_unloaded_cycle", "Unloaded Cycle", "Start Exercise: Unloaded Cycle"),
    ("start_exercise_unloaded_full_speed", "Unloaded Full Speed", "Start Exercise: Unloaded Full Speed"),
    ("start_exercise_loaded_full_speed", "Loaded Full Speed", "Start Exercise: Loaded Full Speed"),
    ("start_exercise_eco", "Eco Exercise Cycle", "Start Exercise: Eco Exercise Cycle"),
]
SET_EXERCISE_MODE = "set_exercise_mode"
SET_EXERCISE_DURATION = "set_exercise_duration"
SET_NEXT_EXERCISE = "set_next_exercise"
NEXT_EXERCISE_FORMAT = "%Y-%m-%d %H:%M"
START_TOOLTIP = ("Starts the exercise now, as Start an Exercise in the Kohler app does. genmon can not "
                 "stop it: to stop it early, use the controller on the generator.")
LOADED_TOOLTIP = ("Starts the exercise now, as Start an Exercise in the Kohler app does. The transfer "
                  "switch moves the house load to the generator for the exercise. genmon can not stop "
                  "it: to stop it early, use the controller on the generator.")
MODE_TOOLTIP = ("The type of the scheduled exercises, as Schedule an Exercise in the Kohler app sets it. "
                "In Home Assistant it is a number: 1 Unloaded Full Speed, 2 Unloaded Cycle, "
                "3 Loaded Full Speed, 4 Eco Exercise Cycle.")
DURATION_TOOLTIP = ("How long the scheduled exercises run, 10 to 30 minutes, as the Kohler app allows.")
NEXT_TOOLTIP = ("The date and time of the next scheduled exercise, in the generator's time. The exercises "
                "after it follow at the exercise frequency.")
# a refused start: seen while the engine was still stopping
START_REFUSED = ("The controller did not start the exercise. If the engine has just run, wait until the "
                 "Engine State is Standby and try again.")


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

            self.ExerciseCommands = self.config.ReadValue(
                "kohler_rdc_exercise_commands", return_type=bool, default=False
            )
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

    # ------------ KohlerRDC:GetStartInfo ---------------------------------------
    # the About page shows the firmware version, once the controller has sent it
    def GetStartInfo(self, NoTile=False):

        StartInfo = super(KohlerRDC, self).GetStartInfo(NoTile=NoTile)
        try:
            ReturnValue, Firmware = self.GetSingleEntry("firmware")
            if ReturnValue and re.match(r"^\d+\.\d+\.\d+$", str(Firmware)):
                StartInfo["Firmware"] = str(Firmware)
        except Exception as e1:
            self.LogErrorLine("Error in GetStartInfo: " + str(e1))
        return StartInfo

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

    # ----------  KohlerRDC::GetButtons -----------------------------------------
    # the exercise commands, if the kohler_rdc_exercise_commands setting is
    # on (the Maintenance page and Home Assistant show them)
    def GetButtons(self, singlebuttonname=None):

        if not getattr(self, "ExerciseCommands", False):
            return None if singlebuttonname is not None else []
        buttons = []
        for command, exercise, title in START_EXERCISE_COMMANDS:
            buttons.append({
                "onewordcommand": command,
                "title": title,
                "tooltip": LOADED_TOOLTIP if exercise == "Loaded Full Speed" else START_TOOLTIP,
                # not a register: the web page needs a step to send the
                # button as a list (see ExecuteRemoteCommand)
                "command_sequence": [{"reg": "command",
                                      "value": "%04x" % wire.EXERCISE_START_CODES[exercise]}],
            })
        buttons.append({
            "onewordcommand": SET_EXERCISE_MODE,
            "title": "Set Exercise Mode",
            "tooltip": MODE_TOOLTIP,
            "command_sequence": [{"reg": "%04x" % wire.EXERCISE_MODE_PARAM, "input_title": "Mode (1 to 4)",
                                  "type": "int", "length": 2, "bounds_regex": "^[1-4]$",
                                  # the web page shows a list of these (Home
                                  # Assistant a number)
                                  "options": {str(mode): name for mode, name in wire.EXERCISE_MODES.items()}}],
        })
        buttons.append({
            "onewordcommand": SET_EXERCISE_DURATION,
            "title": "Set Exercise Duration",
            "tooltip": DURATION_TOOLTIP,
            # Home Assistant takes the unit from the title and the range from
            # the expression (10 to 30)
            "command_sequence": [{"reg": "%04x" % wire.EXERCISE_DURATION_PARAM, "input_title": "Minutes",
                                  "type": "int", "length": 2, "bounds_regex": "^([12][0-9]|30)$"}],
        })
        buttons.append({
            "onewordcommand": SET_NEXT_EXERCISE,
            "title": "Set Next Exercise",
            "tooltip": NEXT_TOOLTIP,
            "command_sequence": [{"reg": "%04x" % wire.NEXT_EXERCISE_PARAM, "input_title": "YYYY-MM-DD HH:MM",
                                  "type": "datetime",
                                  "bounds_regex": r"^\d{4}-\d{2}-\d{2} \d{1,2}:\d{2}$"}],
        })
        if singlebuttonname is not None:
            for button in buttons:
                if button["onewordcommand"] == singlebuttonname:
                    return button
            return None
        return buttons

    # ----------  KohlerRDC::ExecuteRemoteCommand -------------------------------
    # the buttons (set_button_command): a list of {"onewordcommand",
    # "command_sequence"}, the input's value in command_sequence[0]["value"].
    # Returns "OK" or why not.
    def ExecuteRemoteCommand(self, CommandSetList):

        try:
            if not isinstance(CommandSetList, list) or not len(CommandSetList):
                return "Error: invalid input in ExecuteRemoteCommand"
            for button_command in CommandSetList:
                if not isinstance(button_command, dict) or "onewordcommand" not in button_command:
                    return "Error: invalid input in ExecuteRemoteCommand"
                value = None
                sequence = button_command.get("command_sequence")
                if isinstance(sequence, list) and len(sequence) and isinstance(sequence[0], dict):
                    value = sequence[0].get("value")
                result = self.RunExerciseCommand(str(button_command["onewordcommand"]), value)
                if result != "OK":
                    return result
            return "OK"
        except Exception as e1:
            self.LogErrorLine("Error in ExecuteRemoteCommand: " + str(e1))
            return "Error in ExecuteRemoteCommand"

    # ----------  KohlerRDC::SetGeneratorRemoteCommand --------------------------
    # "setremote=<command>": the exercise commands without an input (the
    # start exercise commands)
    def SetGeneratorRemoteCommand(self, CmdString):

        try:
            CmdList = CmdString.split("=")
            if len(CmdList) != 2 or CmdList[0].strip().lower() != "setremote":
                self.LogError("Validation Error: Error parsing command string in SetGeneratorRemoteCommand: "
                              + CmdString)
                return "Error"
            Command = CmdList[1].strip().lower()
            if Command in (SET_EXERCISE_MODE, SET_EXERCISE_DURATION, SET_NEXT_EXERCISE):
                return "This command needs a value: use the Maintenance page"
            return self.RunExerciseCommand(Command)
        except Exception as e1:
            self.LogErrorLine("Error in SetGeneratorRemoteCommand: " + str(e1))
            return "Error"

    # ----------  KohlerRDC::RunExerciseCommand ---------------------------------
    # command: a button's onewordcommand; value: its input. Returns "OK" or
    # why not.
    def RunExerciseCommand(self, command, value=None):

        if not getattr(self, "ExerciseCommands", False):
            return "Exercise commands are off (the Kohler Exercise Commands setting)"
        if self.Protocol is None:
            return "The controller is not connected to genmon"
        command = command.strip().lower()
        for name, exercise, _ in START_EXERCISE_COMMANDS:
            if command == name:
                error = self.Protocol.SendCommand(wire.COMMAND_START_EXERCISE,
                                                  wire.EXERCISE_START_CODES[exercise],
                                                  "start an exercise, " + exercise)
                if error == REFUSED:
                    error = START_REFUSED
                return self.CommandResult("Start an exercise (%s)" % exercise, error)
        if command == SET_EXERCISE_MODE:
            try:
                mode = int(str(value).strip())
            except (TypeError, ValueError):
                mode = None
            if mode not in wire.EXERCISE_MODES:
                return "The exercise mode must be 1 to 4"
            error = self.Protocol.WriteValues([(wire.EXERCISE_MODE_PARAM, wire.encode_int32(mode))],
                                              "exercise mode %d, %s" % (mode, wire.EXERCISE_MODES[mode]))
            return self.CommandResult("Set the exercise mode to " + wire.EXERCISE_MODES[mode], error)
        if command == SET_EXERCISE_DURATION:
            try:
                minutes = int(str(value).strip())
            except (TypeError, ValueError):
                minutes = 0
            if not wire.EXERCISE_DURATION_MIN <= minutes <= wire.EXERCISE_DURATION_MAX:
                return "The exercise duration must be 10 to 30 minutes"
            error = self.Protocol.WriteValues([(wire.EXERCISE_DURATION_PARAM, wire.encode_int32(minutes))],
                                              "exercise duration %d minutes" % minutes)
            return self.CommandResult("Set the exercise duration to %d minutes" % minutes, error)
        if command == SET_NEXT_EXERCISE:
            try:
                when = datetime.datetime.strptime(str(value).strip(), NEXT_EXERCISE_FORMAT)
            except (TypeError, ValueError):
                return "The next exercise must be given as YYYY-MM-DD HH:MM"
            if when <= datetime.datetime.now():
                return "The next exercise must be in the future"
            ticks = wire.datetime_to_ticks(when)
            text = when.strftime(NEXT_EXERCISE_FORMAT)
            error = self.Protocol.WriteValues([(wire.NEXT_EXERCISE_PARAM, wire.encode_int64(ticks))],
                                              "next exercise " + text)
            return self.CommandResult("Set the next exercise to " + text, error)
        return "Command not found."

    # ----------  KohlerRDC::CommandResult --------------------------------------
    # logs the outcome of an exercise command; "OK" or the error
    def CommandResult(self, what, error):
        if error is None:
            self.LogError(what + ": accepted by the controller")
            return "OK"
        self.LogError(what + ": " + error)
        return error
