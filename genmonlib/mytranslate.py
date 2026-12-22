#!/usr/bin/env python
# -------------------------------------------------------------------------------
#    FILE: mytranslate.py
# PURPOSE: Texts in the language of the "language" setting (genmon.conf), for the
#          messages an add-on sends. The translations are those of the web
#          interface, static/lang/<language>.json.
#
# -------------------------------------------------------------------------------

import json
import os
import re

from genmonlib.mycommon import MyCommon
from genmonlib.myconfig import MyConfig

LANG_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "static", "lang"
)


# ------------ Translate class --------------------------------------------------
class Translate(MyCommon):
    """The language is read once: genmon and its add-ons are restarted when the
    settings are saved. For English, and for a missing or damaged file, every
    text is returned as it is."""

    # ------------ Translate::init-----------------------------------------------
    def __init__(self, ConfigFilePath=MyCommon.DefaultConfPath, log=None, langdir=LANG_DIR):

        super(Translate, self).__init__()
        self.log = log
        self.Strings = {}
        try:
            config = MyConfig(
                filename=os.path.join(ConfigFilePath, "genmon.conf"),
                section="GenMon",
                log=self.log,
            )
            language = config.ReadValue("language", default="en")
            if language == "en" or not re.match(r"^[A-Za-z][\w-]*$", language):
                return
            with open(os.path.join(langdir, language + ".json"), encoding="utf-8") as f:
                strings = json.load(f)["strings"]
            if not isinstance(strings, dict):
                raise ValueError('"strings" is not an object')
            self.Strings = strings
        except Exception as e1:
            self.LogErrorLine("Error in Translate init: " + str(e1))

    # ------------ Translate::T--------------------------------------------------
    def T(self, text, context=None, **values):
        """text in the set language, like T() in genmon.js: "context|text" is
        looked up first. {name} is filled in from values after translating."""
        key = text.strip()
        translated = self.Strings.get("%s|%s" % (context, key)) if context else None
        if translated is None:
            translated = self.Strings.get(key, text)
        if not isinstance(translated, str):  # plural forms are for genmon.js
            translated = text
        for name, value in values.items():
            translated = translated.replace("{" + name + "}", str(value))
        return translated

    # ------------ Translate::TState---------------------------------------------
    def TState(self, text):
        """A health text of one or more sentences, " Threads are dead.  Not
        receiving data. ", or a list of them with names, "Pi Undervoltage:Has
        occurred. , ...": each name and each sentence is translated on its own."""
        if not self.Strings:
            return text

        def Sentences(part):
            return " ".join(self.T(s) for s in re.split(r"(?<=\.)\s+", part.strip()) if s)

        result = []
        for item in text.split(","):
            name, colon, state = item.partition(":")
            if colon:
                result.append(self.T(name).strip() + ": " + Sentences(state))
            else:
                result.append(Sentences(item))
        return ", ".join(result)
