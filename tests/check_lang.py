#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: check_lang.py
# PURPOSE: Checks the web interface translation files static/lang/<code>.json
#          (loaded by genmon.js, see the "Translation" comment above T()).
#
#          Errors (exit code 1):
#          - the file is not JSON, or not {"strings": {...}};
#          - a translation is not a string or a set of plural forms
#            ({"one": ..., "few": ..., "many": ..., "other": ...}, form names
#            as the browser's Intl.PluralRules gives them), or the plural
#            forms have no "other" (a form left out falls back to it);
#          - a translation uses a {placeholder} that its English key does not
#            have (it would be shown as typed), or leaves out one the key has
#            (the value would not be shown; a plural form may leave out {n}:
#            "one day");
#          - the context of a key ("value|Open") is not one genmon.js uses, so
#            the key is never looked up.
#
#          Stale keys (reported only, so that rewording a label or a tooltip
#          in English never fails the tests; an error with --strict, for
#          running by hand):
#          - a key that is found nowhere in the genmon sources (a short key,
#            one word or a piece of a sentence, only as a whole string): genmon.js and
#            the other scripts, the templates, the data files (controller
#            JSON, tooltips, alarm lists) and the Python code that sends text
#            to the web interface. Such a key was usually renamed or removed in
#            English. A key may be in the file before T() is applied to its
#            text (a later translation step); it is stale only when its text
#            is gone from the sources.
#
#          With --used, a key is reported unless its text reaches T() today:
#          a literal written as T('...') in genmon.js, or text the controllers
#          and the monitor send to the web interface (the Python code without
#          genserv, data/controller, the alarm lists), and the settings labels
#          and tooltips (genservsettings.py, data/tooltips.txt). Keys kept
#          ahead for a later step (buttons and dialogs not yet wrapped in T())
#          are listed this way.
#
#          With --missing, what a language file does not have yet is listed:
#          - the literals given to T() that have no key in it;
#          - the keys another language file has and this one does not. This is
#            how the text the controllers send is found: there is no list of
#            it in English. A key with a context is listed only when the file
#            does not have the plain key either ("value|Open" is needed only
#            where "Open" does not fit), except the units: "unit|V" also
#            switches on the decimal sign of the language.
#          It is a list for translators, never an error.
#
#          Strings genmon builds at run time (readings, dates, composed
#          messages) can not be found this way: Genmon.i18n.debug(true) in the
#          browser console lists the strings a page could not translate.
#
#   USAGE: from the root of the repository:
#              python3 tests/check_lang.py            (all files)
#              python3 tests/check_lang.py ru --strict
#              python3 tests/check_lang.py ru --used
#              python3 tests/check_lang.py es --missing
# -------------------------------------------------------------------------------

import html
import json
import os
import re
import sys

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANG_DIR = os.path.join(REPO_DIR, "static", "lang")
PLURAL_FORMS = {"zero", "one", "two", "few", "many", "other"}
PLACEHOLDER = re.compile(r"\{(\w+)\}")

# Where text shown in the web interface comes from. static/lang and tests are
# left out: a key must not find itself.
SOURCE_DIRS = ["static/js", "templates", "data", "genmonlib", "addon"]
SOURCE_EXT = (".js", ".html", ".json", ".txt", ".csv", ".py")


def source_files(repo_dir=REPO_DIR):
    for name in sorted(os.listdir(repo_dir)):
        if name.endswith(".py") and os.path.isfile(os.path.join(repo_dir, name)):
            yield os.path.join(repo_dir, name)
    for sub in SOURCE_DIRS:
        for root, dirs, files in os.walk(os.path.join(repo_dir, sub)):
            dirs.sort()
            for name in sorted(files):
                if name.endswith(SOURCE_EXT) and not name.endswith(".min.js"):
                    yield os.path.join(root, name)


# Python joins string literals that follow each other ("a long "  "text"), as the
# add-on descriptions in genservsettings.py are written over several lines
PY_JOINED = re.compile(r"(?<!\\)([\"'])[ \t]*\r?\n[ \t]*\1")


def joined_literals(text):
    """The Python source with literals split over lines joined into one."""
    return PY_JOINED.sub("", text)


def read_sources(repo_dir=REPO_DIR):
    parts = []
    for path in source_files(repo_dir):
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        parts.append(text)
        if path.endswith(".py"):
            parts.append(joined_literals(text))
    text = "\n".join(parts)
    return text + "\n" + decoded(text)


# --used: text that reaches T() today. In these files only the literals given
# to T() count: the page scripts, the templates and self.T() in genserv.py.
def t_calls_only(rel):
    return rel.startswith(("static/js/", "templates/")) or rel == "genserv.py"


