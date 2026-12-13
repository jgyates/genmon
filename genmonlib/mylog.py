# -------------------------------------------------------------------------------
# PURPOSE: setup logging
#
#  AUTHOR: Jason G Yates
#    DATE: 03-Dec-2016
#
# MODIFICATIONS:
# -------------------------------------------------------------------------------
import logging
import logging.handlers
import os
import shutil


# ---------- MakeLogFolder ------------------------------------------------------
# The log folder of a new install (/var/log/genmon/) does not exist until the
# first start. True if the folder exists or was made (e.g. not without root).
def MakeLogFolder(folder):

    if not folder or os.path.isdir(folder):
        return True
    try:
        os.makedirs(folder, mode=0o755)
        return True
    except OSError:
        return False


# ---------- SetupLogger --------------------------------------------------------
def SetupLogger(logger_name, log_file, level=logging.INFO, stream=False):

    logger = logging.getLogger(logger_name)

    # remove existing logg handlers
    for handler in logger.handlers[:]:  # make a copy of the list
        logger.removeHandler(handler)
        handler.close()     # e.g. the log file it had open

    logger.setLevel(level)

    if log_file != "":
        MakeLogFolder(os.path.dirname(log_file))
        formatter = logging.Formatter("%(asctime)s : %(message)s")
        rotate = logging.handlers.RotatingFileHandler(
            log_file, mode="a", maxBytes=50000, backupCount=5
        )
        rotate.setFormatter(formatter)
        logger.addHandler(rotate)

    if stream:  # print to screen also?
        LOG_FORMAT = "%(message)s"
        streamHandler = logging.StreamHandler()
        formatter = logging.Formatter(LOG_FORMAT)
        streamHandler.setFormatter(formatter)
        # Dont format stream log messages
        logger.addHandler(streamHandler)

    return logging.getLogger(logger_name)


# ---------- Console logs -------------------------------------------------------
# genloader sends the console output (stdout and stderr) of each program it
# starts to <program>_console.log in the log folder, so an error printed before
# the program's own log is set up (e.g. a failed import) is kept. genmon keeps
# the files small (TrimConsoleLog).
CONSOLE_LOG_MAX_BYTES = 256 * 1024


# ---------- ConsoleLogPath -----------------------------------------------------
# genserv.py -> <log_location>/genserv_console.log
def ConsoleLogPath(log_location, program):

    name = os.path.splitext(os.path.basename(program))[0]
    return os.path.join(log_location, name + "_console.log")


# ---------- OpenConsoleLog -----------------------------------------------------
# for a program about to start: the output of its last run is moved to
# <path>.1, and a new file is opened for appending. The caller closes it after
# starting the program (which has its own copy).
def OpenConsoleLog(path):

    if os.path.isfile(path) and os.path.getsize(path) > 0:
        os.replace(path, path + ".1")
    return open(path, "ab")


# ---------- TrimConsoleLog -----------------------------------------------------
# a running program's console log larger than max_bytes is copied to <path>.1
# and emptied. The program writes to it in append mode, so it carries on at the
# start of the file. True if the file was trimmed.
def TrimConsoleLog(path, max_bytes=CONSOLE_LOG_MAX_BYTES):

    try:
        if os.path.getsize(path) <= max_bytes:
            return False
    except OSError:
        return False
    shutil.copyfile(path, path + ".1")
    os.truncate(path, 0)
    return True
