#!/usr/bin/env python
# -------------------------------------------------------------------------------
#    FILE: protocolbase.py
# PURPOSE: Base class for the communication protocol a controller uses
#
#  AUTHOR: Jason G Yates
#    DATE: 20-Dec-2026
#
# MODIFICATIONS:
# -------------------------------------------------------------------------------

from __future__ import (  # For python 3.x compatibility with print function
    print_function,
)

import threading

from genmonlib.mysupport import MySupport


# ------------ ProtocolBase class -----------------------------------------------
# A controller keeps its protocol object in self.Protocol. The code shared by
# all controllers (controller.py, genmon.py) uses only what is defined here, so
# a controller that does not use modbus can supply its own protocol class
# derived from this one. Controllers that only speak modbus (Evolution, H-Panel,
# Power Zone, custom) can use the modbus specific members of ModbusBase.
class ProtocolBase(MySupport):

    # -------------------------__init__------------------------------------------
    def __init__(self, config=None):

        super(ProtocolBase, self).__init__()
        self.config = config
        self.InitComplete = False
        self.IsStopping = False
        # packets sent (TxPacketCount) and received (RxPacketCount). The
        # controller sees communication as active while RxPacketCount changes.
        self.RxPacketCount = 0
        self.TxPacketCount = 0
        # delay in seconds between requests, 0 for none
        self.BetweenFrameDelay = 0.0
        # lock to keep a sequence of requests (e.g. a remote command) together
        self.CommAccessLock = threading.RLock()

    # ---------- ProtocolBase::GetCommStats--------------------------------------
    # return a list of dicts with communication stats. Keep "Packet Count", it
    # is read by the Home Assistant add-on (Communication Stats/Packet Count)
    def GetCommStats(self):
        return [
            {"Packet Count": "M: %d, S: %d" % (self.TxPacketCount, self.RxPacketCount)}
        ]

    # ---------- ProtocolBase::ResetCommStats------------------------------------
    def ResetCommStats(self):
        self.RxPacketCount = 0
        self.TxPacketCount = 0

    # ---------- ProtocolBase::GetWatchdogPollTime-------------------------------
    # seconds between the communication watchdog checks (genmon.py ComWatchDog).
    # It must be longer than the slowest request, or a slow but working link
    # looks like no communication between two checks.
    def GetWatchdogPollTime(self):
        return 2.0

    # ------------ProtocolBase::Flush--------------------------------------------
    # discard any data waiting to be read
    def Flush(self):
        pass

    # ------------ProtocolBase::Close--------------------------------------------
    def Close(self):
        pass