JS_STRING = r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\""
T_FORMS = r"\{(?:\s*\w+\s*:\s*(?:" + JS_STRING + r")\s*,?)+\s*\}"
T_CALL = re.compile(r"\bTH?\(\s*(" + T_FORMS + "|" + JS_STRING + r")")
T_FORM = re.compile(JS_STRING)


def t_literals(repo_dir=REPO_DIR):
    """The keys of the literals given to T() and TH() in the page scripts, the
    templates and genserv.py, in the order of the sources. Of plural forms the
    key is "other". Comments are left out."""
    keys = {}
    for path in source_files(repo_dir):
        rel = os.path.relpath(path, repo_dir).replace(os.sep, "/")
        if not t_calls_only(rel):
            continue
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        if rel.endswith(".js"):
            text = re.sub(r"^[ \t]*/\*.*?\*/", "", text, flags=re.S | re.M)
        for m in T_CALL.finditer(text):
            literal = m.group(1)
            if literal.startswith("{"):
                other = re.search(r"\bother\s*:\s*(" + JS_STRING + ")", literal)
                if not other:
                    continue
                literal = other.group(1)
            literal = re.sub(r"\\u([0-9a-fA-F]{4})", lambda u: chr(int(u.group(1), 16)), literal[1:-1])
            keys[re.sub(r"\\(.)", r"\1", literal).strip()] = True
    return [k for k in keys if k]


def missing_keys(strings, literals, others):
    """Returns (literals given to T() without a key, keys only other language
    files have) for the strings of one language file."""
    plain = {k.split("|", 1)[-1] for k in strings}
    not_keys = [k for k in literals if k not in plain]
    seen = set(not_keys)
    only_others = []
    for key in others:
        context, _, english = key.rpartition("|")
        if key in strings or key in seen or (context and context != "unit" and english in strings):
            continue
        seen.add(key)
        only_others.append(key)
    return not_keys, only_others


def read_used_sources(repo_dir=REPO_DIR):
    parts = []
    for path in source_files(repo_dir):
        rel = os.path.relpath(path, repo_dir).replace(os.sep, "/")
        if rel.startswith("addon/"):
            continue
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        if t_calls_only(rel):
            # only the literals given to T() or TH(): T('Off'), T({one: '{n} entry', other: '{n} entries'})
            literals = []
            for m in T_CALL.finditer(text):
                literals.extend(s[1:-1] for s in T_FORM.findall(m.group(1)))
            text = "\n".join(literals)
        parts.append(text)
    text = "\n".join(parts)
    return text + "\n" + decoded(text)


def decoded(sources):
    """The sources with HTML entities (&amp; &hellip;) and JS/JSON \\uXXXX
    escapes decoded, so "Loading…" is found where the code has
    "Loading&hellip;" or "Loading\\u2026"."""
    text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), sources)
    return html.unescape(text)


def is_short(text):
    """A key that is easily found inside other text: one word, at most 12
    characters, or one that starts like the middle of a sentence (a small
    letter or a punctuation mark)."""
    return " " not in text or len(text) <= 12 or bool(re.match(r"[a-z.,;:!?)\]-]", text))


# string literals and element texts; each kind is searched on its own, so a
# "title" inside a '...' JS string is found too
WHOLE = [re.compile(r"'((?:\\.|[^'\\\n])*)'"), re.compile(r'"((?:\\.|[^"\\\n])*)"'),
         re.compile(r"`([^`\n]*)`"), re.compile(r">([^<>\n]*)<")]
# "Batt volt Level 1 :", a ComAp alarm: controllerAlarm() in genmon.js looks up
# the name alone
ALARM_NAME = re.compile(r"(\S.*?)\s+(?:Level [12]|Sensor Failure)\s*:")
_whole_cache = {}


def whole_strings(sources):
    """Every whole string in the sources: a string literal, the text of an
    HTML element (>text<), a line, a field of a line split at "," or "=", its quotes removed
    (alarm lists), the text after "=" (tooltips), or the name in a ComAp
    alarm; with the spaces around it removed (padded values)."""
    if id(sources) not in _whole_cache:
        found = set()
        for pattern in WHOLE:
            found.update(s.strip() for s in pattern.findall(sources))
        for line in sources.splitlines():
            found.add(line.strip())
            found.update(f.strip(" \t\"')") for f in re.split(r"[,=]", line))
            if "=" in line:
                found.add(line.split("=", 1)[1].strip())
        found.update([m.group(1) for m in map(ALARM_NAME.fullmatch, found) if m])
        _whole_cache.clear()
        _whole_cache[id(sources)] = (sources, found)
    return _whole_cache[id(sources)][1]


def in_sources(text, sources):
    """True when the English text appears in the sources, as typed or with
    the quotes escaped the way a JS, Python or JSON string literal has them.
    A short text (is_short) must appear as a whole string, not as a part of
    a longer one: "Tue" is not found in "Tuesday", "This will" not in
    'This will <strong>overwrite</strong>...'. sources is what
    read_sources() returns."""
    candidates = {text, text.replace("'", "\\'"), text.replace('"', '\\"')}
    if is_short(text):
        whole = whole_strings(sources)
        return any(c in whole for c in candidates)
    return any(c in sources for c in candidates)


def contexts(repo_dir=REPO_DIR):
    """The whole strings of genmon.js: a context is given to T() as one, or is
    put before a key there ('unit|' + u)."""
    with open(os.path.join(repo_dir, "static", "js", "genmon.js"), encoding="utf-8") as f:
        return {s[1:-1].rstrip("|") for s in re.findall(r"'[a-z][a-z0-9 ]*\|?'", f.read())}


def check_file(path, sources):
    """Returns (errors, stale_keys, number_of_strings) for one language file."""
    errors = []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        return ["not valid JSON: %s" % e], [], 0
    if not isinstance(data, dict) or set(data) != {"strings"} or not isinstance(data["strings"], dict):
        return ['must be {"strings": {...}} and nothing else'], [], 0
    strings = data["strings"]
    stale = []
    known = contexts()
    for key, value in strings.items():
        if "|" in key and key.split("|", 1)[0] not in known:
            errors.append("%r: genmon.js has no context %r" % (key, key.split("|", 1)[0]))
        english = key.split("|", 1)[1] if "|" in key else key
        allowed = set(PLACEHOLDER.findall(english))
        if isinstance(value, str):
            texts = [value]
        elif isinstance(value, dict) and value and set(value) <= PLURAL_FORMS \
                and all(isinstance(v, str) for v in value.values()):
            texts = list(value.values())
            if "n" not in allowed:
                errors.append("%r: plural forms, but the key has no {n}" % key)
            if "other" not in value:
                errors.append("%r: plural forms without \"other\" (the form a missing one falls back to)" % key)
        else:
            errors.append("%r: must be a string or plural forms %s" % (key, sorted(PLURAL_FORMS)))
            continue
        for t in texts:
            extra = set(PLACEHOLDER.findall(t)) - allowed
            if extra:
                errors.append("%r: placeholder %s is not in the key" % (key, ", ".join(sorted(extra))))
            left_out = allowed - set(PLACEHOLDER.findall(t)) - ({"n"} if isinstance(value, dict) else set())
            if left_out:
                errors.append("%r: placeholder %s is left out" % (key, ", ".join(sorted(left_out))))
        if not in_sources(english, sources):
            stale.append(key)
    return errors, stale, len(strings)


def list_missing(files):
    """--missing: prints what each of the files does not have yet."""
    all_strings = {}
    for name in sorted(f for f in os.listdir(LANG_DIR) if f.endswith(".json")):
        with open(os.path.join(LANG_DIR, name), encoding="utf-8") as f:
            all_strings[name] = json.load(f)["strings"]
    literals = t_literals()
    for name in files:
        others = [k for other, strings in all_strings.items() if other != name for k in strings]
        not_keys, only_others = missing_keys(all_strings[name], literals, others)
        print("%s: %d strings, %d given to T() without a key, %d more in other languages"
              % (name, len(all_strings[name]), len(not_keys), len(only_others)))
        for k in not_keys:
            print("  T(): %r" % k)
        for k in only_others:
            print("  other: %r" % k)
    return 0


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")   # a console without UTF-8
    strict = "--strict" in argv
    used = "--used" in argv
    codes = [a for a in argv if not a.startswith("-")]
    if not os.path.isdir(LANG_DIR):
        print("no %s" % LANG_DIR)
        return 0
    files = sorted(f for f in os.listdir(LANG_DIR) if f.endswith(".json"))
    if codes:
        files = [f for f in files if f[:-5] in codes]
    if "--missing" in argv:
        return list_missing(files)
    sources = read_used_sources() if used else read_sources()
    label = "not used" if used else "stale"
    failed = False
    for name in files:
        errors, stale, count = check_file(os.path.join(LANG_DIR, name), sources)
        print("%s: %d strings, %d errors, %d %s" % (name, count, len(errors), len(stale), label))
        for e in errors:
            print("  error: " + e)
        for k in stale:
            print("  %s: %r" % (label, k))
        if errors or (strict and stale):
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
