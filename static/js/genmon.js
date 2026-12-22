/* ============================================================
   Genmon v2 — Main Application
   jQuery 4 SPA with dark/light themes, live polling, SVG gauges
   ============================================================ */

;(function($, window, undefined) {
'use strict';

/* ============================================================
   CONFIG
   ============================================================ */
var CFG = {
  baseUrl:      '/cmd/',
  pollMs:       3000,   // gui_status_json
  pagePollMs:   5000,   // page-specific data
  regPollMs:    1000,   // register view
  ajaxTimeout:  4000,
  storageKey:   'genmon_v2',
  version:      '2.0.0',
  csrfToken:    ($('meta[name="csrf-token"]').attr('content') || '')
};

/* State-changing requests need the X-CSRFToken header. Only same-origin
   non-GET requests get it, so it never leaks to other hosts (e.g. GitHub). */
$.ajaxSetup({
  beforeSend: function(xhr, s) {
    if (!s.crossDomain && String(s.type || 'GET').toUpperCase() !== 'GET') {
      xhr.setRequestHeader('X-CSRFToken', CFG.csrfToken);
    }
  }
});

/* ============================================================
   STATE
   ============================================================ */
var S = {
  startInfo:     null,
  currentPage:   null,
  baseStatus:    'READY',
  switchState:   'Auto',
  writeAccess:   false,
  use24Hour:     false,
  connected:     true,
  gauges:        [],
  tileConfig:    [],
  chart:         null,
  regLabels:     null,
  prevRegData:   null,
  regTimestamps: {},
  dirty:         {}   /* pages with unsaved changes, e.g. {settings:true, journal:true} */
};

/* ============================================================
   UTILITIES
   ============================================================ */
var _escEl = document.createElement('div');
function esc(s) {
  if (s == null) return '';
  _escEl.textContent = String(s);
  return _escEl.innerHTML;
}
/** Allow only safe inline HTML tags (br, b, i, em, strong, font with color attr) */
function safeHtml(s) {
  if (s == null) return '';
  /* First escape everything, then selectively un-escape known safe tags */
  var h = esc(s);
  h = h.replace(/&lt;br\s*\/?&gt;/gi, '<br>');
  h = h.replace(/&lt;(\/?(?:b|i|em|strong))&gt;/gi, '<$1>');
  h = h.replace(/&lt;font\s+color=(?:&apos;|&#39;|&quot;|')([a-zA-Z]+)(?:&apos;|&#39;|&quot;|')&gt;/gi, '<span style="color:$1">');
  h = h.replace(/&lt;\/font&gt;/gi, '</span>');
  return h;
}
/* ---- Translation ----
   static/lang/<language>.json holds {"strings": {"English text": "translation"}}.
   The key is the English text, so text without a translation is shown as it
   is, and with the language "en" (the default) T() returns what it is given.
   Translate on output only: put T() around a string where it is written into
   HTML, never around the data. The keys and values genmon sends (status
   values, tile titles, log names) are also identifiers, in this file, in MQTT
   and in Home Assistant, so the data stays in English.
   Context: the same English word may need another translation in another
   place (as a label or as a value: gender, case). T(s, ctx) first looks up
   the key "ctx|s" (e.g. "value|Open"), then "s". The status pages pass
   "label" for the names and "value" for the values they show (kvRow,
   renderJson); a language file adds "value|Open" only where the plain
   "Open" does not fit both.
   A key is a whole sentence or label, never a piece of one: a word or a
   name inside a sentence goes in as {name} (with TH() when it is HTML).
   Spaces around the text are not part of the key: a value a controller pads
   ("Stopped             ") is translated as "Stopped".
   Values: T('Next service in {days} days', {days: 12}) puts the values into
   {name} after translating, so the language file keeps the placeholders and
   may move them: "Обслуживание через {days} дн.".
   Numbers: a text that depends on a count gives its English forms and n:
     T({one: '{n} entry', other: '{n} entries'}, {n: count})
   The key is the "other" form. The language file gives the forms of its own
   language, named as the browser's Intl.PluralRules names them (one, two,
   few, many, other; which ones a language has depends on the language):
     "{n} entries": {"one": "{n} запись", "few": "{n} записи", "many": "{n} записей", "other": "{n} записи"}
   Always give "other": a form the file leaves out falls back to "other". In
   Russian, Ukrainian, Belarusian and Polish "other" is the form for fractions
   ("1,5 записи"), so the fallback is right there. In Czech, Slovak and
   Lithuanian fractions are "many", in Romanian and Slovenian "few": there
   "other" is the wrong form for 1.5, and the file must give that form.
   Missing strings: Genmon.i18n.debug(true) in the browser console records
   every string T() could not translate (in this tab, until debug(false));
   Genmon.i18n.missing() lists them and Genmon.i18n.dump() gives them as a
   language file skeleton. Strings that start with a digit (readings, dates)
   are not recorded. */
var I18N = {};
var I18N_LANG = 'en';
var I18N_MISSING = null;   /* {text: true} while the debug option is on */
var _pluralRules = {};
try { if (window.sessionStorage.getItem('genmon_i18n_debug') === '1') I18N_MISSING = {}; } catch (e) { /* no storage */ }
function _i18nHas(k) { return Object.prototype.hasOwnProperty.call(I18N, k); }
function _i18nKey(s, ctx) {
  if (ctx && _i18nHas(ctx + '|' + s)) return ctx + '|' + s;
  return _i18nHas(s) ? s : null;
}
/** The plural form of n in a language: "one", "few", "many"… */
function pluralForm(lang, n) {
  try {
    if (!_pluralRules[lang]) _pluralRules[lang] = new Intl.PluralRules(lang);
    return _pluralRules[lang].select(n);
  } catch (e) { return n === 1 ? 'one' : 'other'; }   /* no Intl.PluralRules */
}
function _i18nFill(s, values) {
  if (!values) return s;
  return s.replace(/\{(\w+)\}/g, function(m, name) {
    return (Object.prototype.hasOwnProperty.call(values, name) && values[name] != null) ? String(values[name]) : m;
  });
}
function T(s, ctx, values) {
  if (ctx && typeof ctx === 'object') { values = ctx; ctx = null; }
  var forms = null;
  if (s && typeof s === 'object' && typeof s.other === 'string') { forms = s; s = s.other; }
  if (typeof s !== 'string') return s;
  var key = _i18nKey(s, ctx);
  /* some controllers pad their values ("Stopped             "): look up the trimmed text */
  if (key === null && s.trim() !== s && _i18nKey(s.trim(), ctx) !== null) { s = s.trim(); key = _i18nKey(s, ctx); }
  var tr = key !== null ? I18N[key] : null;
  var n = (values && typeof values.n === 'number') ? values.n : null;
  var out = null;
  if (typeof tr === 'string') {
    out = tr;
  } else if (tr && typeof tr === 'object' && n !== null) {
    var f = pluralForm(I18N_LANG, n);
    out = typeof tr[f] === 'string' ? tr[f] : tr.other;
  }
  if (typeof out !== 'string') {
    if (I18N_MISSING && key === null && I18N_LANG !== 'en' && /[A-Za-z]{2}/.test(s) && !/^\s*\d/.test(s)) I18N_MISSING[s] = true;
    out = forms && n !== null && typeof forms[pluralForm('en', n)] === 'string' ? forms[pluralForm('en', n)] : s;
  }
  return _i18nFill(out, values);
}
/** T() for text with markup: the translation is escaped, then each {name}
    is filled with the given HTML (a button name in bold, a file name). */
function TH(s, html) { return _i18nFill(esc(T(s)), html); }
/** A unit of measure ("V", "kW", "Hz"): only its own "unit|" key, never a
    plain key, so a short unit cannot pick up the translation of a word. */
function TU(u) {
  if (typeof u !== 'string') return u;
  var k = 'unit|' + u.trim();
  return _i18nHas(k) ? I18N[k] : u;
}
/** A message from the server. Fixed texts are looked up whole; a text that
    starts with a known prefix ("Error sending test email : <exception>")
    keeps its tail as {error}. */
function serverText(m) {
  if (typeof m !== 'string') return m;
  var pre = [['Error sending test email : ', 'Error sending test email: {error}'],
             ['Error Initializing email: ', 'Error Initializing email: {error}'],
             ['Error getting parameters in email test: ', 'Error getting parameters in email test: {error}'],
             ['Error parsing parameters in email test: ', 'Error parsing parameters in email test: {error}'],
             ['Register data could not be sent: ', 'Register data could not be sent: {error}'],
             ['Log files could not be sent: ', 'Log files could not be sent: {error}'],
             ['Archive contains links or files outside genmon_backup/: ', 'Archive contains links or files outside genmon_backup/: {error}']];
  for (var i = 0; i < pre.length; i++) {
    if (m.indexOf(pre[i][0]) === 0) return T(pre[i][1], {error: m.slice(pre[i][0].length)});
  }
  return T(m);
}
/* ---- Dates and numbers in the page language (Intl) ---- */
/** 12- or 24-hour times: null leaves it to the language; set from the
    "Use 24 Hour Time" setting. */
var I18N_HOUR12 = null;
/** Day before month in dates such as "25/03/2021": the "Alternate Date
    Format" setting, set from gui_status_json AltDateformat. */
var I18N_ALTDATE = false;
/** ISO 8601 local time from the server ("2026-12-17T20:10:46"; the seconds
    may be missing) as numbers, or null. */
function parseISOLocal(s) {
  var m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(s || '');
  if (!m) return null;
  return {y: +m[1], mo: +m[2], d: +m[3], h: +m[4], mi: +m[5], s: m[6] ? +m[6] : 0, hasSeconds: !!m[6]};
}
var _EN_MONTHS = {January: 1, February: 2, March: 3, April: 4, May: 5, June: 6, July: 7,
                  August: 8, September: 9, October: 10, November: 11, December: 12};
/** A date the server sends in English with the month name, so it cannot be
    misread: "Thursday December 17, 2026 20:10:46", "Wednesday July 8, 2020 13:18".
    The numbers, or null for any other text. */
function parseEnglishDate(s) {
  var m = /^\s*(?:[A-Za-z]+,?\s+)?([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*$/.exec(s || '');
  if (!m || !_EN_MONTHS[m[1]]) return null;
  return {y: +m[3], mo: _EN_MONTHS[m[1]], d: +m[2], h: +m[4], mi: +m[5], s: m[6] ? +m[6] : 0, hasSeconds: !!m[6]};
}
/** Date parts in the page language. The parts are the local time of the
    monitor or the generator: they are formatted as UTC, so the time zone of
    the browser changes nothing. null when the browser cannot format. */
function fmtDate(p, opts) {
  var o = {timeZone: 'UTC'};
  for (var k in opts) if (opts.hasOwnProperty(k)) o[k] = opts[k];
  if (o.hour && I18N_HOUR12 !== null) o.hour12 = I18N_HOUR12;
  try {
    return new Intl.DateTimeFormat(I18N_LANG || 'en', o)
      .format(new Date(Date.UTC(p.y, p.mo - 1, p.d, p.h || 0, p.mi || 0, p.s || 0)));
  } catch (e) { return null; }
}
/** A date the controller sends with numbers, "03/25/2021" (month first, or
    day first with the "Alternate Date Format" setting), as numbers, or null.
    A date that does not fit the setting (month 25) is not read. */
function parseNumericDate(s) {
  var m = /^\s*(\d{1,2})\/(\d{1,2})\/(\d{4})\s*$/.exec(s || '');
  if (!m) return null;
  var mo = I18N_ALTDATE ? +m[2] : +m[1], d = I18N_ALTDATE ? +m[1] : +m[2];
  if (mo < 1 || mo > 12 || d < 1 || d > 31) return null;
  return {y: +m[3], mo: mo, d: d};
}
/** A date with numbers in the page language ("25.03.2021"); English and
    anything else stay as they are. */
function fmtDateNum(s) {
  if (!I18N_LANG || I18N_LANG === 'en') return s;
  var p = parseNumericDate(s);
  return (p && fmtDate(p, {year: 'numeric', month: '2-digit', day: '2-digit'})) || s;
}
/** Date and time in full, as in Detailed Status. */
function fmtDateLong(p) {
  var o = {weekday: 'long', year: 'numeric', month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit'};
  if (p.hasSeconds) o.second = '2-digit';
  return fmtDate(p, o);
}
/** A month (1-12) or a weekday (0 = Sunday) name in the page language;
    width "long" or "short". */
function monthName(mo, width) {
  return fmtDate({y: 2001, mo: mo, d: 1}, {month: width || 'long'}) || '';
}
function weekdayName(wd, width) {
  return fmtDate({y: 2001, mo: 1, d: 7 + wd}, {weekday: width || 'long'}) || '';  /* 7 Jan 2001 was a Sunday */
}
/** "AM" or "PM" for an hour (0-23) in the page language. */
function dayPeriod(h) {
  try {
    var parts = new Intl.DateTimeFormat(I18N_LANG || 'en', {hour: 'numeric', hour12: true, timeZone: 'UTC'})
      .formatToParts(new Date(Date.UTC(2001, 0, 1, h)));
    for (var i = 0; i < parts.length; i++) if (parts[i].type === 'dayPeriod') return parts[i].value;
  } catch (e) { /* old browser */ }
  return h >= 12 ? 'PM' : 'AM';
}
/** A decimal number as text ("13.00") in the page language ("13,00"), with
    the same number of decimals and no grouping. Whole numbers ("0012345678"),
    English and other text stay as they are. */
function fmtNum(s) {
  if (!I18N_LANG || I18N_LANG === 'en') return s;
  var m = /^(-?)(\d+)(?:\.(\d+))?$/.exec(s);
  if (!m || !m[3]) return s;
  var dec = m[3] ? m[3].length : 0;
  try {
    return new Intl.NumberFormat(I18N_LANG, {minimumFractionDigits: dec, maximumFractionDigits: dec, useGrouping: false})
      .format(parseFloat(s));
  } catch (e) { return s; }
}
/** The number at the start of a text ("119.84°F") in the page language
    ("119,84°F"); the rest stays as it is. */
function fmtNumIn(s) {
  return String(s).replace(/^-?\d+(?:\.\d+)?/, function(n) { return fmtNum(n); });
}
/** Day and month of a chart date (a browser-local Date) in the page language
    ("19.11"); English keeps the chart's own "11/19". */
function chartDate(d, en) {
  if (!I18N_LANG || I18N_LANG === 'en') return en;
  return fmtDate({y: d.getFullYear(), mo: d.getMonth() + 1, d: d.getDate()}, {day: '2-digit', month: '2-digit'}) || en;
}
/** Date and time of a log line, "07/08/20 13:18:46" or "01-14-2020 13:18:46"
    (month first, or day first with the "Alternate Date Format" setting; a
    two-digit year is 20YY), as numbers, or null. */
function parseLogDate(s) {
  var m = /^\s*(\d{1,2})[\/-](\d{1,2})[\/-](\d{2}|\d{4})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*$/.exec(s || '');
  if (!m) return null;
  var mo = I18N_ALTDATE ? +m[2] : +m[1], d = I18N_ALTDATE ? +m[1] : +m[2], y = +m[3];
  if (y < 100) y += 2000;
  if (mo < 1 || mo > 12 || d < 1 || d > 31) return null;
  return {y: y, mo: mo, d: d, h: +m[4], mi: +m[5], s: m[6] ? +m[6] : 0, hasSeconds: !!m[6]};
}
/** Date and time with numbers in the page language ("08.07.2020, 13:18:46");
    p from parseLogDate() or parseISOLocal(). null when it can not format. */
function fmtDateTimeNum(p) {
  var o = {year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit'};
  if (p.hasSeconds) o.second = '2-digit';
  return fmtDate(p, o);
}
/** A log message in the page language. Messages are looked up whole; an
    Evolution or Power Zone alarm ("Overcrank : Alarm Code: 1100") is the
    alarm name and its code; "Running-Manual" and "Stopped Auto" are looked up
    as "Running - Manual" and "Stopped - Auto". English stays as it is. */
function logMsg(msg) {
  msg = String(msg == null ? '' : msg).trim();
  if (!I18N_LANG || I18N_LANG === 'en' || _i18nHas(msg)) return T(msg);
  var a = /^(.*?)\s*:\s*Alarm Code:?\s*(\d+)$/.exec(msg);
  if (a) {
    var name = T(a[1].trim());
    return a[2] === '0000' ? T('{alarm} — warning', {alarm: name})
                           : T('{alarm} — alarm code {code}', {alarm: name, code: a[2]});
  }
  var r = /^(Running|Stopped)\s*-?\s*(\S.*)$/.exec(msg);
  if (r && _i18nHas(r[1] + ' - ' + r[2])) return T(r[1] + ' - ' + r[2]);
  return controllerAlarm(msg) || T(msg);
}
/** The compound alarm lines of two controllers, or null for any other text and
    when the language file has no sentence for them:
      H-100: "Shutdown BATTERY VOLTS(Low )" - what happened, the input, the limit
      ComAp: "Gen V L1-N Level 2 : confirmed" - the protection, its level, its state
    A name without a translation (ComAp's "Gen V L1-N") stays as the controller
    shows it. The H-100 writes its log itself, so no genmon source has these
    texts; they are listed here for tests/check_lang.py:
      "BATTERY VOLTS", "Throttle Stuck", "O2 SENSOR", "GEN READY TO RUN",
      "READY FOR LOAD", "CRANKING", "IN WARM UP", "TOTAL POWER KW"
    and the H-100 transfer switch labels, put together in generac_HPanel.py:
      "Utility Voltage L1-N", "Utility Voltage L2-N", "Utility Voltage L1-L2"
    and short words check_lang.py does not look for inside a longer text:
      "High", "Low Water", "Start fail", "System error", "Wrong config" */
function controllerAlarm(msg) {
  function fill(text, values) { return _i18nHas(text) ? T(text, values) : null; }
  var h = /^(Shutdown|Warning|Alarm)\s+(\S.*?)\s*\((Low|High)\s*\)$/.exec(msg);
  if (h) {
    var v = {alarm: T(h[2], 'h100'), limit: T(h[3], 'limit')};
    if (h[1] === 'Shutdown') return fill('{alarm} ({limit}) — shutdown', v);
    if (h[1] === 'Warning') return fill('{alarm} ({limit}) — warning', v);
    return fill('{alarm} ({limit}) — alarm', v);
  }
  var c = /^(\S.*?)\s+(?:Level ([12])|Sensor Failure)\s*:\s*(\S.*)$/.exec(msg);
  if (c) {
    var p = {alarm: T(c[1], 'comap'), level: c[2], state: T(c[3], 'alarm state')};
    return c[2] ? fill('{alarm}, level {level}: {state}', p) : fill('{alarm}, sensor failure: {state}', p);
  }
  return null;
}
/** A log line "07/08/20 13:18:46 Overcrank : Alarm Code: 1100" as {time, msg}
    in the page language; time is '' when the line has no date. */
function logEntry(line) {
  line = String(line == null ? '' : line);
  var m = /^\s*(\d{1,2}[\/-]\d{1,2}[\/-]\d{2,4}\s+\d{1,2}:\d{2}:\d{2})\s+(.*)$/.exec(line);
  if (!m) return {time: '', msg: logMsg(line)};
  var p = I18N_LANG && I18N_LANG !== 'en' ? parseLogDate(m[1]) : null;
  return {time: (p && fmtDateTimeNum(p)) || m[1], msg: logMsg(m[2])};
}
/** A line of the outage log, "12-21-2026 14:00:00, Duration: 0:05:02" with an
    optional ", Estimated Fuel: 1.20 gal", in the page language. */
function outageEntry(line) {
  if (!I18N_LANG || I18N_LANG === 'en') return line;
  var m = /^\s*(\d{1,2}-\d{1,2}-\d{4} \d{1,2}:\d{2}:\d{2}), Duration: (.+?)(?:, Estimated Fuel: (.+?))?\s*$/.exec(line || '');
  if (!m) return T(line);
  var p = parseLogDate(m[1]);
  var v = {date: (p && fmtDateTimeNum(p)) || m[1], duration: fmtDuration(m[2])};
  if (m[3]) { v.fuel = TV(m[3]); return T('{date}, Duration: {duration}, Estimated Fuel: {fuel}', v); }
  return T('{date}, Duration: {duration}', v);
}
/** An outage duration, "0:05:02" or "1 day, 2:03:04" (Python's timedelta),
    in the page language. */
function fmtDuration(s) {
  s = String(s == null ? '' : s).trim();
  var m = /^(\d+) days?, (\d+:\d{2}:\d{2})$/.exec(s);
  return m ? T({one: '{n} day, {time}', other: '{n} days, {time}'}, {n: +m[1], time: m[2]}) : s;
}
/** "2026-12-21 14:00:00" (outage status) in the page language. */
function fmtSpaceISO(s) {
  var p = parseISOLocal(String(s).replace(' ', 'T'));
  return (p && fmtDateTimeNum(p)) || s;
}
/** A number with a time unit ("hour", "day") in the page language: "24h",
    "24 ч". Falls back to the English short form in old browsers. */
function fmtUnit(n, unit) {
  try {
    return new Intl.NumberFormat(I18N_LANG || 'en', {style: 'unit', unit: unit, unitDisplay: 'narrow'}).format(n);
  } catch (e) { return n + ({hour: 'h', day: 'd'}[unit] || ' ' + unit); }
}
/** The weather in words, as OpenWeatherMap sends it ("broken clouds"; "Broken
    Clouds" with an older pyowm). genmon passes it on in English: the weather
    icon, MQTT and Home Assistant use that text. The texts OpenWeatherMap has
    (openweathermap.org/weather-conditions), listed for tests/check_lang.py:
      "thunderstorm with light rain", "thunderstorm with rain",
      "thunderstorm with heavy rain", "light thunderstorm", "thunderstorm",
      "heavy thunderstorm", "ragged thunderstorm",
      "thunderstorm with light drizzle", "thunderstorm with drizzle",
      "thunderstorm with heavy drizzle", "light intensity drizzle", "drizzle",
      "heavy intensity drizzle", "light intensity drizzle rain",
      "drizzle rain", "heavy intensity drizzle rain",
      "shower rain and drizzle", "heavy shower rain and drizzle",
      "shower drizzle", "light rain", "moderate rain", "heavy intensity rain",
      "very heavy rain", "extreme rain", "freezing rain",
      "light intensity shower rain", "shower rain",
      "heavy intensity shower rain", "ragged shower rain", "light snow",
      "snow", "heavy snow", "sleet", "light shower sleet", "shower sleet",
      "light rain and snow", "rain and snow", "light shower snow",
      "shower snow", "heavy shower snow", "mist", "smoke", "haze",
      "sand/dust whirls", "fog", "sand", "dust", "volcanic ash", "squalls",
      "tornado", "clear sky", "few clouds", "scattered clouds",
      "broken clouds", "overcast clouds" */
function weatherText(s) {
  if (typeof s !== 'string' || !I18N_LANG || I18N_LANG === 'en') return s;
  var low = s.trim().toLowerCase(), t = T(low, 'weather');
  return t === low ? s : t;
}
/** A value shown to the user. "13.00 V": the number stays, the unit goes
    through TU(). Anything else is looked up with the "value" context. */
function TV(v) {
  if (typeof v !== 'string') return v;
  var m = /^\s*([-+]?\d[\d.,]*)\s*([^\d\s].*?)\s*$/.exec(v);
  if (m && _i18nHas('unit|' + m[2])) return fmtNum(m[1]) + ' ' + TU(m[2]);
  if (I18N_LANG && I18N_LANG !== 'en') {
    var sd = /^\s*(\d+) hrs or (\d{1,2}\/\d{1,2}\/\d{4})\s*$/.exec(v);
    if (sd) return T('{hours} hrs or {date}', {hours: sd[1], date: fmtDateNum(sd[2])});
    if (parseNumericDate(v)) return fmtDateNum(v);
    /* Weather: "NW (315 Degrees), 3.6 mph" */
    var wd = /^([NESW]{1,3}) \((\d+(?:\.\d+)?) Degrees\), (\S+ \S+)$/.exec(v);
    if (wd) return T('{direction} ({degrees} Degrees), {speed}', {direction: T(wd[1], 'wind'), degrees: fmtNum(wd[2]), speed: TV(wd[3])});
    var os = /^System in outage since (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})$/.exec(v);
    if (os) return T('System in outage since {date}', {date: fmtSpaceISO(os[1])});
    var lo = /^Last outage occurred at (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) and lasted (.+)\.$/.exec(v);
    if (lo) return T('Last outage occurred at {date} and lasted {duration}.', {date: fmtSpaceISO(lo[1]), duration: fmtDuration(lo[2])});
    /* Monitor: "Generator Monitor running for 2 days, 3:04:05." */
    var rt = /^(.+?) running for ((?:\d+ days?, )?\d+:\d{2}:\d{2})\.$/.exec(v);
    if (rt) return T('{program} running for {time}.', {program: T(rt[1]), time: fmtDuration(rt[2])});
    /* Monitor: system uptime "1 day, 14:15:15" (Python's timedelta) */
    if (/^\d+ days?, \d+:\d{2}:\d{2}$/.test(v)) return fmtDuration(v);
    /* Monitor: power log size "0.25 MB of 5.00 MB" */
    var mb = /^([\d.]+) MB of ([\d.]+) MB$/.exec(v);
    if (mb) return T('{used} MB of {max} MB', {used: fmtNum(mb[1]), max: fmtNum(mb[2])});
    /* Raspberry Pi throttling: "Has occurred. Undervoltage Detected. " */
    if (/^(?:(?:Has occurred|Throttling Active|ARM frequency capped|Undervoltage Detected)\.\s*)+$/.test(v)) {
      return v.trim().split(/\.\s*/).filter(Boolean).map(function(x) { return T(x + '.'); }).join(' ');
    }
    if (/^\s*\d{1,2}[\/-]\d{1,2}[\/-]\d{2,4}\s+\d{1,2}:\d{2}:\d{2}\s+\S/.test(v)) {
      var le = logEntry(v);
      return le.time + ' ' + le.msg;
    }
  }
  if (I18N_LANG && I18N_LANG !== 'en') {
    var dp = parseEnglishDate(v);
    var ds = dp && fmtDateLong(dp);
    if (ds) return ds;
    var ua = /^UNKNOWN ALARM: (\S+)$/.exec(v);
    if (ua) return T('UNKNOWN ALARM: {code}', {code: ua[1]});
    /* Several states or alarms in one value, "Running, Fuel Relay Open":
       each on its own, when all of them have a translation */
    if (v.indexOf(', ') > 0 && _i18nKey(v.trim(), 'value') === null) {
      var states = v.trim().split(', ');
      if (states.every(function(x) { return _i18nKey(x, 'value') !== null; })) {
        return states.map(function(x) { return T(x, 'value'); }).join(', ');
      }
    }
  }
  return T(v, 'value');
}
/** Console helpers for translators: Genmon.i18n.debug(true), .missing(), .dump(). */
var I18nDebug = {
  debug: function(on) {
    on = on !== false;
    try {
      if (on) window.sessionStorage.setItem('genmon_i18n_debug', '1');
      else window.sessionStorage.removeItem('genmon_i18n_debug');
    } catch (e) { /* no storage: on for this page only */ }
    I18N_MISSING = on ? (I18N_MISSING || {}) : null;
    return on;
  },
  missing: function() { return I18N_MISSING ? Object.keys(I18N_MISSING).sort() : []; },
  dump: function() {
    var o = {};
    this.missing().forEach(function(k) { o[k] = ''; });
    return JSON.stringify({ strings: o }, null, 2);
  }
};
/** Get the translations for the page language (<html lang>, set by genserv).
    English needs none; a missing or damaged file leaves the page in English. */
function loadLang() {
  var el = document.documentElement;
  var lang = el.getAttribute('lang') || 'en';
  I18N_LANG = lang;
  if (lang === 'en' || !/^[A-Za-z0-9_-]+$/.test(lang)) return $.Deferred().resolve().promise();
  return $.ajax({ url: 'lang/' + lang + '.json', data: { v: el.getAttribute('data-lang-ver') || '1' },
                  dataType: 'json', timeout: 10000 })
    .done(function(d) { if (d && d.strings && typeof d.strings === 'object') I18N = d.strings; });
}
/** The name of a language in the page language ("fr": "French", or
    "Французский" on a Russian page), from the browser. The code itself
    where the browser can not name it (an old browser, an unknown code). */
function languageName(code) {
  try {
    var lang = document.documentElement.getAttribute('lang') || 'en';
    var name = new Intl.DisplayNames([lang], { type: 'language' }).of(code);
    if (name && name !== code) return name.charAt(0).toLocaleUpperCase(lang) + name.slice(1);
  } catch (e) { /* no Intl.DisplayNames */ }
  return code;
}
function roundNum(v) {
  var n = parseFloat(v);
  if (isNaN(n)) return v;
  return parseFloat(n.toPrecision(12));
}
function formatVal(v, u) {
  if (v == null || v === '') return '--';
  return esc(fmtNum(String(roundNum(v)))) + (u ? ' <span class="unit">' + esc(TU(u)) + '</span>' : '');
}
function statusKey(bs) {
  if (!bs) return 'ready';
  var m = {
    'ready':'ready','alarm':'alarm','exercising':'exercise',
    'running':'running','running-manual':'running-manual',
    'servicedue':'service','off':'off','manual':'manual'
  };
  return m[String(bs).toLowerCase().replace(/\s+/g,'-')] || 'ready';
}

/* ============================================================
   WiFi signal strength conversion + dial configuration
   ============================================================
   There is NO universal standard for turning a WiFi RSSI (dBm) into a
   "signal quality" percentage. Vendors disagree on what 0% and 100% mean,
   so every dBm<->% mapping is an approximation. We standardise on the linear
   mapping used by Microsoft's Native WiFi API (the wlanSignalQuality field),
   because it is the most widely referenced and what Windows itself reports:

       quality% = 2 * (dBm + 100)   (clamped to 0..100)
       dBm      = quality% / 2 - 100

   i.e.  -50 dBm (or stronger) => 100%,  -100 dBm (or weaker) => 0%,
   and every 0.5 dBm ~= 1%. Example: -75 dBm reads 50%.

   References:
     - Microsoft Native WiFi wlanSignalQuality (WLAN_SIGNAL_QUALITY).
     - https://stackoverflow.com/questions/15797920 (percent<->dBm).

   History / rationale (see github discussion #1504):
     Earlier genmon builds scaled -30 dBm=100% / -90 dBm=0%. That had no cited
     source and made mid-range signals look weaker than users expected
     (a -75 dBm showed 25%). The -50/-100 scale is the de-facto standard, so
     we adopt it here and document it so the choice can be defended later.

   Note: genmon.py reports whatever the WiFi driver supplies — dBm for the
   built-in Raspberry Pi adapter, a percentage for many USB adapters. The tile
   converts between the two so both readouts (and the dial needle) are shown
   consistently regardless of what the driver reports. */
var WifiSignal = {
  DBM_AT_100: -50,   /* dBm at (or above) which quality is 100% */
  DBM_AT_0: -100,    /* dBm at (or below) which quality is 0% */
  dbmToPct: function(dbm) {
    return Math.round(Math.max(0, Math.min(100, 2 * (dbm + 100))));
  },
  pctToDbm: function(pct) {
    return Math.round(pct / 2 - 100);
  },
  /* Scientific dial scale (dBm) with red->green colour zones. The scale runs
     to -30 dBm so strong real-world signals (which sit around -30..-45) still
     move the needle even though anything >= -50 dBm is already 100%. */
  DIAL_MIN: -90,
  DIAL_MAX: -30,
  DIAL_LABELS: [-90, -70, -50, -30],
  DIAL_ZONES: [
    { from: -90, to: -70, color: '#F44336' },  /* poor  */
    { from: -70, to: -60, color: '#FF9800' },  /* fair  */
    { from: -60, to: -30, color: '#4CAF50' }   /* good  */
  ],
  /* Signal quality zone for a given dBm. Boundaries match DIAL_ZONES so the
     header status-bar icon and the tile dial always agree on colour. */
  zoneForDbm: function(dbm) {
    if (dbm >= -60) return 'good';
    if (dbm >= -70) return 'fair';
    return 'poor';
  },
  /* Fan-icon fill level (1..4) using the same dBm boundaries as the zones. */
  barsForDbm: function(dbm) {
    if (dbm >= -50) return 4;
    if (dbm >= -60) return 3;
    if (dbm >= -70) return 2;
    return 1;
  }
};

/* ============================================================
   STORE  (server-backed persistence via genmon.conf ui_prefs)
   ============================================================ */
var Store = {
  _c: {},
  _syncTimer: null,
  _loaded: false,   /* true only after a successful pull — guards against overwriting server data */

  /* Pull prefs from server (synchronous, called once at init) */
  _pull: function() {
    try {
      var raw = $.ajax({url: CFG.baseUrl + 'get_ui_prefs',
        dataType:'text', async:false, timeout:4000}).responseText;
      if (raw && raw.charAt(0) === '{') {
        var d = JSON.parse(raw);
        if (d && typeof d === 'object') {
          if (Object.keys(d).length) this._c = d;
          this._loaded = true;   /* server responded with valid JSON (even if empty) */
        }
      }
    } catch(e) { /* server unavailable — _loaded stays false, writes are blocked */ }
  },

  /* Push prefs to server (debounced 2s, fire-and-forget) */
  _push: function() {
    if (!this._loaded) return;
    var self = this;
    clearTimeout(this._syncTimer);
    this._syncTimer = setTimeout(function() { self._flush(); }, 2000);
  },
  _flush: function() {
    if (!this._loaded) return;   /* never overwrite server data if we failed to load */
    clearTimeout(this._syncTimer);
    try {
      $.ajax({url: CFG.baseUrl + 'set_ui_prefs', method: 'POST',
        data: { set_ui_prefs: JSON.stringify(this._c) },
        dataType:'text', timeout:4000});
    } catch(e) {}
  },

  get: function(k, d) { var v = this._c[k]; return v !== undefined ? v : d; },
  set: function(k, v) { this._c[k] = v; this._push(); },
  /* tile prefs: { order: ['info-switch','battery-voltage',...], hidden: {'cpu-temp':true}, sizes: {'battery-voltage':'lg'} } */
  getDash: function() { return this.get('dash', {}); },
  setDash: function(d) { this.set('dash', d); },
  /* Generate a stable slug from a tile title, e.g. "Battery Voltage" -> "battery-voltage" */
  slugify: function(title) {
    return (title||'').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'tile';
  },
  /* Build the canonical key list from info tiles + gauge tiles + special keys.
     Also migrates any legacy numeric prefs to string keys. */
  buildKeyMap: function(infoTiles, gaugeTiles, specialKeys) {
    var allKeys = [];
    var numToKey = {};  /* legacy numeric index -> string key */
    var keyToGauge = {}; /* string key -> gauge array index */
    /* Info tiles: use their .id */
    for (var i = 0; i < infoTiles.length; i++) {
      var ik = infoTiles[i].id;
      allKeys.push(ik);
      numToKey[i] = ik;
    }
    /* Gauge tiles: slugify title (deduplicate with suffix if needed) */
    /* Skip graph-type tiles (powergraph) — they render as the special chart tile */
    var seen = {};
    for (var g = 0; g < gaugeTiles.length; g++) {
      if ((gaugeTiles[g].type||'').toLowerCase() === 'graph') continue;
      var base = this.slugify(gaugeTiles[g].title || gaugeTiles[g].subtype || ('gauge-' + g));
      var key = base;
      if (seen[key]) { var n = 2; while (seen[key + '-' + n]) n++; key = key + '-' + n; }
      seen[key] = true;
      allKeys.push(key);
      numToKey[infoTiles.length + g] = key;
      keyToGauge[key] = g;
    }
    /* Special keys */
    if (specialKeys) for (var s = 0; s < specialKeys.length; s++) allKeys.push(specialKeys[s]);
    return { allKeys: allKeys, numToKey: numToKey, keyToGauge: keyToGauge };
  },
  /* Migrate legacy numeric prefs inside a dash object to string keys */
  _migrateDash: function(d, numToKey) {
    var dominated = false;
    /* Migrate order array */
    if (Array.isArray(d.order)) {
      for (var i = 0; i < d.order.length; i++) {
        if (typeof d.order[i] === 'number' && numToKey[d.order[i]] !== undefined) {
          d.order[i] = numToKey[d.order[i]];
          dominated = true;
        }
      }
    }
    /* Migrate keyed maps (hidden, sizes, fontSizes, gaugeTypes) */
    var maps = ['hidden', 'sizes', 'fontSizes', 'gaugeTypes'];
    for (var mi = 0; mi < maps.length; mi++) {
      var m = d[maps[mi]];
      if (!m) continue;
      var keys = Object.keys(m);
      for (var ki = 0; ki < keys.length; ki++) {
        var nk = parseInt(keys[ki], 10);
        if (!isNaN(nk) && numToKey[nk] !== undefined) {
          m[numToKey[nk]] = m[keys[ki]];
          delete m[keys[ki]];
          dominated = true;
        }
      }
    }
    return dominated;
  },
  getTileOrder: function(allKeys, numToKey) {
    var d = this.getDash(), o = d.order;
    /* Migrate legacy numeric values if present */
    if (numToKey && this._migrateDash(d, numToKey)) {
      this.setDash(d);
      o = d.order;
    }
    if (!Array.isArray(o) || !o.length) return allKeys.slice();
    /* Rebuild from saved order — filter invalid, append missing */
    var result = [], seen = {};
    for (var k = 0; k < o.length; k++) {
      var key = o[k];
      if (!seen[key] && allKeys.indexOf(key) !== -1) { result.push(key); seen[key] = true; }
    }
    for (var m = 0; m < allKeys.length; m++) {
      if (!seen[allKeys[m]]) result.push(allKeys[m]);
    }
    return result;
  },
  setTileOrder: function(order) { var d = this.getDash(); d.order = order; this.setDash(d); },
  isTileHidden: function(i) { var d = this.getDash(); return d.hidden && d.hidden[i] === true; },
  setTileHidden: function(i, hide) {
    var d = this.getDash();
    if (!d.hidden) d.hidden = {};
    if (hide) d.hidden[i] = true; else delete d.hidden[i];
    this.setDash(d);
  },
  getTileSize: function(i) { var d = this.getDash(); return (d.sizes && d.sizes[i]) || null; },
  setTileSize: function(i, sz) {
    var d = this.getDash();
    if (!d.sizes) d.sizes = {};
    if (sz) d.sizes[i] = sz; else delete d.sizes[i];
    this.setDash(d);
  },
  getTileFontSize: function(i) { var d = this.getDash(); return (d.fontSizes && d.fontSizes[i]) || null; },
  setTileFontSize: function(i, sz) {
    var d = this.getDash();
    if (!d.fontSizes) d.fontSizes = {};
    if (sz) d.fontSizes[i] = sz; else delete d.fontSizes[i];
    this.setDash(d);
  },
  getGaugeType: function(i) { var d = this.getDash(); return (d.gaugeTypes && d.gaugeTypes[i]) || null; },
  setGaugeType: function(i, t) {
    var d = this.getDash();
    if (!d.gaugeTypes) d.gaugeTypes = {};
    if (t) d.gaugeTypes[i] = t; else delete d.gaugeTypes[i];
    this.setDash(d);
  },
  getChartSize: function() { var d = this.getDash(); return d.chartSize || null; },
  setChartSize: function(sz) { var d = this.getDash(); d.chartSize = sz; this.setDash(d); },
  resetDash: function() { this.set('dash', {}); }
};

/* ============================================================
   THEME
   ============================================================ */
var Theme = {
  init: function() { this.apply(Store.get('theme','dark')); },
  toggle: function() {
    this.apply($('html').attr('data-theme') === 'dark' ? 'light' : 'dark');
  },
  apply: function(t) {
    if (!($('html').attr('data-theme').split(/\s+/).includes('system'))) {
      $('html').attr('data-theme', t);
      Store.set('theme', t);
    }

    /* refresh Chart.js colors that can't use CSS var() */
    if (S.chart) {
      var cs = getComputedStyle(document.documentElement);
      var g = cs.getPropertyValue('--chart-grid').trim() || 'rgba(148,163,184,.1)';
      var k = cs.getPropertyValue('--chart-tick').trim() || '#94a3b8';
      var sx = S.chart.options.scales;
      sx.x.grid.color = g; sx.x.ticks.color = k;
      sx.y.grid.color = g; sx.y.ticks.color = k;
      S.chart.update('none');
    }
  }
};

/* ============================================================
   API
   ============================================================ */
var API = {
  _errs: 0,
  get: function(cmd, timeout) {
    return $.ajax({
      url: CFG.baseUrl + cmd, dataType: 'json',
      timeout: timeout || CFG.ajaxTimeout, cache: false
    }).done(function() {
      API._errs = 0;
      if (!S.connected) { S.connected = true; UI.connBadge(); }
    }).fail(function(xhr) {
      API._errs++;
      // Detect auth redirect
      if (xhr.responseText && xhr.responseText.indexOf('<form') >= 0) {
        window.location.href = '/';
        return;
      }
      if (API._errs > 3 && S.connected) { S.connected = false; UI.connBadge(); }
    });
  },
  /* State-changing command: POST /cmd/<cmd> with body <cmd>=<val>.
     For a read only login genserv refuses write commands with a normal
     (HTTP 200) reply of "Read Only Mode" or "Access denied". That is reported
     here and the returned promise is left unresolved, so the caller shows
     neither its success message nor its generic error message. */
  set: function(cmd, val, timeout, dataType) {
    var data = {};
    data[cmd] = (val === undefined || val === null) ? '' : val;
    var d = $.Deferred();
    $.ajax({
      url: CFG.baseUrl + cmd, method: 'POST', data: data,
      dataType: dataType || 'text', timeout: timeout || CFG.ajaxTimeout * 3, cache: false
    }).done(function(resp, status, xhr) {
      if (API._writeDenied(xhr.responseText)) {
        Modal.alert(T('Denied'), T('Write access required.'));
        return;
      }
      d.resolve(resp, status, xhr);
    }).fail(function(xhr, status, err) {
      d.reject(xhr, status, err);
    });
    return d.promise();
  },
  /* true if a /cmd/ reply is genserv refusing a write for a read only login */
  _writeDenied: function(text) {
    var t = String(text || '').trim().replace(/^"+|"+$/g, '');
    return t === 'Read Only Mode' || t === 'Access denied';
  }
};

/* ============================================================
   MODAL
   ============================================================ */
var Modal = {
  _$ov: null,
  _cb: null,
  _prevFocus: null,   /* element to give focus back to when the dialog closes */
  _canClose: true,    /* Escape closes the dialog (not the restart dialog) */
  /** Mark a string as pre-escaped HTML so Modal.show() won't double-escape it */
  html: function(s) { return {_trusted: true, _html: s}; },
  init: function() {
    var self = this;
    this._$ov = $('#modal-overlay');
    /* keyboard: Escape closes, Tab stays inside the dialog */
    this._$ov.on('keydown', function(e) {
      if (e.key === 'Escape' && self._canClose) { e.preventDefault(); self.close(); return; }
      if (e.key !== 'Tab') return;
      var $f = self._$ov.find('button, input, select, textarea, a[href], [tabindex]:not([tabindex="-1"])')
        .filter(':visible:not(:disabled)');
      if (!$f.length) { e.preventDefault(); return; }
      var first = $f[0], last = $f[$f.length - 1];
      if (e.shiftKey && (document.activeElement === first || !$.contains(self._$ov[0], document.activeElement))) {
        e.preventDefault(); last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault(); first.focus();
      }
    });
  },
  /* Remember what had focus (the first dialog only, if one replaces another),
     then move focus into the dialog so screen readers announce it */
  _focusIn: function(sel) {
    if (!this._prevFocus || !document.contains(this._prevFocus)) {
      var el = document.activeElement;
      this._prevFocus = (el && !$.contains(this._$ov[0], el)) ? el : null;
    }
    var $ov = this._$ov;
    setTimeout(function() {
      var $t = $ov.find(sel || '.modal-body').first();
      if ($t.length) $t[0].focus();
    }, 0);
  },
  show: function(title, body, buttons) {
    var bh = '';
    if (buttons) buttons.forEach(function(b) {
      bh += '<button type="button" class="btn ' + (b.cls||'btn-outline') + '" data-action="' +
            esc(b.action||'close') + '">' + esc(b.text) + '</button>';
    });
    this._$ov.html(
      '<div class="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title">' +
      '<div class="modal-header"><span id="modal-title">' + esc(title) + '</span>' +
      '<button type="button" class="modal-close" data-action="close" aria-label="' +
      esc(T('Close {title}', {title: title})) + '">&times;</button></div>' +
      '<div class="modal-body" tabindex="-1">' + (body._trusted ? body._html : esc(body)) + '</div>' +
      (bh ? '<div class="modal-footer">' + bh + '</div>' : '') +
      '</div>'
    ).removeClass('hidden');
    this._canClose = true;
    this._focusIn();
    var self = this;
    this._$ov.find('[data-action]').off('click').on('click', function() {
      var a = $(this).data('action');
      if (a === 'close') self.close();
      else if (self._cb) self._cb(a, self._$ov.find('.modal'));
    });
    return this;
  },
  onAction: function(fn) { this._cb = fn; return this; },
  close: function() {
    this._$ov.addClass('hidden').html('');
    this._cb = null;
    this._canClose = true;
    /* give focus back to the control that opened the dialog */
    var el = this._prevFocus;
    this._prevFocus = null;
    if (el && typeof el.focus === 'function' && document.contains(el)) {
      try { el.focus(); } catch (e) { /* ignore */ }
    }
  },
  alert: function(t, m) {
    this.show(t, Modal.html('<p>' + (m && m._trusted ? m._html : esc(m)) + '</p>'), [{text:T('OK'),cls:'btn-primary',action:'close'}]);
  },
  confirm: function(t, m, fn, cancelFn) {
    this.show(t, Modal.html('<p>' + (m && m._trusted ? m._html : esc(m)) + '</p>'), [
      {text:T('Cancel'),action:'close'}, {text:T('Confirm'),cls:'btn-primary',action:'yes'}
    ]).onAction(function(a) { if (a==='yes') { Modal.close(); if (fn) fn(); } else { if (cancelFn) cancelFn(); } });
  },
  prompt: function(t, label, def, fn) {
    this.show(t, Modal.html(
      '<div class="form-group"><label class="form-label" for="modal-input">' + esc(label) + '</label>' +
      '<input class="form-input" id="modal-input" value="' + esc(def||'') + '"></div>'),
      [{text:T('Cancel'),action:'close'}, {text:T('OK'),cls:'btn-primary',action:'ok'}]
    ).onAction(function(a, $m) {
      if (a==='ok') { var v=$m.find('#modal-input').val(); Modal.close(); if (fn) fn(v); }
    });
    /* the text box gets focus; Enter is OK */
    this._focusIn('#modal-input');
    this._$ov.find('#modal-input').on('keydown', function(e) {
      if (e.key === 'Enter') { e.preventDefault(); Modal._$ov.find('[data-action="ok"]').trigger('click'); }
    });
  },
  /* Restart modal: shows spinner + countdown, polls backend, auto-dismiss */
  restart: function(msg, newUrl, reloadOnAlive) {
    var self = this, secs = 20, timer = null, poller = null, alive = false;
    var redirectMode = !!newUrl;
    /* Detect cross-protocol switch (HTTPS↔HTTP). AJAX polling cannot work
       cross-protocol: mixed-content blocks HTTP polls from an HTTPS page, and
       self-signed certs block HTTPS polls from an HTTP page. In this case we
       skip polling entirely and show a clickable link after a countdown. */
    var crossProto = redirectMode &&
      (new URL(newUrl)).protocol !== location.protocol;
    var body = '<div class="restart-modal">' +
      '<div class="restart-spinner"></div>' +
      '<p class="restart-msg">' + esc(msg || T('Settings saved. Service is restarting\u2026')) + '</p>' +
      (redirectMode
        ? '<p class="restart-countdown">' + T('Redirecting to {url} in {secs}s\u2026', {url: '<b>' + esc(newUrl) + '</b>', secs: '<span id="restart-secs">' + secs + '</span>'}) + '</p>'
        : '<p class="restart-countdown">' + T('Waiting {secs}s for service\u2026', {secs: '<span id="restart-secs">' + secs + '</span>'}) + '</p>') +
      '<div class="restart-bar-track"><div class="restart-bar-fill" id="restart-bar"></div></div>' +
      '</div>';
    this._$ov.html(
      '<div class="modal restart-modal-wrap" role="dialog" aria-modal="true" aria-labelledby="modal-title">' +
      '<div class="modal-header"><span id="modal-title">' + esc(T('Restarting')) + '</span>' +
      '</div>' +
      '<div class="modal-body" tabindex="-1">' + body + '</div></div>'
    ).removeClass('hidden');
    /* disable normal close */
    this._$ov.find('[data-action]').off('click');
    this._cb = null;
    this._canClose = false;
    this._focusIn();
    var total = secs, elapsed = 0, showedFallback = false;
    function tick() {
      elapsed++;
      var rem = total - elapsed;
      $('#restart-secs').text(Math.max(rem, 0));
      var pct = Math.min(elapsed / total * 100, 100);
      $('#restart-bar').css('width', pct + '%');
      if (rem <= 0 && !alive) {
        if (crossProto) {
          /* Cross-protocol: countdown done, show link immediately */
          clearInterval(timer);
          $('.restart-spinner').hide();
          var toHttps = (new URL(newUrl)).protocol === 'https:';
          var hint = toHttps
            ? T('If you see a certificate warning, accept it and import the CA certificate from Settings.')
            : T('Your browser may have cached the old HTTPS redirect. If the link does not work, try an incognito/private window or clear your browser cache.');
          $('.restart-countdown').html(
            '<a href="' + esc(newUrl) + '" style="color:var(--accent);font-weight:600">' +
            esc(T('Click here to open {url}', {url: newUrl})) + '</a><br>' +
            '<span style="font-size:.85em;color:var(--text-muted)">' + esc(hint) + '</span>'
          );
          return;
        }
        if (!showedFallback && !redirectMode) {
          showedFallback = true;
          $('.restart-bar-track').hide();
          $('.restart-countdown').html(
            esc(T('Service is taking longer than expected\u2026')) + '<br><br>' +
            '<button class="btn btn-primary" onclick="location.reload()" ' +
            'style="margin-top:8px">' + esc(T('Reload Now')) + '</button>');
        }
        total += 10;
      }
      if (!redirectMode && elapsed >= 40 && !alive) {
        clearInterval(timer);
        clearInterval(poller);
        location.reload();
      }
    }
    function poll() {
      var target = redirectMode ? newUrl + 'getbase' : CFG.baseUrl + 'getbase';
      $.ajax({ url: target, dataType: 'json', timeout: 3000, cache: false })
        .done(function(d) {
          if (d && d !== 'Closing') {
            alive = true;
            clearInterval(timer);
            clearInterval(poller);
            if (redirectMode) {
              location.href = newUrl;
            } else if (reloadOnAlive) {
              /* Full page reload — needed after software update so the
                 browser picks up new HTML/JS/CSS and the version banner
                 refreshes. */
              location.reload();
            } else {
              self.close();
              S.connected = true; UI.connBadge(); API._errs = 0;
              /* a saved setting may be in start_info (24 hour time):
                 get it again before drawing the page */
              API.get('start_info_json', 10000).done(function(data) {
                if (!data) return;
                S.startInfo = data;
                TimeInput.useStartInfo(data);
              }).always(function() { Pages.render(S.currentPage); });
            }
          }
        })
        .fail(function() {
          if (redirectMode && elapsed >= 30) {
            /* Server not reachable at new URL after extended wait. */
            clearInterval(timer);
            clearInterval(poller);
            $('.restart-spinner').hide();
            $('.restart-countdown').html(
              esc(T('The server is running but your browser cannot reach it at the new address.')) + '<br>' +
              esc(T('This usually means the certificate is not yet trusted.')) + '<br><br>' +
              '<a href="' + esc(newUrl) + '" style="color:var(--accent);font-weight:600">' +
              esc(T('Click here to open {url}', {url: newUrl})) + '</a><br>' +
              '<span style="font-size:.85em;color:var(--text-muted)">' + esc(T('If you see a certificate warning, accept it and import the CA certificate from Settings.')) + '</span>'
            );
          }
          /* Non-redirect fallback is handled by tick() auto-reload at 40s */
        });
    }
    /* Start after 3s grace period (backend needs time to enter restart state) */
    setTimeout(function() {
      timer = setInterval(tick, 1000);
      /* Only poll if same protocol — cross-protocol AJAX is unreliable */
      if (!crossProto) poller = setInterval(poll, 2500);
    }, 3000);
  }
};

/* ============================================================
   ICONS  (inline SVG paths – Feather-style)
   ============================================================ */
var ICONS = {
  status:        '<rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/>',
  maintenance:   '<path d="M14.7 6.3a1 1 0 000 1.4l1.6 1.6a1 1 0 001.4 0l3.77-3.77a6 6 0 01-7.94 7.94l-6.91 6.91a2.12 2.12 0 01-3-3l6.91-6.91a6 6 0 017.94-7.94l-3.76 3.76z"/>',
  outage:        '<path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/>',
  logs:          '<path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/>',
  monitor:       '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
  notifications: '<path d="M18 8A6 6 0 006 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 01-3.46 0"/>',
  journal:       '<path d="M4 19.5A2.5 2.5 0 016.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 014 19.5v-15A2.5 2.5 0 016.5 2z"/>',
  settings:      '<line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/>',
  addons:        '<path d="M20.59 13.41l-7.17 7.17a2 2 0 01-2.83 0L2 12V2h10l8.59 8.59a2 2 0 010 2.82z"/><line x1="7" y1="7" x2="7.01" y2="7"/>',
  about:         '<circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/>',
  registers:     '<rect x="4" y="4" width="16" height="16" rx="2"/><line x1="9" y1="4" x2="9" y2="20"/><line x1="15" y1="4" x2="15" y2="20"/><line x1="4" y1="9" x2="20" y2="9"/><line x1="4" y1="15" x2="20" y2="15"/>',
  advanced:      '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 00.33 1.82l.06.06a2 2 0 01-2.83 2.83l-.06-.06a1.65 1.65 0 00-1.82-.33 1.65 1.65 0 00-1 1.51V21a2 2 0 01-4 0v-.09A1.65 1.65 0 009 19.4a1.65 1.65 0 00-1.82.33l-.06.06a2 2 0 01-2.83-2.83l.06-.06A1.65 1.65 0 004.68 15a1.65 1.65 0 00-1.51-1H3a2 2 0 010-4h.09A1.65 1.65 0 004.6 9a1.65 1.65 0 00-.33-1.82l-.06-.06a2 2 0 012.83-2.83l.06.06A1.65 1.65 0 009 4.68a1.65 1.65 0 001-1.51V3a2 2 0 014 0v.09a1.65 1.65 0 001 1.51 1.65 1.65 0 001.82-.33l.06-.06a2 2 0 012.83 2.83l-.06.06A1.65 1.65 0 0019.4 9a1.65 1.65 0 001.51 1H21a2 2 0 010 4h-.09a1.65 1.65 0 00-1.51 1z"/>',
  /* Extra icons for buttons & settings categories */
  home:          '<path d="M3 9l9-7 9 7v11a2 2 0 01-2 2H5a2 2 0 01-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/>',
  shield:        '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
  lock:          '<rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0110 0v4"/>',
  user:          '<path d="M20 21v-2a4 4 0 00-4-4H8a4 4 0 00-4 4v2"/><circle cx="12" cy="7" r="4"/>',
  wifi:          '<path d="M5 12.55a11 11 0 0114.08 0"/><path d="M1.42 9a16 16 0 0121.16 0"/><path d="M8.53 16.11a6 6 0 016.95 0"/><line x1="12" y1="20" x2="12.01" y2="20"/>',
  cloud:         '<path d="M18 10h-1.26A8 8 0 109 20h9a5 5 0 000-10z"/>',
  cpu:           '<rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><line x1="9" y1="1" x2="9" y2="4"/><line x1="15" y1="1" x2="15" y2="4"/><line x1="9" y1="20" x2="9" y2="23"/><line x1="15" y1="20" x2="15" y2="23"/><line x1="20" y1="9" x2="23" y2="9"/><line x1="20" y1="14" x2="23" y2="14"/><line x1="1" y1="9" x2="4" y2="9"/><line x1="1" y1="14" x2="4" y2="14"/>',
  mail:          '<path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"/><polyline points="22 6 12 13 2 6"/>',
  save:          '<path d="M19 21H5a2 2 0 01-2-2V5a2 2 0 012-2h11l5 5v11a2 2 0 01-2 2z"/><polyline points="17 21 17 13 7 13 7 21"/><polyline points="7 3 7 8 15 8"/>',
  download:      '<path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>',
  upload:        '<path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/>',
  plus:          '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>',
  trash:         '<polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 01-2 2H7a2 2 0 01-2-2V6m3 0V4a2 2 0 012-2h4a2 2 0 012 2v2"/>',
  play:          '<polygon points="5 3 19 12 5 21 5 3"/>',
  stop:          '<rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/>',
  power:         '<path d="M18.36 6.64a9 9 0 11-12.73 0"/><line x1="12" y1="2" x2="12" y2="12"/>',
  refresh:       '<polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 11-2.12-9.36L23 10"/>',
  clock:         '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  check:         '<polyline points="20 6 9 17 4 12"/>',
  search:        '<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>',
  warning:       '<path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
  modbus:        '<rect x="4" y="4" width="16" height="16" rx="2"/><line x1="9" y1="4" x2="9" y2="20"/><line x1="15" y1="4" x2="15" y2="20"/><line x1="4" y1="9" x2="20" y2="9"/><line x1="4" y1="15" x2="20" y2="15"/>',
  zap:           '<path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/>',
  archive:       '<polyline points="21 8 21 21 3 21 3 8"/><rect x="1" y="3" width="22" height="5"/><line x1="10" y1="12" x2="14" y2="12"/>',
  droplet:       '<path d="M12 2.69l5.66 5.66a8 8 0 11-11.31 0z"/>',
  wind:          '<path d="M9.59 4.59A2 2 0 1111 8H2m10.59 11.41A2 2 0 1014 16H2m15.73-8.27A2.5 2.5 0 1119.5 12H2"/>',
  sort:          '<line x1="12" y1="5" x2="12" y2="19"/><polyline points="19 12 12 19 5 12"/>',
  printer:       '<polyline points="6 9 6 2 18 2 18 9"/><path d="M6 18H4a2 2 0 01-2-2v-5a2 2 0 012-2h16a2 2 0 012 2v5a2 2 0 01-2 2h-2"/><rect x="6" y="14" width="12" height="8"/>',
  clipboard:     '<path d="M16 4h2a2 2 0 012 2v14a2 2 0 01-2 2H6a2 2 0 01-2-2V6a2 2 0 012-2h2"/><rect x="8" y="2" width="8" height="4" rx="1" ry="1"/>'
};
function icon(name) {
  return '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' +
    (ICONS[name]||ICONS.about) + '</svg>';
}
/** Small icon for placement inside buttons */
function btnIcon(name, sz) {
  sz = sz || 14;
  return '<svg class="btn-ico" width="'+sz+'" height="'+sz+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' +
    (ICONS[name]||'') + '</svg>';
}
/**
 * Download a CA cert via fetch+blob to bypass Chrome's insecure-origin
 * download restriction.  Falls back to showing the PEM text inline.
 */
function _certDL(url, filename) {
  var st = document.getElementById('cert-dl-status');
  if (st) { st.style.display = 'none'; st.textContent = ''; }
  fetch(url).then(function(r) {
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return r.blob();
  }).then(function(blob) {
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    setTimeout(function(){ URL.revokeObjectURL(a.href); a.remove(); }, 200);
    /* Show post-download hint */
    if (st) {
      st.innerHTML = '<span style="color:var(--green)">' + icon('check') + '</span> ' +
        TH('{file} saved to Downloads. Now double-click it and follow the steps below.',
           {file: '<strong>' + esc(filename) + '</strong>'});
      st.style.display = '';
    }
  })['catch'](function() {
    /* Download blocked — fetch PEM text and show fallback textarea */
    fetch('/download/ca.pem').then(function(r){ return r.text(); }).then(function(pem) {
      var fb = document.getElementById('cert-pem-fallback');
      var ta = document.getElementById('cert-pem-text');
      if (fb && ta) { ta.value = pem; fb.style.display = ''; }
    })['catch'](function(){
      if (st) {
        st.innerHTML = icon('warning') + ' ' + esc(T('Could not download. Make sure the server is running with Local CA mode enabled.'));
        st.style.display = '';
      }
    });
  });
}
window._certDL = _certDL;

/* ============================================================
   NAV
   ============================================================ */
var NAV_ITEMS = [
  { id:'status',        label:'Dashboard',       page:'status',        icon:'status' },
  { id:'maintenance',   label:'Maintenance',     page:'maint',         icon:'maintenance' },
  { id:'outage',        label:'Outage',          page:'outage',        icon:'outage' },
  { id:'logs',          label:'Logs',            page:'logs',          icon:'logs' },
  { id:'monitor',       label:'Monitor',         page:'monitor',       icon:'monitor' },
  { id:'journal',       label:'Service Journal', page:'journal',       icon:'journal' },
  { id:'settings',      label:'Settings',        page:'settings',      icon:'settings' },
  { id:'registers',     label:'Modbus',          page:'registers',     icon:'modbus' },
  { id:'addons',        label:'Add-Ons',         page:'addons',        icon:'addons' },
  { id:'about',         label:'About',           page:'about',         icon:'about' }
];

var Nav = {
  build: function(pages) {
    var showModbus = Store.get('showModbus', true);
    var labels = {status: T('Dashboard'), maintenance: T('Maintenance'), outage: T('Outage'),
      logs: T('Logs'), monitor: T('Monitor'), journal: T('Service Journal'), settings: T('Settings'),
      addons: T('Add-Ons'), about: T('About'), registers: T('Modbus')};
    var h = '';
    NAV_ITEMS.forEach(function(n) {
      if (!pages || pages[n.page] !== false) {
        if (n.id === 'registers' && !showModbus) return;
        h += '<a class="nav-item" href="#' + n.id + '" data-page="' + n.id + '">' +
             icon(n.icon) + '<span>' + esc(labels[n.id] || n.label) + '</span></a>';
      }
    });
    $('#nav-menu').html(h).on('click', '.nav-item', function(e) {
      e.preventDefault();
      Router.go($(this).data('page'));
      Nav.closeMobile();
    });
  },
  setActive: function(id) {
    $('.nav-item').removeClass('active');
    $('.nav-item[data-page="'+id+'"]').addClass('active');
  },
  toggleMobile: function() {
    $('#sidebar').hasClass('open') ? Nav.closeMobile() : Nav.openMobile();
  },
  openMobile: function() {
    $('#sidebar').addClass('open');
    $('#sidebar-overlay').addClass('visible');
  },
  closeMobile: function() {
    $('#sidebar').removeClass('open');
    $('#sidebar-overlay').removeClass('visible');
  }
};

/* ============================================================
   TIME INPUTS
   Browsers show <input type="time"> and "datetime-local" in 12 or 24 hour
   time from the computer's locale, and a page cannot change that. When
   "Use 24 Hour Time" is set, the time is two selects (hour 00-23, minute)
   instead. Values are always "HH:MM" and "YYYY-MM-DDTHH:MM".
   ============================================================ */
var TimeInput = {
  /* the setting comes in start_info_json (read at startup and after a restart) */
  useStartInfo: function(data) {
    S.use24Hour = !!data && (data.use24hourtime === true || data.use24hourtime === 'true');
    I18N_HOUR12 = !S.use24Hour;
  },
  _options: function(count, selected) {
    var h = '';
    for (var i = 0; i < count; i++) {
      var v = String(i).padStart(2, '0');
      h += '<option value="' + v + '"' + (i === selected ? ' selected' : '') + '>' + v + '</option>';
    }
    return h;
  },
  /* a time field with the given id and "HH:MM" value */
  html: function(id, value) {
    value = value || '00:00';
    if (!S.use24Hour)
      return '<input class="form-input" type="time" id="' + id + '" value="' + esc(value) + '">';
    var t = value.split(':');
    return '<div class="time24" id="' + id + '">' +
      '<select class="form-select" id="' + id + '-h" aria-label="' + esc(T('Hour')) + '">' + TimeInput._options(24, parseInt(t[0], 10) || 0) + '</select>' +
      '<span class="time24-sep">:</span>' +
      '<select class="form-select" id="' + id + '-m" aria-label="' + esc(T('Minute')) + '">' + TimeInput._options(60, parseInt(t[1], 10) || 0) + '</select></div>';
  },
  get: function(id) {
    var $el = $('#' + id);
    if ($el.is('input')) return $el.val();
    return $('#' + id + '-h').val() + ':' + $('#' + id + '-m').val();
  },
  set: function(id, value) {
    var $el = $('#' + id);
    if ($el.is('input')) { $el.val(value); return; }
    var t = (value || '00:00').split(':');
    $('#' + id + '-h').val(String(parseInt(t[0], 10) || 0).padStart(2, '0'));
    $('#' + id + '-m').val(String(parseInt(t[1], 10) || 0).padStart(2, '0'));
  }
};

/* a date and time field ("YYYY-MM-DDTHH:MM") with the calendar icon */
var DateTimeInput = {
  html: function(id, value, calIcon) {
    value = value || '';
    if (!S.use24Hour)
      return '<div class="input-icon-wrap">' + calIcon +
        '<input class="form-input input-with-icon" type="datetime-local" id="' + id + '" value="' + esc(value) + '"></div>';
    var dt = value.split('T');
    return '<div class="datetime24"><div class="input-icon-wrap">' + calIcon +
      '<input class="form-input input-with-icon" type="date" id="' + id + '" value="' + esc(dt[0] || '') + '"></div>' +
      TimeInput.html(id + '-t', dt[1] || '00:00') + '</div>';
  },
  get: function(id) {
    var $el = $('#' + id);
    if ($el.attr('type') !== 'date') return $el.val();
    return $el.val() + 'T' + TimeInput.get(id + '-t');
  },
  set: function(id, value) {
    var $el = $('#' + id);
    if ($el.attr('type') !== 'date') { $el.val(value); return; }
    var dt = (value || '').split('T');
    $el.val(dt[0] || '');
    TimeInput.set(id + '-t', dt[1] || '00:00');
  }
};

/* ============================================================
   ROUTER
   ============================================================ */
var Router = {
  _navigate: function(page) {
    /* Cleanup previous page */
    if (S.currentPage === 'status' && Pages.status._clockTimer) {
      clearInterval(Pages.status._clockTimer);
      Pages.status._clockTimer = null;
    }
    delete S.dirty[S.currentPage];
    S.currentPage = page;
    Nav.setActive(page);
    window.location.hash = '#' + page;
    $('#customize-btn').toggle(page === 'status').removeClass('edit-active');
    S.editMode = false;
    Pages.render(page);
    /* page entrance animation */
    var $c = $('#content');
    $c.removeClass('page-enter');
    void $c[0].offsetWidth;          /* reflow to restart animation */
    $c.addClass('page-enter');
    Poll.setPage(page);
  },
  go: function(page) {
    if (S.currentPage === page) return;
    if (S.dirty[S.currentPage]) {
      var prev = S.currentPage;
      Modal.confirm(T('Unsaved Changes'),
        T('You have unsaved changes. Discard them?'),
        function() { delete S.dirty[prev]; Router._navigate(page); },
        function() { /* stay — restore hash */ window.location.hash = '#' + prev; }
      );
      return;
    }
    Router._navigate(page);
  },
  init: function() {
    var h = window.location.hash.replace('#','') || 'status';
    if (h === 'advanced') h = 'settings'; /* advanced merged into settings */
    var valid = NAV_ITEMS.some(function(n){return n.id===h;});
    Router.go(valid ? h : 'status');
    $(window).on('hashchange', function() {
      var p = window.location.hash.replace('#','') || 'status';
      if (p !== S.currentPage) Router.go(p);
    });
  }
};

/* ============================================================
   POLLING
   ============================================================ */
var Poll = {
  _st: null, _pt: null, _rt: null,
  start: function() {
    this.stopAll();
    this._st = setInterval(function(){ Poll.fetchStatus(); }, CFG.pollMs);
    Poll.fetchStatus();
  },
  stopAll: function() {
    clearInterval(this._st); clearInterval(this._pt); clearInterval(this._rt);
    this._st = this._pt = this._rt = null;
  },
  setPage: function(page) {
    clearInterval(this._pt); clearInterval(this._rt);
    this._pt = this._rt = null;
    if (page === 'registers') {
      this._rt = setInterval(function(){ Poll.fetchRegs(); }, CFG.regPollMs);
      Poll.fetchRegs();
    } else if (Pages[page] && Pages[page].cmd) {
      this._pt = setInterval(function(){ Poll.fetchPage(page); }, CFG.pagePollMs);
    }
  },
  fetchStatus: function() {
    API.get('gui_status_json').done(function(d) {
      if (!d) return;
      S.baseStatus    = d.basestatus  || 'READY';
      S.switchState  = d.switchstate || 'Auto';
      S.engineState  = d.enginestate || '';
      S.kwOutput     = d.kwOutput    || '0 kW';
      if (d.RunHours != null) {
        S.runHours = parseFloat(d.RunHours) || 0;
        /* Live-fill journal hours field if it's still at default 0 */
        var $jh = $('#j-hours');
        if ($jh.length && S.runHours && (!$jh.val() || $jh.val() === '0')) {
          $jh.val(S.runHours);
        }
      }
      S.altDateFmt   = !!d.AltDateformat;
      I18N_ALTDATE   = S.altDateFmt;
      S.updateAvailable = !!d.UpdateAvailable;
      if (d.Weather) S.weather = d.Weather;
      UI.statusBadge(S.baseStatus);
      var isoMon = d.DateISO ? parseISOLocal(d.DateISO.MonitorTime) : null;
      $('#monitor-time').text((I18N_LANG !== 'en' && isoMon &&
        fmtDate(isoMon, {year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit'})) ||
        d.MonitorTime || '');
      if (d.DateISO) Pages.status._setClockISO(d.DateISO);
      UI.updatePill();
      /* Fetch canonical base status for consistent color mapping */
      API.get('getbase').done(function(gb) {
        if (gb) S.getBase = String(gb).replace(/"/g, '').trim().toUpperCase();
      });
      /* --- Alert bar: system health + unsent feedback --- */
      if (d.SystemHealth && d.SystemHealth !== 'OK') {
        var hl = /thread|dead|log file/i.test(d.SystemHealth) ? 'error' : 'warn';
        AlertBar.set('health', hl, String(d.SystemHealth).split('.').map(function(p) { return p.trim(); })
          .filter(Boolean).map(function(p) { return T(p + '.'); }).join(' '));
      } else { AlertBar.clear('health'); }
      if (d.UnsentFeedback && d.UnsentFeedback.toLowerCase() === 'true') {
        AlertBar.set('feedback', 'info', T('Unknown values detected. Enable Auto Feedback in Settings to help improve the software.'));
      } else { AlertBar.clear('feedback'); }
      if (d.indicators) UI.indicators(d.indicators);
      else if (d.tiles || d.SystemHealth) {
        /* Fallback: derive indicators from tiles + SystemHealth when
           backend doesn't provide the indicators dict (e.g. upstream genmon) */
        var ind = {};
        if (d.tiles) {
          for (var ti = 0; ti < d.tiles.length; ti++) {
            var tt = d.tiles[ti], sub = (tt.subtype||'').toLowerCase();
            if (sub === 'wifi' && tt.value) {
              ind.wifi = Math.abs(parseFloat(tt.value)) || 0;
            } else if (sub === 'temperature' && /cpu/i.test(tt.title||'') && tt.value) {
              ind.cpuTemp = parseFloat(tt.value) || 0;
              var um = String(tt.text||'').match(/([CF])\s*$/i);
              if (um) ind.cpuTempUnits = um[1].toUpperCase();
            }
          }
        }
        if (d.SystemHealth) ind.health = d.SystemHealth === 'OK' ? 'ok' : 'warn';
        UI.indicators(ind);
      }
      UI.weatherPill();
      if (S.currentPage === 'status') {
        if (d.tiles) Pages._updateGauges(d.tiles);
        Pages.status._updateInfoTiles(d);
        Pages.status._updateWeatherTile();
        /* Auto-show weather tile when data arrives for the first time */
        if (S.weather && S.weather.length && !Store.get('weatherSeen')) {
          Store.set('weatherSeen', true);
          if (!Store.isTileHidden('weather') && !$('[data-tile="weather"]').length) {
            var $wt = $(Pages.status._weatherTileHtml()).hide();
            $wt.appendTo($('#tile-grid'));
            $wt.fadeIn(200);
            Pages.status._updateWeatherTile();
          }
        }
      }
    });
  },
  fetchPage: function(page, initial) {
    var definition = Pages[page];
    if (!definition || !definition.cmd) return;
    var content = document.getElementById('content');
    var heading = content.firstElementChild;
    function isCurrent() {
      return S.currentPage === page && content.firstElementChild === heading;
    }
    API.get(definition.cmd).done(function(d) {
      if (d && isCurrent() && definition.update) definition.update(d);
    }).fail(function() {
      if (initial && isCurrent() && definition.loadError) definition.loadError();
    });
  },
  fetchRegs: function() {
    API.get('registers_json').done(function(d) {
      if (d && S.currentPage === 'registers') Pages.registers.update(d);
    });
  }
};

/* ============================================================
   ALERT BAR  — non-blocking system warnings
   ============================================================ */
var AlertBar = {
  _alerts: {},
  _LEVELS: {info:0, warn:1, error:2},
  _ICONS: {
    info:  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>',
    warn:  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
    error: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg>'
  },
  set: function(src, level, msg) {
    this._alerts[src] = {level: level, msg: msg};
    this._render();
  },
  clear: function(src) {
    if (this._alerts[src]) { delete this._alerts[src]; this._render(); }
  },
  _render: function() {
    var $bar = $('#alert-bar');
    if (!$bar.length) return;
    var keys = Object.keys(this._alerts);
    if (!keys.length) {
      $bar.removeClass('active alert-bar-info alert-bar-warn alert-bar-error');
      return;
    }
    var self = this, top = 'info', msgs = [];
    keys.forEach(function(k) {
      var a = self._alerts[k];
      if (self._LEVELS[a.level] > self._LEVELS[top]) top = a.level;
      msgs.push(a.msg);
    });
    $bar.removeClass('alert-bar-info alert-bar-warn alert-bar-error')
        .addClass('active alert-bar-' + top)
        .html(this._ICONS[top] + '<span>' + msgs.join(' &mdash; ') + '</span>');
  }
};

/* ============================================================
   UI HELPERS
   ============================================================ */
var UI = {
  statusBadge: function(st) {
    $('#status-badge').attr('data-status', statusKey(st));
    $('#status-text').text(T(st, 'value'));
  },
  connBadge: function() {
    var $f = $('#footer-connection');
    var $bar = $f.closest('.footer');
    if (S.connected) {
      $f.removeClass('error').text('\u2713 ' + T('Connected'));
      $bar.removeClass('footer-disconnected');
      AlertBar.clear('conn');
    } else {
      $f.addClass('error').text('\u2717 ' + T('Disconnected'));
      $bar.addClass('footer-disconnected');
      AlertBar.set('conn', 'error', T('Lost connection to server'));
    }
  },

  /** One accessible key/value row (definition term + description). */
  kvRow: function(key, val, valCls) {
    return '<div class="kv-row">' +
      '<dt class="kv-key">' + esc(T(key, 'label')) + '</dt>' +
      '<dd class="kv-val' + (valCls || '') + '">' +
      esc(val != null && val !== '' ? (key === 'Conditions' ? weatherText(val) : TV(val)) : '--') + '</dd></div>';
  },
  /** Wrap kv rows in a single definition list so AT separates labels from values. */
  kvDl: function(rowsHtml) {
    return rowsHtml ? '<dl class="status-dl">' + rowsHtml + '</dl>' : '';
  },

  /** Recursively render nested JSON as collapsible KV sections.
   *  Uses headings + expandable buttons for sections, <dl> for key/value
   *  rows, and <ul> for plain lists — so AT can navigate without run-on text. */
  renderJson: function(data, depth) {
    if (data == null || typeof data !== 'object') return '<span>' + esc(String(data)) + '</span>';
    depth = depth || 0;
    /* Detailed Status is h2; nested sections start at h3 */
    var hl = Math.min(3 + depth, 6);
    var h = '';
    if (Array.isArray(data)) {
      var hasObj = false;
      for (var ai = 0; ai < data.length; ai++) {
        if (data[ai] && typeof data[ai] === 'object') { hasObj = true; break; }
      }
      if (!hasObj) {
        h += '<ul class="status-list" role="list">';
        for (var i = 0; i < data.length; i++) {
          h += '<li class="kv-row" role="listitem"><span class="kv-val">' +
            esc(data[i] != null ? T(data[i], 'value') : '') + '</span></li>';
        }
        return h + '</ul>';
      }
      for (i = 0; i < data.length; i++) {
        var item = data[i];
        if (item && typeof item === 'object') {
          h += UI.renderJson(item, depth);
        } else {
          h += '<div class="kv-row"><span class="kv-val">' + esc(item != null ? T(item, 'value') : '') + '</span></div>';
        }
      }
      return h;
    }
    var pending = '';
    function flushScalars() {
      if (!pending) return;
      h += '<dl class="status-dl">' + pending + '</dl>';
      pending = '';
    }
    for (var key in data) {
      if (!data.hasOwnProperty(key)) continue;
      var v = data[key];
      if (v && typeof v === 'object') {
        flushScalars();
        h += '<div class="status-section">' +
          '<h' + hl + ' class="status-section-hdr">' +
          '<button type="button" class="status-section-title open" aria-expanded="true">' +
          esc(T(key, 'label')) + '</button></h' + hl + '>' +
          '<div class="status-kv">' +
          UI.renderJson(v, depth + 1) + '</div></div>';
      } else {
        pending += '<div class="kv-row">' +
          '<dt class="kv-key">' + esc(T(key, 'label')) + '</dt>' +
          '<dd class="kv-val">' + esc(v != null ? TV(v) : '') + '</dd></div>';
      }
    }
    flushScalars();
    return h;
  },

  /** Build a form field from settings definition array
   *  def = [type, label, sort, currentValue, tooltip, options/regex] */
  /* "disable" keys that should display as positive "Enable" toggles.
     Checked = feature enabled; the saved config value is inverted. */
  _invertLabel: function(name) {
    /* a function, so that T() runs once the language is loaded;
       returns [English label, translated label] */
    return {
      disableweather: ['Enable Weather', T('Enable Weather')],
      disablesmtp: ['Enable Outbound Email (SMTP)', T('Enable Outbound Email (SMTP)')],
      disableimap: ['Enable Inbound Email Commands (IMAP)', T('Enable Inbound Email Commands (IMAP)')]
    }[name];
  },

  /* Labels and tooltips come from genservsettings.py and data/tooltips.txt and
     are shown translated. The search box matches the translated label and the
     English one. */
  formField: function(name, def, value) {
    var type = def[0], label = T(def[1]), tip = T(def[4]||'');
    var searchText = function(shown, en) { return (shown + (shown !== en ? ' ' + en : '')).toLowerCase(); };
    var search = searchText(label, def[1]);
    var invert = UI._invertLabel(name);
    if (type === 'boolean') {
      var checked = (value===true||value==='true'||value===1);
      if (invert) { checked = !checked; label = invert[1]; search = searchText(invert[1], invert[0]); }
      return '<div class="form-group setting-field" data-label="'+esc(search)+'">' +
        '<div class="setting-toggle-row">' +
        '<label class="toggle"><input type="checkbox" id="f_'+esc(name)+'" name="'+esc(name)+'"' +
        (invert ? ' data-invert="1"' : '') +
        (checked ? ' checked' : '') + '><span class="toggle-slider"></span></label>' +
        '<label class="setting-toggle-label" for="f_'+esc(name)+'">' + esc(label) + '</label></div>' +
        (tip ? '<div class="form-hint">' + esc(tip) + '</div>' : '') + '</div>';
    }
    var h = '<div class="form-group setting-field" data-label="'+esc(search)+'">' +
      '<label class="form-label" for="f_'+esc(name)+'">' + esc(label) + '</label>';
    if (type === 'list' && def[5]) {
      var opts = String(def[5]).split(',');
      h += '<select class="form-select" id="f_'+esc(name)+'" name="'+esc(name)+'">';
      opts.forEach(function(o){ o=o.trim();
        h += '<option value="'+esc(o)+'"'+(String(value)===o?' selected':'')+'>'+
          esc(name === 'language' ? languageName(o) : T(o, 'value'))+'</option>';
      });
      h += '</select>';
    } else if (type === 'password') {
      var pwBounds = def[5] ? ' data-bounds="'+esc(def[5])+'"' : '';
      h += '<div class="pw-wrap"><input class="form-input" type="password" id="f_'+esc(name)+'" name="'+esc(name)+'" value="'+esc(value)+'"'+pwBounds+'>' +
        '<button type="button" class="pw-toggle" tabindex="-1" title="' + esc(T('Show/hide')) + '">' +
        '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg></button></div>';
    } else if (type === 'readonly') {
      h += '<div class="ro-wrap" style="display:flex;align-items:center;gap:6px">' +
        '<input class="form-input" type="text" id="f_'+esc(name)+'" value="'+esc(value)+'" readonly ' +
        'style="background:#e9ecef;border-color:#ced4da;opacity:.85;cursor:default;user-select:all;color:#495057;flex:1">' +
        '<button type="button" class="btn btn-sm" style="white-space:nowrap;padding:2px 8px;font-size:12px" ' +
        'data-copied="' + esc(T('Copied!')) + '" data-copy="' + esc(T('Copy')) + '" ' +
        'onclick="var i=this.previousElementSibling;i.select();document.execCommand(\'copy\');this.textContent=this.dataset.copied;var b=this;setTimeout(function(){b.textContent=b.dataset.copy;},1500)" ' +
        'title="' + esc(T('Copy to clipboard')) + '">' + esc(T('Copy')) + '</button></div>';
    } else if (type === 'int') {
      var intBounds = def[5] ? ' data-bounds="'+esc(def[5])+'"' : '';
      h += '<input class="form-input" type="number" id="f_'+esc(name)+'" name="'+esc(name)+'" value="'+esc(value)+'"'+intBounds+'>';
    } else {
      var txtBounds = def[5] ? ' data-bounds="'+esc(def[5])+'"' : '';
      h += '<input class="form-input" type="text" id="f_'+esc(name)+'" name="'+esc(name)+'" value="'+esc(value)+'"'+txtBounds+'>';
    }
    if (tip) h += '<div class="form-hint">' + esc(tip) + '</div>';
    h += '</div>';
    return h;
  },

  /* ---- Bounds validation (non-blocking, advisory only) ---- */
  _VALIDATORS: {
    required:  function(v)      { return v.trim().length > 0 ? '' : T('Required'); },
    digits:    function(v)      { return v===''||/^\d+$/.test(v) ? '' : T('Must be digits only'); },
    number:    function(v)      { return v===''||!isNaN(Number(v)) ? '' : T('Must be a number'); },
    integer:   function(v)      { return v===''||/^-?\d+$/.test(v) ? '' : T('Must be a whole number'); },
    range:     function(v,a,b)  { var n=Number(v); return v===''||(!isNaN(n)&&n>=a&&n<=b) ? '' : T('Must be between {min} and {max}', {min: a, max: b}); },
    min:       function(v,n)    { return v===''||v.length>=n ? '' : T({one: 'At least {n} character', other: 'At least {n} characters'}, {n: n}); },
    max:       function(v,n)    { return v===''||v.length<=n ? '' : T({one: 'At most {n} character', other: 'At most {n} characters'}, {n: n}); },
    minmax:    function(v,a,b)  { return v===''||(v.length>=a&&v.length<=b) ? '' : T({one: 'Must be {min}\u2013{n} character', other: 'Must be {min}\u2013{n} characters'}, {min: a, n: b}); },
    email:     function(v)      { return v===''||/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v) ? '' : T('Invalid email address'); },
    IPAddress: function(v)      { return v===''||/^(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d?)$/.test(v) ? '' : T('Invalid IP address'); },
    InternetAddress: function(v){ return v===''||/^[a-zA-Z0-9]([a-zA-Z0-9\-\.]*[a-zA-Z0-9])?(\.[a-zA-Z]{2,})?$/.test(v)||UI._VALIDATORS.IPAddress(v)==='' ? '' : T('Invalid address'); },
    HTTPAddress:     function(v){ return v===''||/^https?:\/\/.+/.test(v) ? '' : T('Must be an http(s) URL'); },
    UnixFile:   function(v)     { return v===''||/^\/[^\0]+$/.test(v) ? '' : T('Must be a Unix file path'); },
    UnixDir:    function(v)     { return v===''||/^\/[^\0]+\/$/.test(v) ? '' : T('Must be a Unix directory path'); },
    UnixDevice: function(v)     { return v===''||/^\/dev\/[^\0]+$/.test(v) ? '' : T('Must be a /dev/ device path'); },
    InternationalPhone: function(v){ return v===''||/^\+?[\d\s\-().]{7,20}$/.test(v) ? '' : T('Invalid phone number'); },
    username:  function(v)      { return v===''||/^[a-zA-Z0-9_\-@.]{3,50}$/.test(v) ? '' : T('Invalid username'); }
  },
  /** Parse a bounds string like "required digits range:0:27" into callable checks */
  parseBounds: function(boundsStr) {
    if (!boundsStr) return null;
    var rules = [], parts = boundsStr.split(/\s+/);
    for (var i = 0; i < parts.length; i++) {
      var p = parts[i], segs = p.split(':'), name = segs[0];
      if (UI._VALIDATORS[name]) {
        var args = segs.slice(1).map(Number);
        rules.push({ name: name, args: args });
      }
    }
    return rules.length ? rules : null;
  },
  /** Validate a value against parsed rules. Returns first error message or '' */
  validateBounds: function(value, rules) {
    if (!rules) return '';
    for (var i = 0; i < rules.length; i++) {
      var r = rules[i], fn = UI._VALIDATORS[r.name];
      if (fn) {
        var msg = fn.apply(null, [value].concat(r.args));
        if (msg) return msg;
      }
    }
    return '';
  },
  /** Live-validate an input with [data-bounds]. Adds/removes .field-invalid + hint. */
  _checkField: function(el) {
    var $el = $(el), bounds = $el.attr('data-bounds');
    if (!bounds) return;
    var rules = UI.parseBounds(bounds);
    var msg = UI.validateBounds($el.val(), rules);
    var $grp = $el.closest('.form-group, .adn-param-row');
    $grp.find('.field-error-hint').remove();
    if (msg) {
      $el.addClass('field-invalid');
      $el.after('<div class="field-error-hint">' + esc(msg) + '</div>');
    } else {
      $el.removeClass('field-invalid');
    }
  },
  /** Bind live validation on all [data-bounds] inputs inside a container */
  bindBoundsValidation: function($container) {
    $container.off('input.bounds change.bounds').on('input.bounds change.bounds', '[data-bounds]', function() {
      UI._checkField(this);
    });
  },

  /** Put focus back on an element that was re-rendered (no-op if it is gone) */
  refocus: function($el) {
    if ($el && $el.length) $el[0].focus({preventScroll: true});
  },

  /** Collect form values from a container into key=val&key=val string (raw, not encoded) */
  collectForm: function(sel) {
    var parts = [];
    $(sel).find('[name]').each(function() {
      var $e = $(this), n = $e.attr('name');
      /* Radio groups share a name; only the checked one carries the value */
      if ($e.is(':radio') && !$e.is(':checked')) return;
      var v = $e.is(':checkbox') ? ($e.is(':checked')?'true':'false') : $e.val();
      /* Invert "disable" keys back: UI shows Enable (checked=on) but config key is disable */
      if ($e.is(':checkbox') && $e.attr('data-invert') === '1') {
        v = (v === 'true') ? 'false' : 'true';
      }
      parts.push(encodeURIComponent(n) + '=' + encodeURIComponent(v));
    });
    return parts.join('&');
  },

  /** Bind section-title click toggle globally inside $container */
  bindSectionToggles: function($c) {
    $c.off('click.sect', '.status-section-title').on('click.sect', '.status-section-title', function() {
      var $btn = $(this);
      var open = !$btn.hasClass('open');
      $btn.toggleClass('open', open).attr('aria-expanded', open ? 'true' : 'false');
      $btn.closest('.status-section').children('.status-kv').slideToggle(200);
    });
  },

  /** Save which sections are open inside $container */
  saveOpenSections: function($c) {
    var open = {};
    $c.find('.status-section-title').each(function() {
      open[$(this).text().trim()] = $(this).hasClass('open');
    });
    return open;
  },

  /** Restore open/closed state after re-render */
  restoreOpenSections: function($c, map) {
    if (!map) return;
    $c.find('.status-section-title').each(function() {
      var key = $(this).text().trim();
      if (key in map) {
        var isOpen = !!map[key];
        $(this).toggleClass('open', isOpen).attr('aria-expanded', isOpen ? 'true' : 'false');
        $(this).closest('.status-section').children('.status-kv').toggle(isOpen);
      }
    });
  },

  /** Re-render a JSON panel preserving open/closed section state */
  refreshJsonPanel: function($p, data) {
    var saved = UI.saveOpenSections($p);
    $p.html(UI.renderJson(data));
    UI.restoreOpenSections($p, saved);
    UI.bindSectionToggles($p);
  },

  /* ---- Header status-bar indicators (Android-style) ---- */
  indicators: function(ind) {
    var parts = [];

    /* WiFi signal strength (dBm, positive number means -N dBm) */
    if (ind.wifi) {
      var dbm = ind.wifi;  /* e.g. 42 means -42 dBm */
      var wPct = WifiSignal.dbmToPct(-dbm);
      var bars = WifiSignal.barsForDbm(-dbm);
      var zone = WifiSignal.zoneForDbm(-dbm);
      var wc = zone === 'good' ? 'ind-ok' : zone === 'fair' ? 'ind-warn' : 'ind-bad';
      parts.push(
        '<div class="hdr-ind '+wc+'" title="'+esc(T('WiFi: {dbm} dBm ({pct}%)', {dbm: -dbm, pct: wPct}))+'">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">' +
        /* Fan-shaped wifi arcs — dim the ones above the signal level */
        '<path d="M1.42 9a16.02 16.02 0 0121.16 0"' + (bars < 4 ? ' class="ind-dim"' : '') + '/>' +
        '<path d="M5 12.55a11 11 0 0114 0"' + (bars < 3 ? ' class="ind-dim"' : '') + '/>' +
        '<path d="M8.53 16.11a6 6 0 016.95 0"' + (bars < 2 ? ' class="ind-dim"' : '') + '/>' +
        '<circle cx="12" cy="20" r="1" fill="currentColor" stroke="none"/>' +
        '</svg><span class="ind-val">'+wPct+'%</span></div>');
    }

    /* CPU temperature */
    if (ind.cpuTemp) {
      var t = ind.cpuTemp;
      /* Derive thresholds and units from the CPU tile's config if available */
      var warnAt = 80, badAt = 85, zonesFound = false;
      var tUnit = (ind.cpuTempUnits || '').toUpperCase();
      if (S.tileConfig) {
        for (var ci = 0; ci < S.tileConfig.length; ci++) {
          var ct = S.tileConfig[ci];
          if (ct && (ct.subtype||'').toLowerCase() === 'temperature' &&
              /cpu/i.test(ct.title||'')) {
            var cu = String(ct.units||'').match(/[CF]/i);
            if (cu) tUnit = cu[0].toUpperCase();
            if (ct.colorzones && ct.colorzones.length >= 2) {
              /* zones: [GREEN 0-nominal, YELLOW nominal-mid, RED mid-max] */
              warnAt = ct.colorzones[0].max;
              badAt = ct.colorzones[1].max;
              zonesFound = true;
            }
            break;
          }
        }
      }
      /* Fallback thresholds are Celsius, so swap in Fahrenheit equivalents */
      if (!zonesFound && tUnit === 'F') { warnAt = 176; badAt = 185; }
      var tDeg = '\u00B0' + tUnit;
      var tc = t < warnAt ? 'ind-ok' : t < badAt ? 'ind-warn' : 'ind-bad';
      parts.push(
        '<div class="hdr-ind '+tc+'" title="'+esc(T('CPU: {temp}', {temp: fmtNumIn(t) + tDeg}))+'">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">' +
        '<path d="M14 14.76V3.5a2.5 2.5 0 00-5 0v11.26a4.5 4.5 0 105 0z"/>' +
        '<circle cx="11.5" cy="17.5" r="2" fill="currentColor" stroke="none" opacity=".5"/>' +
        '</svg><span class="ind-val">'+esc(fmtNumIn(t))+tDeg+'</span></div>');
    }

    /* Packets per second */
    if (ind.pps != null) {
      var pps = ind.pps;
      var crc = ind.crcPct || 0;
      var pc = (pps > 0 && crc < 0.01) ? 'ind-ok' : (pps > 0 && crc < 0.05) ? 'ind-warn' : pps === 0 ? 'ind-warn' : 'ind-bad';
      parts.push(
        '<div class="hdr-ind '+pc+'" title="'+esc(T('Comm: {pps} pkt/s, CRC errors: {crc}%', {pps: pps, crc: (crc*100).toFixed(1)}))+'">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">' +
        '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>' +
        '</svg><span class="ind-val">'+pps+'</span></div>');
    }

    /* System health */
    if (ind.health) {
      var hc = ind.health === 'ok' ? 'ind-ok' : 'ind-bad';
      parts.push(
        '<button type="button" class="hdr-ind '+hc+' hdr-ind-health" title="'+esc(T('System: {state}', {state: T(ind.health, 'value')}))+'"' +
        ' aria-label="'+esc(T('System health: {state}. Open Monitor', {state: T(ind.health, 'value')}))+'">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">' +
        (ind.health === 'ok'
          ? '<path d="M22 11.08V12a10 10 0 11-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/>'
          : '<circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>') +
        '</svg></button>');
    }

    /* The indicators are rebuilt on every poll: keep keyboard focus on the health button */
    var hadFocus = $(document.activeElement).hasClass('hdr-ind-health');
    $('#indicators').html(parts.join(''));
    if (hadFocus) UI.refocus($('#indicators .hdr-ind-health'));
    $('#indicators').off('click.health').on('click.health', '.hdr-ind-health', function(){ Router.go('monitor'); });
  },

  /* ---- Software Update pill in header ---- */
  updatePill: function() {
    var $pill = $('#update-pill');
    if (!S.updateAvailable) {
      if ($pill.length) $pill.remove();
      return;
    }
    if ($pill.length) return; /* already shown */
    var html = '<button class="hdr-update-pill" id="update-pill" title="' + esc(T('A software update is available')) + '">' +
      '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>' +
      '<span class="update-pill-text">' + esc(T('Update Available')) + '</span></button>';
    var $badge = $('#status-badge');
    if ($badge.length) $badge.before(html);
    else $('#indicators').after(html);
    $('#update-pill').on('click', function() { Router.go('about'); });
  },

  /* ---- Weather pill in header ---- */
  weatherPill: function() {
    var $pill = $('#weather-pill');
    var w = S.weather;
    if (!w || !w.length) {
      if ($pill.length) $pill.remove();
      return;
    }
    /* Parse weather array into flat map */
    var m = {};
    for (var i = 0; i < w.length; i++) {
      var obj = w[i];
      for (var k in obj) { if (obj.hasOwnProperty(k)) m[k] = obj[k]; }
    }
    var temp = m['Current Temperature'] || '';
    var cond = m['Conditions'] || '';
    if (!temp) { if ($pill.length) $pill.remove(); return; }
    var ico = Pages.status._weatherConditionIcon(cond);
    var html = '<div class="hdr-ind hdr-weather-pill" id="weather-pill" title="' + esc(cond ? weatherText(cond) : T('Weather')) + '">' +
      '<span class="weather-pill-icon">' + ico + '</span>' +
      '<span class="weather-pill-temp">' + esc(fmtNumIn(temp)) + '</span></div>';
    if ($pill.length) {
      $pill.replaceWith(html);
    } else {
      /* Insert before the status badge */
      var $badge = $('#status-badge');
      if ($badge.length) $badge.before(html);
      else $('#indicators').append(html);
    }
  }
};

/* ============================================================
   W E L C O M E   T O U R
   ============================================================ */
var Tour = {
  _step: 0,
  /* a function, so that T() runs once the language is loaded */
  _steps: function() {
    var b = function(s) { return '<b>' + esc(s) + '</b>'; };
    return [
      { title: T('Welcome to Genmon!'),
        body: esc(T('This dashboard gives you a live overview of your generator. Let\u2019s take a quick look at how to make it yours.')),
        target: null },
      { title: T('Customize your dashboard'),
        body: TH('Click the {edit} button (pencil icon) in the header to enter edit mode. Once in edit mode you can:', {edit: b(T('Edit'))}) +
              '<ul style="margin:.5em 0 0 1.2em;padding:0;font-size:.9em">' +
              '<li>' + TH('{drag} tiles to reorder them', {drag: b(T('Drag & drop'))}) + '</li>' +
              '<li>' + TH('{resize} tiles (small / medium / large)', {resize: b(T('Resize'))}) + '</li>' +
              '<li>' + TH('{look} \u2013 pick a different gauge style per tile', {look: b(T('Change the look'))}) + '</li>' +
              '<li>' + TH('{hide} any tile you don\u2019t need (\u00d7 button)', {hide: b(T('Hide'))}) + '</li></ul>',
        target: '#customize-btn' },
      { title: T('Detailed Status'),
        body: TH('Below the tiles you\u2019ll find a collapsible {panel} panel with all generator data. Click its header to expand it.', {panel: b(T('Detailed Status'))}),
        target: '#status-panel-hdr' },
      { title: T('Detail View mode'),
        body: TH('Prefer raw data over gauges? Open the {panel} panel (pencil icon) and toggle {option} to auto-expand the status panel and hide the tile grid. This preference is saved.',
                 {panel: b(T('Edit Dashboard')), option: b(T('Disable graphical Dashboard'))}),
        target: '#customize-btn' }
    ];
  },

  start: function() {
    this._step = 0;
    this._render();
  },

  _render: function() {
    var steps = this._steps();
    var s = steps[this._step];
    /* Remove previous */
    $('.tour-overlay, .tour-spotlight, .tour-tooltip').remove();

    /* Backdrop */
    var $ov = $('<div class="tour-overlay"></div>');
    $('body').append($ov);

    /* Spotlight + tooltip */
    var pos = null;
    if (s.target) {
      var $t = $(s.target);
      if ($t.length && $t.is(':visible')) {
        var r = $t[0].getBoundingClientRect();
        pos = { top: r.top, left: r.left, width: r.width, height: r.height };
        var $sp = $('<div class="tour-spotlight"></div>').css({
          top: pos.top - 6, left: pos.left - 6,
          width: pos.width + 12, height: pos.height + 12
        });
        $('body').append($sp);
      }
    }

    /* Tooltip */
    var isLast = this._step >= steps.length - 1;
    var $tt = $('<div class="tour-tooltip">' +
      '<div class="tour-title">' + esc(s.title) + '</div>' +
      '<div class="tour-body">' + s.body + '</div>' +
      '<div class="tour-footer">' +
        '<span class="tour-counter">' + (this._step+1) + ' / ' + steps.length + '</span>' +
        '<div class="tour-btns">' +
          '<button class="btn btn-sm btn-outline tour-skip">' + esc(T('Skip')) + '</button>' +
          '<button class="btn btn-sm btn-primary tour-next">' + esc(isLast ? T('Done') : T('Next')) + '</button>' +
        '</div>' +
      '</div></div>');

    $('body').append($tt);

    /* Position tooltip near target  */
    if (pos) {
      var ttW = $tt.outerWidth(), ttH = $tt.outerHeight();
      var wW = $(window).width(), wH = $(window).height();
      var tTop = pos.top + pos.height + 14;
      var above = false;
      if (tTop + ttH > wH - 10) { tTop = pos.top - ttH - 14; above = true; }
      /* Clamp so tooltip never goes off-screen */
      if (tTop + ttH > wH - 10) tTop = wH - ttH - 10;
      if (tTop < 10) tTop = 10;
      var tLeft = pos.left + pos.width / 2 - ttW / 2;
      if (tLeft < 10) tLeft = 10;
      if (tLeft + ttW > wW - 10) tLeft = wW - ttW - 10;
      $tt.css({ top: tTop, left: tLeft });
      /* Arrow pointing at target */
      var arrowLeft = pos.left + pos.width / 2 - tLeft;
      arrowLeft = Math.max(16, Math.min(arrowLeft, ttW - 16));
      var $arrow = $('<div class="tour-arrow"></div>').css('left', arrowLeft + 'px');
      if (above) $arrow.addClass('tour-arrow-down');
      $tt.prepend($arrow);
    } else {
      $tt.css({ top: '50%', left: '50%', transform: 'translate(-50%,-50%)' });
    }

    /* Button handlers */
    var self = this;
    $tt.find('.tour-skip').on('click', function() { self._finish(); });
    $tt.find('.tour-next').on('click', function() {
      if (isLast) { self._finish(); }
      else { self._step++; self._render(); }
    });
    $ov.on('click', function() { self._finish(); });
  },

  _finish: function() {
    $('.tour-overlay, .tour-spotlight, .tour-tooltip').remove();
    Store.set('tourSeen', true);
  }
};

/* ============================================================
   P A G E S
   ============================================================ */
var Pages = {
  render: function(page) {
    var $c = $('#content');
    if (Pages[page] && Pages[page].render) {
      Pages[page].render($c);
      $c.scrollTop(0);
      Poll.fetchPage(page, true);
    } else {
      $c.html('<div class="text-muted text-center mt-2">' + esc(T('Page not found.')) + '</div>');
    }
  },

  /** Titles of a tiles array, used to see if the gauge list changed */
  _tileSig: function(tiles) {
    var t = [];
    for (var i = 0; i < (tiles||[]).length; i++) t.push(tiles[i].title || '');
    return t.join('|');
  },

  /** The gauge list can change while the page is open (genmon restarted after
      an update or a settings change, or an add on started sending data). When
      the tiles from the status poll no longer match the ones the dashboard was
      built with, fetch start_info again and rebuild the dashboard.
      Returns true while that fetch is running (skip updating the old gauges). */
  _checkTileChange: function(tiles) {
    if (S._tileRefetching) return true;
    if (!S.tileConfig || S.editMode) return false;
    var sig = Pages._tileSig(tiles);
    if (sig === Pages._tileSig(S.tileConfig)) return false;
    /* only once per new tile list, so a list that never matches cannot
       cause a fetch on every poll */
    if (S._tileRefetchSig === sig) return false;
    S._tileRefetchSig = sig;
    S._tileRefetching = true;
    API.get('start_info_json', 10000).done(function(data) {
      if (!data || !data.tiles) return;
      S.startInfo = data;
      if (S.currentPage === 'status' && !S.editMode) Pages.render('status');
    }).always(function() { S._tileRefetching = false; });
    return true;
  },

  /** Update gauge values from gui_status_json tiles array */
  _updateGauges: function(tiles) {
    if (Pages._checkTileChange(tiles)) return;
    S._lastGaugeTiles = tiles;
    var self = Pages.status;
    var km = S.keyMap;
    if (!km) return;
    for (var i = 0; i < tiles.length; i++) {
      /* Convert gauge index i to its string key */
      var iLen = S.infoTileCount != null ? S.infoTileCount : self.INFO_TILES.length;
      var key = km.numToKey[iLen + i];
      if (!key) continue;
      var sub = (tiles[i].subtype||'').toLowerCase();
      var fixed = self._FIXED_GAUGES[sub];

      if (fixed === 'thermo') {
        self._updateThermo(key, tiles[i]);
        continue;
      }
      if (fixed === 'wifibar') {
        self._updateWifi(key, i, tiles[i]);
        continue;
      }

      var g = S.gauges[i];
      if (g) {
        g.set(tiles[i].value);
        var lbl = tiles[i].text ||
          (roundNum(tiles[i].value) + (S.tileConfig[i] ? ' ' + (S.tileConfig[i].units||'') : ''));
        g.setLabel(TV(lbl));
      }
      var $tv = $('#tile-val-'+key);
      if ($tv.length) {
        var tu = S.tileConfig[i] ? S.tileConfig[i].units : '';
        $tv.html(formatVal(tiles[i].value, tu));
      }
    }
  },

  /* ========== STATUS / DASHBOARD ========== */
  status: {
    cmd: 'status_json',
    _dragSrc: null,
    /* Virtual info tiles prepended before gauge tiles */
    /* Gauge type choices: 'radial' (default dial), 'arc' (half-donut), 'hbar' (horizontal bar), 'fuel' (tank) */
    /* 'thermo' (thermometer) and 'wifibar' (signal bars) are fixed types that cannot be changed */
    GAUGE_TYPES: ['radial','arc','hbar'],
    GAUGE_TYPE_LABELS: {radial:'\u25D4', arc:'\u25E0', hbar:'\u2501'},
    /* Fixed (non-user-changeable) gauge types keyed by tile subtype */
    _FIXED_GAUGES: { cpu:'thermo', temperature:'thermo', wifi:'wifibar', wifipercent:'wifibar' },
    /* Default gauge type per tile title keyword */
    _defaultGaugeType: function(title, subtype) {
      var fixed = Pages.status._FIXED_GAUGES[subtype];
      if (fixed) return fixed;
      var t = (title||'').toLowerCase();
      if (/fuel/i.test(t)) return 'fuel';
      if (/current/i.test(t)) return 'hbar';
      if (/power/i.test(t) && !/graph/i.test(t)) return 'arc';
      if (/battery/i.test(t)) return 'radial';
      if (/rpm/i.test(t)) return 'radial';
      if (/frequency|freq/i.test(t)) return 'arc';
      if (/voltage|volt/i.test(t)) return 'hbar';
      return 'radial';
    },
    INFO_TILES: [
      {id:'info-switch',  title:'Switch State',  field:'switchstate', icon:'maintenance',
       subs: [{label:'Base Status', field:'basestatus'},
              {label:'Engine', field:'enginestate'}, {label:'Health', field:'SystemHealth'}]},
      {id:'info-engine',  title:'Engine State',  field:'enginestate', icon:'status',
       subs: [{label:'RPM', field:'RPM'}, {label:'Frequency', field:'Frequency'},
              {label:'Battery', field:'BatteryVoltage'}, {label:'Run Hours', field:'RunHours'}]},
      {id:'info-power',   title:'Power Output',  field:'kwOutput',    icon:'monitor', needsPower:true,
       subs: [{label:'Output', field:'OutputVoltage'},
              {label:'Frequency', field:'Frequency'}, {label:'RPM', field:'RPM'}]},
      {id:'info-line',    title:'Line Status',   field:'UtilityVoltage', icon:'power', needsOutage:true,
       subs: [{label:'Max', field:'UtilityMaxVoltage'}, {label:'Min', field:'UtilityMinVoltage'},
              {label:'Threshold', field:'UtilityThresholdVoltage'}]},
      {id:'info-logs',    title:'Recent Logs',   field:'_logs', icon:'logs', isLogs:true}
    ],
    TILE_SIZES: ['sm','md','lg'],
    FONT_SIZES: ['sm','md','lg'],
    render: function($c) {
      var info = S.startInfo, tiles = info.tiles || [];
      var pg = info.pages || {};
      var infoTiles = Pages.status.INFO_TILES.filter(function(t) {
        if (t.isLogs && pg.logs === false) return false;
        if (t.needsOutage && pg.outage === false) return false;
        if (t.needsPower && !info.PowerGraph) return false;
        return true;
      });
      S.tileConfig = tiles;
      S.gauges = [];
      S.editMode = false;
      S.infoTileCount = infoTiles.length;
      /* Extract chart title from the first powergraph tile */
      S.chartTitle = null;
      for (var ct = 0; ct < tiles.length; ct++) {
        if ((tiles[ct].type||'').toLowerCase() === 'graph') { S.chartTitle = tiles[ct].title; break; }
      }

      /* Special (non-gauge) tiles that participate in ordering */
      var specialKeys = ['overview'];
      if (info.PowerGraph && window.Chart) specialKeys.push('chart');
      specialKeys.push('clock');
      specialKeys.push('weather');
      /* Temperature chart tiles — one per sensor, hidden by default */
      S.sensors = info.Sensors || [];
      for (var ts = 0; ts < S.sensors.length; ts++) {
        var tcKey = 'tempchart-' + Store.slugify(S.sensors[ts]);
        specialKeys.push(tcKey);
        if (!Store.get('tempChartsInit')) Store.setTileHidden(tcKey, true);
      }
      if (S.sensors.length && !Store.get('tempChartsInit')) Store.set('tempChartsInit', true);
      S.specialKeys = specialKeys;

      /* Overview tile is hidden by default until user explicitly shows it */
      if (!Store.get('overviewShown')) Store.setTileHidden('overview', true);

      /* Build string-key map for all tiles */
      var km = Store.buildKeyMap(infoTiles, tiles, specialKeys);
      S.keyMap = km;  /* { allKeys, numToKey, keyToGauge } */

      var order = Store.getTileOrder(km.allKeys, km.numToKey);
      var detailView = !!Store.get('detailView');
      var alwaysDetail = !!Store.get('alwaysDetail');
      var h = '<div class="dash-header">' +
        '<h1 class="page-title">' + icon('status') + ' ' + esc(T('Dashboard')) + '</h1>' +
        '</div>';

      var self = Pages.status;

      /* --- Tile grid --- */
      h += '<div id="tile-grid" class="tile-grid" role="list" aria-label="' + esc(T('Dashboard tiles')) + '">';
      for (var oi = 0; oi < order.length; oi++) {
        var key = order[oi];
        if (Store.isTileHidden(key)) continue;
        if (key === 'overview') {
          h += self._overviewTileHtml();
        } else if (key === 'chart') {
          h += self._chartTileHtml();
        } else if (key.indexOf('tempchart-') === 0) {
          var tcSensor = null;
          for (var tci = 0; tci < S.sensors.length; tci++) {
            if ('tempchart-' + Store.slugify(S.sensors[tci]) === key) { tcSensor = S.sensors[tci]; break; }
          }
          if (tcSensor) h += self._tempChartTileHtml(tcSensor);
        } else if (key === 'clock') {
          h += self._clockTileHtml();
        } else if (key === 'weather') {
          /* Auto-hide weather tile when no weather data has ever been received */
          if (!S.weather && !Store.get('weatherSeen')) continue;
          h += self._weatherTileHtml();
        } else if (km.keyToGauge[key] !== undefined) {
          var gi = km.keyToGauge[key];
          var t = tiles[gi];
          if (!t) continue;
          h += self._tileHtml(key, gi, t);
        } else {
          /* Info tile — find by id */
          var infoIdx = -1;
          for (var ii = 0; ii < infoTiles.length; ii++) { if (infoTiles[ii].id === key) { infoIdx = ii; break; } }
          if (infoIdx >= 0) h += self._infoTileHtml(key, infoTiles[infoIdx]);
        }
      }

      h += '</div>'; // tile-grid

      /* --- Hidden tile drawer (shown in edit mode) --- */
      h += '<div id="tile-drawer" class="tile-drawer" style="display:none">' +
        '<div class="view-mode-label edit-detail-toggle" id="view-mode-toggle" title="' + esc(T('Switch to a text-only status view')) + '">' +
        '<label class="toggle"><input type="checkbox" id="detail-view-cb"' + (detailView ? ' checked' : '') + '>' +
        '<span class="toggle-slider"></span></label>' +
        '<span>' + esc(T('Disable graphical Dashboard')) + '</span></div>' +
        '<div class="view-mode-label edit-detail-toggle" id="always-detail-toggle" title="' + esc(T('Keep the Detailed Status section always visible')) + '">' +
        '<label class="toggle"><input type="checkbox" id="always-detail-cb"' + (alwaysDetail ? ' checked' : '') + '>' +
        '<span class="toggle-slider"></span></label>' +
        '<span>' + esc(T('Always Show Detailed Status')) + '</span></div>' +
        '<div class="tile-drawer-header">' + icon('status') +
        ' <span>' + esc(T('Hidden Tiles')) + '</span>' +
        '<button class="btn btn-sm btn-outline" id="dash-reset">'+btnIcon('refresh')+' '+esc(T('Reset Layout'))+'</button></div>' +
        '<div id="tile-drawer-list" class="tile-drawer-list"></div></div>';

      /* --- Status text (collapsible, auto-expanded in detail view) --- */
      h += '<div class="card status-panel-card mt-2">' +
        '<h2 class="card-header status-panel-toggle" id="status-panel-hdr" style="cursor:pointer;user-select:none"' +
        ' role="button" tabindex="0" aria-expanded="' + (detailView || alwaysDetail ? 'true' : 'false') + '" aria-controls="status-panel">' +
        icon('logs') + ' <span>' + esc(T('Detailed Status')) + '</span>' +
        '<svg class="status-chevron" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false" style="margin-left:auto;transition:transform .2s"><polyline points="6 9 12 15 18 9"/></svg>' +
        '</h2>' +
        '<div id="status-panel" class="status-panel" role="region" aria-labelledby="status-panel-hdr" style="display:' + (detailView || alwaysDetail ? 'block' : 'none') + '">' +
        '<div class="text-muted text-center">' + esc(T('Loading status\u2026')) + '</div></div></div>';

      $c.html(h);

      /* Init gauges */
      for (var goi = 0; goi < order.length; goi++) {
        var gKey = order[goi];
        if (Store.isTileHidden(gKey)) continue;
        var gi2 = km.keyToGauge[gKey];
        if (gi2 !== undefined) {
          self._initGauge(gKey, gi2, tiles[gi2]);
        }
      }

      /* Init power chart */
      if (info.PowerGraph && window.Chart && !Store.isTileHidden('chart')) {
        self._initChart();
        self._fetchChartData();
      }

      /* Init temperature charts */
      if (window.Chart && S.sensors.length) {
        for (var tci2 = 0; tci2 < S.sensors.length; tci2++) {
          var tcKey2 = 'tempchart-' + Store.slugify(S.sensors[tci2]);
          if (!Store.isTileHidden(tcKey2)) {
            self._initTempChart(S.sensors[tci2]);
            self._fetchTempChartData(S.sensors[tci2]);
          }
        }
      }

      /* Init clock */
      if (!Store.isTileHidden('clock')) self._initClock();

      /* Init weather tile data */
      if (S.weather) {
        Store.set('weatherSeen', true);
        if (!Store.isTileHidden('weather')) self._updateWeatherTile();
      }

      /* Fetch outage data for Line Status tile (one-shot) */
      if (pg.outage !== false) self._fetchOutageSubs();

      /* --- Event bindings --- */

      /* Apply detail view mode */
      if (detailView) {
        $('#tile-grid').hide();
        $('#status-panel-hdr').find('.status-chevron').css('transform', 'rotate(180deg)');
      } else if (alwaysDetail) {
        $('#status-panel-hdr').find('.status-chevron').css('transform', 'rotate(180deg)');
      }

      /* Detail view toggle */
      $('#detail-view-cb').on('change', function() {
        var on = $(this).is(':checked');
        Store.set('detailView', on);
        if (on) {
          $('#tile-grid').slideUp(250);
          $('#status-panel').slideDown(250);
          $('#status-panel-hdr').attr('aria-expanded', 'true')
            .find('.status-chevron').css('transform', 'rotate(180deg)');
          /* Auto-enable Always Show Detailed Status */
          if (!$('#always-detail-cb').is(':checked')) {
            $('#always-detail-cb').prop('checked', true).trigger('change');
          }
        } else {
          $('#tile-grid').slideDown(250);
          if (!$('#always-detail-cb').is(':checked')) {
            $('#status-panel').slideUp(200);
            $('#status-panel-hdr').attr('aria-expanded', 'false')
              .find('.status-chevron').css('transform', '');
          }
        }
      });

      /* Always show detailed status toggle */
      $('#always-detail-cb').on('change', function() {
        var on = $(this).is(':checked');
        Store.set('alwaysDetail', on);
        if (on) {
          $('#status-panel').slideDown(250);
          $('#status-panel-hdr').attr('aria-expanded', 'true')
            .find('.status-chevron').css('transform', 'rotate(180deg)');
        } else if (!$('#detail-view-cb').is(':checked')) {
          $('#status-panel').slideUp(200);
          $('#status-panel-hdr').attr('aria-expanded', 'false')
            .find('.status-chevron').css('transform', '');
        }
      });

      /* Status panel toggle */
      $('#status-panel-hdr').on('click', function() {
        var $body = $('#status-panel');
        var open = $body.is(':visible');
        $body.slideToggle(200);
        $(this).attr('aria-expanded', open ? 'false' : 'true');
        $(this).find('.status-chevron').css('transform', open ? '' : 'rotate(180deg)');
      }).on('keydown', function(e) {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          $(this).trigger('click');
        }
      });

      /* Clock mode toggle */
      $c.on('click', '.clock-mode-btn', function() {
        var mode = $(this).data('cmode');
        Store.set('clockMode', mode);
        $(this).siblings('.clock-mode-btn').removeClass('active');
        $(this).addClass('active');
        $('#clock-face').empty();
        self._renderClock();
      });

      /* Edit/customize toggle */
      $('#customize-btn').off('click').on('click', function() {
        S.editMode = !S.editMode;
        $(this).toggleClass('edit-active', S.editMode);
        var $g = $('#tile-grid');
        $g.toggleClass('editing', S.editMode);
        $g.find('.tile').attr('draggable', S.editMode ? 'true' : 'false');
        $g.find('.tile-edit-controls').toggle(S.editMode);
        /* Edit chrome is aria-hidden while browsing; expose it only in edit mode */
        $g.find('.tile-hide-btn, .tile-drag-handle, .tile-edit-controls')
          .attr('aria-hidden', S.editMode ? 'false' : 'true');
        $g.find('.tile-hide-btn, .tile-edit-controls button')
          .attr('tabindex', S.editMode ? '0' : '-1');
        if (S.editMode) {
          self._buildDrawer();
          $('#tile-drawer').slideDown(200);
        } else {
          $('#tile-drawer').slideUp(200);
        }
      });

      /* Hide tile (X button) */
      $c.on('click', '.tile-hide-btn', function(e) {
        e.stopPropagation();
        var key = $(this).closest('.tile').data('tile');
        if (key === undefined || key === null) return;
        Store.setTileHidden(key, true);
        $(this).closest('.tile').fadeOut(200, function() {
          $(this).remove();
          self._buildDrawer();
        });
      });

      /* Tile size controls */
      $c.on('click', '.tile-size-btn', function(e) {
        e.stopPropagation();
        var $tile = $(this).closest('.tile');
        if ($tile.hasClass('tile-overview')) return; /* handled by ov-span-btn */
        var key = $tile.data('tile');
        var dir = $(this).data('dir');
        var gtype = $tile.attr('data-gtype');
        /* Arc gauge: cap at lg (2 columns) */
        var maxSize = (gtype === 'arc') ? 'lg' : null;
        var sizes = Pages.status.TILE_SIZES;
        var cur = $tile.data('size') || 'md';
        var ci = sizes.indexOf(cur);
        var maxIdx = maxSize ? sizes.indexOf(maxSize) : sizes.length - 1;
        var ni = dir === 'up' ? Math.min(ci+1, maxIdx) : Math.max(ci-1, 0);
        var ns = sizes[ni];
        $tile.data('size', ns)
          .removeClass('tile-sm tile-md tile-lg')
          .addClass('tile-' + ns);
        Store.setTileSize(key, ns === 'md' ? null : ns);
        /* Re-init gauge to pick up new size */
        var gi3 = km.keyToGauge[key];
        if (gi3 !== undefined && tiles[gi3]) {
          self._initGauge(key, gi3, tiles[gi3]);
          API.get('gui_status_json').done(function(d) {
            if (d && d.tiles) Pages._updateGauges(d.tiles);
          });
        }
      });

      /* Font size controls (info / text tiles) */
      $c.on('click', '.tile-font-btn', function(e) {
        e.stopPropagation();
        var $tile = $(this).closest('.tile');
        if ($tile.hasClass('tile-overview')) return; /* handled by ov-font-btn / ov-reverse-btn */
        var key = $tile.data('tile');
        var dir = $(this).data('dir');
        var sizes = Pages.status.FONT_SIZES;
        var cur = $tile.data('fontsize') || 'md';
        var ci = sizes.indexOf(cur);
        var ni = dir === 'up' ? Math.min(ci+1, sizes.length-1) : Math.max(ci-1, 0);
        var ns = sizes[ni];
        $tile.data('fontsize', ns)
          .removeClass('tile-font-sm tile-font-md tile-font-lg')
          .addClass('tile-font-' + ns);
        Store.setTileFontSize(key, ns === 'md' ? null : ns);
      });

      /* Overview tile: width (span) control */
      $c.on('click', '.ov-span-btn', function(e) {
        e.stopPropagation();
        var $tile = $(this).closest('.tile-overview');
        var dir = $(this).data('dir');
        var spans = Pages.status.OV_SPANS;
        var cur = $tile.attr('data-ov-span') || 'full';
        if (cur !== 'full') cur = parseInt(cur, 10);
        var ci = -1;
        for (var i = 0; i < spans.length; i++) { if (spans[i] === cur || spans[i] == cur) { ci = i; break; } }
        if (ci < 0) ci = spans.length - 1;
        var ni = dir === 'up' ? Math.min(ci+1, spans.length-1) : Math.max(ci-1, 0);
        var ns = spans[ni];
        $tile.attr('data-ov-span', ns)
          .removeClass('ov-span-2 ov-span-3 ov-span-4 ov-span-full')
          .addClass('ov-span-' + ns);
        Store.set('ovSpan', ns);
      });

      /* Overview tile: font size control */
      $c.on('click', '.ov-font-btn', function(e) {
        e.stopPropagation();
        var $tile = $(this).closest('.tile-overview');
        var dir = $(this).data('dir');
        var fonts = Pages.status.OV_FONTS;
        var cur = 'md';
        for (var fi = 0; fi < fonts.length; fi++) {
          if ($tile.hasClass('ov-font-' + fonts[fi])) { cur = fonts[fi]; break; }
        }
        var ci = fonts.indexOf(cur);
        var ni = dir === 'up' ? Math.min(ci+1, fonts.length-1) : Math.max(ci-1, 0);
        var ns = fonts[ni];
        $tile.removeClass('ov-font-sm ov-font-md ov-font-lg').addClass('ov-font-' + ns);
        Store.set('ovFont', ns);
      });

      /* Overview tile: reverse (coloured background) toggle */
      $c.on('click', '.ov-reverse-btn', function(e) {
        e.stopPropagation();
        var $tile = $(this).closest('.tile-overview');
        var rev = !$tile.hasClass('ov-reversed');
        $tile.toggleClass('ov-reversed', rev);
        $(this).text(rev ? '\u25cb' : '\u25cf');
        Store.set('ovReversed', rev);
      });

      /* Change gauge type */
      $c.on('click', '.gauge-pick-btn', function() {
        var $btn = $(this), $tile = $btn.closest('.tile');
        var key = $tile.data('tile');
        var gtype = $btn.data('gtype');
        if (!key || !gtype) return;
        $btn.siblings('.gauge-pick-btn').removeClass('active');
        $btn.addClass('active');
        Store.setGaugeType(key, gtype);
        $tile.attr('data-gtype', gtype);
        /* WiFi tile: Bars <-> Dial is a pure CSS view swap (the dial gauge is
           already built into #gw-idx by _initGauge), so just refresh values. */
        if (gtype === 'wifibar' || gtype === 'wifidial') {
          if (S._lastGaugeTiles) self._updateGauges(S._lastGaugeTiles);
          return;
        }
        /* Enforce size constraints per gauge type */
        if (gtype === 'radial') {
          $tile.removeClass('tile-sm tile-lg').addClass('tile-md').data('size', 'md');
          Store.setTileSize(key, null);
        }
        var gi4 = km.keyToGauge[key];
        if (gi4 !== undefined && tiles[gi4]) {
          self._initGauge(key, gi4, tiles[gi4]);
          /* Rebuild edit controls to reflect new gauge-type constraints */
          $tile.find('.tile-edit-controls').replaceWith(self._editControlsHtml(false, key));
          if (S.editMode) {
            $tile.find('.tile-edit-controls').show()
              .attr('aria-hidden', 'false')
              .find('button').attr('tabindex', '0');
          }
          /* Refresh the value immediately */
          API.get('gui_status_json').done(function(d) {
            if (d && d.tiles) Pages._updateGauges(d.tiles);
          });
        }
      });

      /* Re-add tile from drawer */
      $c.on('click', '.drawer-tile', function() {
        var key = $(this).data('tile');
        if (key === undefined || key === null) return;
        /* the drawer is rebuilt below: remember where focus was */
        var drawerIdx = this === document.activeElement ? $('#tile-drawer-list .drawer-tile').index(this) : -1;
        Store.setTileHidden(key, false);
        /* Mark weather as seen so it persists after re-add */
        if (key === 'weather') Store.set('weatherSeen', true);
        /* Mark overview as explicitly shown */
        if (key === 'overview') Store.set('overviewShown', true);
        var $new;
        if (key === 'overview') $new = $(self._overviewTileHtml());
        else if (key === 'chart') $new = $(self._chartTileHtml());
        else if (key.indexOf('tempchart-') === 0) {
          var tcSensor2 = null;
          for (var tci3 = 0; tci3 < S.sensors.length; tci3++) {
            if ('tempchart-' + Store.slugify(S.sensors[tci3]) === key) { tcSensor2 = S.sensors[tci3]; break; }
          }
          if (tcSensor2) $new = $(self._tempChartTileHtml(tcSensor2));
        }
        else if (key === 'clock') $new = $(self._clockTileHtml());
        else if (key === 'weather') $new = $(self._weatherTileHtml());
        else if (km.keyToGauge[key] !== undefined) {
          var rgi = km.keyToGauge[key];
          $new = $(self._tileHtml(key, rgi, tiles[rgi]));
        } else {
          /* Info tile */
          var rii = -1;
          for (var ri = 0; ri < infoTiles.length; ri++) { if (infoTiles[ri].id === key) { rii = ri; break; } }
          if (rii >= 0) $new = $(self._infoTileHtml(key, infoTiles[rii]));
        }
        if (!$new || !$new.length) return;
        $new.attr('draggable', 'true').hide();
        $new.find('.tile-edit-controls').show();
        /* Overview tile always goes to the top */
        if (key === 'overview') $new.prependTo($('#tile-grid'));
        else $new.appendTo($('#tile-grid'));
        $new.fadeIn(200);
        var rgi2 = km.keyToGauge[key];
        if (rgi2 !== undefined) {
          self._initGauge(key, rgi2, tiles[rgi2]);
        }
        if (key === 'chart' && S.startInfo.PowerGraph && window.Chart) {
          self._initChart(); self._fetchChartData();
        }
        if (key.indexOf('tempchart-') === 0 && window.Chart) {
          var tcSensor3 = null;
          for (var tci4 = 0; tci4 < S.sensors.length; tci4++) {
            if ('tempchart-' + Store.slugify(S.sensors[tci4]) === key) { tcSensor3 = S.sensors[tci4]; break; }
          }
          if (tcSensor3) { self._initTempChart(tcSensor3); self._fetchTempChartData(tcSensor3); }
        }
        if (key === 'clock') self._initClock();
        if (key === 'weather' && S.weather) self._updateWeatherTile();
        /* Add to order if missing */
        var ord = Store.getTileOrder(km.allKeys);
        if (ord.indexOf(key) === -1) ord.push(key);
        Store.setTileOrder(ord);
        self._buildDrawer();
        if (drawerIdx >= 0) {
          var $dt = $('#tile-drawer-list .drawer-tile');
          UI.refocus($dt.length ? $dt.eq(Math.min(drawerIdx, $dt.length - 1)) : $('#customize-btn'));
        }
        /* refresh values */
        API.get('gui_status_json').done(function(d){
          if (d && d.tiles) Pages._updateGauges(d.tiles);
          if (d) self._updateInfoTiles(d);
          if (d && d.Weather) { S.weather = d.Weather; self._updateWeatherTile(); }
        });
      });

      /* Reset layout */
      $c.on('click', '#dash-reset', function() {
        Store.resetDash();
        S.editMode = false;
        $('#customize-btn').removeClass('edit-active');
        Pages.render('status');
      });

      /* Drag and drop — live reflow */
      var _dragRafPending = false;
      $c.on('dragstart', '.tile[draggable="true"]', function(e) {
        self._dragSrc = this;
        $(this).addClass('tile-dragging');
        e.originalEvent.dataTransfer.effectAllowed = 'move';
        e.originalEvent.dataTransfer.setData('text/plain', '');
      });
      $c.on('dragend', '.tile', function() {
        $(this).removeClass('tile-dragging');
        $('#tile-grid .tile').removeClass('tile-drag-over');
        $('#tile-grid .tile-drop-placeholder').remove();
        self._dragSrc = null;
        /* Persist final order (all string keys) */
        var newOrder = [];
        $('#tile-grid').children('.tile').each(function() {
          var ti = $(this).data('tile');
          if (ti !== undefined) newOrder.push(ti);
        });
        /* Append any hidden tiles not in the visible grid */
        var ak = km.allKeys;
        for (var hi = 0; hi < ak.length; hi++) {
          if (newOrder.indexOf(ak[hi]) === -1) newOrder.push(ak[hi]);
        }
        Store.setTileOrder(newOrder);
      });
      /* Helper: find the nearest tile index for a given mouse position */
      function _nearestTileIdx(grid, x, y) {
        var $tiles = $(grid).children('.tile:not(.tile-dragging)');
        if (!$tiles.length) return -1;
        var best = -1, bestDist = Infinity;
        $tiles.each(function(i) {
          var r = this.getBoundingClientRect();
          var cx = r.left + r.width / 2, cy = r.top + r.height / 2;
          var d = Math.abs(x - cx) + Math.abs(y - cy);
          if (d < bestDist) { bestDist = d; best = i; }
        });
        /* If mouse is past the center of the best tile, insert after; else before */
        if (best >= 0) {
          var br = $tiles[best].getBoundingClientRect();
          if (x > br.left + br.width / 2 || y > br.top + br.height / 2) best++;
        }
        return best;
      }
      $c.on('dragover', '.tile', function(e) {
        e.preventDefault();
        e.originalEvent.dataTransfer.dropEffect = 'move';
        if (!self._dragSrc || this === self._dragSrc || _dragRafPending) return;
        var tgt = this;
        _dragRafPending = true;
        requestAnimationFrame(function() {
          _dragRafPending = false;
          if (!self._dragSrc || tgt === self._dragSrc) return;
          var $grid = $('#tile-grid');
          var $src = $(self._dragSrc), $tgt = $(tgt);
          var srcIdx = $grid.children('.tile').index($src);
          var tgtIdx = $grid.children('.tile').index($tgt);
          if (srcIdx < 0 || tgtIdx < 0) return;
          if (srcIdx < tgtIdx) $src.insertAfter($tgt);
          else $src.insertBefore($tgt);
        });
      });
      /* Allow drop on empty grid space */
      $('#tile-grid').on('dragover', function(e) {
        e.preventDefault();
        e.originalEvent.dataTransfer.dropEffect = 'move';
        if (!self._dragSrc || _dragRafPending) return;
        /* Only act if hovering empty space (not a tile) */
        if ($(e.target).closest('.tile').length) return;
        var mx = e.originalEvent.clientX, my = e.originalEvent.clientY;
        _dragRafPending = true;
        requestAnimationFrame(function() {
          _dragRafPending = false;
          if (!self._dragSrc) return;
          var $grid = $('#tile-grid');
          var $src = $(self._dragSrc);
          var $others = $grid.children('.tile:not(.tile-dragging)');
          if (!$others.length) { $grid.append($src); return; }
          var idx = _nearestTileIdx($grid[0], mx, my);
          if (idx <= 0) { $src.insertBefore($others.first()); }
          else if (idx >= $others.length) { $src.insertAfter($others.last()); }
          else { $src.insertBefore($others.eq(idx)); }
        });
      }).on('drop', function(e) {
        e.preventDefault();
      });
      $c.on('drop', '.tile', function(e) {
        e.preventDefault();
        e.stopPropagation();
      });

      /* Chart buttons (power + temperature) */
      $c.on('click', '.chart-btn', function() {
        var sensor = $(this).data('sensor');
        var $tile = $(this).closest('.tile-chart');
        $tile.find('.chart-btn').removeClass('active');
        $(this).addClass('active');
        if (sensor) {
          Pages.status._loadTempChart(sensor, $(this).data('mins'));
        } else {
          Pages.status._loadChart($(this).data('mins'));
        }
      });

      /* Chart size buttons */
      $c.on('click', '.chart-size-btn', function() {
        var sz = $(this).data('csz');
        var $tile = $(this).closest('.tile-chart');
        $tile.removeClass('tile-sm tile-md tile-lg tile-xl').addClass('tile-' + sz);
        $tile.data('size', sz);
        $(this).siblings('.chart-size-btn').removeClass('active');
        $(this).addClass('active');
        Store.setChartSize(sz);
        if (S.chart) S.chart.resize();
        /* Resize temp charts too */
        var sensor = $tile.data('sensor');
        if (sensor && Pages.status._tempCharts[sensor]) {
          Pages.status._tempCharts[sensor].chart.resize();
        }
      });

      /* Load live tile values immediately when opening the dashboard. */
      API.get('gui_status_json').done(function(d){
        if (d && d.tiles) Pages._updateGauges(d.tiles);
        if (d) self._updateInfoTiles(d);
        if (d && d.Weather) {
          S.weather = d.Weather;
          /* Auto-show weather tile when data arrives for the first time */
          if (!Store.get('weatherSeen')) {
            Store.set('weatherSeen', true);
            if (!Store.isTileHidden('weather') && !$('[data-tile="weather"]').length) {
              var $wt = $(self._weatherTileHtml()).hide();
              $wt.appendTo($('#tile-grid'));
              $wt.fadeIn(200);
            }
          }
          self._updateWeatherTile();
        }
      });
    },

    /* --- Special tile HTML builders --- */
    _chartTileHtml: function() {
      var chartSize = Store.getChartSize() || 'xl';
      return '<div class="tile tile-chart tile-' + esc(chartSize) + '" role="listitem" data-tile="chart" data-size="' + esc(chartSize) + '" draggable="false">' +
        '<button type="button" class="tile-hide-btn" title="' + esc(T('Hide tile')) + '" tabindex="-1" aria-hidden="true">&times;</button>' +
        '<div class="tile-drag-handle" title="' + esc(T('Drag to reorder')) + '" aria-hidden="true">' + icon('monitor') + '</div>' +
        '<div class="tile-edit-controls" style="display:none" aria-hidden="true"><div class="tile-ctrl-row">' +
        '<span class="tile-ctrl-label">' + esc(T('Width')) + '</span>' +
        '<button type="button" class="chart-size-btn' + (chartSize==='md'?' active':'') + '" data-csz="md" title="' + esc(T('1 column')) + '" tabindex="-1">1</button>' +
        '<button type="button" class="chart-size-btn' + (chartSize==='lg'?' active':'') + '" data-csz="lg" title="' + esc(T('2 columns')) + '" tabindex="-1">2</button>' +
        '<button type="button" class="chart-size-btn' + (chartSize==='xl'?' active':'') + '" data-csz="xl" title="' + esc(T('3 columns')) + '" tabindex="-1">3</button>' +
        '</div></div>' +
        '<h2 class="tile-title">' + esc(T(S.chartTitle || 'Power Output', 'label')) + '</h2>' +
        '<div class="chart-wrap" aria-hidden="true"><canvas id="pwr-chart"></canvas></div>' +
        '<div class="chart-controls" aria-label="' + esc(T('Chart time range')) + '">' +
        '<button type="button" class="chart-btn" data-mins="60">' + esc(fmtUnit(1, 'hour')) + '</button>' +
        '<button type="button" class="chart-btn" data-mins="360">' + esc(fmtUnit(6, 'hour')) + '</button>' +
        '<button type="button" class="chart-btn" data-mins="1440">' + esc(fmtUnit(24, 'hour')) + '</button>' +
        '<button type="button" class="chart-btn" data-mins="10080">' + esc(fmtUnit(7, 'day')) + '</button>' +
        '<button type="button" class="chart-btn active" data-mins="43200">' + esc(fmtUnit(30, 'day')) + '</button>' +
        '</div></div>';
    },

    _clockTileHtml: function() {
      var savedSize = Store.getTileSize('clock') || 'sm';
      var clockMode = Store.get('clockMode', 'digital');
      return '<div class="tile tile-clock tile-' + esc(savedSize) + '" role="listitem" data-tile="clock" data-size="' + esc(savedSize) + '" draggable="false">' +
        '<button type="button" class="tile-hide-btn" title="' + esc(T('Hide tile')) + '" tabindex="-1" aria-hidden="true">&times;</button>' +
        '<div class="tile-drag-handle" title="' + esc(T('Drag to reorder')) + '" aria-hidden="true">' + icon('clock') + '</div>' +
        '<div class="tile-edit-controls" style="display:none" aria-hidden="true"><div class="tile-ctrl-row">' +
        '<span class="tile-ctrl-label">' + esc(T('Size')) + '</span>' +
        '<button type="button" class="tile-size-btn" data-dir="down" title="' + esc(T('Smaller')) + '" tabindex="-1">&minus;</button>' +
        '<button type="button" class="tile-size-btn" data-dir="up" title="' + esc(T('Larger')) + '" tabindex="-1">+</button>' +
        '</div><div class="tile-ctrl-row">' +
        '<span class="tile-ctrl-label">' + esc(T('Style')) + '</span>' +
        '<button type="button" class="clock-mode-btn' + (clockMode==='digital'?' active':'') + '" data-cmode="digital" title="' + esc(T('Digital', 'clock')) + '" tabindex="-1">' + esc(T('D', 'clock')) + '</button>' +
        '<button type="button" class="clock-mode-btn' + (clockMode==='analog'?' active':'') + '" data-cmode="analog" title="' + esc(T('Analog', 'clock')) + '" tabindex="-1">' + esc(T('A', 'clock')) + '</button>' +
        '</div></div>' +
        '<h2 class="tile-title">' + esc(T('Clock')) + '</h2>' +
        '<div id="clock-face"></div></div>';
    },

    _weatherTileHtml: function() {
      var savedSize = Store.getTileSize('weather') || 'md';
      return '<div class="tile tile-weather tile-' + esc(savedSize) + '" role="listitem" data-tile="weather" data-size="' + esc(savedSize) + '" draggable="false">' +
        '<button type="button" class="tile-hide-btn" title="' + esc(T('Hide tile')) + '" tabindex="-1" aria-hidden="true">&times;</button>' +
        '<div class="tile-drag-handle" title="' + esc(T('Drag to reorder')) + '" aria-hidden="true">' + icon('cloud') + '</div>' +
        '<div class="tile-edit-controls" style="display:none" aria-hidden="true"><div class="tile-ctrl-row">' +
        '<span class="tile-ctrl-label">' + esc(T('Size')) + '</span>' +
        '<button type="button" class="tile-size-btn" data-dir="down" title="' + esc(T('Smaller')) + '" tabindex="-1">&minus;</button>' +
        '<button type="button" class="tile-size-btn" data-dir="up" title="' + esc(T('Larger')) + '" tabindex="-1">+</button>' +
        '</div></div>' +
        '<h2 class="tile-title">' + esc(T('Weather')) + '</h2>' +
        '<div id="weather-tile-body" class="weather-body">' +
        '<div class="text-muted" style="font-size:.8rem;text-align:center;padding:16px 0">' + esc(T('No weather data')) + '</div>' +
        '</div></div>';
    },

    OV_SPANS: [2, 3, 4, 'full'],
    OV_FONTS: ['sm', 'md', 'lg'],
    _overviewTileHtml: function() {
      var span = Store.get('ovSpan') || 'full';
      if (span == 5) span = 'full';  // migrate old default
      var font = Store.get('ovFont') || 'md';
      var rev  = !!Store.get('ovReversed');
      return '<div class="tile tile-overview ov-span-' + span + ' ov-font-' + esc(font) + (rev ? ' ov-reversed' : '') + '" ' +
        'role="listitem" data-tile="overview" data-ov-span="' + span + '" draggable="false">' +
        '<button type="button" class="tile-hide-btn" title="' + esc(T('Hide tile')) + '" tabindex="-1" aria-hidden="true">&times;</button>' +
        '<div class="tile-drag-handle" title="' + esc(T('Drag to reorder')) + '" aria-hidden="true">' + icon('status') + '</div>' +
        '<div class="tile-edit-controls" style="display:none" aria-hidden="true">' +
        '<div class="tile-ctrl-row">' +
        '<span class="tile-ctrl-label">' + esc(T('Size')) + '</span>' +
        '<button type="button" class="tile-size-btn ov-span-btn" data-dir="down" title="' + esc(T('Narrower')) + '" tabindex="-1">&minus;</button>' +
        '<button type="button" class="tile-size-btn ov-span-btn" data-dir="up" title="' + esc(T('Wider')) + '" tabindex="-1">+</button>' +
        '</div>' +
        '<div class="tile-ctrl-row">' +
        '<span class="tile-ctrl-label">' + esc(T('Font')) + '</span>' +
        '<button type="button" class="tile-font-btn ov-font-btn" data-dir="down" title="' + esc(T('Smaller font')) + '" tabindex="-1">A&minus;</button>' +
        '<button type="button" class="tile-font-btn ov-font-btn" data-dir="up" title="' + esc(T('Larger font')) + '" tabindex="-1">A+</button>' +
        '</div>' +
        '<div class="tile-ctrl-row">' +
        '<button type="button" class="tile-font-btn ov-reverse-btn" title="' + esc(T('Toggle coloured background')) + '" tabindex="-1">' + (rev ? '\u25cb' : '\u25cf') + '</button>' +
        '</div>' +
        '</div>' +
        '<h2 class="sr-only">' + esc(T('Overview')) + '</h2>' +
        '<div class="overview-headline" id="overview-headline" data-level="ready">--</div>' +
        '<div class="overview-sub" id="overview-sub"></div></div>';
    },

    _updateOverview: function(d) {
      var $hl = $('#overview-headline');
      if (!$hl.length) return;
      var sw = d.switchstate || S.switchState || 'Auto';
      var eng = d.enginestate || S.engineState || 'Off';
      /* Use canonical getbase for color (consistent across all controllers) */
      var base = S.getBase || d.basestatus || S.baseStatus || 'READY';

      /* Map the 8 canonical getbase states to color levels */
      var bl = base.toUpperCase();
      var levelMap = {
        'READY': 'ready', 'ALARM': 'alarm', 'EXERCISING': 'exercise',
        'RUNNING': 'run', 'RUNNING-MANUAL': 'runmanual',
        'SERVICEDUE': 'service', 'OFF': 'off', 'MANUAL': 'manual'
      };
      var level = levelMap[bl] || 'ready';

      /* Build headline — omit base state when READY (already implied by green) */
      var hv = {switch: T(sw, 'value'), engine: T(eng, 'value'), state: T(base, 'value')};
      var headline = bl !== 'READY' ? T('Switch {switch} \u2013 Engine {engine} \u2013 {state}', hv)
                                    : T('Switch {switch} \u2013 Engine {engine}', hv);
      $hl.text(headline).attr('data-level', level);
      /* Mirror level onto tile for reversed-mode background */
      $hl.closest('.tile-overview').attr('data-ov-level', level);

      /* Sub-text: last outage info */
      var sub = S._overviewOutageText || T('No outage information available.');
      $('#overview-sub').text(sub);
    },

    _infoTileHtml: function(idx, info) {
      var savedSize = Store.getTileSize(idx) || 'md';
      var savedFont = Store.getTileFontSize(idx) || 'md';
      /* Logs tile has special body */
      if (info.isLogs) {
        return '<div class="tile tile-info tile-logs tile-' + esc(savedSize) + ' tile-font-' + esc(savedFont) + '" ' +
          'role="listitem" data-tile="' + idx + '" data-size="' + esc(savedSize) + '" data-fontsize="' + esc(savedFont) + '" draggable="false">' +
          '<button type="button" class="tile-hide-btn" title="' + esc(T('Hide tile')) + '" tabindex="-1" aria-hidden="true">&times;</button>' +
          '<div class="tile-drag-handle" title="' + esc(T('Drag to reorder')) + '" aria-hidden="true">' + icon(info.icon) + '</div>' +
          Pages.status._editControlsHtml(true) +
          '<h2 class="tile-title">' + esc(T(info.title, 'label')) + '</h2>' +
          '<div class="tile-logs-body" id="info-logs-body">'+
          '<div class="text-muted" style="font-size:.75rem;text-align:center;padding:8px 0">' + esc(T('No log data')) + '</div></div></div>';
      }
      var subsHtml = '';
      if (info.subs && info.subs.length) {
        subsHtml = '<ul class="tile-subs" id="info-subs-' + esc(info.id) + '">';
        for (var s = 0; s < info.subs.length; s++) {
          subsHtml += '<li class="tile-sub"><span class="tile-sub-label">' + esc(T(info.subs[s].label, 'label')) + ':</span>' +
            '<span class="tile-sub-val" data-field="' + esc(info.subs[s].field) + '">--</span></li>';
        }
        subsHtml += '</ul>';
      }
      return '<div class="tile tile-info tile-' + esc(savedSize) + ' tile-font-' + esc(savedFont) + '" ' +
        'role="listitem" data-tile="' + idx + '" data-size="' + esc(savedSize) + '" data-fontsize="' + esc(savedFont) + '" draggable="false">' +
        '<button type="button" class="tile-hide-btn" title="' + esc(T('Hide tile')) + '" tabindex="-1" aria-hidden="true">&times;</button>' +
        '<div class="tile-drag-handle" title="' + esc(T('Drag to reorder')) + '" aria-hidden="true">' + icon(info.icon) + '</div>' +
        Pages.status._editControlsHtml(true) +
        '<h2 class="tile-title">' + esc(T(info.title, 'label')) + '</h2>' +
        '<div class="tile-info-value" id="info-val-' + esc(info.id) + '">--</div>' +
        subsHtml + '</div>';
    },

    _tileHtml: function(idx, gaugeIdx, t) {
      var self = Pages.status;
      var sub = (t.subtype||'').toLowerCase();
      var fixed = self._FIXED_GAUGES[sub];
      if (fixed === 'thermo') return self._thermoTileHtml(idx, t);
      if (fixed === 'wifibar') return self._wifiTileHtml(idx, t, sub);
      var fuel = /fuel/i.test(t.type||'') || /fuel/i.test(t.title||'');
      var gtype = fuel ? 'fuel' : (Store.getGaugeType(idx) || self._defaultGaugeType(t.title, sub));
      var defaultSize = t['default-size'] === 3 ? 'lg' : 'md';
      /* Radial: force sm; arc: cap at lg */
      var savedSize = Store.getTileSize(idx) || defaultSize;
      if (gtype === 'radial' || gtype === 'fuel') savedSize = 'md';
      else if (gtype === 'arc' && savedSize === 'lg') savedSize = 'lg';
      var savedFont = Store.getTileFontSize(idx) || 'md';
      return '<div class="tile tile-' + esc(savedSize) + ' tile-font-' + esc(savedFont) + '" ' +
        'role="listitem" data-tile="' + idx + '" data-size="' + esc(savedSize) + '" data-fontsize="' + esc(savedFont) + '" data-gtype="' + esc(gtype) + '" draggable="false">' +
        '<button type="button" class="tile-hide-btn" title="' + esc(T('Hide tile')) + '" tabindex="-1" aria-hidden="true">&times;</button>' +
        '<div class="tile-drag-handle" title="' + esc(T('Drag to reorder')) + '" aria-hidden="true">' + icon('status') + '</div>' +
        Pages.status._editControlsHtml(false, idx) +
        '<h2 class="tile-title">' + esc(T(t.title, 'label')) + '</h2>' +
        '<div class="tile-gauge" id="gw-' + idx + '" aria-hidden="true"></div>' +
        '<div class="tile-value" id="tile-val-' + idx + '">--</div></div>';
    },

    /* --- Temperature thermometer tile — classic vertical thermometer --- */
    _thermoTileHtml: function(idx, t) {
      var max = t.maximum || 100, min = t.minimum || 0;
      /* Vertical thermometer: tube (x=19..41, rounded top) + bulb (cx=30, cy=118, r=18) */
      var bp = 'M19,16 A11,11 0 0,1 41,16 L41,103.7 A18,18 0 1,1 19,103.7 Z';
      return '<div class="tile tile-md tile-thermo" role="listitem" data-tile="' + idx + '" data-size="md" data-gtype="thermo" ' +
        'data-min="' + min + '" data-max="' + max + '" draggable="false">' +
        '<button type="button" class="tile-hide-btn" title="' + esc(T('Hide tile')) + '" tabindex="-1" aria-hidden="true">&times;</button>' +
        '<div class="tile-drag-handle" title="' + esc(T('Drag to reorder')) + '" aria-hidden="true">' + icon('status') + '</div>' +
        '<div class="tile-edit-controls" style="display:none" aria-hidden="true"></div>' +
        '<h2 class="tile-title">' + esc(T(t.title, 'label')) + '</h2>' +
        '<div class="thermo-wrap" id="gw-' + idx + '" aria-hidden="true">' +
          '<svg class="thermo-svg" viewBox="0 0 70 140" focusable="false">' +
            '<defs>' +
              '<clipPath id="tclip-'+idx+'">' +
                '<path d="'+bp+'"/>' +
              '</clipPath>' +
              '<linearGradient id="tgrad-'+idx+'" gradientUnits="userSpaceOnUse" x1="0" y1="104" x2="0" y2="5">' +
                '<stop offset="0%" stop-color="#4CAF50"/>' +
                '<stop offset="25%" stop-color="#8BC34A"/>' +
                '<stop offset="50%" stop-color="#FFEB3B"/>' +
                '<stop offset="75%" stop-color="#FF9800"/>' +
                '<stop offset="100%" stop-color="#F44336"/>' +
              '</linearGradient>' +
            '</defs>' +
            /* thermometer body background */
            '<path d="'+bp+'" class="thermo-body"/>' +
            /* coloured fill (clipped to thermometer shape) */
            '<rect class="thermo-fill" id="thermo-fill-'+idx+'" x="0" y="104" width="70" height="140" ' +
              'clip-path="url(#tclip-'+idx+')" fill="url(#tgrad-'+idx+')"/>' +
            /* outline stroke */
            '<path d="'+bp+'" class="thermo-outline"/>' +
            /* tick marks on the right side */
            '<g class="thermo-ticks" id="thermo-ticks-'+idx+'"></g>' +
          '</svg>' +
        '</div>' +
        '<div class="thermo-val" id="thermo-cval-' + idx + '">--&deg;</div>' +
        '<div class="thermo-unit" id="thermo-unit-' + idx + '">&deg;C</div></div>';
    },

    /* --- WiFi signal tile — bars view (default) or scientific dBm dial --- */
    /* Returns the stored view preference for the WiFi tile: 'wifidial' or 'wifibar' (default). */
    _wifiGtype: function(idx) {
      return Store.getGaugeType(idx) === 'wifidial' ? 'wifidial' : 'wifibar';
    },
    /* Bars vs Dial picker shown in the WiFi tile's edit controls */
    _wifiPickerHtml: function(idx) {
      var cur = Pages.status._wifiGtype(idx);
      return '<div class="tile-edit-controls" style="display:none" aria-hidden="true">' +
        '<div class="tile-ctrl-row gauge-type-picker">' +
        '<span class="tile-ctrl-label">' + esc(T('Style')) + '</span>' +
        '<button type="button" class="gauge-pick-btn wide' + (cur === 'wifibar' ? ' active' : '') + '" data-gtype="wifibar" title="' + esc(T('Signal bars')) + '" tabindex="-1">' + esc(T('Bars')) + '</button>' +
        '<button type="button" class="gauge-pick-btn wide' + (cur === 'wifidial' ? ' active' : '') + '" data-gtype="wifidial" title="' + esc(T('Scientific dBm dial')) + '" tabindex="-1">' + esc(T('Dial')) + '</button>' +
        '</div></div>';
    },
    _wifiTileHtml: function(idx, t, sub) {
      var isPct = sub === 'wifipercent';
      var gtype = Pages.status._wifiGtype(idx);
      return '<div class="tile tile-md tile-wifi" role="listitem" data-tile="' + idx + '" data-size="md" data-gtype="' + gtype + '" ' +
        'data-wifi-pct="' + (isPct ? '1' : '0') + '" draggable="false">' +
        '<button type="button" class="tile-hide-btn" title="' + esc(T('Hide tile')) + '" tabindex="-1" aria-hidden="true">&times;</button>' +
        '<div class="tile-drag-handle" title="' + esc(T('Drag to reorder')) + '" aria-hidden="true">' + icon('status') + '</div>' +
        Pages.status._wifiPickerHtml(idx) +
        '<h2 class="tile-title">' + esc(T(t.title, 'label')) + '</h2>' +
        /* Bars view */
        '<div class="wifi-wrap wifi-view-bars" aria-hidden="true">' +
          '<svg class="wifi-svg" viewBox="0 0 24 24" focusable="false" aria-hidden="true">' +
            '<path id="wifi-a3-'+idx+'" class="wifi-arc wifi-arc-dim" d="M1.42 9a16.02 16.02 0 0121.16 0" fill="none" stroke-width="2.2" stroke-linecap="round"/>' +
            '<path id="wifi-a2-'+idx+'" class="wifi-arc wifi-arc-dim" d="M5 12.55a11 11 0 0114 0" fill="none" stroke-width="2.2" stroke-linecap="round"/>' +
            '<path id="wifi-a1-'+idx+'" class="wifi-arc wifi-arc-dim" d="M8.53 16.11a6 6 0 016.95 0" fill="none" stroke-width="2.2" stroke-linecap="round"/>' +
            '<circle id="wifi-dot-'+idx+'" class="wifi-dot wifi-arc-dim" cx="12" cy="20" r="1.4"/>' +
          '</svg>' +
        '</div>' +
        /* Dial view (radial gauge injected into #gw-idx by _initGauge) */
        '<div class="tile-gauge wifi-view-dial" id="gw-' + idx + '" aria-hidden="true"></div>' +
        '<div class="wifi-pct" id="wifi-pct-' + idx + '">--%</div>' +
        '<div class="wifi-dbm" id="wifi-dbm-' + idx + '">-- ' + esc(TU('dBm')) + '</div></div>';
    },

    _editControlsHtml: function(showFontCtrl, tileKey) {
      var self = Pages.status;
      /* Determine the current gauge type for this tile to adjust controls */
      var gtype = null, isFuel = false, isFixed = false;
      if (tileKey !== undefined && S.keyMap && S.keyMap.keyToGauge[tileKey] !== undefined) {
        var gi = S.keyMap.keyToGauge[tileKey];
        var tc = (S.tileConfig && S.tileConfig[gi]) ? S.tileConfig[gi] : null;
        isFuel = tc && (/fuel/i.test(tc.type||'') || /fuel/i.test(tc.title||''));
        var sub = tc ? (tc.subtype||'').toLowerCase() : '';
        isFixed = !!self._FIXED_GAUGES[sub];
        gtype = isFixed ? self._FIXED_GAUGES[sub]
              : isFuel ? 'fuel'
              : (Store.getGaugeType(tileKey) || self._defaultGaugeType(tc ? tc.title : '', sub));
      }
      /* Fixed gauges (thermo, wifibar): no controls at all */
      if (isFixed) return '<div class="tile-edit-controls" style="display:none" aria-hidden="true"></div>';
      /* Radial & fuel: no size control. Arc: size up to lg only. */
      var showSize = (gtype !== 'radial' && gtype !== 'fuel');
      var h = '<div class="tile-edit-controls" style="display:none" aria-hidden="true">';
      if (showSize) {
        h += '<div class="tile-ctrl-row">' +
          '<span class="tile-ctrl-label">' + esc(T('Size')) + '</span>' +
          '<button type="button" class="tile-size-btn" data-dir="down" title="' + esc(T('Smaller')) + '" tabindex="-1">&minus;</button>' +
          '<button type="button" class="tile-size-btn" data-dir="up" title="' + esc(T('Larger')) + '" tabindex="-1">+</button>' +
          '</div>';
      }
      if (showFontCtrl) {
        h += '<div class="tile-ctrl-row">' +
          '<span class="tile-ctrl-label">' + esc(T('Font')) + '</span>' +
          '<button type="button" class="tile-font-btn" data-dir="down" title="' + esc(T('Smaller font')) + '" tabindex="-1">A&minus;</button>' +
          '<button type="button" class="tile-font-btn" data-dir="up" title="' + esc(T('Larger font')) + '" tabindex="-1">A+</button>' +
          '</div>';
      }
      /* Gauge style picker — hide for fuel tiles (only radial/fuel work) */
      if (tileKey !== undefined && S.keyMap && S.keyMap.keyToGauge[tileKey] !== undefined && !isFuel) {
        var cur = gtype || 'radial';
        h += '<div class="tile-ctrl-row gauge-type-picker">' +
          '<span class="tile-ctrl-label">' + esc(T('Style')) + '</span>';
        var gtNames = {radial: T('Round gauge'), arc: T('Half-round gauge'), hbar: T('Bar gauge')};
        for (var g = 0; g < self.GAUGE_TYPES.length; g++) {
          var gt = self.GAUGE_TYPES[g];
          h += '<button type="button" class="gauge-pick-btn' + (gt === cur ? ' active' : '') + '" data-gtype="' + gt + '" title="' + esc(gtNames[gt] || gt) + '" tabindex="-1">' + self.GAUGE_TYPE_LABELS[gt] + '</button>';
        }
        h += '</div>';
      }
      h += '</div>';
      return h;
    },

    _initGauge: function(idx, gaugeIdx, gt) {
      var $w = $('#gw-'+idx);
      if (!$w.length || !gt) return;
      var self = Pages.status;
      var sub = (gt.subtype||gt.type||'').toLowerCase();
      /* WiFi tile: always build the dBm dial into #gw-idx (hidden by CSS in
         bars mode) so switching Bars<->Dial is an instant view swap. */
      if (self._FIXED_GAUGES[sub] === 'wifibar') {
        $w.empty();
        S.gauges[gaugeIdx] = new GenmonGauge($w[0], {
          min: WifiSignal.DIAL_MIN, max: WifiSignal.DIAL_MAX,
          labels: WifiSignal.DIAL_LABELS, zones: WifiSignal.DIAL_ZONES,
          divisions: 6, subdivisions: 2, title: '', units: TU('dBm')
        });
        return;
      }
      /* Fixed gauges are rendered by _tileHtml — skip standard init */
      if (self._FIXED_GAUGES[sub]) return;
      var fuel = /fuel/i.test(gt.type||'') || /fuel/i.test(gt.title||'');
      var gtype = fuel ? 'fuel' : (Store.getGaugeType(idx) || self._defaultGaugeType(gt.title, sub));
      /* Tag the tile with its gauge type for CSS */
      $w.closest('.tile').attr('data-gtype', gtype);
      var zones = GenmonGauge.parseZones ? GenmonGauge.parseZones(gt.colorzones) : [];
      var labels = GenmonGauge.parseLabels ? GenmonGauge.parseLabels(gt.labels) : [];
      $w.empty();
      switch (gtype) {
        case 'fuel':
          S.gauges[gaugeIdx] = new GenmonFuelGauge($w[0], {
            min:gt.minimum||0, max:gt.maximum||100, title:gt.title ? T(gt.title, 'label') : '', units:TU(gt.units||'%'),
            empty: T('E', 'fuel'), full: T('F', 'fuel')
          });
          break;
        case 'hbar':
          S.gauges[gaugeIdx] = new GenmonHBar($w[0], {
            min:gt.minimum||0, max:gt.maximum||100,
            zones:zones, labels:labels, units:TU(gt.units||'')
          });
          break;
        case 'arc':
          S.gauges[gaugeIdx] = new GenmonArc($w[0], {
            min:gt.minimum||0, max:gt.maximum||100,
            zones:zones, units:TU(gt.units||'')
          });
          break;
        default: /* radial */
          S.gauges[gaugeIdx] = new GenmonGauge($w[0], {
            min:gt.minimum||0, max:gt.maximum||100,
            labels:labels, zones:zones,
            divisions:gt.divisions||10, subdivisions:gt.subdivisions||2,
            title:gt.title ? T(gt.title, 'label') : '', units:TU(gt.units||'')
          });
          break;
      }
    },

    _buildDrawer: function() {
      var tiles = S.tileConfig || [], infoTiles = Pages.status.INFO_TILES, h = '';
      var km = S.keyMap;
      if (!km) return;
      var specialTitles = {overview: T('Status Overview'), chart: T(S.chartTitle || 'Power Output', 'label'), clock: T('Clock'), weather: T('Weather')};
      /* Add temp chart titles */
      if (S.sensors) {
        for (var tdi = 0; tdi < S.sensors.length; tdi++) {
          var tdKey = 'tempchart-' + Store.slugify(S.sensors[tdi]);
          specialTitles[tdKey] = T('{sensor} Graph', {sensor: T(S.sensors[tdi], 'label')});
        }
      }
      for (var i = 0; i < km.allKeys.length; i++) {
        var key = km.allKeys[i];
        /* Show weather in drawer if auto-hidden (no data) or explicitly hidden */
        var isHidden = Store.isTileHidden(key);
        var isAutoHidden = (key === 'weather' && !isHidden && !S.weather && !Store.get('weatherSeen') && !$('[data-tile="weather"]').length);
        if (!isHidden && !isAutoHidden) continue;
        var title;
        if (specialTitles[key]) {
          title = specialTitles[key];
        } else if (km.keyToGauge[key] !== undefined) {
          title = tiles[km.keyToGauge[key]] ? T(tiles[km.keyToGauge[key]].title, 'label') : '?';
        } else {
          /* Info tile */
          title = key;
          for (var ii = 0; ii < infoTiles.length; ii++) { if (infoTiles[ii].id === key) { title = T(infoTiles[ii].title, 'label'); break; } }
        }
        h += '<button type="button" class="drawer-tile" data-tile="' + esc(key) + '"' +
          ' aria-label="' + esc(T('Add {tile} tile', {tile: title})) + '">' +
          '<span class="drawer-tile-icon" aria-hidden="true">+</span>' +
          '<span>' + esc(title) + '</span></button>';
      }
      $('#tile-drawer-list').html(h || '<div class="text-muted">' + esc(T('All tiles are visible.')) + '</div>');
    },

    _updateInfoTiles: function(d) {
      /* Update overview card */
      Pages.status._updateOverview(d);

      var infoTiles = Pages.status.INFO_TILES;
      for (var i = 0; i < infoTiles.length; i++) {
        var it = infoTiles[i];
        /* Logs tile — special rendering */
        if (it.isLogs) {
          var $lb = $('#info-logs-body');
          var _logs = d.RecentLogs || S._cachedLogs;
          if ($lb.length && _logs) {
            var logs = _logs;
            var html = '';
            /* logs can be {Title: string} or [{Title: [entries]}] */
            if (Array.isArray(logs)) {
              for (var li = 0; li < logs.length; li++) {
                var obj = logs[li];
                for (var k in obj) {
                  if (!obj.hasOwnProperty(k)) continue;
                  var val = Array.isArray(obj[k]) ? (obj[k][0] || '') : obj[k];
                  html += '<div class="log-entry" role="group" aria-label="' + esc(T(k, 'label')) + '">' +
                    '<div class="log-label">' + esc(T(k, 'label')) + '</div>' +
                    '<div class="log-text" title="' + esc(TV(val)) + '">' + esc(TV(val)) + '</div></div>';
                }
              }
            } else {
              for (var key in logs) {
                if (!logs.hasOwnProperty(key)) continue;
                var v = logs[key];
                if (typeof v !== 'string') v = Array.isArray(v) ? (v[0] || '') : String(v);
                html += '<div class="log-entry" role="group" aria-label="' + esc(T(key, 'label')) + '">' +
                  '<div class="log-label">' + esc(T(key, 'label')) + '</div>' +
                  '<div class="log-text" title="' + esc(TV(v)) + '">' + esc(TV(v)) + '</div></div>';
              }
            }
            if (html) { $lb.html(html); }
            else { $lb.html('<div class="text-muted" style="font-size:.85rem;padding:6px 0">' + esc(T('No recent log entries.')) + '</div>'); }
          }
          continue;
        }
        var $el = $('#info-val-' + it.id);
        if ($el.length) {
          var val = d[it.field] || '--';
          /* Round numeric kwOutput and append unit */
          if (it.field === 'kwOutput' && val !== '--') {
            var kwn = parseFloat(val);
            if (!isNaN(kwn)) val = roundNum(kwn) + ' kW';
          }
          /* Fallback: if power output is blank, pull from the power gauge tile */
          if (val === '--' && it.field === 'kwOutput' && S._lastGaugeTiles && S.tileConfig) {
            for (var pi = 0; pi < S.tileConfig.length; pi++) {
              if ((S.tileConfig[pi].subtype||'').toLowerCase() === 'power' && S._lastGaugeTiles[pi]) {
                var gv = S._lastGaugeTiles[pi];
                var txt = gv.text || ((gv.value != null ? roundNum(gv.value) : '') + ' ' + (S.tileConfig[pi].units||'')).trim();
                if (txt) { val = txt; break; }
              }
            }
          }
          $el.text(fmtNum(String(TV(val))));
        }
        /* Fallback: main value from outage data */
        if ($el.length && (val === '--' || val === '0V' || val === '0 V') && it.field === 'UtilityVoltage'
            && S._outageSubs && S._outageSubs.UtilityVoltage !== undefined) {
          $el.text(fmtNum(String(TV(S._outageSubs.UtilityVoltage))));
        }
        /* Update sub-values */
        if (it.subs) {
          var $subs = $('#info-subs-' + it.id);
          $subs.find('.tile-sub-val').each(function() {
            var f = $(this).data('field');
            if (f) {
              var v = d[f];
              /* Fallback: check cached status_json line data */
              if (v === undefined && S._lineSubs && S._lineSubs[f] !== undefined) v = S._lineSubs[f];
              /* Fallback: derive from gauge tile data when backend omits the field */
              if (v === undefined && S._lastGaugeTiles && S.tileConfig) {
                var gMap = {Frequency:'frequency', RPM:'rpm', OutputVoltage:'linevolts',
                            BatteryVoltage:'batteryvolts'};
                var wantSensor = gMap[f];
                if (wantSensor) {
                  for (var gi = 0; gi < S.tileConfig.length; gi++) {
                    var st = (S.tileConfig[gi].subtype||'').toLowerCase();
                    if (st === wantSensor && S._lastGaugeTiles[gi]) {
                      v = S._lastGaugeTiles[gi].text || roundNum(S._lastGaugeTiles[gi].value);
                      break;
                    }
                  }
                }
              }
              /* Fallback: check outage data for utility fields */
              if (v === undefined && S._outageSubs && S._outageSubs[f] !== undefined) v = S._outageSubs[f];
              if (v !== undefined) $(this).text(f === 'RunHours' ? fmtNum(String(v).trim()) : TV(v));
            }
          });
        }
      }
    },

    /** Fetch outage_json once and cache utility voltage fields for the Line Status tile */
    _fetchOutageSubs: function() {
      API.get('outage_json').done(function(d) {
        if (!d) return;
        var items = d.Outage || d.outage || [];
        if (!Array.isArray(items)) return;
        var map = {
          'Utility Voltage': 'UtilityVoltage',
          'Utility Voltage Maximum': 'UtilityMaxVoltage',
          'Utility Voltage Minimum': 'UtilityMinVoltage',
          'Utility Threshold Voltage': 'UtilityThresholdVoltage'
        };
        var subs = {};
        for (var i = 0; i < items.length; i++) {
          var obj = items[i];
          for (var k in obj) {
            if (!obj.hasOwnProperty(k)) continue;
            if (map[k]) subs[map[k]] = obj[k];
            /* Capture outage summary for overview card */
            var kl = k.toLowerCase();
            if (/number of outages/i.test(k)) {
              var cnt = parseInt(obj[k], 10);
              if (!S._overviewOutageDate) {
                S._overviewOutageText = (isNaN(cnt) || cnt === 0)
                  ? T('No outage has occurred since program launched.')
                  : T({one: '{n} outage since program launched.', other: '{n} outages since program launched.'}, {n: cnt});
              }
            }
            if (/last\s*outage/i.test(k) && !/log/i.test(k)) {
              var raw = String(obj[k]).trim();
              if (raw && raw !== '--' && raw.toLowerCase() !== 'unknown' && raw.toLowerCase() !== 'none') {
                S._overviewOutageDate = raw;
                var outDate = new Date(raw);
                if (!isNaN(outDate.getTime())) {
                  var diffDays = Math.floor((new Date() - outDate) / 86400000);
                  S._overviewOutageText = diffDays > 30
                    ? T('No outage in the last month. (Last: {date})', {date: raw})
                    : T('Last outage: {date}', {date: raw});
                } else {
                  S._overviewOutageText = T('Last outage: {date}', {date: raw});
                }
              }
            }
            if (kl === 'system in outage') {
              if (String(obj[k]).toLowerCase() === 'yes') {
                S._overviewOutageText = T('System is currently in an outage!');
              }
            }
          }
        }
        if (Object.keys(subs).length) S._outageSubs = subs;
      });
    },

    /* --- Thermometer gauge update --- */
    _updateThermo: function(domIdx, t) {
      var $tile = $('[data-tile="'+domIdx+'"]');
      if (!$tile.length) return;
      var val = parseFloat(t.value) || 0;
      var min = parseFloat($tile.attr('data-min')) || 0;
      var max = parseFloat($tile.attr('data-max')) || 100;
      var pct = Math.max(0, Math.min(1, (val - min) / (max - min)));
      /* Fill from y=104 (0%) up to y=5 (100%) */
      var fillY = 104 - pct * 99;
      $('#thermo-fill-'+domIdx).attr('y', fillY.toFixed(1));
      /* Value text */
      var dispVal = Math.round(val * 10) / 10;
      $('#thermo-cval-'+domIdx).text(fmtNum(String(dispVal)) + '\u00B0');
      /* Tick marks (generate once) */
      var $tg = $('#thermo-ticks-'+domIdx);
      if (!$tg.children().length) {
        var tickHtml = '';
        for (var i = 0; i <= 10; i++) {
          var y = 16 + (88 / 10) * i;
          var major = (i % 5 === 0);
          tickHtml += '<line x1="42" y1="'+y.toFixed(1)+'" x2="'+(major?55:50)+'" y2="'+y.toFixed(1)+'" class="thermo-tick'+(major?' major':'')+'"/>';
        }
        tickHtml += '<text class="thermo-label" x="57" y="19" text-anchor="start">' + max + '</text>';
        tickHtml += '<text class="thermo-label" x="57" y="106" text-anchor="start">' + min + '</text>';
        $tg.html(tickHtml);
      }
      /* Unit label */
      var unit = (t.text && t.text.indexOf('F') !== -1) ? '\u00B0F' : '\u00B0C';
      $('#thermo-unit-'+domIdx).text(unit);
    },

    /* --- WiFi signal update (drives both the bars view and the dBm dial) --- */
    _updateWifi: function(domIdx, gaugeIdx, t) {
      var $tile = $('[data-tile="'+domIdx+'"]');
      if (!$tile.length) return;
      var isPct = $tile.attr('data-wifi-pct') === '1';
      var raw = parseFloat(t.value) || 0;
      var dbm, pct;
      if (isPct) {
        /* Driver reported a percentage — derive an approximate dBm for the dial. */
        pct = Math.round(Math.max(0, Math.min(100, raw)));
        dbm = WifiSignal.pctToDbm(pct);
      } else {
        /* Driver reported dBm (positive magnitude, e.g. 42 => -42 dBm). */
        dbm = -Math.abs(raw);
        pct = WifiSignal.dbmToPct(dbm);
      }
      var arcs = pct >= 66 ? 3 : pct >= 33 ? 2 : pct > 0 ? 1 : 0;
      /* Single color: red(0) → yellow(60) → green(120) mapped to 0-100% */
      var hue = Math.round(pct * 1.2);          /* 0→0°  50→60°  100→120° */
      var col = 'hsl(' + hue + ',85%,45%)';
      for (var a = 1; a <= 3; a++) {
        var on = a <= arcs;
        var $arc = $('#wifi-a'+a+'-'+domIdx);
        $arc.toggleClass('wifi-arc-on', on).toggleClass('wifi-arc-dim', !on);
        if (on) { $arc.attr('stroke', col); } else { $arc.removeAttr('stroke'); }
      }
      var $dot = $('#wifi-dot-'+domIdx);
      $dot.toggleClass('wifi-arc-on', arcs > 0).toggleClass('wifi-arc-dim', arcs === 0);
      if (arcs > 0) { $dot.attr('fill', col); } else { $dot.removeAttr('fill'); }
      $('#wifi-pct-'+domIdx).text(pct + '%');
      $('#wifi-dbm-'+domIdx).text(dbm + ' ' + TU('dBm'));
      /* Dial view: move the needle and show dBm in the LCD */
      var g = (gaugeIdx != null) ? S.gauges[gaugeIdx] : null;
      if (g && g.set) { g.set(dbm); if (g.setLabel) g.setLabel(dbm + ''); }
    },

    /* --- Weather tile helpers --- */
    _weatherConditionIcon: function(condition) {
      /* Map OWM detailed status to an SVG icon */
      var c = (condition || '').toLowerCase();
      if (/clear|sunny/.test(c))
        return '<svg class="wthr-icon wthr-sun" viewBox="0 0 24 24"><circle cx="12" cy="12" r="5" fill="currentColor"/>' +
          '<g stroke="currentColor" stroke-width="2" stroke-linecap="round">' +
          '<line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/>' +
          '<line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/>' +
          '<line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/>' +
          '<line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/>' +
          '</g></svg>';
      if (/few clouds|scattered/.test(c))
        return '<svg class="wthr-icon wthr-partcloud" viewBox="0 0 24 24"><circle cx="8" cy="8" r="4" fill="currentColor" opacity=".7"/>' +
          '<g stroke="currentColor" stroke-width="1.5" stroke-linecap="round" opacity=".5">' +
          '<line x1="8" y1="1" x2="8" y2="2.5"/><line x1="2" y1="8" x2="3.5" y2="8"/>' +
          '<line x1="3.17" y1="3.17" x2="4.23" y2="4.23"/><line x1="12.83" y1="3.17" x2="11.77" y2="4.23"/></g>' +
          '<path d="M18 14h-1.26A6 6 0 007 16h11a4 4 0 000-8 4.07 4.07 0 00-.76.07" fill="none" stroke="currentColor" stroke-width="2"/></svg>';
      if (/cloud|overcast|broken/.test(c))
        return '<svg class="wthr-icon wthr-cloud" viewBox="0 0 24 24"><path d="M18 10h-1.26A8 8 0 109 20h9a5 5 0 000-10z" fill="none" stroke="currentColor" stroke-width="2"/></svg>';
      if (/rain|drizzle|shower/.test(c))
        return '<svg class="wthr-icon wthr-rain" viewBox="0 0 24 24"><path d="M18 10h-1.26A8 8 0 109 20h9a5 5 0 000-10z" fill="none" stroke="currentColor" stroke-width="2"/>' +
          '<g stroke="currentColor" stroke-width="1.5" stroke-linecap="round" opacity=".6">' +
          '<line x1="8" y1="22" x2="7" y2="25"/><line x1="12" y1="22" x2="11" y2="25"/><line x1="16" y1="22" x2="15" y2="25"/></g></svg>';
      if (/thunder|storm/.test(c))
        return '<svg class="wthr-icon wthr-storm" viewBox="0 0 24 24"><path d="M18 10h-1.26A8 8 0 109 20h9a5 5 0 000-10z" fill="none" stroke="currentColor" stroke-width="2"/>' +
          '<polyline points="13 16 11 20 14 20 12 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
      if (/snow|sleet|blizzard/.test(c))
        return '<svg class="wthr-icon wthr-snow" viewBox="0 0 24 24"><path d="M18 10h-1.26A8 8 0 109 20h9a5 5 0 000-10z" fill="none" stroke="currentColor" stroke-width="2"/>' +
          '<g fill="currentColor" opacity=".6"><circle cx="8" cy="23" r="1"/><circle cx="12" cy="23" r="1"/><circle cx="16" cy="23" r="1"/></g></svg>';
      if (/mist|fog|haze|smoke/.test(c))
        return '<svg class="wthr-icon wthr-fog" viewBox="0 0 24 24">' +
          '<g stroke="currentColor" stroke-width="2" stroke-linecap="round">' +
          '<line x1="3" y1="10" x2="21" y2="10"/><line x1="5" y1="14" x2="19" y2="14"/><line x1="7" y1="18" x2="17" y2="18"/></g></svg>';
      /* fallback: generic cloud */
      return '<svg class="wthr-icon wthr-cloud" viewBox="0 0 24 24"><path d="M18 10h-1.26A8 8 0 109 20h9a5 5 0 000-10z" fill="none" stroke="currentColor" stroke-width="2"/></svg>';
    },

    _updateWeatherTile: function() {
      var $body = $('#weather-tile-body');
      if (!$body.length) return;
      var w = S.weather;
      if (!w || !w.length) {
        $body.html('<div class="text-muted" style="font-size:.8rem;text-align:center;padding:16px 0">' + esc(T('No weather data')) + '</div>');
        return;
      }
      /* Parse the array of {key: value} dicts into a flat map */
      var m = {};
      for (var i = 0; i < w.length; i++) {
        var obj = w[i];
        for (var k in obj) { if (obj.hasOwnProperty(k)) m[k] = obj[k]; }
      }
      var temp = m['Current Temperature'] || '--';
      var cond = m['Conditions'] || '';
      var humidity = m['Humidity'] || '';
      var wind = m['Wind'] || '';
      var clouds = m['Cloud Coverage'] || '';

      var h = '<div class="wthr-main">' +
        '<div class="wthr-icon-wrap">' + Pages.status._weatherConditionIcon(cond) + '</div>' +
        '<div class="wthr-temp">' + esc(fmtNumIn(temp)) + '</div>' +
        '</div>';
      if (cond) h += '<div class="wthr-cond">' + esc(weatherText(cond)) + '</div>';
      var details = [];
      if (humidity) details.push('<span>' + icon('droplet') + ' ' + esc(TV(humidity)) + '</span>');
      if (wind) details.push('<span>' + icon('wind') + ' ' + esc(TV(wind)) + '</span>');
      if (clouds) details.push('<span>' + icon('cloud') + ' ' + esc(TV(clouds)) + '</span>');
      if (details.length) h += '<div class="wthr-details">' + details.join('') + '</div>';
      $body.html(h);
    },

    update: function(data) {
      if (!data) return;
      /* Extract utility line sub-values from status_json Line section */
      Pages.status._extractLineSubs(data);
      /* Extract recent log entries from status_json */
      Pages.status._extractLogs(data);
      /* Extract Time entries for the clock tile */
      Pages.status._extractClockTimes(data);
      var $p = $('#status-panel');
      var saved = UI.saveOpenSections($p);
      $p.html(UI.renderJson(data));
      /* Default all sections to open unless previously collapsed */
      $p.find('.status-section-title').each(function() {
        var key = $(this).text().trim();
        var shouldOpen = (key in saved) ? saved[key] : true;
        $(this).toggleClass('open', shouldOpen).attr('aria-expanded', shouldOpen ? 'true' : 'false');
        $(this).closest('.status-section').children('.status-kv').toggle(shouldOpen);
      });
      UI.bindSectionToggles($p);
    },
    /* Reference "now" for charts. Log timestamps are written in the monitor
     * (Pi) wall-clock and parsed as browser-local, so anchor the axis window to
     * the monitor's current time. Otherwise a browser in a different timezone
     * than the generator shifts the data off the window. Falls back to the
     * browser clock until monitor time is known. */
    _chartNow: function() {
      var snap = this._interpolate(this._monitorSnap);
      if (snap && snap.date && !isNaN(snap.date.getTime())) return snap.date;
      return new Date();
    },
    _initChart: function() {
      var ctx = document.getElementById('pwr-chart');
      if (!ctx || !window.Chart) return;
      var cs = getComputedStyle(document.documentElement);
      var gridC = cs.getPropertyValue('--chart-grid').trim() || 'rgba(148,163,184,.1)';
      var tickC = cs.getPropertyValue('--chart-tick').trim() || '#94a3b8';
      S.chart = new Chart(ctx, {
        type:'line',
        data:{ datasets:[{
          label:TU('kW'), data:[], borderColor:'#3b82f6',
          backgroundColor:'rgba(59,130,246,.1)', tension:0, fill:true,
          pointRadius:3, pointBackgroundColor:'#3b82f6', pointBorderColor:'#3b82f6'
        }]},
        options:{
          responsive:true, maintainAspectRatio:false,
          scales:{
            x:{type:'linear', display:true, grid:{color:gridC}, ticks:{
              color:tickC, maxTicksLimit:8, maxRotation:0, autoSkip:true, font:{size:10},
              callback: function(val) {
                var d = new Date(val);
                var mm = String(d.getMonth()+1).padStart(2,'0');
                var dd = String(d.getDate()).padStart(2,'0');
                var hh = String(d.getHours()).padStart(2,'0');
                var mi = String(d.getMinutes()).padStart(2,'0');
                var span = this.max - this.min;
                /* 7d+: date only */
                if (span > 6 * 86400000) return chartDate(d, mm+'/'+dd);
                /* 24h-7d: date + time */
                if (span > 86400000) return chartDate(d, mm+'/'+dd)+' '+hh+':'+mi;
                return hh+':'+mi;
              }
            },
            afterBuildTicks: function(axis) {
              var span = axis.max - axis.min;
              /* For 7d+: generate ticks at midnight boundaries */
              if (span > 6 * 86400000) {
                var step = span > 20 * 86400000 ? 3 : 1; /* every 3 days for 30d, every day for 7d */
                var ticks = [];
                var d = new Date(axis.min);
                d.setHours(0,0,0,0); d.setDate(d.getDate()+1); /* start at next midnight */
                while (d.getTime() <= axis.max) {
                  ticks.push({value: d.getTime()});
                  d.setDate(d.getDate() + step);
                }
                axis.ticks = ticks;
              }
            }},
            y:{display:true, grid:{color:gridC}, ticks:{color:tickC}, beginAtZero:true}
          },
          plugins:{legend:{display:false},tooltip:{callbacks:{title:function(items){
            if(!items.length)return '';
            var d=new Date(items[0].parsed.x);
            var mm=String(d.getMonth()+1).padStart(2,'0');
            var dd=String(d.getDate()).padStart(2,'0');
            var hh=String(d.getHours()).padStart(2,'0');
            var mi=String(d.getMinutes()).padStart(2,'0');
            return chartDate(d, mm+'/'+dd)+' '+hh+':'+mi;
          }}}}, animation:{duration:400}
        }
      });
    },
    _fetchChartData: function() {
      API.get('power_log_json?power_log_json=43200', 20000).done(function(d) {
        if (!d || !Array.isArray(d)) return;
        /* Parse once — data arrives newest-first; build chronological array */
        var parsed = [];
        for (var i = d.length - 1; i >= 0; i--) {
          var p = d[i];
          var raw = p[0] || '';
          var val = parseFloat(p[1]) || 0;
          var dt = null;
          try {
            /* Expect locale timestamp like "MM/DD/YY HH:MM:SS" */
            var parts = raw.split(' ');
            if (parts.length === 2) {
              var dp = parts[0].split('/');
              var tp = parts[1].split(':');
              if (dp.length === 3 && tp.length >= 2) {
                var yr = parseInt(dp[2], 10);
                if (yr < 100) yr += 2000;
                dt = new Date(yr, parseInt(dp[0], 10) - 1, parseInt(dp[1], 10),
                              parseInt(tp[0], 10), parseInt(tp[1], 10), parseInt(tp[2] || 0, 10));
              }
            }
          } catch(e) {}
          parsed.push({ raw: raw, val: val, date: dt });
        }
        S.chartRawData = parsed;
        var $active = $('#tile-grid .chart-btn.active');
        var mins = $active.length ? $active.data('mins') : 43200;
        Pages.status._loadChart(mins);
      });
    },
    _loadChart: function(mins) {
      var data = S.chartRawData;
      if (!S.chart || !data) return;
      var now = this._chartNow();
      var cutoff = new Date(now.getTime() - mins * 60000);
      var points = [];
      for (var i = 0; i < data.length; i++) {
        var p = data[i];
        if (!p.date) continue;
        if (p.date < cutoff) continue;
        points.push({x: p.date.getTime(), y: p.val});
      }
      /* No data in range: flat line at last known value (usually 0) */
      if (!points.length && data.length) {
        var last = 0;
        for (var j = data.length - 1; j >= 0; j--) {
          if (data[j].date) { last = data[j].val; break; }
        }
        points = [{x: cutoff.getTime(), y: last}, {x: now.getTime(), y: last}];
      }
      /* Extrapolate edges: extend first value back to cutoff, last value forward to now */
      if (points.length) {
        if (points[0].x > cutoff.getTime()) {
          points.unshift({x: cutoff.getTime(), y: points[0].y});
        }
        if (points[points.length-1].x < now.getTime()) {
          points.push({x: now.getTime(), y: points[points.length-1].y});
        }
      }
      /* Remove any leftover no-data overlay */
      var $wrap = $('#pwr-chart').closest('.chart-wrap');
      $wrap.find('.chart-nodata').remove();
      /* Set time bounds so the axis is proportional */
      S.chart.options.scales.x.min = cutoff.getTime();
      S.chart.options.scales.x.max = now.getTime();
      S.chart.data.datasets[0].data = points;
      S.chart.update();
    },

    /* --- Temperature chart tiles --- */
    _tempCharts: {},  /* { sensorName: { chart, rawData } } */

    _tempChartTileHtml: function(sensorName) {
      var key = 'tempchart-' + Store.slugify(sensorName);
      var chartSize = Store.getChartSize() || 'xl';
      return '<div class="tile tile-chart tile-' + esc(chartSize) + '" role="listitem" data-tile="' + esc(key) + '" data-size="' + esc(chartSize) + '" data-sensor="' + esc(sensorName) + '" draggable="false">' +
        '<button type="button" class="tile-hide-btn" title="' + esc(T('Hide tile')) + '" tabindex="-1" aria-hidden="true">&times;</button>' +
        '<div class="tile-drag-handle" title="' + esc(T('Drag to reorder')) + '" aria-hidden="true">' + icon('monitor') + '</div>' +
        '<div class="tile-edit-controls" style="display:none" aria-hidden="true"><div class="tile-ctrl-row">' +
        '<span class="tile-ctrl-label">' + esc(T('Width')) + '</span>' +
        '<button type="button" class="chart-size-btn' + (chartSize==='md'?' active':'') + '" data-csz="md" title="' + esc(T('1 column')) + '" tabindex="-1">1</button>' +
        '<button type="button" class="chart-size-btn' + (chartSize==='lg'?' active':'') + '" data-csz="lg" title="' + esc(T('2 columns')) + '" tabindex="-1">2</button>' +
        '<button type="button" class="chart-size-btn' + (chartSize==='xl'?' active':'') + '" data-csz="xl" title="' + esc(T('3 columns')) + '" tabindex="-1">3</button>' +
        '</div></div>' +
        '<h2 class="tile-title">' + esc(T(sensorName, 'label')) + '</h2>' +
        '<div class="chart-wrap" aria-hidden="true"><canvas id="temp-chart-' + esc(Store.slugify(sensorName)) + '"></canvas></div>' +
        '<div class="chart-controls" aria-label="' + esc(T('Chart time range')) + '">' +
        '<button type="button" class="chart-btn" data-mins="60" data-sensor="' + esc(sensorName) + '">' + esc(fmtUnit(1, 'hour')) + '</button>' +
        '<button type="button" class="chart-btn" data-mins="360" data-sensor="' + esc(sensorName) + '">' + esc(fmtUnit(6, 'hour')) + '</button>' +
        '<button type="button" class="chart-btn active" data-mins="1440" data-sensor="' + esc(sensorName) + '">' + esc(fmtUnit(24, 'hour')) + '</button>' +
        '<button type="button" class="chart-btn" data-mins="10080" data-sensor="' + esc(sensorName) + '">' + esc(fmtUnit(7, 'day')) + '</button>' +
        '<button type="button" class="chart-btn" data-mins="43200" data-sensor="' + esc(sensorName) + '">' + esc(fmtUnit(30, 'day')) + '</button>' +
        '</div></div>';
    },

    _initTempChart: function(sensorName) {
      var slug = Store.slugify(sensorName);
      var ctx = document.getElementById('temp-chart-' + slug);
      if (!ctx || !window.Chart) return;
      var cs = getComputedStyle(document.documentElement);
      var gridC = cs.getPropertyValue('--chart-grid').trim() || 'rgba(148,163,184,.1)';
      var tickC = cs.getPropertyValue('--chart-tick').trim() || '#94a3b8';
      var chart = new Chart(ctx, {
        type:'line',
        data:{ datasets:[{
          label:'°', data:[], borderColor:'#f59e0b',
          backgroundColor:'rgba(245,158,11,.1)', tension:0, fill:true,
          pointRadius:0, pointBackgroundColor:'#f59e0b', pointBorderColor:'#f59e0b'
        }]},
        options:{
          responsive:true, maintainAspectRatio:false,
          scales:{
            x:{type:'linear', display:true, grid:{color:gridC}, ticks:{
              color:tickC, maxTicksLimit:8, maxRotation:0, autoSkip:true, font:{size:10},
              callback: function(val) {
                var d = new Date(val);
                var mm = String(d.getMonth()+1).padStart(2,'0');
                var dd = String(d.getDate()).padStart(2,'0');
                var hh = String(d.getHours()).padStart(2,'0');
                var mi = String(d.getMinutes()).padStart(2,'0');
                var span = this.max - this.min;
                if (span > 6 * 86400000) return chartDate(d, mm+'/'+dd);
                if (span > 86400000) return chartDate(d, mm+'/'+dd)+' '+hh+':'+mi;
                return hh+':'+mi;
              }
            },
            afterBuildTicks: function(axis) {
              var span = axis.max - axis.min;
              if (span > 6 * 86400000) {
                var step = span > 20 * 86400000 ? 3 : 1;
                var ticks = [];
                var d = new Date(axis.min);
                d.setHours(0,0,0,0); d.setDate(d.getDate()+1);
                while (d.getTime() <= axis.max) {
                  ticks.push({value: d.getTime()});
                  d.setDate(d.getDate() + step);
                }
                axis.ticks = ticks;
              }
            }},
            y:{display:true, grid:{color:gridC}, ticks:{color:tickC}}
          },
          plugins:{legend:{display:false},tooltip:{callbacks:{title:function(items){
            if(!items.length)return '';
            var d=new Date(items[0].parsed.x);
            var mm=String(d.getMonth()+1).padStart(2,'0');
            var dd=String(d.getDate()).padStart(2,'0');
            var hh=String(d.getHours()).padStart(2,'0');
            var mi=String(d.getMinutes()).padStart(2,'0');
            return chartDate(d, mm+'/'+dd)+' '+hh+':'+mi;
          }}}}, animation:{duration:400}
        }
      });
      this._tempCharts[sensorName] = { chart: chart, rawData: null };
    },

    _fetchTempChartData: function(sensorName, mins) {
      var self = Pages.status;
      if (!mins) {
        var key = 'tempchart-' + Store.slugify(sensorName);
        var $active = $('[data-tile="' + key + '"] .chart-btn.active');
        mins = $active.length ? $active.data('mins') : 1440;
      }
      API.get('sensor_log_json?sensor_log_json=' + mins + '&sensor=' + encodeURIComponent(sensorName), 20000).done(function(d) {
        if (!d || !Array.isArray(d)) return;
        var parsed = [];
        for (var i = d.length - 1; i >= 0; i--) {
          var p = d[i];
          var raw = p[0] || '';
          var val = parseFloat(p[1]) || 0;
          var dt = null;
          try {
            var parts = raw.split(' ');
            if (parts.length === 2) {
              var dp = parts[0].split('/');
              var tp = parts[1].split(':');
              if (dp.length === 3 && tp.length >= 2) {
                var yr = parseInt(dp[2], 10);
                if (yr < 100) yr += 2000;
                dt = new Date(yr, parseInt(dp[0], 10) - 1, parseInt(dp[1], 10),
                              parseInt(tp[0], 10), parseInt(tp[1], 10), parseInt(tp[2] || 0, 10));
              }
            }
          } catch(e) {}
          parsed.push({ raw: raw, val: val, date: dt });
        }
        self._loadTempChart(sensorName, mins, parsed);
      });
    },

    _loadTempChart: function(sensorName, mins, parsed) {
      var entry = this._tempCharts[sensorName];
      if (!entry || !entry.chart) return;
      if (!parsed) { this._fetchTempChartData(sensorName, mins); return; }
      var now = this._chartNow();
      var cutoff = new Date(now.getTime() - mins * 60000);
      var points = [];
      for (var i = 0; i < parsed.length; i++) {
        var p = parsed[i];
        if (!p.date) continue;
        points.push({x: p.date.getTime(), y: p.val});
      }
      if (!points.length) {
        points = [{x: cutoff.getTime(), y: 0}, {x: now.getTime(), y: 0}];
      }
      if (points.length) {
        if (points[0].x > cutoff.getTime()) {
          points.unshift({x: cutoff.getTime(), y: points[0].y});
        }
        if (points[points.length-1].x < now.getTime()) {
          points.push({x: now.getTime(), y: points[points.length-1].y});
        }
      }
      entry.chart.options.scales.x.min = cutoff.getTime();
      entry.chart.options.scales.x.max = now.getTime();
      entry.chart.data.datasets[0].data = points;
      entry.chart.update();
    },

    /* --- Clock tile (dual-time: Monitor + Generator) --- */
    _clockTimer: null,
    _monitorSnap: null,   /* { epoch, receivedAt } */
    _generatorSnap: null,
    _STALE_MS: 10000,

    /**
     * Parse genmon time string like "Saturday March 07, 2026 19:16:39"
     * or "Saturday March 7, 2026 19:17" (no seconds). Returns epoch ms or null.
     */
    _parseTimeStr: function(s) {
      var p = parseEnglishDate(s);
      if (!p) return null;
      return { epoch: new Date(p.y, p.mo - 1, p.d, p.h, p.mi, p.s).getTime(), hasSeconds: p.hasSeconds };
    },

    /** Monitor and generator time from gui_status_json DateISO (local time,
     *  ISO 8601). Once a time has come this way, the status_json strings are
     *  no longer read for it; an empty value keeps the strings. */
    _isoClock: {},
    _setClockISO: function(iso) {
      var self = Pages.status, now = Date.now();
      [['MonitorTime', '_monitorSnap'], ['GeneratorTime', '_generatorSnap']].forEach(function(x) {
        var p = parseISOLocal(iso[x[0]]);
        self._isoClock[x[0]] = !!p;
        if (p) self[x[1]] = {epoch: new Date(p.y, p.mo - 1, p.d, p.h, p.mi, p.s).getTime(),
                             receivedAt: now, hasSeconds: p.hasSeconds};
      });
    },

    /** Extract recent log entries from status_json "Last Log Entries" section.
     *  Caches on S._cachedLogs for fallback when gui_status_json lacks RecentLogs. */
    _extractLogs: function(data) {
      if (!data) return;
      var items = data.Status || data;
      if (!Array.isArray(items)) return;
      for (var i = 0; i < items.length; i++) {
        var obj = items[i];
        if (obj && obj['Last Log Entries']) {
          var lle = obj['Last Log Entries'];
          var logs = lle.Logs || lle;
          if (logs && typeof logs === 'object' && Object.keys(logs).length) {
            S._cachedLogs = logs;
          }
          return;
        }
      }
    },

    /** Extract utility line sub-values from status_json Line section.
     *  Maps "Utility Max Voltage" etc. to the field names used by INFO_TILES. */
    _extractLineSubs: function(data) {
      if (!data) return;
      var fieldMap = {
        'Utility Max Voltage': 'UtilityMaxVoltage',
        'Utility Min Voltage': 'UtilityMinVoltage',
        'Utility Threshold Voltage': 'UtilityThresholdVoltage'
      };
      var items = data.Status || data;
      if (!Array.isArray(items)) return;
      for (var i = 0; i < items.length; i++) {
        var obj = items[i];
        if (obj && obj.Line && Array.isArray(obj.Line)) {
          var subs = {};
          for (var li = 0; li < obj.Line.length; li++) {
            var entry = obj.Line[li];
            for (var k in entry) {
              if (entry.hasOwnProperty(k) && fieldMap[k]) {
                subs[fieldMap[k]] = entry[k];
              }
            }
          }
          S._lineSubs = subs;
          return;
        }
      }
    },

    /** Extract Monitor Time / Generator Time from status_json data */
    _extractClockTimes: function(data) {
      if (!data) return;
      var self = Pages.status, timeArr = null;
      /* status_json returns {Status:[...,{Time:[...]},...]}} */
      var arr = Array.isArray(data) ? data
              : (data.Status && Array.isArray(data.Status)) ? data.Status
              : null;
      if (arr) {
        for (var i = 0; i < arr.length; i++) {
          if (arr[i] && arr[i].Time) { timeArr = arr[i].Time; break; }
        }
      } else if (data.Time) { timeArr = data.Time; }
      if (!Array.isArray(timeArr)) return;
      var now = Date.now();
      for (var j = 0; j < timeArr.length; j++) {
        var e = timeArr[j];
        if (e['Monitor Time'] && !self._isoClock.MonitorTime)     { var mt = self._parseTimeStr(e['Monitor Time']);   if (mt) self._monitorSnap   = {epoch:mt.epoch, receivedAt:now, hasSeconds:mt.hasSeconds}; }
        if (e['Generator Time'] && !self._isoClock.GeneratorTime) { var gt = self._parseTimeStr(e['Generator Time']); if (gt) self._generatorSnap = {epoch:gt.epoch, receivedAt:now, hasSeconds:gt.hasSeconds}; }
      }
    },

    /** Advance snapshot by wall-clock elapsed time; flag stale after 10 s */
    _interpolate: function(snap) {
      if (!snap) return null;
      var elapsed = Date.now() - snap.receivedAt;
      var epoch = snap.hasSeconds ? snap.epoch + elapsed : snap.epoch;
      return { date: new Date(epoch), stale: elapsed > Pages.status._STALE_MS, hasSeconds: snap.hasSeconds };
    },

    _initClock: function() {
      var self = Pages.status;
      self._renderClock();
      clearInterval(self._clockTimer);
      self._clockTimer = setInterval(function() { self._renderClock(); }, 1000);
    },

    _renderClock: function() {
      var $f = $('#clock-face');
      if (!$f.length) { clearInterval(Pages.status._clockTimer); return; }
      var self = Pages.status;
      var mSnap = self._interpolate(self._monitorSnap);
      var gSnap = self._interpolate(self._generatorSnap);
      if (Store.get('clockMode', 'digital') === 'analog') {
        self._renderAnalogClock($f, mSnap, gSnap);
      } else {
        self._renderDigitalClock($f, mSnap, gSnap);
      }
    },

    _renderDigitalClock: function($f, mSnap, gSnap) {
      var pad = function(n) { return n < 10 ? '0'+n : ''+n; };
      var timeBlock = function(snap, label, cssClass) {
        if (!snap) return '<div class="clk-block ' + cssClass + ' clock-stale">' +
          '<div class="clk-lbl">' + label + '</div>' +
          '<div class="clk-time"><span class="clk-digits">--:--</span></div></div>';
        var d = snap.date, h = d.getHours(), use24 = S.use24Hour;
        var ampm = dayPeriod(h), hDisp = use24 ? h : (h % 12 || 12);
        return '<div class="clk-block ' + cssClass + (snap.stale ? ' clock-stale' : '') + '">' +
          '<div class="clk-lbl">' + label + '</div>' +
          '<div class="clk-time">' +
            '<span class="clk-digits">' + pad(hDisp) + '<span class="clk-sep">:</span>' + pad(d.getMinutes()) + '</span>' +
            (snap.hasSeconds
              ? '<span class="clk-right"><span class="clk-sec">' + pad(d.getSeconds()) + '</span>' +
                (use24 ? '' : '<span class="clk-ampm">' + ampm + '</span>') + '</span>'
              : (use24 ? '' : '<span class="clk-right"><span class="clk-ampm">' + ampm + '</span></span>')
            ) +
          '</div></div>';
      };
      var dateLine = '';
      if (mSnap && mSnap.date) {
        var d = mSnap.date;
        dateLine = esc(fmtDate({y: d.getFullYear(), mo: d.getMonth() + 1, d: d.getDate()},
                               {weekday: 'long', month: 'short', day: 'numeric'}) || d.toDateString());
      }
      $f.removeClass('clock-analog-wrap').html(
        '<div class="clock-digital clock-dual">' +
          timeBlock(mSnap, T('Monitor'), 'clk-mon') +
          '<div class="clk-divider"></div>' +
          timeBlock(gSnap, T('Generator'), 'clk-gen') +
          (dateLine ? '<div class="clock-date">' + dateLine + '</div>' : '') +
        '</div>'
      );
    },

    _renderAnalogClock: function($f, mSnap, gSnap) {
      var snap = mSnap || gSnap;
      if (!snap) {
        if (!$f.find('.analog-clock-svg').length)
          $f.html('<div class="text-muted" style="font-size:.75rem;text-align:center;padding:12px">' + esc(T('Waiting for time data\u2026')) + '</div>');
        return;
      }
      var now = snap.date;
      var h = now.getHours() % 12, m = now.getMinutes(), s = now.getSeconds();
      var hAngle = (h + m/60) * 30, mAngle = (m + s/60) * 6, sAngle = s * 6;
      if (!$f.find('.analog-clock-svg').length) {
        var svg = '<svg class="analog-clock-svg" viewBox="0 0 100 100" width="100%" height="100%">' +
          '<defs><filter id="clk-shadow" x="-10%" y="-10%" width="120%" height="120%">' +
            '<feDropShadow dx="0" dy="1" stdDeviation="1.5" flood-opacity=".15"/></filter></defs>' +
          '<circle cx="50" cy="50" r="48" fill="var(--clock-face)" stroke="var(--clock-ring)" stroke-width="1.2" filter="url(#clk-shadow)"/>' +
          '<circle cx="50" cy="50" r="46" fill="none" stroke="var(--clock-inner-ring)" stroke-width="0.3"/>';
        var nums = {0:'12', 3:'3', 6:'6', 9:'9'};
        for (var i = 0; i < 12; i++) {
          var a = i * 30, rad = (a - 90) * Math.PI / 180;
          if (nums[i] !== undefined) {
            var nr = 37;
            svg += '<text x="'+(50+nr*Math.cos(rad))+'" y="'+(50+nr*Math.sin(rad))+'" ' +
              'text-anchor="middle" dominant-baseline="central" ' +
              'fill="var(--clock-tick-major)" font-size="7" font-weight="600" ' +
              'font-family="system-ui,sans-serif">' + nums[i] + '</text>';
          } else {
            var r1 = 41, r2 = 44;
            svg += '<line x1="'+(50+r1*Math.cos(rad))+'" y1="'+(50+r1*Math.sin(rad))+'" ' +
              'x2="'+(50+r2*Math.cos(rad))+'" y2="'+(50+r2*Math.sin(rad))+'" ' +
              'stroke="var(--clock-tick-minor)" stroke-width=".7" stroke-linecap="round"/>';
          }
        }
        for (var mi = 0; mi < 60; mi++) {
          if (mi % 5 === 0) continue;
          var ma = mi * 6, mrad = (ma - 90) * Math.PI / 180;
          svg += '<circle cx="'+(50+43*Math.cos(mrad))+'" cy="'+(50+43*Math.sin(mrad))+'" r=".35" fill="var(--clock-dot)"/>';
        }
        svg += '<path id="clk-h" d="M48.5,50 L50,22 L51.5,50 Z" fill="var(--clock-hour)" stroke="var(--clock-hour)" stroke-width=".3" stroke-linejoin="round"/>' +
          '<path id="clk-m" d="M49.2,50 L50,14 L50.8,50 Z" fill="var(--clock-minute)" stroke="var(--clock-minute)" stroke-width=".2" stroke-linejoin="round"/>' +
          '<line id="clk-s" x1="50" y1="56" x2="50" y2="12" stroke="var(--accent)" stroke-width=".6" stroke-linecap="round"/>' +
          '<circle cx="50" cy="50" r="2.5" fill="var(--clock-hub)" stroke="var(--clock-hub-ring)" stroke-width=".5"/>' +
          '<circle cx="50" cy="50" r="1.2" fill="var(--accent)"/>' +
          '<text id="clk-lbl" x="50" y="66" text-anchor="middle" fill="var(--clock-tick-minor)" font-size="4" font-family="system-ui,sans-serif">' + esc(T('Monitor')) + '</text>' +
          '</svg>' +
          '<div id="clk-gen-line" class="clock-gen-line"></div>';
        $f.addClass('clock-analog-wrap').html(svg);
      }
      $f.find('#clk-h').attr('transform', 'rotate('+hAngle+' 50 50)');
      $f.find('#clk-m').attr('transform', 'rotate('+mAngle+' 50 50)');
      $f.find('#clk-s').toggle(!!snap.hasSeconds).attr('transform', 'rotate('+sAngle+' 50 50)');
      $f.find('.analog-clock-svg').toggleClass('clock-stale-svg', !!snap.stale);
      /* Generator time line below dial */
      var pad = function(n) { return n < 10 ? '0'+n : ''+n; };
      var $gl = $f.find('#clk-gen-line');
      if (gSnap && gSnap.date) {
        var gd = gSnap.date, gh = gd.getHours(), use24 = S.use24Hour;
        var gampm = dayPeriod(gh), ghDisp = use24 ? gh : (gh % 12 || 12);
        var gTime = pad(ghDisp) + ':' + pad(gd.getMinutes()) + (gSnap.hasSeconds ? ':' + pad(gd.getSeconds()) : '');
        $gl.text(T('Gen {time}', {time: gTime + (use24 ? '' : ' ' + gampm)}))
           .toggleClass('clock-stale', !!gSnap.stale);
      } else {
        $gl.text(T('Gen {time}', {time: '--:--'}));
      }
    }
  },

  /* ========== MAINTENANCE ========== */
  maintenance: {
    cmd: 'maint_json',
    _CMD_INFO: {
      starttransfer: {title:'Start Generator + Transfer', cls:'btn-success', desc:'Generator will start, warm up, then activate the transfer switch. Your house will run on generator power.'},
      start:         {title:'Start Generator (No Transfer)', cls:'btn-primary', desc:'Generator will start, warm up and run idle without activating the transfer switch. Your house stays on utility power.'},
      startexercise: {title:'Start Exercise (Quiet Mode)', cls:'btn-outline', desc:'Generator will start in reduced speed mode (quiet mode) without activating the transfer switch. This does NOT start a timed exercise cycle; the generator keeps running until it is stopped. The engine state will show as RUNNING but the engine will run at reduced speed (e.g. quiet mode).'},
      stop:          {title:'Stop Generator', cls:'btn-danger', desc:'Generator will stop. If it is powering a load, the transfer switch will deactivate first and there will be a cool-down period.'},
      auto:          {title:'Auto', cls:'btn-outline', desc:'Generator will automatically start and transfer in case of a power outage. This is the normal operating mode.'},
      off:           {title:'Off', cls:'btn-outline', desc:'Generator is turned off and will NOT start automatically in case of a power outage.'},
      manual:        {title:'Manual', cls:'btn-outline', desc:'Generator will start, warm up and run idle without activating the transfer switch.'},
      resetalarm:    {title:'Reset Alarm', cls:'btn-danger', desc:'Reset the alarm condition on your generator.'},
      ackalarm:      {title:'Acknowledge Alarm', cls:'btn-outline', desc:'Acknowledge the alarm condition on your generator.'}
    },
    render: function($c) {
      var info = S.startInfo;
      var h = '<div class="page-title">' + icon('maintenance') + ' ' + esc(T('Maintenance')) + '</div>';

      /* ── Generator Control ── */
      if (info.RemoteCommands || info.RemoteExercise || info.RemoteButtons || info.ResetAlarms || info.AckAlarms) {
        h += '<div class="card mb-2"><div class="card-header">' + icon('power') + ' ' + esc(T('Generator Control')) + '</div><div class="card-body">';
        h += '<div id="sw-state" class="maint-switch-state mb-2">' +
          '<span class="kv-key">' + esc(T('Current Switch Position')) + '</span> ' +
          '<span class="maint-sw-badge">' + esc(T(S.switchState, 'value')) + '</span></div>';

        /* Generator actions */
        if (info.RemoteCommands || info.RemoteExercise) {
          h += '<div class="maint-cmd-section">' +
            '<div class="maint-cmd-label">' + esc(T('Generator Actions')) + '</div>' +
            '<p class="form-hint" style="margin:0 0 8px">' +
            (info.RemoteCommands ? esc(T('Start or stop the generator. Starting with transfer powers your house from the generator.')) : '') +
            (info.RemoteCommands && info.RemoteExercise ? ' ' : '') +
            (info.RemoteExercise ? esc(T('Start Exercise runs the generator in reduced speed (quiet) mode; it is not a timed exercise cycle.')) : '') +
            '</p>' +
            '<div class="btn-group flex-wrap">';
          if (info.RemoteCommands && info.RemoteTransfer)
            h += '<button class="btn btn-success btn-sm" data-cmd="starttransfer">'+btnIcon('play')+' '+esc(T('Start + Transfer'))+'</button>';
          if (info.RemoteCommands)
            h += '<button class="btn btn-primary btn-sm" data-cmd="start">'+btnIcon('play')+' '+esc(T('Start (No Transfer)'))+'</button>';
          if (info.RemoteExercise)
            h += '<button class="btn btn-outline btn-sm" data-cmd="startexercise" title="' +
              esc(T(Pages.maintenance._CMD_INFO.startexercise.desc)) + '">'+btnIcon('play')+' '+esc(T('Start Exercise (Quiet)'))+'</button>';
          if (info.RemoteCommands)
            h += '<button class="btn btn-danger btn-sm" data-cmd="stop">'+btnIcon('stop')+' '+esc(T('Stop Generator'))+'</button>';
          h += '</div></div>';
        }

        /* Switch position */
        if (info.RemoteButtons) {
          h += '<div class="maint-cmd-section">' +
            '<div class="maint-cmd-label">' + esc(T('Switch Position')) + '</div>' +
            '<p class="form-hint" style="margin:0 0 8px">' + esc(T('Set the generator\'s operating mode. Auto is the normal setting for automatic outage protection.')) + '</p>' +
            '<div class="btn-group flex-wrap">' +
            '<button class="btn btn-outline btn-sm" data-cmd="auto">' + esc(T('Auto', 'value')) + '</button>' +
            '<button class="btn btn-outline btn-sm" data-cmd="off">' + esc(T('Off', 'value')) + '</button>' +
            '<button class="btn btn-outline btn-sm" data-cmd="manual">' + esc(T('Manual', 'value')) + '</button>' +
            '</div></div>';
        }

        /* Alarms */
        if (info.ResetAlarms || info.AckAlarms) {
          h += '<div class="maint-cmd-section">' +
            '<div class="maint-cmd-label">' + esc(T('Alarm Control')) + '</div>' +
            '<div class="btn-group flex-wrap">';
          if (info.ResetAlarms)
            h += '<button class="btn btn-danger btn-sm" data-cmd="resetalarm">'+btnIcon('refresh')+' '+esc(T('Reset Alarm'))+'</button>';
          if (info.AckAlarms)
            h += '<button class="btn btn-outline btn-sm" data-cmd="ackalarm">'+btnIcon('check')+' '+esc(T('Acknowledge Alarm'))+'</button>';
          h += '</div></div>';
        }
        h += '</div></div>';
      }

      /* ── Exercise Schedule ── */
      if (info.ExerciseControls) {
        h += '<div class="card mb-2"><div class="card-header">' + icon('clock') + ' ' + esc(T('Exercise Schedule')) + '</div><div class="card-body">' +
          '<div id="ex-info" class="maint-exercise-current mb-2">' + esc(T('Loading…')) + '</div>' +
          '<div id="ex-data"></div>' +
          '<div class="form-row">' +
          '<div class="form-group"><label class="form-label">' + esc(T('Day')) + '</label>' +
          '<select class="form-select" id="ex-day">' +
          'Monday,Tuesday,Wednesday,Thursday,Friday,Saturday,Sunday'.split(',').map(function(d){
            return '<option value="'+d+'">'+esc(T(d, 'value'))+'</option>';
          }).join('') + '</select></div>' +
          '<div class="form-group"><label class="form-label">' + esc(T('Time')) + '</label>' +
          TimeInput.html('ex-time', '12:00') + '</div>' +
          '<div class="form-group"><label class="form-label">' + esc(T('Frequency')) + '</label>' +
          '<select class="form-select" id="ex-freq">' +
          ['Weekly', 'Biweekly', 'Monthly'].map(function(f) {
            return '<option value="'+f+'">'+esc(T(f, 'value'))+'</option>';
          }).join('') + '</select></div></div>';
        if (info.WriteQuietMode)
          h += '<div class="mb-2"><label class="checkbox-label"><input type="checkbox" id="ex-quiet"> ' + esc(T('Quiet Mode')) + '</label>' +
            '<div class="form-hint">' + esc(T('Exercise without engaging the transfer switch')) + '</div></div>';
        h += '<div class="form-actions" style="border:none;padding:0;margin:0">' +
          '<button class="btn btn-primary btn-sm" id="ex-save">'+btnIcon('save')+' '+esc(T('Save Schedule'))+'</button></div></div></div>';
      }

      /* ── Set Generator Time ── */
      if (info.SetGenTime) {
        h += '<div class="card mb-2"><div class="card-header">' + icon('clock') + ' ' + esc(T('Generator Time')) + '</div><div class="card-body">' +
          '<p class="form-hint" style="margin:0 0 10px">' + esc(T('Synchronize the generator\'s internal clock with the monitor\'s system time. This may take up to one minute.')) + '</p>' +
          '<button class="btn btn-outline btn-sm" id="maint-settime">'+btnIcon('clock')+' '+esc(T('Set Generator Time'))+'</button></div></div>';
      }

      /* ── Reset Power Log / Fuel Estimates ── */
      if (info.PowerGraph) {
        h += '<div class="card mb-2"><div class="card-header">' + icon('trash') + ' ' + esc(T('Reset Power Log & Fuel Estimate')) + '</div><div class="card-body">' +
          '<p class="form-hint" style="margin:0 0 10px">' + esc(T('Clear the power log and reset fuel consumption estimates. Use this after refilling your fuel tank so the fuel estimate starts fresh.')) + '</p>' +
          '<button class="btn btn-danger btn-sm" id="maint-reset-power">'+btnIcon('trash')+' '+esc(T('Reset Power Log & Fuel Estimate'))+'</button></div></div>';
      }

      /* ── Custom buttons ── */
      if (info.buttons && info.buttons.length) {
        h += '<div class="card mb-2"><div class="card-header">' + icon('cpu') + ' ' + esc(T('Custom Commands')) + '</div><div class="card-body">';
        info.buttons.forEach(function(b, idx) {
          var inputs = (b.command_sequence || []).filter(function(c){ return !!c.input_title; });
          var hasInputs = inputs.length > 0;
          h += '<div class="custom-cmd-group mb-2">';
          h += '<div class="custom-cmd-row">';
          h += '<button class="btn btn-outline btn-sm custom-btn" data-bi="'+idx+'">' + esc(T(b.title, 'button')) + '</button>';
          if (hasInputs) {
            b.command_sequence.forEach(function(c, ci) {
              if (!c.input_title) return;
              h += ' <input type="text" class="input input-sm custom-cmd-input" id="cmd-input-'+idx+'-'+ci+'"' +
                ' placeholder="' + esc(T(c.input_title)) + '"' +
                ' style="width:140px;display:inline-block">';
            });
          }
          h += '</div>';
          /* Tooltips shown inline (like the Settings page) instead of as hover popups.
             A button-level tooltip (same level as onewordcommand) describes the whole
             command; each command_sequence input may also define its own tooltip. */
          if (b.tooltip) h += '<div class="form-hint">' + esc(T(b.tooltip)) + '</div>';
          if (hasInputs) {
            b.command_sequence.forEach(function(c) {
              if (!c.input_title || !c.tooltip) return;
              var prefix = inputs.length > 1 ? esc(T(c.input_title)) + ': ' : '';
              h += '<div class="form-hint">' + prefix + esc(T(c.tooltip)) + '</div>';
            });
          }
          h += '</div>';
        });
        h += '</div></div>';
      }

      /* ── Maintenance data from backend ── */
      h += '<div id="maint-data"><div class="text-muted text-center">' + esc(T('Loading…')) + '</div></div>';

      $c.html(h);

      /* ── Populate exercise from gui_status ── */
      Pages.maintenance._populateExercise();

      /* ── Remote command handler ── */
      $c.on('click', '[data-cmd]', function() {
        var cmd = $(this).data('cmd');
        if (info.LoginActive && !S.writeAccess) { Modal.alert(T('Denied'), T('Write access required.')); return; }
        var ci = Pages.maintenance._CMD_INFO[cmd];
        var msg = ci ? T(ci.desc) : T('Send command: {command}?', {command: cmd});
        Modal.confirm(ci ? T(ci.title) : T('Confirm'), msg, function() {
          API.set('setremote', cmd).done(function(){ Modal.alert(T('Sent'), T('Command sent: {command}.', {command: ci ? T(ci.title) : cmd})); });
        });
      });

      /* ── Save exercise ── */
      $('#ex-save').on('click', function() {
        if (info.LoginActive && !S.writeAccess) { Modal.alert(T('Denied'), T('Write access required.')); return; }
        var val = $('#ex-day').val()+','+TimeInput.get('ex-time')+','+$('#ex-freq').val();
        API.set('setexercise', val).done(function(){ Modal.alert(T('Saved'), T('Exercise schedule updated.')); })
          .fail(function(){ Modal.alert(T('Error'), T('Failed to save.')); });
        if (info.WriteQuietMode) API.set('setquiet', $('#ex-quiet').is(':checked')?'On':'Off');
      });

      /* ── Set Generator Time ── */
      $('#maint-settime').on('click', function() {
        if (info.LoginActive && !S.writeAccess) { Modal.alert(T('Denied'), T('Write access required.')); return; }
        Modal.confirm(T('Set Generator Time'),
          T('Synchronize the generator clock with the monitor system time? This may take up to one minute.'),
          function() {
            API.set('settime', ' ').done(function(){ Modal.alert(T('OK'), T('Generator time set.')); })
              .fail(function(){ Modal.alert(T('Error'), T('Failed to set time.')); });
          });
      });

      /* ── Reset Power Log ── */
      $('#maint-reset-power').on('click', function() {
        if (info.LoginActive && !S.writeAccess) { Modal.alert(T('Denied'), T('Write access required.')); return; }
        Modal.confirm(T('Reset Power Log'),
          T('This will delete the power log and reset fuel consumption estimates. Use this after refilling your fuel tank. Continue?'),
          function() {
            API.set('power_log_clear', ' ').done(function(){ Modal.alert(T('OK'), T('Power log and fuel estimate have been reset.')); })
              .fail(function(){ Modal.alert(T('Error'), T('Failed to reset power log.')); });
          });
      });

      /* ── Custom button handler ── */
      $c.on('click', '.custom-btn', function() {
        var idx = $(this).data('bi');
        var b = info.buttons[idx];
        if (!b) return;
        if (b.command_sequence && b.command_sequence.length) {
          var seq = JSON.parse(JSON.stringify(b.command_sequence));
          /* Gather values from inline inputs */
          var valid = true;
          seq.forEach(function(c, ci) {
            if (!c.input_title) return;
            var val = $('#cmd-input-'+idx+'-'+ci).val() || '';
            if (c.bounds_regex) {
              try {
                if (!new RegExp(c.bounds_regex).test(val)) {
                  Modal.alert(T('Invalid Input'), T('Value for "{name}" does not match the required format.', {name: T(c.input_title)}));
                  valid = false;
                  return;
                }
              } catch(e) { /* bad regex, skip check */ }
            }
            if (c.type === 'int') {
              c.value = parseInt(val, 10) || 0;
            } else {
              c.value = val;
            }
          });
          if (!valid) return;
          Modal.confirm(T('Confirm'), T('Execute command: {command}?', {command: T(b.title, 'button')}), function() {
            API.set('set_button_command', JSON.stringify([{onewordcommand: b.onewordcommand || b.title, command_sequence: seq}]))
              .done(function(r){ var msg = String(r).trim().replace(/^"+|"+$/g, ''); Modal.alert(T('Done'), msg === 'OK' ? T('Command executed.') : serverText(msg)); })
              .fail(function(){ Modal.alert(T('Error'), T('Failed to send command.')); });
          });
        } else {
          Modal.confirm(T('Confirm'), T('Execute command: {command}?', {command: T(b.title, 'button')}), function() {
            API.set('set_button_command', JSON.stringify(b.onewordcommand||b.title))
              .done(function(r){ var msg = String(r).trim().replace(/^"+|"+$/g, ''); Modal.alert(T('Done'), msg === 'OK' ? T('Command executed.') : serverText(msg)); });
          });
        }
      });
    },
    _populateExercise: function() {
      /* Try to get current exercise schedule from last polled gui_status into form */
      API.get('gui_status_json').done(function(d) {
        if (!d || !d.ExerciseInfo) return;
        var ei = d.ExerciseInfo;
        if (ei.Day) $('#ex-day').val(ei.Day);
        if (ei.Hour != null && ei.Minute != null)
          TimeInput.set('ex-time', String(ei.Hour).padStart(2,'0')+':'+String(ei.Minute).padStart(2,'0'));
        if (ei.Frequency) $('#ex-freq').val(ei.Frequency);
        if (ei.QuietMode === 'On') $('#ex-quiet').prop('checked', true);
        /* show current schedule text */
        var txt = T(ei.Frequency||'Weekly', 'value')+' '+(ei.Day ? T(ei.Day, 'value') : '')+' '+
          String(ei.Hour||0).padStart(2,'0')+':'+String(ei.Minute||0).padStart(2,'0');
        if (ei.QuietMode) txt += ' — ' + T('Quiet Mode') + ' ' + T(ei.QuietMode, 'value');
        $('#ex-info').html('<span class="kv-key">' + esc(T('Current Schedule')) + '</span> <span class="kv-val" style="font-weight:600">'+esc(txt)+'</span>');
      });
    },
    _renderMaintData: function(data) {
      /* Render maint_json as cards similar to Monitor page */
      var sections = data.Maintenance || data.maintenance || [];
      if (!Array.isArray(sections) || !sections.length) {
        UI.refreshJsonPanel($('#maint-data'), data);
        return;
      }
      var h = '';
      /* Group flat kv pairs vs sub-sections */
      var flat = [], subs = [];
      sections.forEach(function(item) {
        for (var k in item) {
          if (!item.hasOwnProperty(k)) continue;
          if (Array.isArray(item[k])) {
            subs.push({name: k, items: item[k]});
          } else {
            flat.push({key: k, val: item[k]});
          }
        }
      });
      if (flat.length) {
        h += '<div class="card mb-2"><div class="card-header">' + icon('about') + ' ' + esc(T('Generator Info')) + '</div><div class="card-body">';
        var flatRows = '';
        flat.forEach(function(f) {
          flatRows += UI.kvRow(f.key, f.val);
        });
        h += UI.kvDl(flatRows) + '</div></div>';
      }
      var exHtml = '';
      function _collectExKv(items) {
        if (!Array.isArray(items)) return;
        items.forEach(function(item) {
          if (item && typeof item === 'object') {
            for (var k in item) {
              if (!item.hasOwnProperty(k)) continue;
              if (Array.isArray(item[k])) { _collectExKv(item[k]); }
              else {
                /* Skip "Exercise Time" — already shown formatted in #ex-info */
                var kl = k.toLowerCase();
                if (kl === 'exercise time' || kl === 'exercise frequency') continue;
                exHtml += UI.kvRow(k, item[k]);
              }
            }
          }
        });
      }
      subs.forEach(function(s) {
        var nl = s.name.toLowerCase();
        /* Merge any Exercise section into the Exercise Schedule card */
        if (nl === 'exercise' || nl === 'exercise time') {
          _collectExKv(s.items);
          return;
        }
        h += '<div class="card mb-2"><div class="card-header">' + icon('maintenance') + ' '+esc(T(s.name))+'</div><div class="card-body">';
        var subRows = '';
        if (Array.isArray(s.items)) {
          s.items.forEach(function(item) {
            if (item && typeof item === 'object') {
              for (var k in item) {
                if (item.hasOwnProperty(k))
                  subRows += UI.kvRow(k, item[k]);
              }
            }
          });
        }
        h += UI.kvDl(subRows) + '</div></div>';
      });
      if (exHtml) $('#ex-data').html(UI.kvDl(exHtml));
      $('#maint-data').html(h);
    },
    update: function(data) {
      if (!data) return;
      Pages.maintenance._renderMaintData(data);
      $('#sw-state').html(
        '<span class="kv-key">' + esc(T('Current Switch Position')) + '</span> ' +
        '<span class="maint-sw-badge">' + esc(T(S.switchState, 'value')) + '</span>');
    }
  },

  /* ========== OUTAGE ========== */
  outage: {
    cmd: 'outage_json',
    render: function($c) {
      $c.html('<div class="page-title">'+icon('outage')+' '+esc(T('Outage Log'))+'</div>' +
        '<div id="outage-data"><div class="text-muted text-center">'+esc(T('Loading…'))+'</div></div>');
    },
    update: function(d) {
      if (!d) return;
      var sections = d.Outage || d.outage || [];
      if (!Array.isArray(sections) || !sections.length) {
        UI.refreshJsonPanel($('#outage-data'), d);
        return;
      }
      var secIcons = {
        'Outage Log': '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
          '<path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>'
      };
      var flat = [], subs = [];
      sections.forEach(function(item) {
        for (var k in item) {
          if (!item.hasOwnProperty(k)) continue;
          var v = item[k];
          if (Array.isArray(v)) {
            subs.push({name:k, items:v});
          } else if (v && typeof v === 'object') {
            subs.push({name:k, items:v});
          } else {
            flat.push({key:k, val:v});
          }
        }
      });
      var h = '';
      if (flat.length) {
        h += '<div class="card mb-2"><div class="card-header">' + icon('outage') + ' ' + esc(T('Outage Status')) + '</div><div class="card-body">';
        var flatRows = '';
        flat.forEach(function(f) {
          var cls = '';
          var kl = f.key.toLowerCase();
          if (kl === 'system in outage') cls = (String(f.val).toLowerCase() === 'yes') ? ' mon-val-warn' : ' mon-val-ok';
          flatRows += UI.kvRow(f.key, f.val, cls);
        });
        h += UI.kvDl(flatRows) + '</div></div>';
      }
      subs.forEach(function(s) {
        var ic = secIcons[s.name] || '';
        var secId = 'outage-h-' + String(s.name).toLowerCase().replace(/[^a-z0-9]+/g, '-');
        h += '<div class="card mb-2"><h2 class="card-header" id="' + secId + '">' + ic + ' ' + esc(T(s.name)) + '</h2><div class="card-body">';
        var items = Array.isArray(s.items) ? s.items : [s.items];
        var strItems = [], kvRows = '';
        items.forEach(function(item) {
          if (typeof item === 'string') {
            strItems.push(item);
          } else if (item && typeof item === 'object') {
            for (var k in item) {
              if (item.hasOwnProperty(k))
                kvRows += UI.kvRow(k, item[k]);
            }
          }
        });
        if (strItems.length) {
          /* One list for log lines — same pattern as Logs / dashboard tiles */
          h += '<ul class="logs-list" role="list" aria-labelledby="' + secId + '">';
          strItems.forEach(function(line) {
            h += '<li class="logs-entry" role="listitem"><span class="logs-entry-msg">' +
              esc(outageEntry(line)) + '</span></li>';
          });
          h += '</ul>';
        }
        h += UI.kvDl(kvRows);
        h += '</div></div>';
      });
      $('#outage-data').html(h || '<div class="text-muted text-center">' + esc(T('No outage data.')) + '</div>');
    }
  },

  /* ========== LOGS ========== */
  logs: {
    cmd: 'logs_json',
    _entryDateRe: /^\s*(\d{1,2})[\/-](\d{1,2})[\/-](\d{2,4})\s+(\d{1,2}:\d{2}:\d{2})\s+(.*)$/,
    render: function($c) {
      $c.html(
        '<h1 class="page-title">' + icon('logs') + ' ' + esc(T('Logs')) + '</h1>' +
        /* Decorative day map — same data is in the lists below; hide from AT */
        '<div id="cal-heatmap" class="cal-heatmap-wrap" aria-hidden="true"></div>' +
        '<div id="logs-data"><div class="text-muted text-center">' + esc(T('Loading…')) + '</div></div>'
      );
    },
    update: function(d) {
      Pages.logs._renderLogCards(d);
      Pages.logs._buildCalendar(d);
    },
    /* Flatten [{"Alarm Log":[...]},{"Run Log":[...]}] into {"Alarm Log":[...],"Run Log":[...]} */
    _flattenLogs: function(raw) {
      if (!Array.isArray(raw)) return raw;
      var out = {};
      for (var i = 0; i < raw.length; i++) {
        var item = raw[i];
        if (item && typeof item === 'object') {
          for (var k in item) { if (item.hasOwnProperty(k)) out[k] = item[k]; }
        }
      }
      return out;
    },
    /** Split "MM/DD/YY HH:MM:SS message" into {time, msg} for clearer AT reading */
    _splitLogEntry: function(raw) {
      var m = Pages.logs._entryDateRe.exec(String(raw || ''));
      if (!m) return { time: '', msg: String(raw || '') };
      return { time: m[1] + '/' + m[2] + '/' + m[3] + ' ' + m[4], msg: (m[5] || '').trim() };
    },
    _renderLogCards: function(d) {
      if (!d || !d.Logs) { UI.refreshJsonPanel($('#logs-data'), d); return; }
      var logs = this._flattenLogs(d.Logs);
      var secIcons = {
        'Alarm Log':   icon('warning'),
        'Service Log': icon('maintenance'),
        'Run Log':     icon('play')
      };
      var h = '';
      for (var logName in logs) {
        if (!logs.hasOwnProperty(logName)) continue;
        var entries = logs[logName];
        var ic = secIcons[logName] || icon('logs');
        var count = Array.isArray(entries) ? entries.length : 0;
        var secId = 'logs-h-' + String(logName).toLowerCase().replace(/[^a-z0-9]+/g, '-');
        /* Use div+h2 (not labelled <section>) so AT gets one list without
           region enter/exit between every entry — same pattern as dashboard tiles. */
        h += '<div class="card mb-2">' +
          '<h2 class="card-header" id="' + secId + '">' +
          ic + ' ' + esc(T(logName));
        if (count) {
          h += ' <span class="badge logs-count-badge" aria-hidden="true">' + count + '</span>' +
            '<span class="sr-only">, ' + esc(T({ one: '{n} entry', other: '{n} entries' }, { n: count })) + '</span>';
        }
        h += '</h2><div class="card-body">';
        if (Array.isArray(entries) && entries.length) {
          /* role="list" restores list semantics when list-style is removed (WebKit) */
          h += '<ul class="logs-list" role="list" aria-labelledby="' + secId + '">';
          entries.forEach(function(e) {
            var parts = I18N_LANG && I18N_LANG !== 'en' ? logEntry(e) : Pages.logs._splitLogEntry(e);
            /* Inner flex wrapper — display:flex on <li> can break list continuity in AT */
            h += '<li class="logs-entry" role="listitem"><div class="logs-entry-row">';
            if (parts.time) {
              h += '<time class="logs-entry-time">' + esc(parts.time) + '</time> ';
            }
            h += '<span class="logs-entry-msg">' + esc(parts.msg || e) + '</span></div></li>';
          });
          h += '</ul>';
        } else {
          h += '<div class="text-muted">' + esc(T('No entries.')) + '</div>';
        }
        h += '</div></div>';
      }
      $('#logs-data').html(h || '<div class="text-muted text-center">' + esc(T('No log data.')) + '</div>');
    },

    /* ---- Calendar heatmap (GitHub-style 1-year lookback) ---- */
    _parseBuckets: function(d) {
      var buckets = {}; // key = 'YYYY-MM-DD'
      var today = new Date();
      today.setHours(0,0,0,0);
      var oneYearAgo = new Date(today);
      oneYearAgo.setFullYear(oneYearAgo.getFullYear() - 1);

      var severityMap = function(name) {
        var n = (name || '').toLowerCase();
        if (n.indexOf('alarm') !== -1) return 3;
        if (n.indexOf('service') !== -1) return 2;
        return 1;
      };
      var dateRe = Pages.logs._entryDateRe;

      var flatLogs = Pages.logs._flattenLogs(d.Logs);
      for (var logName in flatLogs) {
        if (!flatLogs.hasOwnProperty(logName)) continue;
        var entries = flatLogs[logName];
        if (!Array.isArray(entries)) continue;
        var sev = severityMap(logName);
        for (var i = 0; i < entries.length; i++) {
          var m = dateRe.exec(entries[i]);
          if (!m) continue;
          var p1 = parseInt(m[1],10), p2 = parseInt(m[2],10), yr = parseInt(m[3],10);
          if (yr < 100) yr += 2000;
          var mm, dd;
          if (S.altDateFmt) { dd = p1; mm = p2; } else { mm = p1; dd = p2; }
          if (mm < 1 || mm > 12 || dd < 1 || dd > 31) continue;
          var entryDate = new Date(yr, mm - 1, dd);
          if (entryDate < oneYearAgo || entryDate > today) continue;
          var key = yr + '-' + ('0'+mm).slice(-2) + '-' + ('0'+dd).slice(-2);
          if (!buckets[key]) buckets[key] = {sev:0, events:[]};
          if (sev > buckets[key].sev) buckets[key].sev = sev;
          buckets[key].events.push(logMsg(m[5]));
        }
      }
      return buckets;
    },

    _buildCalendar: function(d) {
      var $w = $('#cal-heatmap');
      if (!$w.length || !d || !d.Logs) return;

      /* Parse and cache buckets */
      var buckets = Pages.logs._parseBuckets(d);
      Pages.logs._calBuckets = buckets;

      /* Determine how many months to show based on viewport */
      var screenW = window.innerWidth || document.documentElement.clientWidth;
      var totalMonths;
      if (screenW <= 480) totalMonths = 1;
      else if (screenW <= 768) totalMonths = 6;
      else totalMonths = 12;
      Pages.logs._calTotalMonths = totalMonths;
      Pages.logs._calPage = 0;

      Pages.logs._renderCalPage();
    },

    _renderCalPage: function() {
      var $w = $('#cal-heatmap');
      if (!$w.length) return;
      var buckets = Pages.logs._calBuckets || {};
      var totalMonths = Pages.logs._calTotalMonths || 12;
      var page = Pages.logs._calPage || 0;

      var today = new Date();
      today.setHours(0,0,0,0);

      /* For paging: page 0 = most recent N months, page 1 = previous N, etc.
         When totalMonths < 12, we allow paging through the year. */
      var maxPages = Math.ceil(12 / totalMonths);
      if (page >= maxPages) page = maxPages - 1;
      if (page < 0) page = 0;
      Pages.logs._calPage = page;

      /* Calculate start/end for this page */
      var endDate = new Date(today);
      endDate.setMonth(endDate.getMonth() - page * totalMonths);
      var startDate = new Date(endDate);
      startDate.setMonth(startDate.getMonth() - totalMonths);
      /* Snap start to beginning of that week */
      var startDay = new Date(startDate);
      startDay.setDate(startDay.getDate() - startDay.getDay());
      /* Snap end */
      var endDay = new Date(endDate);

      /* Count weeks */
      var tmpD = new Date(startDay);
      var weeks = 0;
      while (tmpD <= endDay) { tmpD.setDate(tmpD.getDate() + 7); weeks++; }
      if (weeks < 1) weeks = 1;

      var CELL = 11, GAP = 2, STEP = CELL + GAP;
      var MONTH_GAP = 6; /* extra px between months */
      var days = 7;
      var LEFT = 32;
      var TOP = 4;
      var BOTTOM_LABEL = 14; /* space below grid for month labels */

      /* Per-cell month gaps: when the 1st of a month appears mid-column,
         cells before the 1st stay at the old x-offset while cells from
         the 1st onward shift right by MONTH_GAP, visually splitting the
         straddling week column into two partial columns. */
      var monthNames = [];
      for (var mn = 1; mn <= 12; mn++) monthNames.push(monthName(mn, 'short'));
      var lastMonth = -1;
      var gapOffset = 0;
      var monthLabelPositions = [];
      var maxX = LEFT;
      var cellsHtml = '';

      var cursor = new Date(startDay);
      for (var wi = 0; wi < weeks; wi++) {
        for (var dj = 0; dj < 7; dj++) {
          if (cursor > endDay || cursor < startDate) {
            cursor.setDate(cursor.getDate() + 1);
            continue;
          }
          var cm = cursor.getMonth();
          if (cm !== lastMonth) {
            if (lastMonth !== -1) gapOffset += MONTH_GAP;
            var yr = cursor.getFullYear() % 100;
            var lx = LEFT + wi * STEP + gapOffset, prevL = monthLabelPositions[monthLabelPositions.length - 1];
            /* a partial month at the start leaves too little room for its label
               (longer month names in some languages): drop it */
            if (prevL && lx - prevL.x < prevL.label.length * 5) monthLabelPositions.pop();
            monthLabelPositions.push({
              x: LEFT + wi * STEP + gapOffset,
              label: monthNames[cm] + " \u2019" + ('0' + yr).slice(-2)
            });
            lastMonth = cm;
          }
          var cellX = LEFT + wi * STEP + gapOffset;
          if (cellX + CELL > maxX) maxX = cellX + CELL;
          var ck = cursor.getFullYear() + '-' + ('0'+(cm+1)).slice(-2) + '-' + ('0'+cursor.getDate()).slice(-2);
          var b = buckets[ck];
          var lvl = b ? b.sev : 0;
          var cls = 'cal-cell cal-lv' + lvl;
          var tip = I18N_LANG && I18N_LANG !== 'en'
            ? (fmtDate({y: cursor.getFullYear(), mo: cm + 1, d: cursor.getDate()}, {year: 'numeric', month: '2-digit', day: '2-digit'}) || ck)
            : ck;
          if (b && b.events.length) {
            tip += '\n' + b.events.join('\n');
          } else {
            tip += '\n' + T('No events');
          }
          cellsHtml += '<rect x="' + cellX + '" y="' + (TOP + dj * STEP) +
            '" width="' + CELL + '" height="' + CELL + '" rx="2" class="' + cls + '">' +
            '<title>' + tip.replace(/&/g,'&amp;').replace(/</g,'&lt;') + '</title></rect>';
          cursor.setDate(cursor.getDate() + 1);
        }
      }

      var W = maxX + GAP + 2;
      var H = TOP + days * STEP + BOTTOM_LABEL + 2;

      var html = '<svg class="cal-heatmap-svg" viewBox="0 0 ' + W + ' ' + H +
                 '" width="100%" preserveAspectRatio="xMidYMin meet" focusable="false">';

      /* Day-of-week labels (left side) */
      var dayLabels = ['', weekdayName(1, 'short'), '', weekdayName(3, 'short'), '', weekdayName(5, 'short'), '', weekdayName(0, 'short')];
      for (var di = 0; di < 7; di++) {
        if (dayLabels[di]) {
          html += '<text x="' + (LEFT - 4) + '" y="' + (TOP + di * STEP + CELL - 1) +
            '" text-anchor="end" class="cal-label">' + dayLabels[di] + '</text>';
        }
      }

      html += cellsHtml;

      /* Month + year labels along bottom */
      var labelY = TOP + days * STEP + BOTTOM_LABEL - 2;
      for (var ml = 0; ml < monthLabelPositions.length; ml++) {
        html += '<text x="' + monthLabelPositions[ml].x + '" y="' + labelY +
          '" class="cal-label cal-month-label">' + monthLabelPositions[ml].label + '</text>';
      }

      html += '</svg>';

      /* Legend + page controls */
      html += '<div class="cal-legend">';
      if (totalMonths < 12) {
        html += '<span class="cal-page-nav">' +
          '<button type="button" class="cal-pg-btn" id="cal-pg-prev" tabindex="-1" title="' + esc(T('Older')) + '"' + (page >= maxPages - 1 ? ' disabled' : '') + '>&lsaquo;</button>' +
          '<button type="button" class="cal-pg-btn" id="cal-pg-next" tabindex="-1" title="' + esc(T('Newer')) + '"' + (page <= 0 ? ' disabled' : '') + '>&rsaquo;</button></span>';
      }
      html += '<span class="cal-legend-label">' + esc(T('Less')) + '</span>' +
        '<span class="cal-cell-preview cal-lv0"></span>' +
        '<span class="cal-cell-preview cal-lv1"></span>' +
        '<span class="cal-cell-preview cal-lv2"></span>' +
        '<span class="cal-cell-preview cal-lv3"></span>' +
        '<span class="cal-legend-label">' + esc(T('More severe')) + '</span>' +
        '<span class="cal-legend-key"><span class="cal-dot cal-lv1"></span>' + esc(T('Run')) +
        '<span class="cal-dot cal-lv2"></span>' + esc(T('Service')) +
        '<span class="cal-dot cal-lv3"></span>' + esc(T('Alarm')) + '</span></div>';

      $w.html(html);

      /* Bind page buttons */
      if (totalMonths < 12) {
        $('#cal-pg-prev').on('click', function() {
          Pages.logs._calPage++;
          Pages.logs._renderCalPage();
        });
        $('#cal-pg-next').on('click', function() {
          Pages.logs._calPage--;
          Pages.logs._renderCalPage();
        });
      }
    }
  },

  /* ========== MONITOR ========== */
  monitor: {
    cmd: 'monitor_json',
    render: function($c) {
      $c.html('<div class="page-title">'+icon('monitor')+' '+esc(T('Monitor'))+'</div>' +
        '<div id="mon-data"><div class="text-muted text-center">'+esc(T('Loading…'))+'</div></div>');
    },
    update: function(d) {
      if (!d) return;
      /* d = {Monitor: [{sectionName: [{key:val},...] }, ...]} */
      var sections = d.Monitor || d.monitor || [];
      if (!Array.isArray(sections) || !sections.length) {
        /* fallback to generic renderer if unexpected shape */
        UI.refreshJsonPanel($('#mon-data'), d);
        return;
      }

      /* icon map for section headers */
      var secIcons = {
        'Generator Monitor Stats':
          '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
          '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>',
        'Communication Stats':
          '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
          '<path d="M22 2L11 13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>',
        'Platform Stats':
          '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
          '<rect x="2" y="3" width="20" height="14" rx="2" ry="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg>',
        'Weather':
          '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
          '<path d="M18 10h-1.26A8 8 0 109 20h9a5 5 0 000-10z"/></svg>',
        'External Data':
          '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
          '<path d="M21 16V8a2 2 0 00-1-1.73l-7-4a2 2 0 00-2 0l-7 4A2 2 0 002 8v8a2 2 0 001 1.73l7 4a2 2 0 002 0l7-4A2 2 0 0021 16z"/><polyline points="3.27 6.96 12 12.01 20.73 6.96"/><line x1="12" y1="22.08" x2="12" y2="12"/></svg>'
      };

      var h = '';
      sections.forEach(function(secObj) {
        for (var secName in secObj) {
          if (!secObj.hasOwnProperty(secName)) continue;
          var items = secObj[secName];
          var ic = secIcons[secName] || '';
          h += '<div class="card mb-2"><div class="card-header">' + ic + ' ' + esc(T(secName)) + '</div><div class="card-body">';

          if (Array.isArray(items)) {
            var rows = '', body = '';
            function flushRows() {
              if (rows) { body += UI.kvDl(rows); rows = ''; }
            }
            items.forEach(function(item) {
              if (item && typeof item === 'object') {
                for (var k in item) {
                  if (!item.hasOwnProperty(k)) continue;
                  var v = item[k];
                  if (v && typeof v === 'object') {
                    /* nested sub-section */
                    flushRows();
                    body += '<div class="mon-subsec"><div class="mon-subsec-title">' + esc(T(k)) + '</div>' +
                      Pages.monitor._renderObj(v) + '</div>';
                  } else {
                    rows += Pages.monitor._kvRow(k, v);
                  }
                }
              }
            });
            flushRows();
            h += body;
          } else if (items && typeof items === 'object') {
            /* External Data: object with named sub-sections */
            h += '<div class="ext-data-grid">';
            for (var edKey in items) {
              if (!items.hasOwnProperty(edKey)) continue;
              h += '<div class="ext-data-card"><div class="ext-data-card-hdr">' + esc(T(edKey)) + '</div>' +
                '<div class="ext-data-card-body">' + Pages.monitor._renderObj(items[edKey]) + '</div></div>';
            }
            h += '</div>';
          }
          h += '</div></div>';
        }
      });

      $('#mon-data').html(h);
    },
    _renderObj: function(obj) {
      var h = '', pending = '';
      function flush() {
        if (pending) { h += UI.kvDl(pending); pending = ''; }
      }
      if (Array.isArray(obj)) {
        obj.forEach(function(item) {
          if (item && typeof item === 'object') {
            for (var k in item) {
              if (!item.hasOwnProperty(k)) continue;
              var v = item[k];
              if (v && typeof v === 'object') {
                flush();
                h += '<div class="ext-data-nested"><div class="ext-data-nested-hdr">' + esc(T(k)) + '</div>' +
                  Pages.monitor._renderObj(v) + '</div>';
              } else {
                pending += Pages.monitor._kvRow(k, v);
              }
            }
          } else {
            pending += Pages.monitor._kvRow('#' + obj.indexOf(item), item);
          }
        });
      } else if (obj && typeof obj === 'object') {
        for (var k in obj) {
          if (!obj.hasOwnProperty(k)) continue;
          var v = obj[k];
          if (v && typeof v === 'object') {
            flush();
            h += '<div class="ext-data-nested"><div class="ext-data-nested-hdr">' + esc(T(k)) + '</div>' +
              Pages.monitor._renderObj(v) + '</div>';
          } else {
            pending += Pages.monitor._kvRow(k, v);
          }
        }
      }
      flush();
      return h;
    },
    _kvRow: function(k, v) {
      var val = (v != null) ? String(v) : '--';
      var cls = '';
      /* highlight certain values */
      var kl = k.toLowerCase();
      if (kl.indexOf('error') >= 0 || kl.indexOf('exception') >= 0 || kl.indexOf('invalid') >= 0) {
        var num = parseFloat(val);
        if (!isNaN(num) && num > 0) cls = ' mon-val-warn';
      }
      if (kl === 'monitor health') {
        cls = val.toLowerCase() === 'ok' ? ' mon-val-ok' : ' mon-val-warn';
      }
      if (kl === 'update available') {
        cls = val.toLowerCase() === 'no' ? '' : ' mon-val-warn';
      }
      if (kl === 'status') {
        var vl = val.toLowerCase();
        cls = (vl === 'ok' || vl === 'sleeping' || vl === 'mppt') ? ' mon-val-ok' : ' mon-val-warn';
      }
      /* a bare decimal ("Packets/Second": 182.75) with the page's decimal sign */
      if (/^-?\d+\.\d+$/.test(val)) val = fmtNum(val);
      return UI.kvRow(k, val, cls);
    }
  },

  /* ========== NOTIFICATIONS ========== */
  notifications: {
    cmd: null, // manual fetch
    render: function($c) {
      $c.html('<div class="page-title">'+icon('notifications')+' Notifications</div>' +
        '<div id="notif-wrap"><div class="text-muted text-center">Loading…</div></div>');
      API.get('notifications').done(function(d){ Pages.notifications._build(d); });
    },
    _build: function(data) {
      if (!data) return;
      var CATS = ['outage','error','warn','info','software_update','fuel'];
      var CAT_LABELS = {outage:'Outage',error:'Error',warn:'Warning',info:'Info',software_update:'Updates',fuel:'Fuel'};
      var sorted = [];
      for (var em in data) {
        if (!data.hasOwnProperty(em)) continue;
        var raw = data[em][1];
        var cats = (raw && raw.length) ? raw.split(',') : CATS.slice();
        sorted.push({ email:em, order:data[em][0], cats:cats });
      }
      sorted.sort(function(a,b){return a.order-b.order;});

      function recipientCard(r) {
        var c = '<div class="notif-card">' +
          '<div class="notif-card-top">' +
          '<input class="form-input n-email" type="email" name="notif_email" autocomplete="email" value="'+esc(r.email)+'" placeholder="email@example.com">' +
          '<button class="btn btn-sm btn-danger n-del" title="'+esc(T('Remove'))+'" aria-label="'+esc(T('Remove'))+'">&times;</button></div>' +
          '<div class="notif-cats">';
        CATS.forEach(function(cat) {
          var checked = r.cats.indexOf(cat) >= 0 ? ' checked' : '';
          c += '<label class="notif-cat-label"><input type="checkbox" class="n-cat sr-only" data-cat="'+esc(cat)+'"'+checked+'>' +
            '<span class="notif-cat-chip">'+(CAT_LABELS[cat]||cat)+'</span></label>';
        });
        c += '</div></div>';
        return c;
      }

      var h = '<div class="card"><div class="card-header">' + icon('mail') + ' Email Recipients</div><div class="card-body">' +
        '<div id="notif-list" class="notif-list">';
      sorted.forEach(function(r) { h += recipientCard(r); });
      h += '</div>' +
        '<div class="form-actions" style="border:none;margin-top:12px">' +
        '<button class="btn btn-sm btn-outline" id="n-add">'+btnIcon('plus')+' Add Recipient</button>' +
        '<button class="btn btn-sm btn-primary" id="n-save">'+btnIcon('save')+' Save</button></div></div></div>';

      var $w = $('#notif-wrap').html(h);

      /* Add */
      $('#n-add').on('click', function() {
        var card = recipientCard({email:'', cats:[]});
        $('#notif-list').append(card);
      });
      /* Delete */
      $w.on('click', '.n-del', function(){ $(this).closest('.notif-card').remove(); });
      /* Save */
      $('#n-save').on('click', function() {
        var parts = [];
        $w.find('.notif-card').each(function() {
          var em = $(this).find('.n-email').val().trim();
          if (!em) return;
          var cats = [];
          $(this).find('.n-cat:checked').each(function(){ cats.push($(this).data('cat')); });
          parts.push(em+'='+cats.join(','));
        });
        Modal.restart(T('Notification settings saved. Service is restarting\u2026'));
        $.ajax({ url: CFG.baseUrl + 'setnotifications', method: 'POST',
          data: { setnotifications: parts.join('&') } });
        delete S.dirty['notifications'];
      });

      /* Dirty tracking for notifications */
      function _notifSnap() {
        var parts = [];
        $w.find('.notif-card').each(function() {
          var em = $(this).find('.n-email').val().trim();
          var cats = [];
          $(this).find('.n-cat:checked').each(function(){ cats.push($(this).data('cat')); });
          parts.push(em+'='+cats.join(','));
        });
        return parts.join('&');
      }
      var _notifInitial = _notifSnap();
      $w.on('change input', '.n-email, .n-cat', function() {
        S.dirty['notifications'] = (_notifSnap() !== _notifInitial);
      });
      $w.on('click', '.n-del', function() {
        setTimeout(function() { S.dirty['notifications'] = (_notifSnap() !== _notifInitial); }, 0);
      });
      $('#n-add').on('click', function() {
        setTimeout(function() { S.dirty['notifications'] = (_notifSnap() !== _notifInitial); }, 0);
      });
    },
    update: function() {}
  },

  /* ========== SERVICE JOURNAL ========== */
  journal: {
    cmd: 'get_maint_log_json',
    _data: [],
    _newestFirst: false,
    render: function($c) {
      var calIcon = '<svg class="cal-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
        '<rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/>' +
        '<line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>';
      var h = '<div class="page-title">'+icon('journal')+' '+esc(T('Service Journal'))+'</div>';
      h += '<div class="card mb-2"><div class="card-header">' + icon('plus') + ' ' + esc(T('New Entry')) + '</div><div class="card-body">' +
        '<div class="form-row">' +
        '<div class="form-group"><label class="form-label">'+esc(T('Date'))+'</label>' +
        DateTimeInput.html('j-date', '', calIcon) + '</div>' +
        '<div class="form-group"><label class="form-label">'+esc(T('Type'))+'</label>' +
        '<select class="form-select" id="j-type">' + Pages.journal._typeOptions() + '</select></div>' +
        '<div class="form-group"><label class="form-label">'+esc(T('Engine Hours'))+'</label>' +
        '<input class="form-input" type="number" id="j-hours" min="0" step="0.1" placeholder="0"></div></div>' +
        '<div class="form-group"><label class="form-label">'+esc(T('Comment'))+'</label>' +
        '<textarea class="form-textarea" id="j-cmt" rows="2" placeholder="'+esc(T('Describe the work performed…'))+'"></textarea></div>' +
        '<div class="form-actions" style="border:none;padding:0;margin:0">' +
        '<button class="btn btn-sm btn-primary" id="j-add">'+btnIcon('plus')+' '+esc(T('Add Entry'))+'</button></div></div></div>';
      h += '<div class="set-toolbar">' +
        '<div class="set-search-wrap">' +
        btnIcon('search', 16) +
        '<input class="set-search-input" id="j-search" type="text" placeholder="'+esc(T('Search journal…'))+'"></div>' +
        '<button class="btn btn-sm btn-outline" id="j-sort-toggle">' +
        btnIcon('sort', 14) + ' <span id="j-sort-label">'+esc(T('Newest First'))+'</span></button>' +
        '<button class="btn btn-sm btn-outline" id="j-print" title="'+esc(T('Print the entries shown'))+'">' +
        btnIcon('printer', 14) + ' '+esc(T('Print'))+'</button></div>';
      h += '<div id="j-list" class="journal-list"><div class="text-muted text-center">'+esc(T('Loading…'))+'</div></div>';
      $c.html(h);

      Pages.journal._newestFirst = Store.get('journalNewestFirst', false);
      function _updateSortBtn() {
        var nf = Pages.journal._newestFirst;
        $('#j-sort-label').text(nf ? T('Newest First') : T('Oldest First'));
        $('#j-sort-toggle').toggleClass('btn-primary', nf).toggleClass('btn-outline', !nf);
      }
      _updateSortBtn();

      $('#j-sort-toggle').on('click', function() {
        Pages.journal._newestFirst = !Pages.journal._newestFirst;
        Store.set('journalNewestFirst', Pages.journal._newestFirst);
        Store._flush();
        _updateSortBtn();
        Pages.journal._renderList();
      });

      $('#j-search').on('input', function() { Pages.journal._renderList(); });
      $('#j-print').on('click', function() { Pages.journal._print(); });

      /* datetime-local wants local time; toISOString() is UTC, so shift by the offset first */
      var _now = new Date();
      DateTimeInput.set('j-date', new Date(_now.getTime() - _now.getTimezoneOffset() * 60000).toISOString().slice(0,16));

      /* Auto-fill engine hours from the global polling data */
      if (S.runHours) {
        $('#j-hours').val(S.runHours);
      }

      $('#j-add').on('click', function() {
        var d = new Date(DateTimeInput.get('j-date'));
        var entry = {
          date: String(d.getMonth()+1).padStart(2,'0')+'/'+String(d.getDate()).padStart(2,'0')+'/'+
                d.getFullYear()+' '+String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0'),
          type: $('#j-type').val(), hours: parseFloat($('#j-hours').val()) || 0,
          /* backend flattens real newlines, so encode them as <br> */
          comment: $('#j-cmt').val().replace(/\r\n|\r|\n/g, '<br>')
        };
        API.set('add_maint_log', JSON.stringify(entry)).done(function() {
          $('#j-cmt').val('');
          delete S.dirty['journal'];
          API.get('get_maint_log_json').done(function(d){ Pages.journal._list(d); });
        }).fail(function(){ Modal.alert(T('Error'), T('Failed to add entry.')); });
      });

      /* Dirty tracking: mark dirty when the comment has content */
      $('#j-cmt').on('input', function() {
        if ($(this).val().trim()) S.dirty['journal'] = true;
        else delete S.dirty['journal'];
      });
    },
    loadError: function() { Pages.journal._list([]); },
    _list: function(data) {
      /* Handle string, object wrapper, or direct array */
      if (typeof data === 'string') { try { data = JSON.parse(data); } catch(e) { data = []; } }
      if (data && !Array.isArray(data) && typeof data === 'object') {
        /* If backend wraps in object, find the array value */
        var keys = Object.keys(data);
        for (var i = 0; i < keys.length; i++) {
          if (Array.isArray(data[keys[i]])) { data = data[keys[i]]; break; }
        }
      }
      Pages.journal._data = data && Array.isArray(data) ? data : [];
      Pages.journal._renderList();
    },
    /** Indices into _data of the entries that match the search, in the chosen order */
    _visibleIndices: function() {
      var all = Pages.journal._data;
      /* Keep the original indices: edit and delete address entries by them */
      var indices = [];
      for (var i = 0; i < all.length; i++) indices.push(i);

      /* Search filter */
      var q = ($('#j-search').val() || '').toLowerCase();
      if (q) {
        indices = indices.filter(function(i) {
          var e = all[i];
          /* Also the date and type as shown, so a search in the page language finds them */
          var text = ((e.date||'')+' '+(e.type||'')+' '+
            Pages.journal._fmtDate(e.date)+' '+T(e.type||'', 'value')+' '+
            (e.comment||'').replace(/<br\s*\/?>/gi, ' ')).toLowerCase();
          return text.indexOf(q) >= 0;
        });
      }

      /* Sort by date (parse "MM/DD/YYYY HH:MM" into comparable timestamps) */
      function _parseJDate(s) {
        var p = (s||'').split(' '), dp = (p[0]||'').split('/'), tp = (p[1]||'00:00').split(':');
        if (dp.length === 3) return new Date(dp[2], dp[0]-1, dp[1], tp[0]||0, tp[1]||0).getTime();
        return 0;
      }
      indices.sort(function(a, b) {
        var da = _parseJDate(all[a].date), db = _parseJDate(all[b].date);
        return Pages.journal._newestFirst ? db - da : da - db;
      });
      return indices;
    },
    /** Comment text as safe HTML: stored <br> and real newlines become line breaks */
    _commentHtml: function(c) {
      return esc((c||'').replace(/<br\s*\/?>/gi, '\n')).replace(/\r\n|\r|\n/g, '<br>');
    },
    /** The entry types: the value stays English (it is what the log stores). */
    _TYPES: ['Maintenance', 'Repair', 'Check', 'Observation', 'Note'],
    _typeOptions: function(sel) {
      return Pages.journal._TYPES.map(function(t) {
        return '<option value="' + t + '"' + (t === sel ? ' selected' : '') + '>' + esc(T(t, 'value')) + '</option>';
      }).join('');
    },
    /** An entry date, "MM/DD/YYYY HH:MM" (always month first), in the page language. */
    _fmtDate: function(s) {
      if (!I18N_LANG || I18N_LANG === 'en') return s || '';
      var m = /^\s*(\d{1,2})\/(\d{1,2})\/(\d{4})\s+(\d{1,2}):(\d{2})\s*$/.exec(s || '');
      if (!m) return s || '';
      return fmtDateTimeNum({y: +m[3], mo: +m[1], d: +m[2], h: +m[4], mi: +m[5], s: 0}) || s;
    },
    _fmtHours: function(h) {
      return I18N_LANG && I18N_LANG !== 'en' ? fmtNum(String(h)) + ' ' + TU('hrs') : String(h) + ' hrs';
    },
    _renderList: function() {
      var all = Pages.journal._data;
      if (!all.length) {
        $('#j-list').html('<div class="text-muted text-center">' + esc(T('No journal entries.')) + '</div>');
        return;
      }
      var indices = Pages.journal._visibleIndices();
      if (!indices.length) {
        $('#j-list').html('<div class="text-muted text-center">' + esc(T('No matching entries.')) + '</div>');
        return;
      }

      var h = '';
      indices.forEach(function(i) {
        var e = all[i];
        var cmt = Pages.journal._commentHtml(e.comment);
        var hrs = e.hours ? ' &middot; ' + esc(Pages.journal._fmtHours(e.hours)) : '';
        h += '<div class="journal-entry">' +
          '<div class="journal-date">'+esc(Pages.journal._fmtDate(e.date))+'</div>' +
          '<div class="journal-text"><strong>'+esc(T(e.type, 'value'))+'</strong>' + hrs + '<br>'+cmt+'</div>' +
          '<div class="journal-actions">' +
          '<button class="btn btn-sm btn-outline j-edit" data-idx="'+i+'" title="'+esc(T('Edit'))+'">' +
          '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
          '<path d="M11 4H4a2 2 0 00-2 2v14a2 2 0 002 2h14a2 2 0 002-2v-7"/>' +
          '<path d="M18.5 2.5a2.121 2.121 0 013 3L12 15l-4 1 1-4 9.5-9.5z"/></svg></button>' +
          '<button class="btn btn-sm btn-danger j-del" data-idx="'+i+'" title="'+esc(T('Delete'))+'">&times;</button></div></div>';
      });
      var $l = $('#j-list').html(h);
      $l.off('click','.j-del').on('click','.j-del', function() {
        var idx = $(this).data('idx');
        Modal.confirm(T('Delete'), T('Delete this journal entry?'), function() {
          API.set('delete_row_maint_log', idx).done(function(){
            API.get('get_maint_log_json').done(function(d){ Pages.journal._list(d); });
          });
        });
      });
      $l.off('click','.j-edit').on('click','.j-edit', function() {
        Pages.journal._editModal($(this).data('idx'));
      });
    },
    _editModal: function(idx) {
      var e = Pages.journal._data[idx];
      if (!e) return;
      /* parse "MM/DD/YYYY HH:MM" to datetime-local value */
      var parts = (e.date||'').split(' ');
      var dp = (parts[0]||'').split('/');
      var tp = (parts[1]||'00:00').split(':');
      var dtVal = '';
      if (dp.length === 3) {
        dtVal = dp[2]+'-'+dp[0].padStart(2,'0')+'-'+dp[1].padStart(2,'0')+'T'+
                (tp[0]||'00').padStart(2,'0')+':'+(tp[1]||'00').padStart(2,'0');
      }
      var calIcon = '<svg class="cal-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
        '<rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/>' +
        '<line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>';
      var cmt = (e.comment||'').replace(/<br\s*\/?>/gi, '\n');
      var body = '<div class="form-group"><label class="form-label">'+esc(T('Date'))+'</label>' +
        DateTimeInput.html('je-date', dtVal, calIcon) + '</div>' +
        '<div class="form-group"><label class="form-label">'+esc(T('Type'))+'</label>' +
        '<select class="form-select" id="je-type">' + Pages.journal._typeOptions(e.type) + '</select></div>' +
        '<div class="form-group"><label class="form-label">'+esc(T('Engine Hours'))+'</label>' +
        '<input class="form-input" type="number" id="je-hours" min="0" step="0.1" value="'+esc(String(e.hours||0))+'"></div>' +
        '<div class="form-group"><label class="form-label">'+esc(T('Comment'))+'</label>' +
        '<textarea class="form-textarea" id="je-cmt" rows="3">'+esc(cmt)+'</textarea></div>';
      Modal.show(T('Edit Journal Entry'), Modal.html(body), [
        {text:T('Cancel'), action:'close'},
        {text:T('Save'), cls:'btn-primary', action:'save'}
      ]).onAction(function(a) {
        if (a !== 'save') return;
        var d = new Date(DateTimeInput.get('je-date'));
        if (isNaN(d.getTime())) { Modal.alert(T('Error'), T('Please enter a valid date.')); return; }
        var entry = {
          date: String(d.getMonth()+1).padStart(2,'0')+'/'+String(d.getDate()).padStart(2,'0')+'/'+
                d.getFullYear()+' '+String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0'),
          type: $('#je-type').val(),
          hours: parseFloat($('#je-hours').val()) || 0,
          comment: $('#je-cmt').val().replace(/\r\n|\r|\n/g, '<br>')
        };
        var obj = {}; obj[String(idx)] = entry;
        var payload = JSON.stringify(obj);
        Modal.close();
        API.set('edit_row_maint_log', payload).done(function() {
          API.get('get_maint_log_json').done(function(d){ Pages.journal._list(d); });
        }).fail(function(){ Modal.alert(T('Error'), T('Failed to save entry.')); });
      });
    },
    /** Print the entries shown (search and sort order applied) as a plain table in a new window */
    _print: function() {
      var all = Pages.journal._data;
      var indices = Pages.journal._visibleIndices();
      if (!indices.length) {
        Modal.alert(T('Print'), all.length ? T('No entries match the search.') : T('There are no journal entries to print.'));
        return;
      }
      var win = window.open('', '_blank');
      if (!win) { Modal.alert(T('Print'), T('The print window was blocked. Allow pop-ups for this page and try again.')); return; }

      var si = S.startInfo || {};
      var sub = [];
      if (si.sitename) sub.push(esc(si.sitename));
      if (si.model && si.model !== 'Unknown') sub.push(esc(si.model) + (si.nominalKW ? ' (' + esc(fmtNum(String(si.nominalKW)) + ' ' + TU('kW')) + ')' : ''));
      var q = ($('#j-search').val() || '').trim();
      var nonEn = I18N_LANG && I18N_LANG !== 'en';
      /* Same form as the entry dates: no seconds, 12 or 24 hours as set */
      var now = new Date();
      var printed = nonEn
        ? fmtDateTimeNum({y: now.getFullYear(), mo: now.getMonth() + 1, d: now.getDate(),
                          h: now.getHours(), mi: now.getMinutes(), s: 0})
        : now.toLocaleString();
      var meta = esc(T({one: '{n} entry', other: '{n} entries'}, {n: indices.length})) +
        (q ? ' ' + esc(T('matching “{search}”', {search: q})) : '') +
        ' &middot; ' + esc(T('printed {date}', {date: printed}));

      var rows = '';
      indices.forEach(function(i) {
        var e = all[i];
        rows += '<tr><td class="nw">' + esc(Pages.journal._fmtDate(e.date)) + '</td><td class="nw">' + esc(T(e.type, 'value')) + '</td>' +
          '<td class="num">' + (e.hours ? esc(nonEn ? fmtNum(String(e.hours)) : String(e.hours)) : '') + '</td>' +
          '<td>' + Pages.journal._commentHtml(e.comment) + '</td></tr>';
      });

      var title = T('Service Journal') + (si.sitename ? ' — ' + si.sitename : '');
      win.document.write('<!DOCTYPE html><html lang="' + esc(I18N_LANG || 'en') + '"><head><meta charset="utf-8"><title>' + esc(title) + '</title><style>' +
        'body{font-family:-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:#000;margin:24px;font-size:11pt}' +
        'h1{font-size:16pt;margin:0 0 4px}.sub{font-size:11pt;margin:0 0 2px}.meta{font-size:9pt;color:#444;margin:0 0 14px}' +
        'table{width:100%;border-collapse:collapse}thead{display:table-header-group}' +
        'th,td{border:1px solid #999;padding:5px 7px;text-align:left;vertical-align:top}' +
        'th{background:#eee;font-size:10pt}tr{break-inside:avoid;page-break-inside:avoid}' +
        '.nw{white-space:nowrap}.num{text-align:right;white-space:nowrap}' +
        '@page{margin:15mm}@media print{body{margin:0}}' +
        '</style></head><body>' +
        '<h1>' + esc(T('Service Journal')) + '</h1>' +
        (sub.length ? '<p class="sub">' + sub.join(' &middot; ') + '</p>' : '') +
        '<p class="meta">' + meta + '</p>' +
        '<table><thead><tr><th>' + esc(T('Date')) + '</th><th>' + esc(T('Type')) + '</th><th class="num">' + esc(T('Engine Hours')) +
        '</th><th>' + esc(T('Comment')) + '</th></tr></thead>' +
        '<tbody>' + rows + '</tbody></table></body></html>');
      win.document.close();
      win.focus();
      win.print();
    },
    update: function(d) { Pages.journal._list(d); }
  },

  /* ========== SETTINGS ========== */
  settings: {
    cmd: null,
    _advData: null,
    _notifData: null,
    /* Category mapping: field key → category id */
    _CAT_MAP: {
      sitename:'general', fueltype:'general', tanksize:'general',
      nominalfrequency:'general', nominalkw:'general', nominalrpm:'general',
      smart_transfer_switch:'general', enhancedexercise:'general',
      http_user:'security', http_pass:'security', http_user_ro:'security', http_pass_ro:'security',
      http_port:'security',
      usehttps:'security', usemfa:'security', mfa_url:'security', mfa_enrolled:'security', email_configured:'security',
      remember_me_days:'security', mfa_trust_days:'security', mfa_trust_extend:'security',
      cert_mode:'security', cert_info:'security', certfile:'security', keyfile:'security',
      allow_iframe:'security',
      port:'comms', use_serial_tcp:'comms', serial_tcp_address:'comms',
      serial_tcp_port:'comms', modbus_tcp:'comms', serial_tcp_keepalive:'comms',
      disableweather:'weather', minimumweatherinfo:'weather', metricweather:'system', use24hourtime:'system',
      weatherkey:'weather', weatherlocation:'weather',
      incoming_mail_folder:'email', processed_mail_folder:'email',
      readonlyemailcommands:'email',
      favicon:'system', system_theme: 'system', language:'system',
      autofeedback:'system', update_check:'system', synctime:'system',
      syncdst:'system', disableoutagecheck:'system', optimizeforslowercpu:'system', 
      disablepowerlog:'system', displayunknown:'system'
    },
    _CATEGORIES: [
      { id:'general',  label:'Generator',      icon:'zap' },
      { id:'security', label:'Security',       icon:'shield' },
      { id:'comms',    label:'Communication',  icon:'wifi' },
      { id:'email',    label:'Email',          icon:'mail' },
      { id:'weather',  label:'Weather',        icon:'cloud' },
      { id:'system',   label:'Monitor',        icon:'cpu' }
    ],
    render: function($c) {
      $c.html('<h1 class="page-title">'+icon('settings')+' '+esc(T('Settings'))+'</h1>' +
        '<div id="set-wrap"><div class="text-muted text-center">'+esc(T('Loading\u2026'))+'</div></div>');
      var self = this;
      API.get('settings', 12000).done(function(d){
        API.get('get_advanced_settings', 12000).done(function(adv){
          self._advData = adv;
          API.get('notifications', 12000).done(function(notif){
            self._notifData = notif;
            self._build(d);
          }).fail(function(){ self._notifData = null; self._build(d); });
        }).fail(function(){ self._advData = null; self._notifData = null; self._build(d); });
      });
    },
    _build: function(data) {
      if (!data) return;
      var self = Pages.settings;
      var CAT = self._CAT_MAP;
      var CATS = self._CATEGORIES;
      var devMode = Store.get('devMode', false);
      var showModbus = Store.get('showModbus', true);

      function _setTabId(cat) { return 'set-tab-' + cat; }
      function _setPanelId(cat) { return 'set-panel-' + cat; }

      /* Dependent field rules:
         NOTE: 'disable*' keys are displayed INVERTED (checked = enabled).
         So 'when:true' means 'when the original config value is true (=disabled)',
         which in the inverted UI means 'when checkbox is UNchecked'. We flip the
         when value for inverted keys so the DOM check logic stays simple. */
      var DEPS = {
        disableweather:  { disables:['minimumweatherinfo','weatherkey','weatherlocation'], when:false },
        usehttps:        { disables:['cert_mode','certfile','keyfile','http_user','http_pass','http_user_ro','http_pass_ro','usemfa','mfa_url'], when:false },
        usemfa:          { disables:['mfa_url','mfa_trust_extend','mfa_trust_days'], when:false },
        mfa_trust_extend:{ disables:['mfa_trust_days'], when:false },
        use_serial_tcp:  { disables:['serial_tcp_address','serial_tcp_port','modbus_tcp','serial_tcp_keepalive'], when:false },
        disablesmtp:     { disables:['email_account','email_pw','sender_account','sender_name','smtp_server','smtp_port','ssl_enabled','tls_disable','ssl_verify_cert','use_html','smtpauth_disable'], when:false },
        disableimap:     { disables:['imap_server','readonlyemailcommands','incoming_mail_folder','processed_mail_folder'], when:false },
        disableoutagecheck: { disables:[], when:false },
        disablepowerlog:    { disables:[], when:false }
      };

      /* Email sub-section definitions */
      var EMAIL_SUBS = [
        { id:'email-smtp', toggle:'disablesmtp', label:T('Outbound Email (SMTP)'),
          icon:'upload',
          desc:T('Configure an SMTP server to send email alerts and notifications.'),
          fields:['email_account','email_pw','sender_account','sender_name','smtp_server','smtp_port','ssl_enabled','smtpauth_disable','tls_disable','ssl_verify_cert','use_html'] },
        { id:'email-imap', toggle:'disableimap', label:T('Inbound Email Commands (IMAP)'),
          icon:'download',
          desc:T('Allow genmon to receive and process commands via email.'),
          fields:['imap_server','readonlyemailcommands','incoming_mail_folder','processed_mail_folder'] }
      ];

      /* Security sub-section definitions */
      var SEC_SUBS = [
        { id:'sec-https',  parent:'usehttps', label:T('HTTPS / SSL Encryption'),
          icon:'lock',
          desc:T('Encrypt all traffic between your browser and the server.'),
          fields:['cert_mode','certfile','keyfile'] },
        { id:'sec-auth',   parent:'usehttps', label:T('Password Authentication'),
          icon:'user',
          desc:T('Require a username and password to access the web interface. You can create a full-access admin account and an optional limited-rights account.'),
          fields:['http_user','http_pass','http_user_ro','http_pass_ro'] },
        { id:'sec-session', parent:'usehttps', label:T('Session & Remember Me'),
          icon:'clock',
          desc:T('Set how many days the browser remembers your login. Set to 0 for a browser-session only \u2014 you\u2019ll be logged out when you close the browser.'),
          fields:['remember_me_days'] },
        { id:'sec-mfa',    parent:'usehttps', label:T('Multi-Factor Authentication'),
          icon:'shield',
          desc:T('Add a second layer of security. After entering your password you\u2019ll need a code from an authenticator app (Google Authenticator, Authy, etc.). MFA applies to all accounts; passkeys and backup codes are admin-only.'),
          fields:['usemfa','mfa_url','mfa_trust_extend','mfa_trust_days'] },
        { id:'sec-passkey', parent:'usehttps', label:T('Passkeys'),
          icon:'lock',
          desc:T('Manage hardware security keys and biometric passkeys for passwordless login. Passkeys are only available for the admin account \u2014 the limited read-only account does not use MFA.'),
          fields:[], custom: 'passkey' },
        { id:'sec-backup',  parent:'usehttps', label:T('Backup Codes'),
          icon:'archive',
          desc:T('Generate single-use recovery codes in case you lose access to your authenticator. Backup codes are only for the admin account.'),
          fields:[], custom: 'backup' }
      ];

      /* Bucket fields into categories */
      var buckets = {};
      CATS.forEach(function(c) { buckets[c.id] = []; });
      for (var k in data) {
        if (!data.hasOwnProperty(k)) continue;
        var def = data[k], section = def[7];
        var cat = (section === 'MyMail') ? 'email' : (CAT[k] || 'general');
        if (!buckets[cat]) buckets[cat] = [];
        buckets[cat].push({ key: k, def: def, order: def[2] || 0 });
      }
      for (var b in buckets) buckets[b].sort(function(a,b){ return a.order - b.order; });

      /* --- Top toolbar --- */
      var h = '<div class="set-toolbar">' +
        '<div class="set-search-wrap">' +
        btnIcon('search', 16) +
        '<input class="set-search-input" id="set-search" type="search" aria-label="'+esc(T('Search settings'))+'" placeholder="'+esc(T('Search settings\u2026'))+'"></div>' +
        '<button class="set-adv-btn'+(devMode?' set-adv-on':'')+' " id="set-adv-toggle">' +
        btnIcon('advanced', 14) + ' ' + esc(T('Advanced')) + '</button></div>';

      /* --- Category tabs (with icons) --- */
      h += '<div class="set-cats" id="set-cats" role="tablist" aria-label="'+esc(T('Settings sections'))+'">';
      CATS.forEach(function(c, i) {
        var cnt = buckets[c.id] ? buckets[c.id].length : 0;
        var isActive = (i === 0);
        h += '<button class="set-cat'+(isActive?' active':'')+'" role="tab" id="'+_setTabId(c.id)+'" data-cat="'+c.id+'"' +
          ' aria-selected="'+(isActive?'true':'false')+'" aria-controls="'+_setPanelId(c.id)+'" tabindex="'+(isActive?'0':'-1')+'">' +
          icon(c.icon) + '<span class="set-cat-label">'+esc(T(c.label))+'</span>' +
          '<span class="set-cat-count">'+cnt+'</span></button>';
        if (c.id === 'email') {
          h += '<button class="set-cat" role="tab" id="'+_setTabId('__notifications__')+'" data-cat="__notifications__"' +
            ' aria-selected="false" aria-controls="'+_setPanelId('__notifications__')+'" tabindex="-1">' +
            icon('notifications') + '<span class="set-cat-label">' + esc(T('Notifications')) + '</span></button>';
        }
      });
      /* Advanced & System Actions tabs (hidden unless dev mode) */
      h += '<button class="set-cat set-cat-adv'+(devMode?'':' hidden')+'" role="tab" id="'+_setTabId('__advanced__')+'" data-cat="__advanced__"' +
        ' aria-selected="false" aria-controls="'+_setPanelId('__advanced__')+'" tabindex="-1">' +
        icon('advanced') + '<span class="set-cat-label">' + esc(T('Advanced')) + '</span></button>';
      h += '<button class="set-cat set-cat-adv'+(devMode?'':' hidden')+'" role="tab" id="'+_setTabId('__sysactions__')+'" data-cat="__sysactions__"' +
        ' aria-selected="false" aria-controls="'+_setPanelId('__sysactions__')+'" tabindex="-1">' +
        icon('power') + '<span class="set-cat-label">' + esc(T('System Actions')) + '</span></button>';
      h += '</div>';

      /* --- Setting panels --- */
      h += '<div id="set-panels">';
      CATS.forEach(function(c, i) {
        var isActive = (i === 0);
        h += '<div class="set-panel'+(isActive?' active':'')+'" role="tabpanel" id="'+_setPanelId(c.id)+'" data-cat="'+c.id+'"' +
          (isActive?'':' hidden')+' aria-labelledby="'+_setTabId(c.id)+'">';
        h += '<div class="set-panel-hdr">' +
          '<div class="set-panel-icon">'+icon(c.icon)+'</div>' +
          '<div><h2 class="set-panel-title">'+esc(T(c.label))+'</h2>' +
          '<div class="set-panel-sub">'+esc(T({one: '{n} setting', other: '{n} settings'}, {n: buckets[c.id].length}))+'</div></div></div>';
        h += '<div class="set-panel-fields">';
        if (c.id === 'security') {
          /* --- Structured security panel --- */
          var secMap = {};
          (buckets[c.id] || []).forEach(function(s) { secMap[s.key] = s; });
          /* Port field */
          if (secMap['http_port']) h += UI.formField('http_port', secMap['http_port'].def, secMap['http_port'].def[3]);
          /* iframe embedding toggle (applies over http and https) */
          if (secMap['allow_iframe']) h += UI.formField('allow_iframe', secMap['allow_iframe'].def, secMap['allow_iframe'].def[3]);
          /* Master toggle: usehttps */
          if (secMap['usehttps']) h += UI.formField('usehttps', secMap['usehttps'].def, secMap['usehttps'].def[3]);
          h += '<div class="set-url-warn" id="sec-url-warn" style="display:none">' +
            '<strong>\u26A0 '+esc(T('WARNING:'))+'</strong> '+esc(T('After saving, your server address will change to:'))+'<br>' +
            '<span id="sec-new-url"></span><br>' +
            esc(T('The server will attempt to redirect you automatically. If the certificate is not yet trusted, you may need to navigate to the new address manually.'))+'</div>';
          h += '<div class="set-sec-hint" id="sec-off-hint">' +
            btnIcon('about',14) + ' ' + esc(T('Enable Webserver Security to configure HTTPS, password protection, and multi-factor authentication.')) + '</div>';
          /* Sub-sections */
          SEC_SUBS.forEach(function(sub) {
            h += '<div class="set-sec-group" id="'+sub.id+'">' +
              '<div class="set-sec-group-hdr">' + icon(sub.icon) +
              '<div><h3 class="set-sec-group-title">'+esc(sub.label)+'</h3>' +
              '<div class="set-sec-group-desc">'+esc(sub.desc)+'</div></div></div>';
            h += '<div class="set-sec-group-fields">';
            if (sub.id === 'sec-mfa') {
              h += '<div class="set-sec-hint mfa-pending-hint" id="mfa-pending-hint" style="display:none">' +
                btnIcon('about',14) +
                ' ' + esc(T('Save and restart with HTTPS enabled first. You can configure MFA after the server is running securely.')) + '</div>';
              h += '<div class="set-sec-hint" id="mfa-auth-hint" style="display:none">' +
                btnIcon('about',14) +
                ' ' + esc(T('Set up a username and password first, save, and log in. You can enable MFA after password authentication is active.')) + '</div>';
            }
            sub.fields.forEach(function(fk) {
              if (!secMap[fk]) return;
              if (fk === 'cert_mode') {
                /* ─── Certificate mode radio-card selector ─── */
                var curMode = String(secMap[fk].def[3] || 'selfsigned');
                var certInfoRaw = secMap['cert_info'] ? secMap['cert_info'].def[3] : '{}';
                try { _certInfo = JSON.parse(certInfoRaw); } catch(e){ _certInfo = {}; }
                var certInfo = _certInfo;

                var modes = [
                  { val:'selfsigned', icon:'zap',    title:T('Quick (Self-Signed)'),
                    desc:T('Works immediately with no setup.'),
                    pro:T('Zero config'), con:T('Browser warning on every visit') },
                  { val:'localca',    icon:'shield', title:T('Trusted Local CA'),
                    desc:T('Generate a local CA you import into your browser once.'),
                    pro:T('No browser warnings'), con:T('One-time import per device') },
                  { val:'custom',     icon:'upload', title:T('Your Own Certificate'),
                    desc:T('Use a certificate you obtained elsewhere.'),
                    pro:T('Full control'), con:T('Manual renewal required') }
                ];
                if (!modes.some(function(m){ return m.val === curMode; })) curMode = 'selfsigned';
                /* Real radio inputs (visually hidden) so the cards are keyboard
                   accessible: Tab into the group, arrow keys to change. */
                h += '<div class="form-group setting-field cert-mode-wrap">' +
                  '<div class="cert-mode-cards" id="f_cert_mode" role="radiogroup" aria-label="'+esc(T('Certificate mode'))+'">';
                modes.forEach(function(m) {
                  var isSel = m.val === curMode;
                  h += '<label class="cert-mode-card'+(isSel ? ' cert-mode-card-sel' : '')+'">' +
                    '<input type="radio" class="sr-only" name="cert_mode" value="'+m.val+'"' +
                    (isSel ? ' checked' : '') + '>' +
                    '<span class="cert-mode-card-hdr">' + icon(m.icon) +
                    '<span>'+esc(m.title)+'</span></span>' +
                    '<span class="cert-mode-card-desc">'+esc(m.desc)+'</span>' +
                    '<span class="cert-mode-badges">' +
                    '<span class="cert-badge cert-badge-pro">'+esc(m.pro)+'</span>' +
                    '<span class="cert-badge cert-badge-con">'+esc(m.con)+'</span>' +
                    '</span></label>';
                });
                h += '</div>'; /* .cert-mode-cards */

                /* Cert status info */
                h += '<div class="cert-status" id="cert-status">';
                if (curMode === 'selfsigned') {
                  h += '<div class="cert-status-line">' + icon('about') + ' ' + esc(T('Ephemeral certificate \u2014 regenerated on each restart. Browsers will show a security warning.')) + '</div>';
                } else if (curMode === 'localca') {
                  if (certInfo.ca_created) {
                    h += '<div class="cert-status-line">' + icon('check') + ' ' + esc(T('CA created: {date}', {date: certInfo.ca_created})) + '</div>';
                  }
                  if (certInfo.srv_expiry) {
                    h += '<div class="cert-status-line">' + icon('check') + ' ' + esc(T('Server cert expires: {date}', {date: certInfo.srv_expiry})) + '</div>';
                  }
                  if (certInfo.san) {
                    h += '<div class="cert-status-line">' + icon('about') + ' ' + esc(T('SAN: {names}', {names: certInfo.san})) + '</div>';
                  }
                } else if (curMode === 'custom') {
                  if (certInfo.expiry) {
                    h += '<div class="cert-status-line">' + icon('check') + ' ' + esc(T('Certificate expires: {date}', {date: certInfo.expiry})) + '</div>';
                  }
                }
                h += '</div>';

                /* Browser import wizard (localca only, shown when on HTTPS).
                   Each step is one sentence; {name} is a button or menu name in bold. */
                var bold = function(s) { return '<strong>' + esc(s) + '</strong>'; };
                var FILE = '<code>genmon-ca.crt</code>', CA = esc('Genmon Local CA');
                var dlBtn = bold(T('Download Certificate'));
                var muted = '<p style="margin:.5em 0 0;font-size:.82rem;color:var(--text-muted)">';
                h += '<div class="cert-import-wizard" id="cert-import-wizard" style="display:none">' +
                  '<div class="cert-import-title">' + icon('download') + ' ' + esc(T('Import CA Certificate Into Your Browser')) + '</div>' +
                  '<div class="cert-step-warn" id="cert-save-first" style="display:none">' +
                    icon('warning') + ' ' + esc(T('The CA certificate has not been generated yet. Save your settings and restart genmon first, then return here to download and import the certificate.')) + '</div>' +
                  '<div class="cert-import-download" id="cert-dl-wrap">' +
                  '<button type="button" class="btn btn-sm" id="cert-dl-crt" onclick="_certDL(\'/download/ca.crt\',\'genmon-ca.crt\')">'+icon('download')+' ' + esc(T('Download Certificate')) + '</button>' +
                  '</div>' +

                  '<div id="cert-dl-status" style="display:none"></div>' +
                  '<div id="cert-pem-fallback" style="display:none">' +
                  '<p style="margin:.5em 0 .3em;font-size:.85rem;color:var(--text-muted)">' + TH('Download blocked? Copy the PEM text below and save it as a {ext} file:', {ext: '<code>.crt</code>'}) + '</p>' +
                  '<textarea id="cert-pem-text" readonly rows="6" style="width:100%;font-size:.75rem;font-family:monospace;background:var(--input-bg);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:8px;resize:vertical"></textarea>' +
                  '<button type="button" class="btn btn-sm" style="margin-top:.4em" onclick="var t=document.getElementById(\'cert-pem-text\');t.select();document.execCommand(\'copy\')">'+icon('clipboard')+' ' + esc(T('Copy')) + '</button>' +
                  '</div>' +
                  '<div class="cert-import-tabs">' +
                  '<button type="button" class="cert-tab cert-tab-sel" data-tab="chrome">Windows (Chrome / Edge)</button>' +
                  '<button type="button" class="cert-tab" data-tab="firefox">Firefox</button>' +
                  '<button type="button" class="cert-tab" data-tab="safari">macOS (Safari / Chrome)</button>' +
                  '<button type="button" class="cert-tab" data-tab="ios">iOS</button>' +
                  '<button type="button" class="cert-tab" data-tab="android">Android</button>' +
                  '</div>' +
                  '<div class="cert-tab-content" data-for="chrome">' +
                  '<ol><li>' + TH('Click {button} above \u2014 a file named {file} will be saved to your Downloads folder.', {button: dlBtn, file: FILE}) + '</li>' +
                  '<li>' + TH('Open your Downloads folder and double-click {file}.', {file: FILE}) + '</li>' +
                  '<li>' + TH('Windows opens the {wizard}. Choose {user}, click Next.', {wizard: bold(T('Certificate Import Wizard')), user: bold(T('Current User'))}) + '</li>' +
                  '<li>' + TH('Select \u201c{option}\u201d, then click {browse}.', {option: bold(T('Place all certificates in the following store')), browse: bold(T('Browse'))}) + '</li>' +
                  '<li class="cert-step-warn">\u26a0\ufe0f ' + TH('{important} Do not use {personal} or {intermediate} \u2014 neither will work!', {important: bold(T('Important:')), personal: '<em>' + esc(T('Personal')) + '</em>', intermediate: '<em>' + esc(T('Intermediate Certification Authorities')) + '</em>'}) +
                  '<br>' + TH('Select {store} and click OK.', {store: bold(T('Trusted Root Certification Authorities'))}) + '</li>' +
                  '<li>' + TH('Click Next \u2192 Finish \u2192 click {yes} on the security prompt.', {yes: bold(T('Yes'))}) + '</li>' +
                  '<li><strong>' + esc(T('Close all Chrome windows completely (check the system tray too).')) + '</strong></li>' +
                  '<li class="cert-step-warn">\u26a0\ufe0f ' + TH('If you visited this page before importing the certificate, Chrome remembers a past warning. To clear it: click the {badge} badge \u2192 {site} \u2192 {clear}, then close and reopen Chrome.', {badge: bold(T('Not secure')), site: bold(T('Site settings')), clear: bold(T('Clear data'))}) + '</li>' +
                  '<li>' + esc(T('Reopen Chrome and navigate to this page \u2014 you should see no security warnings.')) + '</li></ol>' +
                  muted + TH('To verify: {url} \u2192 Manage imported certificates from Windows.', {url: '<code>chrome://certificate-manager/</code>'}) + '</p></div>' +
                  '<div class="cert-tab-content" data-for="firefox" style="display:none">' +
                  '<ol><li>' + esc(T('Click this button \u2014 Firefox will open its import dialog directly:')) +
                  '<div style="margin:.5em 0"><button type="button" class="btn btn-sm" onclick="window.open(\'/import/ca.crt\',\'_self\')">'+icon('shield')+' ' + esc(T('Import into Firefox')) + '</button></div></li>' +
                  '<li>' + TH('Check \u201c{option}\u201d and click OK.', {option: bold(T('Trust this CA to identify websites'))}) + '</li>' +
                  '<li>' + esc(T('Refresh this page \u2014 you should see no security warnings.')) + '</li></ol>' +
                  muted + esc(T('Firefox uses its own certificate store, separate from Windows.')) + '</p></div>' +
                  '<div class="cert-tab-content" data-for="safari" style="display:none">' +
                  '<ol><li>' + TH('Click {button} above to save the file.', {button: dlBtn}) + '</li>' +
                  '<li>' + TH('Open Finder, go to your Downloads folder, and double-click {file} \u2014 it opens in {app}.', {file: FILE, app: bold(T('Keychain Access'))}) + '</li>' +
                  '<li>' + TH('In the list, find \u201c{name}\u201d and double-click it.', {name: CA}) + '</li>' +
                  '<li>' + TH('Expand the {trust} section, set {when} to {always}, then close the window and enter your macOS password to confirm.', {trust: bold(T('Trust')), when: bold(T('When using this certificate')), always: bold(T('Always Trust'))}) + '</li>' +
                  '<li>' + esc(T('Quit and reopen your browser, then navigate to this page \u2014 you should see no security warnings.')) + '</li>' +
                  '<li style="font-size:.85rem;color:var(--text-muted)">' + esc(T('Chrome on macOS also uses the Keychain, so this covers both Safari and Chrome.')) + '</li></ol></div>' +
                  '<div class="cert-tab-content" data-for="ios" style="display:none">' +
                  '<ol><li>' + TH('Open this page on your iOS device and tap {button} above.', {button: dlBtn}) + '</li>' +
                  '<li>' + TH('A prompt will say \u201c{prompt}\u201d Tap {allow}.', {prompt: esc(T('This website is trying to download a configuration profile.')), allow: bold(T('Allow'))}) + '</li>' +
                  '<li>' + TH('Go to {path} \u2192 tap the downloaded profile \u2192 {install}.', {path: bold(T('Settings \u2192 General \u2192 VPN & Device Management')), install: bold(T('Install'))}) + '</li>' +
                  '<li>' + TH('Then go to {path}.', {path: bold(T('Settings \u2192 General \u2192 About \u2192 Certificate Trust Settings'))}) + '</li>' +
                  '<li>' + TH('Enable the toggle for \u201c{name}\u201d to grant full trust.', {name: CA}) + '</li>' +
                  '<li>' + esc(T('Open Safari and navigate to this page \u2014 you should see no security warnings.')) + '</li></ol></div>' +
                  '<div class="cert-tab-content" data-for="android" style="display:none">' +
                  '<ol><li>' + TH('Open this page on your Android device and tap {button} above.', {button: dlBtn}) + '</li>' +
                  '<li>' + TH('If prompted, choose to download the file. Open your {downloads} or {files} app and tap {file}.', {downloads: bold(T('Downloads')), files: bold(T('Files')), file: FILE}) + '</li>' +
                  '<li>' + TH('Android opens the {screen} screen. If the file does not open automatically, go to {path}.', {screen: bold(T('Install Certificate')), path: bold(T('Settings \u2192 Security \u2192 Encryption & credentials \u2192 Install a certificate \u2192 CA certificate'))}) + '</li>' +
                  '<li>' + TH('Tap {button} when warned about CA certificates.', {button: bold(T('Install anyway'))}) + '</li>' +
                  '<li>' + esc(T('You may need to confirm with your PIN, pattern, or fingerprint.')) + '</li>' +
                  '<li>' + esc(T('Open Chrome and navigate to this page \u2014 you should see no security warnings.')) + '</li></ol>' +
                  muted + esc(T('Path may vary by Android version and manufacturer. Look under Security, Biometrics, or Credentials in Settings.')) + '</p></div>' +
                  '</div>'; /* .cert-import-wizard */
                h += '</div>'; /* .cert-mode-wrap */
                return; /* skip default formField */
              }
              if (fk === 'mfa_url') {
                /* Special QR code field — two states: enrolled vs first-time setup */
                var url = secMap[fk].def[3] || '';
                var enrolled = secMap['mfa_enrolled'] && (secMap['mfa_enrolled'].def[3] === true || secMap['mfa_enrolled'].def[3] === 'True');
                var emailOk  = secMap['email_configured'] && (secMap['email_configured'].def[3] === true || secMap['email_configured'].def[3] === 'True');
                var isSecure = location.protocol === 'https:';

                h += '<div class="form-group setting-field" data-label="mfa qrcode" id="mfa-qr-wrap">' +
                  '<div class="mfa-qr-card">';

                if (enrolled && !url) {
                  /* ─── Already enrolled ─── */
                  h += '<div class="mfa-enrolled-status">' +
                    '<div class="mfa-enrolled-header">' +
                    '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="var(--accent)" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">' +
                    '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg>' +
                    '<span>' + esc(T('MFA is active')) + '</span></div>' +
                    '<div class="mfa-enrolled-hint">' + esc(T('Your authenticator app is configured. The QR code is hidden for security.')) + '</div>';

                  /* Method status badges */
                  h += '<div class="mfa-methods">' +
                    '<div class="mfa-method mfa-method-ok">' +
                    '<span class="mfa-method-icon">\u2713</span>' +
                    '<div><strong>' + esc(T('Authenticator App')) + '</strong><span class="mfa-method-note">' + esc(T('Required \u2014 always active')) + '</span></div></div>';

                  h += '<div class="mfa-method ' + (emailOk ? 'mfa-method-ok' : 'mfa-method-off') + '">' +
                    '<span class="mfa-method-icon">' + (emailOk ? '\u2713' : '\u2014') + '</span>' +
                    '<div><strong>' + esc(T('Email One-Time Code')) + '</strong>' +
                    '<span class="mfa-method-note">' +
                    esc(emailOk ? T('Available \u2014 send a code to your email at login')
                                : T('Not configured \u2014 set up email in the Email tab to enable')) +
                    '</span></div></div>';

                  if (isSecure) {
                    h += '<div class="mfa-method mfa-method-opt" id="mfa-badge-passkey">' +
                      '<span class="mfa-method-icon">\u2022</span>' +
                      '<div><strong>' + esc(T('Passkeys')) + '</strong><span class="mfa-method-note">' + esc(T('Available for admin account \u2014 manage in the Passkeys section below')) + '</span></div></div>' +
                      '<div class="mfa-method mfa-method-opt" id="mfa-badge-backup">' +
                      '<span class="mfa-method-icon">\u2022</span>' +
                      '<div><strong>' + esc(T('Backup Codes')) + '</strong><span class="mfa-method-note">' + esc(T('Available for admin account \u2014 generate in the Backup Codes section below')) + '</span></div></div>';
                  }
                  h += '</div>'; /* .mfa-methods */

                  h += '<div class="mfa-enrolled-reset-hint">' + icon('about') +
                    ' ' + esc(T('To reset your authenticator, disable MFA, save, then re-enable it. A new QR code will be generated automatically.')) + '</div>' +
                    '</div>'; /* .mfa-enrolled-status */

                } else if (url) {
                  /* ─── First-time setup / re-enrollment ─── */
                  h += '<div class="mfa-setup-intro">' +
                    '<div class="mfa-setup-intro-title">' + icon('shield') + ' ' + esc(T('Setting up Multi-Factor Authentication')) + '</div>' +
                    '<p>' + esc(T('You\u2019ll need an authenticator app to get started. This is the only required step.')) + '</p>' +
                    '<div class="mfa-methods mfa-methods-preview">' +
                    '<div class="mfa-method mfa-method-req">' +
                    '<span class="mfa-method-icon">\u2022</span>' +
                    '<div><strong>' + esc(T('Authenticator App')) + '</strong><span class="mfa-method-note">' + esc(T('Required \u2014 Google Authenticator, Authy, Microsoft Authenticator, etc.')) + '</span></div></div>' +
                    '<div class="mfa-method ' + (emailOk ? 'mfa-method-opt' : 'mfa-method-off') + '">' +
                    '<span class="mfa-method-icon">\u2022</span>' +
                    '<div><strong>' + esc(T('Email One-Time Code')) + '</strong><span class="mfa-method-note">' +
                    esc(emailOk ? T('Optional \u2014 email is configured, you can use it as a fallback at login')
                                : T('Unavailable \u2014 configure email in the Email tab first')) +
                    '</span></div></div>' +
                    '<div class="mfa-method ' + (isSecure ? 'mfa-method-opt' : 'mfa-method-off') + '">' +
                    '<span class="mfa-method-icon">\u2022</span>' +
                    '<div><strong>' + esc(T('Passkeys')) + '</strong><span class="mfa-method-note">' +
                    esc(isSecure ? T('Optional \u2014 admin account only, configure after setup in the Passkeys section')
                                 : T('Requires HTTPS')) +
                    '</span></div></div>' +
                    '<div class="mfa-method ' + (isSecure ? 'mfa-method-opt' : 'mfa-method-off') + '">' +
                    '<span class="mfa-method-icon">\u2022</span>' +
                    '<div><strong>' + esc(T('Backup Codes')) + '</strong><span class="mfa-method-note">' +
                    esc(isSecure ? T('Optional \u2014 admin account only, generate after setup in the Backup Codes section')
                                 : T('Requires HTTPS')) +
                    '</span></div></div>' +
                    '</div></div>';

                  h += '<div class="mfa-qr-header">' +
                    '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
                    '<rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/>' +
                    '<rect x="3" y="14" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/></svg>' +
                    '<span>' + esc(T('Step 1 \u2014 Scan with your authenticator app')) + '</span></div>' +
                    '<div class="mfa-qr-frame"><div id="mfa-qr-target" data-qr="'+esc(url)+'"></div></div>' +
                    '<details class="mfa-qr-details"><summary>' + esc(T('Can\u2019t scan? Copy the key')) + '</summary>' +
                    '<code class="mfa-qr-uri">'+esc(url)+'</code></details>' +
                    '<div class="mfa-verify-section">' +
                    '<div class="mfa-verify-header">' + esc(T('Step 2 \u2014 Enter the code from your app to verify')) + '</div>' +
                    '<div class="mfa-verify-row">' +
                    '<input id="mfa-verify-code" type="text" maxlength="6" pattern="[0-9]*" inputmode="numeric" autocomplete="one-time-code" placeholder="000000" class="mfa-verify-input">' +
                    '<button type="button" id="mfa-verify-btn" class="mfa-verify-btn">' + esc(T('Verify')) + '</button>' +
                    '</div>' +
                    '<div id="mfa-verify-status" class="mfa-verify-status"></div>' +
                    '</div>';

                } else {
                  h += '<div class="mfa-qr-hint">' + esc(T('Enable HTTPS, save, and restart before configuring MFA. The authenticator secret cannot be displayed over an unencrypted connection.')) + '</div>';
                }
                h += '</div></div>';
              } else {
                h += UI.formField(fk, secMap[fk].def, secMap[fk].def[3]);
              }
            });
            /* Custom UI for passkey management */
            if (sub.custom === 'passkey') {
              h += '<div id="passkey-manage">' +
                '<div id="passkey-list" class="passkey-list"><em>' + esc(T('Loading\u2026')) + '</em></div>' +
                '<button type="button" class="btn btn-sm" id="passkey-register-btn">' + icon('plus') + ' ' + esc(T('Register New Passkey')) + '</button>' +
                '</div>';
            }
            /* Custom UI for backup code management */
            if (sub.custom === 'backup') {
              h += '<div id="backup-manage">' +
                '<div id="backup-status" class="backup-status"><em>' + esc(T('Loading\u2026')) + '</em></div>' +
                '<button type="button" class="btn btn-sm" id="backup-generate-btn">' + icon('refresh') + ' ' + esc(T('Generate New Codes')) + '</button>' +
                '<div id="backup-codes-display" style="display:none">' +
                '<pre id="backup-codes-text" class="backup-codes-text"></pre>' +
                '<button type="button" class="btn btn-sm" id="backup-print-btn">' + esc(T('Print')) + '</button>' +
                '</div>' +
                '</div>';
            }
            h += '</div></div>';
          });
        } else if (c.id === 'email') {
          /* --- Structured email panel --- */
          var emlMap = {};
          (buckets[c.id] || []).forEach(function(s) { emlMap[s.key] = s; });
          EMAIL_SUBS.forEach(function(sub) {
            /* Toggle field */
            if (emlMap[sub.toggle]) h += UI.formField(sub.toggle, emlMap[sub.toggle].def, emlMap[sub.toggle].def[3]);
            h += '<div class="set-sec-group" id="'+sub.id+'">' +
              '<div class="set-sec-group-hdr">' + icon(sub.icon) +
              '<div><h3 class="set-sec-group-title">'+esc(sub.label)+'</h3>' +
              '<div class="set-sec-group-desc">'+esc(sub.desc)+'</div></div></div>';
            h += '<div class="set-sec-group-fields">';
            sub.fields.forEach(function(fk) {
              if (!emlMap[fk]) return;
              h += UI.formField(fk, emlMap[fk].def, emlMap[fk].def[3]);
            });
            h += '</div>';
            /* Test button for SMTP sub-section */
            if (sub.id === 'email-smtp') {
              h += '<button class="btn btn-outline btn-sm" id="test-email-btn" style="margin-top:10px">' +
                btnIcon('mail') + ' ' + esc(T('Test Sending Email')) + '</button>';
            }
            h += '</div>';
          });
        } else {
          (buckets[c.id] || []).forEach(function(s) { h += UI.formField(s.key, s.def, s.def[3]); });
        }
        /* Inject Modbus page toggle into Monitor panel */
        if (c.id === 'system') {
          var modbusLabel = T('Show Modbus Page');
          h += '<div class="form-group setting-field" data-label="' + esc((modbusLabel + ' show modbus page').toLowerCase()) + '">' +
            '<div class="setting-toggle-row">' +
            '<label class="toggle"><input type="checkbox" id="set-modbus-toggle"' +
            (showModbus ? ' checked' : '') + '><span class="toggle-slider"></span></label>' +
            '<label class="setting-toggle-label" for="set-modbus-toggle">' + esc(modbusLabel) + '</label></div>' +
            '<div class="form-hint">' + esc(T('Show the Modbus registers page in the navigation menu')) + '</div></div>';
        }
        /* Save bar at bottom of each category panel */
        h += '<div class="set-save-bar"><button class="btn btn-success set-save-cat">'+btnIcon('save')+' '+esc(T('Save Settings'))+'</button></div>';
        h += '</div></div>';
      });

      /* --- Advanced settings panel (hidden unless dev mode) --- */
      var advData = self._advData;
      h += '<div class="set-panel set-panel-adv'+(devMode?'':' hidden')+'" role="tabpanel" id="'+_setPanelId('__advanced__')+'" data-cat="__advanced__" hidden aria-labelledby="'+_setTabId('__advanced__')+'">';
      h += '<div class="set-panel-hdr">' +
        '<div class="set-panel-icon">'+icon('advanced')+'</div>' +
        '<div><h2 class="set-panel-title">'+esc(T('Advanced Settings'))+'</h2>' +
        '<div class="set-panel-sub">'+esc(T('For experienced users only'))+'</div></div></div>';
      h += '<div class="badge badge-warning mb-2">'+btnIcon('warning',14)+' '+esc(T('Changing these settings may break your system. Proceed with caution.'))+'</div>';
      if (advData && typeof advData === 'object') {
        var advSorted = [];
        for (var ak in advData) { if (advData.hasOwnProperty(ak) && Array.isArray(advData[ak])) advSorted.push({key:ak, def:advData[ak], order:advData[ak][2]||0}); }
        advSorted.sort(function(a,b){return a.order-b.order;});
        h += '<div class="set-panel-fields" id="adv-form">';
        advSorted.forEach(function(s){ h += UI.formField(s.key, s.def, s.def[3]); });
        h += '</div>';
        h += '<div class="set-save-bar"><button class="btn btn-success" id="adv-save">'+btnIcon('save')+' '+esc(T('Save Settings'))+'</button></div>';
      } else {
        h += '<div class="text-muted">'+esc(T('No advanced settings available.'))+'</div>';
      }
      h += '</div>';

      /* --- System Actions panel (hidden unless dev mode) --- */
      h += '<div class="set-panel set-panel-adv'+(devMode?'':' hidden')+'" role="tabpanel" id="'+_setPanelId('__sysactions__')+'" data-cat="__sysactions__" hidden aria-labelledby="'+_setTabId('__sysactions__')+'">';
      h += '<div class="set-panel-hdr">' +
        '<div class="set-panel-icon">'+icon('power')+'</div>' +
        '<div><h2 class="set-panel-title">'+esc(T('System Actions'))+'</h2>' +
        '<div class="set-panel-sub">'+esc(T('Control the running system'))+'</div></div></div>';
      h += '<div class="badge badge-warning mb-2">'+btnIcon('warning',14)+' '+esc(T('These actions affect the running system.'))+'</div>';
      h += '<div class="btn-group flex-wrap" style="gap:8px;margin-top:12px">' +
        '<button class="btn btn-outline btn-sm" data-sys="restart">'+btnIcon('refresh')+' '+esc(T('Restart Service'))+'</button>' +
        '<button class="btn btn-outline btn-sm" data-sys="stop">'+btnIcon('stop')+' '+esc(T('Stop Service'))+'</button>' +
        '<button class="btn btn-danger btn-sm" data-sys="reboot">'+btnIcon('power')+' '+esc(T('Reboot System'))+'</button>' +
        '<button class="btn btn-danger btn-sm" data-sys="shutdown">'+btnIcon('power')+' '+esc(T('Shutdown System'))+'</button></div>';
      h += '</div>';

      /* --- Notifications panel --- */
      var NOTIF_CATS = ['outage','error','warn','info','software_update','fuel'];
      var NOTIF_CAT_LABELS = {outage:T('Outage'),error:T('Error'),warn:T('Warning'),info:T('Info'),software_update:T('Updates'),fuel:T('Fuel')};
      var notifData = self._notifData;

      function _notifRecipientCard(r) {
        var c = '<div class="notif-card">' +
          '<div class="notif-card-top">' +
          '<input class="form-input n-email" type="email" name="notif_email" autocomplete="email" value="'+esc(r.email)+'" placeholder="email@example.com">' +
          '<button class="btn btn-sm btn-danger n-del" title="'+esc(T('Remove'))+'" aria-label="'+esc(T('Remove'))+'">&times;</button></div>' +
          '<div class="notif-cats">';
        NOTIF_CATS.forEach(function(cat) {
          var checked = r.cats.indexOf(cat) >= 0 ? ' checked' : '';
          c += '<label class="notif-cat-label"><input type="checkbox" class="n-cat sr-only" data-cat="'+esc(cat)+'"'+checked+'>' +
            '<span class="notif-cat-chip">'+esc(NOTIF_CAT_LABELS[cat]||cat)+'</span></label>';
        });
        c += '</div></div>';
        return c;
      }

      h += '<div class="set-panel" role="tabpanel" id="'+_setPanelId('__notifications__')+'" data-cat="__notifications__" hidden aria-labelledby="'+_setTabId('__notifications__')+'">';
      h += '<div class="set-panel-hdr">' +
        '<div class="set-panel-icon">'+icon('notifications')+'</div>' +
        '<div><h2 class="set-panel-title">'+esc(T('Notifications'))+'</h2>' +
        '<div class="set-panel-sub">'+esc(T('Email recipients & categories'))+'</div></div></div>';
      h += '<div class="card"><div class="card-header">' + icon('mail') + ' ' + esc(T('Email Recipients')) + '</div><div class="card-body">';
      h += '<div id="notif-list" class="notif-list">';
      if (notifData) {
        var sorted = [];
        for (var nem in notifData) {
          if (!notifData.hasOwnProperty(nem)) continue;
          var nraw = notifData[nem][1];
          var ncats = (nraw && nraw.length) ? nraw.split(',') : NOTIF_CATS.slice();
          sorted.push({ email:nem, order:notifData[nem][0], cats:ncats });
        }
        sorted.sort(function(a,b){return a.order-b.order;});
        sorted.forEach(function(r) { h += _notifRecipientCard(r); });
      }
      h += '</div>' +
        '<div class="form-actions" style="border:none;margin-top:12px">' +
        '<button class="btn btn-sm btn-outline" id="n-add">'+btnIcon('plus')+' '+esc(T('Add Recipient'))+'</button></div></div></div>';
      h += '<div class="set-save-bar"><button class="btn btn-success" id="n-save">'+btnIcon('save')+' '+esc(T('Save Settings'))+'</button></div>';
      h += '</div>';
      h += '</div>'; /* close #set-panels */

      /* (global save bar removed — save button is now inside each tab panel) */

      var $w = $('#set-wrap').html(h);

      function _syncSetTabs(activeCat) {
        $w.find('.set-cat').each(function() {
          var $t = $(this);
          var on = $t.data('cat') === activeCat;
          $t.attr('aria-selected', on ? 'true' : 'false');
          $t.attr('tabindex', on ? '0' : '-1');
          $t.toggleClass('active', on);
        });
        $w.find('.set-panel').each(function() {
          var $p = $(this);
          if ($p.hasClass('hidden')) return;
          var on = $p.data('cat') === activeCat;
          $p.toggleClass('active', on);
          if (on) $p.removeAttr('hidden');
          else if (!$p.hasClass('set-search-mode')) $p.attr('hidden', '');
        });
      }

      /* --- Tab switching (with dirty guard) --- */
      $w.on('click', '.set-cat', function() {
        var $btn = $(this);
        var cat = $btn.data('cat');
        var activeCat = $('.set-cat.active').data('cat');
        if (activeCat === cat) return;
        function doSwitch() {
          $('#set-search-results').hide();
          $('#set-search').val('');
          $('#set-cats').show().removeAttr('aria-hidden');
          _syncSetTabs(cat);
        }
        if (_isTabDirty(activeCat)) {
          Modal.confirm(T('Unsaved Changes'),
            T('You have unsaved changes. Leave without saving?'),
            doSwitch);
          return;
        }
        doSwitch();
      });

      /* Arrow-key navigation between settings tabs */
      $w.on('keydown', '.set-cat', function(e) {
        var $tabs = $w.find('.set-cat:visible');
        var idx = $tabs.index(this);
        var next = -1;
        if (e.key === 'ArrowRight' || e.key === 'ArrowDown') next = (idx + 1) % $tabs.length;
        else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') next = (idx - 1 + $tabs.length) % $tabs.length;
        else if (e.key === 'Home') next = 0;
        else if (e.key === 'End') next = $tabs.length - 1;
        else return;
        e.preventDefault();
        $tabs.eq(next).focus().trigger('click');
      });

      /* --- Search filter (improved: hides non-matching fields and empty panels) --- */
      $('#set-search').on('input', function() {
        var q = $(this).val().toLowerCase();
        if (!q) {
          /* Restore normal tab view */
          $('#set-panels .set-panel').removeClass('set-search-mode');
          $('.setting-field').show();
          $('#set-cats').show().removeAttr('aria-hidden');
          _syncSetTabs($('.set-cat.active').data('cat') || 'general');
          return;
        }
        /* Hide category tabs, show all panels in search mode */
        $('#set-cats').hide().attr('aria-hidden', 'true');
        $('#set-panels .set-panel').each(function() {
          var $panel = $(this);
          /* Skip hidden panels (e.g. Advanced when dev mode is off) */
          if ($panel.hasClass('hidden')) { $panel.removeClass('active set-search-mode').attr('hidden', ''); return; }
          var hasMatch = false;
          $panel.find('.setting-field').each(function() {
            var match = ($(this).data('label') || '').indexOf(q) >= 0;
            $(this).toggle(match);
            if (match) hasMatch = true;
          });
          $panel.toggleClass('set-search-mode', hasMatch);
          if (hasMatch) {
            $panel.addClass('active').removeAttr('hidden');
          } else {
            $panel.removeClass('active set-search-mode').attr('hidden', '');
          }
        });
      });

      /* --- Password toggle --- */
      $w.on('click', '.pw-toggle', function() {
        var $inp = $(this).prev('input');
        $inp.attr('type', $inp.attr('type') === 'password' ? 'text' : 'password');
      });

      /* --- Modbus menu toggle (inside General panel) --- */
      $w.on('change', '#set-modbus-toggle', function() {
        var on = $(this).is(':checked');
        Store.set('showModbus', on);
        Store._flush();
        Nav.build(S.startInfo ? S.startInfo.pages : null);
        Nav.setActive('settings');
      });

      /* --- Advanced mode toggle --- */
      $w.on('click', '#set-adv-toggle', function() {
        var $btn = $(this);
        if ($btn.hasClass('set-adv-on')) {
          Store.set('devMode', false);
          Store._flush();
          $btn.removeClass('set-adv-on');
          $('.set-cat-adv, .set-panel-adv').removeClass('active').addClass('hidden');
          var $first = $('.set-cat:not(.set-cat-adv)').first();
          _syncSetTabs($first.data('cat'));
        } else {
          Modal.confirm(T('Enable Advanced Settings'),
            Modal.html('<strong>'+btnIcon('warning',16)+' '+esc(T('Warning:'))+'</strong> ' +
            esc(T('Advanced settings are intended for experienced users. Incorrect changes can break your system.')) +
            '<br><br>'+esc(T('Enable Advanced Settings?'))),
            function() {
              Store.set('devMode', true);
              Store._flush();
              $btn.addClass('set-adv-on');
              $('.set-cat-adv, .set-panel-adv').removeClass('hidden');
            },
            function() { /* cancelled */ }
          );
        }
      });

      /* --- Dependent field hide/show logic --- */
      var _depsInitial = true;
      function applyDeps() {
        var dur = _depsInitial ? 0 : 250;
        for (var parent in DEPS) {
          if (!DEPS.hasOwnProperty(parent)) continue;
          var rule = DEPS[parent];
          var $cb = $w.find('#f_'+parent);
          if (!$cb.length) continue;
          var checked = $cb.is(':checked');
          var shouldHide = (rule.when === true && checked) || (rule.when === false && !checked);
          rule.disables.forEach(function(child) {
            var $field = $w.find('#f_'+child).closest('.setting-field');
            if (shouldHide) {
              dur ? $field.slideUp(dur) : $field.hide();
            } else {
              dur ? $field.slideDown(dur) : $field.show();
            }
          });
        }
        _depsInitial = false;
      }
      /* Bind change events on parent checkboxes */
      for (var dep in DEPS) {
        if (DEPS.hasOwnProperty(dep)) {
          $w.on('change', '#f_'+dep, applyDeps);
        }
      }
      applyDeps(); /* initial state */

      /* --- Security sub-section visibility cascade --- */
      /* Remember the saved values so we can detect changes */
      var _origHttps = $w.find('#f_usehttps').is(':checked');
      var _origPort  = $w.find('#f_http_port').val() || '80';
      var _origMfa   = $w.find('#f_usemfa').is(':checked');
      var _origUser  = ($w.find('[name=http_user]').val() || '').trim();
      /* Track whether MFA is already enrolled (QR hidden for security) */
      var _mfaEnrolled = !!$w.find('.mfa-enrolled-status').length;
      /* MFA verification gate: true when we are confident the user has a
         working authenticator (already enabled, or just verified a code). */
      var _mfaVerified = _origMfa || _mfaEnrolled;
      var _secInitial = true;
      var _certInfo = {};
      function applySecVis() {
        var dur = _secInitial ? 0 : 250;
        var httpsOn = $w.find('#f_usehttps').is(':checked');
        /* Port: hide when HTTPS on (backend ignores it) */
        _secSlide($w.find('#f_http_port').closest('.setting-field'), !httpsOn, dur);
        /* Show/hide hint + sub-sections */
        _secSlide($w.find('#sec-off-hint'), !httpsOn, dur);
        $w.find('.set-sec-group').each(function(){ _secSlide($(this), httpsOn, dur); });
        /* Self-signed cert → own cert fields */
        var certMode = $w.find('[name=cert_mode]:checked').val() || 'selfsigned';
        $w.find('#f_certfile, #f_keyfile').closest('.setting-field').each(function(){
          _secSlide($(this), httpsOn && certMode === 'custom', dur);
        });
        /* Browser import wizard: visible when localca selected + HTTPS on */
        _secSlide($w.find('#cert-import-wizard'), httpsOn && certMode === 'localca', dur);
        /* If CA cert doesn't exist yet, show 'save first' banner and hide download + tabs.
           If we're already browsing over HTTPS the cert must exist even if cert_info
           isn't populated (e.g. genserv.py hasn't been updated yet). */
        var caReady = !!(_certInfo && _certInfo.ca_created) || location.protocol === 'https:';
        if (httpsOn && certMode === 'localca') {
          $w.find('#cert-save-first')[caReady ? 'hide' : 'show']();
          $w.find('#cert-dl-wrap')[caReady ? 'show' : 'hide']();
          $w.find('.cert-import-tabs, .cert-import-body')[caReady ? 'show' : 'hide']();
          $w.find('#cert-dl-crt').prop('disabled', !caReady);
        }
        /* Cert status: update content + visibility per selected mode */
        var $certStatus = $w.find('#cert-status');
        if (httpsOn) {
          var ci = _certInfo || {};
          var sh = '';
          if (certMode === 'selfsigned') {
            sh = '<div class="cert-status-line">' + icon('about') + ' ' + esc(T('Ephemeral certificate \u2014 regenerated on each restart. Browsers will show a security warning.')) + '</div>';
          } else if (certMode === 'localca') {
            if (ci.mode === 'localca') {
              if (ci.ca_created) sh += '<div class="cert-status-line">' + icon('check') + ' ' + esc(T('CA created: {date}', {date: ci.ca_created})) + '</div>';
              if (ci.srv_expiry) sh += '<div class="cert-status-line">' + icon('check') + ' ' + esc(T('Server cert expires: {date}', {date: ci.srv_expiry})) + '</div>';
              if (ci.san) sh += '<div class="cert-status-line">' + icon('about') + ' ' + esc(T('SAN: {names}', {names: ci.san})) + '</div>';
            }
            if (!sh && location.protocol === 'https:')
              sh = '<div class="cert-status-line">' + icon('check') + ' ' + esc(T('Local CA is active. Download the certificate below to import it into your browser.')) + '</div>';
            if (!sh) sh = '<div class="cert-status-line">' + icon('about') + ' ' + esc(T('Local CA will be generated when you save and restart.')) + '</div>';
          } else if (certMode === 'custom') {
            if (ci.mode === 'custom' && ci.expiry) {
              sh = '<div class="cert-status-line">' + icon('check') + ' ' + esc(T('Certificate expires: {date}', {date: ci.expiry})) + '</div>';
            } else {
              sh = '<div class="cert-status-line">' + icon('about') + ' ' + esc(T('Provide your certificate and key file paths below.')) + '</div>';
            }
          }
          $certStatus.html(sh);
        }
        _secSlide($certStatus, httpsOn, dur);
        /* MFA: requires HTTPS running + password auth already active.
           Disable the toggle and show a hint when prerequisites aren't met. */
        var hasQrData = !!$w.find('#mfa-qr-target').attr('data-qr');
        var $mfaCb   = $w.find('#f_usemfa');
        var authActive = !!_origUser; /* password auth was active when page loaded */
        var mfaReady = httpsOn && (hasQrData || _mfaEnrolled) && authActive;
        /* Pending hint: HTTPS enabled in form but server not yet running HTTPS */
        _secSlide($w.find('#mfa-pending-hint'), httpsOn && !hasQrData && !_mfaEnrolled, dur);
        /* Auth hint: HTTPS is live but no password auth configured/active yet */
        _secSlide($w.find('#mfa-auth-hint'), httpsOn && (hasQrData || _mfaEnrolled) && !authActive, dur);
        if (!mfaReady) {
          $mfaCb.prop('disabled', true).prop('checked', false);
          $mfaCb.closest('.setting-field').css('opacity', '.45');
        } else {
          $mfaCb.prop('disabled', false);
          $mfaCb.closest('.setting-field').css('opacity', '');
        }
        /* MFA QR + verify visible only when MFA on AND server is actually HTTPS */
        var mfaOn = $mfaCb.is(':checked');
        _secSlide($w.find('#mfa-qr-wrap'), mfaReady && mfaOn, dur);
        /* Passkeys & backup codes: only available on a live HTTPS connection with MFA on */
        var isSecure = location.protocol === 'https:';
        _secSlide($w.find('#sec-passkey'), isSecure && httpsOn && mfaOn, dur);
        _secSlide($w.find('#sec-backup'), isSecure && httpsOn && mfaOn, dur);
        _secSlide($w.find('#sec-session'), httpsOn, dur);
        /* Reset verification when MFA is freshly toggled on */
        if (mfaOn && !_origMfa && !_mfaEnrolled) {
          _mfaVerified = false;
          $w.find('#mfa-verify-status').empty();
        } else if (!mfaOn) {
          _mfaVerified = true; /* disabling MFA — no gate needed */
        }
        /* URL change warning */
        var curPort = httpsOn ? '443' : ($w.find('#f_http_port').val() || '80');
        var changed = (httpsOn !== _origHttps) || (!httpsOn && curPort !== _origPort);
        if (changed) {
          var proto = httpsOn ? 'https' : 'http';
          var host = location.hostname;
          var port = (!httpsOn && curPort !== '80') ? ':' + curPort : '';
          $w.find('#sec-new-url').text(proto + '://' + host + port + location.pathname);
        }
        _secSlide($w.find('#sec-url-warn'), changed, dur);
        _secInitial = false;
      }
      function _secSlide($el, show, dur) {
        if (show) { dur ? $el.slideDown(dur) : $el.show(); }
        else      { dur ? $el.slideUp(dur)   : $el.hide(); }
      }
      $w.on('change', '#f_usehttps, [name=cert_mode], #f_usemfa, #f_http_port', applySecVis);
      $w.on('input', '#f_http_port', applySecVis);

      /* --- Auth field coupling --- */
      /* Clearing the username clears password + disables MFA */
      $w.on('input', '[name=http_user]', function() {
        var u = $(this).val().trim();
        if (!u) {
          $w.find('[name=http_pass]').val('');
          var $mfa = $w.find('#f_usemfa');
          if ($mfa.is(':checked')) { $mfa.prop('checked', false).trigger('change'); }
        }
      });
      /* Same for read-only user */
      $w.on('input', '[name=http_user_ro]', function() {
        if (!$(this).val().trim()) {
          $w.find('[name=http_pass_ro]').val('');
        }
      });
      /* Cert mode card selection */
      $w.on('change', '[name=cert_mode]', function() {
        $w.find('.cert-mode-card').removeClass('cert-mode-card-sel');
        $(this).closest('.cert-mode-card').addClass('cert-mode-card-sel');
      });
      /* Cert import wizard tabs */
      $w.on('click', '.cert-tab', function() {
        var tab = $(this).data('tab');
        $(this).closest('.cert-import-wizard').find('.cert-tab').removeClass('cert-tab-sel');
        $(this).addClass('cert-tab-sel');
        $(this).closest('.cert-import-wizard').find('.cert-tab-content').hide()
          .filter('[data-for="'+tab+'"]').show();
      });
      applySecVis();

      /* --- Dot-style QR code renderer --- */
      function _dotQR($el, text, sz) {
        if (!$.fn.qrcode) return;
        /* Render with plugin on a hidden 1024px canvas to extract module grid */
        var $t = $('<div>').css({position:'fixed',left:'-9999px'}).appendTo('body');
        $t.qrcode({width:1024, height:1024, text:text});
        var src = $t.find('canvas')[0];
        if (!src) { $t.remove(); return; }
        var pix = src.getContext('2d').getImageData(0,0,1024,1024).data;
        /* Detect module size from row 0: first 7 modules are dark (finder pattern) */
        var fp = 0;
        for (var i=0; i<1024; i++) { if (pix[i*4]>128) { fp=i; break; } }
        if (!fp) {
          /* Quiet-zone or unexpected layout — fall back to plain plugin QR */
          var fallback = $t.find('canvas')[0];
          if (fallback) {
            fallback.style.width = sz + 'px';
            fallback.style.height = sz + 'px';
            fallback.style.borderRadius = '12px';
            $el.empty().append(fallback);
          }
          $t.remove(); return;
        }
        var ms = fp/7, mc = Math.round(1024/ms);
        /* Build boolean grid */
        var g = [];
        for (var r=0; r<mc; r++) { g[r]=[]; for (var c=0; c<mc; c++) {
          var px=Math.floor((c+.5)*ms), py=Math.floor((r+.5)*ms);
          g[r][c] = pix[(py*1024+px)*4] < 128;
        }}
        $t.remove();

        /* Create HiDPI canvas */
        var dpr = Math.min(window.devicePixelRatio||1, 3);
        var pad = 12;
        var full = sz + pad*2;
        var cv = document.createElement('canvas');
        cv.width = full*dpr; cv.height = full*dpr;
        cv.style.width = full+'px'; cv.style.height = full+'px';
        var ctx = cv.getContext('2d'); ctx.scale(dpr,dpr);

        /* Theme palette — always dark-on-light for scanner compatibility */
        var dk = document.documentElement.getAttribute('data-theme').split(/\s+/).includes('dark');
        var bg  = dk ? '#d6dded' : '#f0f4fa';
        var dot = dk ? '#16203a' : '#1a2640';
        var acc = dk ? '#4f8ffa' : '#3b82f6';

        /* Rounded rect helper with fallback */
        function rr(x,y,w,h,rd) {
          ctx.beginPath();
          if (ctx.roundRect) { ctx.roundRect(x,y,w,h,rd); }
          else { ctx.moveTo(x+rd,y); ctx.lineTo(x+w-rd,y); ctx.arcTo(x+w,y,x+w,y+rd,rd);
            ctx.lineTo(x+w,y+h-rd); ctx.arcTo(x+w,y+h,x+w-rd,y+h,rd);
            ctx.lineTo(x+rd,y+h); ctx.arcTo(x,y+h,x,y+h-rd,rd);
            ctx.lineTo(x,y+rd); ctx.arcTo(x,y,x+rd,y,rd); ctx.closePath(); }
        }

        /* Background */
        ctx.fillStyle = bg; rr(0,0,full,full,12); ctx.fill();

        var cs = sz/mc; /* cell size */
        function isFP(r,c) { return (r<7&&c<7) || (r<7&&c>=mc-7) || (r>=mc-7&&c<7); }

        /* Data modules as dots */
        var dr = cs * 0.34;
        for (var r=0; r<mc; r++) for (var c=0; c<mc; c++) {
          if (!g[r][c] || isFP(r,c)) continue;
          ctx.fillStyle = dot;
          ctx.beginPath();
          ctx.arc(pad+(c+.5)*cs, pad+(r+.5)*cs, dr, 0, Math.PI*2);
          ctx.fill();
        }

        /* Finder patterns — rounded concentric squares in accent colour */
        function drawFP(fr,fc) {
          var x=pad+fc*cs, y=pad+fr*cs, rd=cs*.9;
          ctx.fillStyle = acc; rr(x,y,cs*7,cs*7,rd);           ctx.fill();
          ctx.fillStyle = bg;  rr(x+cs,y+cs,cs*5,cs*5,rd*.55); ctx.fill();
          ctx.fillStyle = acc; rr(x+cs*2,y+cs*2,cs*3,cs*3,rd*.45); ctx.fill();
        }
        drawFP(0,0); drawFP(0,mc-7); drawFP(mc-7,0);

        $el.empty().append(cv);
      }

      var _qrRendered = false;
      function renderMfaQr() {
        if (_qrRendered) return;
        var $wrap = $w.find('#mfa-qr-wrap');
        if (!$wrap.length) return;
        var $target = $wrap.find('#mfa-qr-target');
        if (!$target.length) return;
        var url = $target.attr('data-qr');
        if (!url || !$.fn.qrcode) return;
        _dotQR($target, url, 196);
        _qrRendered = true;
      }
      renderMfaQr();
      /* Re-attempt QR render each time the MFA section becomes visible */
      $w.on('change', '#f_usemfa, #f_usehttps', function() {
        setTimeout(renderMfaQr, 50);
      });

      /* --- Client-side TOTP verifier (Web Crypto API) --- */
      function _b32decode(s) {
        var alpha = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
        s = s.replace(/[\s=-]+/g, '').toUpperCase();
        var bits = '', bytes = [];
        for (var i = 0; i < s.length; i++) {
          var v = alpha.indexOf(s[i]); if (v < 0) continue;
          bits += ('00000' + v.toString(2)).slice(-5);
        }
        for (var i = 0; i + 8 <= bits.length; i += 8)
          bytes.push(parseInt(bits.substr(i, 8), 2));
        return new Uint8Array(bytes);
      }
      function _verifyTOTP(secret, code) {
        /* Returns a Promise<boolean>. Checks current ±1 time steps. */
        var keyBytes = _b32decode(secret);
        return crypto.subtle.importKey('raw', keyBytes, {name:'HMAC',hash:'SHA-1'}, false, ['sign'])
          .then(function(key) {
            var now = Math.floor(Date.now() / 1000);
            var checks = [-1, 0, 1].map(function(offset) {
              var counter = Math.floor(now / 30) + offset;
              var buf = new ArrayBuffer(8);
              var dv = new DataView(buf);
              dv.setUint32(0, Math.floor(counter / 0x100000000), false);
              dv.setUint32(4, counter >>> 0, false);
              return crypto.subtle.sign('HMAC', key, buf).then(function(sig) {
                var h = new Uint8Array(sig);
                var o = h[h.length - 1] & 0x0f;
                var otp = ((h[o]&0x7f)<<24 | h[o+1]<<16 | h[o+2]<<8 | h[o+3]) % 1000000;
                return ('000000' + otp).slice(-6);
              });
            });
            return Promise.all(checks).then(function(codes) {
              return codes.indexOf(code) !== -1;
            });
          });
      }
      /* Verify button handler — calls server to verify AND set enrolled flag */
      $w.on('click', '#mfa-verify-btn', function() {
        var code = ($w.find('#mfa-verify-code').val() || '').replace(/\s/g, '');
        var $status = $w.find('#mfa-verify-status');
        if (code.length !== 6 || !/^\d{6}$/.test(code)) {
          $status.html('<span class="mfa-verify-fail">\u2717 ' + esc(T('Enter a 6-digit code')) + '</span>');
          return;
        }
        var $btn = $w.find('#mfa-verify-btn').prop('disabled', true);
        $.ajax({ url:'/mfa/verify_setup', method:'POST',
          contentType:'application/json', data:JSON.stringify({code:code})
        }).done(function(r) {
          if (r.status === 'ok') {
            _mfaVerified = true;
            _mfaEnrolled = true;
            $status.html('<span class="mfa-verify-ok">\u2713 ' + esc(T('Authenticator verified \u2014 you can now save.')) + '</span>');
          } else {
            $status.html('<span class="mfa-verify-fail">\u2717 ' + esc(r.msg ? T(r.msg) : T('Verification failed')) + '</span>');
          }
        }).fail(function() {
          $status.html('<span class="mfa-verify-fail">\u2717 ' + esc(T('Server error during verification.')) + '</span>');
        }).always(function() { $btn.prop('disabled', false); });
      });
      /* Also verify on Enter key in the input */
      $w.on('keydown', '#mfa-verify-code', function(e) {
        if (e.which === 13) { e.preventDefault(); $w.find('#mfa-verify-btn').click(); }
      });

      /* --- Email sub-section visibility cascade --- */
      var _emlInitial = true;
      function applyEmailVis() {
        var dur = _emlInitial ? 0 : 250;
        EMAIL_SUBS.forEach(function(sub) {
          /* Inverted toggles: checked = enabled */
          var enabled = $w.find('#f_'+sub.toggle).is(':checked');
          var $grp = $w.find('#'+sub.id);
          if (enabled) { dur ? $grp.slideDown(dur) : $grp.show(); }
          else         { dur ? $grp.slideUp(dur)   : $grp.hide(); }
          if (sub.id === 'email-smtp') {
            var $btn = $w.find('#test-email-btn');
            if (enabled) { dur ? $btn.slideDown(dur) : $btn.show(); }
            else         { dur ? $btn.slideUp(dur)   : $btn.hide(); }
          }
        });
        _emlInitial = false;
      }
      $w.on('change', '#f_disablesmtp, #f_disableimap', applyEmailVis);
      applyEmailVis();

      /* --- Passkey management --- */
      function loadPasskeys() {
        var $list = $w.find('#passkey-list');
        if (!$list.length) return;
        $.getJSON('/passkey/list').done(function(d) {
          if (!d.passkeys || !d.passkeys.length) {
            $list.html('<em>' + esc(T('No passkeys registered.')) + '</em>');
            return;
          }
          var $badge = $w.find('#mfa-badge-passkey');
          if ($badge.length) { $badge.removeClass('mfa-method-opt').addClass('mfa-method-ok').find('.mfa-method-icon').text('\u2713'); }
          var html = '';
          d.passkeys.forEach(function(pk) {
            html += '<div style="display:flex;align-items:center;justify-content:space-between;padding:.35rem 0">' +
              '<span>' + esc(pk.name) + '</span>' +
              '<button type="button" class="btn btn-sm btn-danger passkey-del" style="margin-left:1rem" data-id="' + esc(pk.credential_id) + '">' + esc(T('Delete')) + '</button></div>';
          });
          $list.html(html);
        }).fail(function() { $list.html('<em>' + esc(T('Could not load passkeys.')) + '</em>'); });
      }
      if (_origMfa || _mfaEnrolled) { loadPasskeys(); }
      $w.on('click', '#passkey-register-btn', function() {
        var btn = this; btn.disabled = true;
        var h = location.hostname;
        if (/^\d{1,3}(\.\d{1,3}){3}$/.test(h) || h.indexOf(':') !== -1) {
          alert(T('Passkeys require a hostname (e.g. https://generac), not an IP address ({address}). Add a DNS or hosts entry for your generator.', {address: h}));
          btn.disabled = false; return;
        }
        $.post('/passkey/register/begin').done(function(opts) {
          if (opts.error) { Modal.alert(T('Error'), T(opts.error)); btn.disabled = false; return; }
          opts.challenge = _pk_b64toAB(opts.challenge);
          opts.user.id = _pk_b64toAB(opts.user.id);
          if (opts.excludeCredentials) opts.excludeCredentials.forEach(function(c){ c.id = _pk_b64toAB(c.id); });
          navigator.credentials.create({publicKey: opts}).then(function(cred) {
            var body = JSON.stringify({
              id: cred.id,
              rawId: _pk_ABtob64(cred.rawId),
              response: {
                attestationObject: _pk_ABtob64(cred.response.attestationObject),
                clientDataJSON: _pk_ABtob64(cred.response.clientDataJSON)
              },
              type: cred.type,
              name: T('Passkey {date}', {date: (new Date()).toLocaleDateString()})
            });
            return $.ajax({url:'/passkey/register/complete', method:'POST', contentType:'application/json', data:body});
          }).then(function(d) {
            if (d.status === 'ok') { loadPasskeys(); }
            else Modal.alert(T('Error'), d.error ? T(d.error) : T('Registration failed'));
            btn.disabled = false;
          })['catch'](function(e) { console.error(e); btn.disabled = false; });
        }).fail(function() { Modal.alert(T('Error'), T('Failed to start registration')); btn.disabled = false; });
      });
      $w.on('click', '.passkey-del', function() {
        var credId = $(this).data('id');
        Modal.confirm(T('Delete Passkey'), T('Remove this passkey?'), function() {
          $.ajax({url:'/passkey/delete', method:'POST', contentType:'application/json',
            data: JSON.stringify({credential_id: credId})
          }).done(function() { loadPasskeys(); });
        });
      });
      function _pk_b64toAB(b64){var s=atob(b64.replace(/-/g,'+').replace(/_/g,'/'));var a=new Uint8Array(s.length);for(var i=0;i<s.length;i++)a[i]=s.charCodeAt(i);return a.buffer;}
      function _pk_ABtob64(buf){var s='';var a=new Uint8Array(buf);for(var i=0;i<a.length;i++)s+=String.fromCharCode(a[i]);return btoa(s).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');}

      /* --- Backup code management --- */
      function loadBackupStatus() {
        var $s = $w.find('#backup-status');
        if (!$s.length) return;
        $.getJSON('/backup_codes/count').done(function(d) {
          if (d.count > 0) {
            $s.html(esc(T({one: 'You have {n} backup code remaining.', other: 'You have {n} backup codes remaining.'}, {n: d.count})));
            var $badge = $w.find('#mfa-badge-backup');
            if ($badge.length) { $badge.removeClass('mfa-method-opt').addClass('mfa-method-ok').find('.mfa-method-icon').text('\u2713'); }
          } else $s.html('<em>' + esc(T('No backup codes generated yet.')) + '</em>');
        }).fail(function() { $s.html('<em>' + esc(T('Could not load backup code status.')) + '</em>'); });
      }
      if (_origMfa || _mfaEnrolled) { loadBackupStatus(); }
      $w.on('click', '#backup-generate-btn', function() {
        Modal.confirm(T('Generate Backup Codes'), T('This will replace any existing codes. Continue?'), function() {
          $.post('/backup_codes/generate').done(function(d) {
            if (d.status === 'ok') {
              var txt = T('Genmon Backup Codes') + '\n' + '='.repeat(30) + '\n\n';
              d.codes.forEach(function(c, i) { txt += (i+1) + '. ' + c + '\n'; });
              txt += '\n' + T('Store these codes in a safe place.') + '\n' + T('Each code can only be used once.');
              $w.find('#backup-codes-text').text(txt);
              $w.find('#backup-codes-display').slideDown(200);
              loadBackupStatus();
            }
          });
        });
      });
      $w.on('click', '#backup-print-btn', function() {
        var txt = $w.find('#backup-codes-text').text();
        var win = window.open('', '_blank');
        win.document.write('<html><head><title>' + esc(T('Genmon Backup Codes')) + '</title></head><body><pre>' + esc(txt) + '</pre></body></html>');
        win.document.close();
        win.print();
      });

      /* --- Serial/TCP port field hide --- */
      var _commsInitial = true;
      function applyCommsVis() {
        var dur = _commsInitial ? 0 : 250;
        var tcpOn = $w.find('#f_use_serial_tcp').is(':checked');
        var $port = $w.find('#f_port').closest('.setting-field');
        if (tcpOn) { dur ? $port.slideUp(dur) : $port.hide(); }
        else       { dur ? $port.slideDown(dur) : $port.show(); }
        _commsInitial = false;
      }
      $w.on('change', '#f_use_serial_tcp', applyCommsVis);
      applyCommsVis();

      /* --- Test Email button --- */
      $w.on('click', '#test-email-btn', function(e) {
        e.preventDefault();
        var acct = $w.find('#f_email_account').val() || '';
        Modal.prompt(T('Test Sending Email'), T('Enter recipient email address:'), acct, function(to) {
          if (!to) return;
          var payload = JSON.stringify({
            smtp_server:     $w.find('#f_smtp_server').val(),
            smtp_port:       parseInt($w.find('#f_smtp_port').val(), 10) || 587,
            email_account:   $w.find('#f_email_account').val(),
            sender_account:  $w.find('#f_sender_account').val(),
            sender_name:     $w.find('#f_sender_name').val(),
            recipient:       to,
            password:        $w.find('#f_email_pw').val(),
            use_ssl:        ($w.find('#f_ssl_enabled').is(':checked')),
            tls_disable:    ($w.find('#f_tls_disable').is(':checked')),
            ssl_verify_cert:($w.find('#f_ssl_verify_cert').is(':checked')),
            smtpauth_disable:($w.find('#f_smtpauth_disable').is(':checked')),
            use_html:       ($w.find('#f_use_html').is(':checked'))
          });
          API.set('test_email', payload, 15000, 'json')
            .done(function(r) {
              if (r && r.error) Modal.alert(T('Test Email'), serverText(r.error));
              else Modal.alert(T('Test Email'), (r && r.message) ? serverText(r.message) : T('Test email sent successfully.'));
            })
            .fail(function()  { Modal.alert(T('Test Email'), T('Failed to send test email.')); });
        });
      });

      /* --- System action buttons --- */
      $w.on('click', '[data-sys]', function() {
        var cmd = $(this).data('sys');
        var SYS_LABELS = {restart: T('Restart Service'), stop: T('Stop Service'), reboot: T('Reboot System'), shutdown: T('Shutdown System')};
        var sysLabel = SYS_LABELS[cmd] || cmd;
        Modal.confirm(T('System'), T('Run "{action}"?', {action: sysLabel}), function() {
          API.set(cmd, '', 30000).done(function() {
            if (cmd === 'restart') {
              Modal.restart(T('Service is restarting\u2026'));
            } else {
              Modal.alert(T('OK'), T('"{action}" started.', {action: sysLabel}));
            }
          });
        });
      });

      /* --- Live bounds validation on settings inputs --- */
      UI.bindBoundsValidation($w);

      /* --- Save settings (button inside each tab) --- */
      $w.on('click', '.set-save-cat', function() {
        /* --- Auth field validation --- */
        var user = ($w.find('[name=http_user]').val() || '').trim();
        var pass = ($w.find('[name=http_pass]').val() || '').trim();
        var userRo = ($w.find('[name=http_user_ro]').val() || '').trim();
        var passRo = ($w.find('[name=http_pass_ro]').val() || '').trim();
        var mfaOn = $w.find('#f_usemfa').is(':checked');

        if (user && !pass) {
          Modal.alert(T('Password Required'),
            T('You have a username set but no password. Please enter a password or clear the username.'));
          return;
        }
        if (userRo && !passRo) {
          Modal.alert(T('Password Required'),
            T('The read-only account has a username but no password. Please enter a password or clear the username.'));
          return;
        }
        if (mfaOn && (!user || !pass)) {
          Modal.alert(T('Password Required for MFA'),
            T('Multi-factor authentication requires a username and password. Please set up password authentication before enabling MFA.'));
          $w.find('#f_usemfa').prop('checked', false).trigger('change');
          return;
        }

        /* Block save if MFA is being newly enabled but not yet verified */
        if (mfaOn && !_mfaVerified) {
          Modal.alert(T('MFA Not Verified'),
            T('Please scan the QR code with your authenticator app and verify a code before saving. This prevents being locked out of your server.'));
          return;
        }
        var val = UI.collectForm('#set-panels .set-panel:not([data-cat^="__"])');
        /* Detect if the server URL will change (HTTPS toggle or port) */
        var httpsOn = $('#f_usehttps').is(':checked');
        var httpPort = $('#f_http_port').val() || '80';
        var curHttps = location.protocol === 'https:';
        var curPort = location.port || (curHttps ? '443' : '80');
        /* HTTPS always runs on 443; the http_port field is only for plain HTTP */
        var newPort = httpsOn ? '443' : httpPort;
        var urlChanged = (httpsOn !== curHttps) || (newPort !== curPort);
        var newUrl = null;
        if (urlChanged) {
          var proto = httpsOn ? 'https' : 'http';
          var host = location.hostname;
          var portSuffix = (httpsOn || newPort === '80') ? '' : ':' + newPort;
          newUrl = proto + '://' + host + portSuffix + '/';
        }
        /* a new language needs a full page load: genserv puts it in the page */
        var $lang = $('#f_language');
        var langChanged = $lang.length > 0 &&
          $lang.val() !== (document.documentElement.getAttribute('lang') || 'en');
        Modal.restart(T('Settings saved. Service is restarting\u2026'), newUrl, langChanged);
        $.ajax({ url: CFG.baseUrl + 'setsettings', method: 'POST',
          data: { setsettings: val },
          dataType:'text', timeout:12000, cache:false
        });
        CATS.forEach(function(c) { _tabSnaps[c.id] = _snapForTab(c.id); });
        _checkDirty();
      });

      /* --- Save advanced --- */
      $w.on('click', '#adv-save', function() {
        var val = UI.collectForm('#adv-form');
        Modal.restart(T('Advanced settings saved. Service is restarting\u2026'));
        $.ajax({ url: CFG.baseUrl + 'set_advanced_settings', method: 'POST',
          data: { set_advanced_settings: val },
          dataType:'text', timeout:12000, cache:false
        });
        _tabSnaps['__advanced__'] = _snapForTab('__advanced__');
        _checkDirty();
      });

      /* --- Per-tab dirty tracking --- */
      function _notifSnap() {
        var parts = [];
        $w.find('.notif-card').each(function() {
          var em = $(this).find('.n-email').val().trim();
          var cats = [];
          $(this).find('.n-cat:checked').each(function(){ cats.push($(this).data('cat')); });
          parts.push(em+'='+cats.join(','));
        });
        return parts.join('&');
      }
      function _snapForTab(cat) {
        if (cat === '__notifications__') return _notifSnap();
        if (cat === '__advanced__') return advData ? UI.collectForm('#adv-form') : '';
        if (cat === '__sysactions__') return '';
        return UI.collectForm('.set-panel[data-cat="'+cat+'"]');
      }
      var _tabSnaps = {};
      CATS.forEach(function(c) { _tabSnaps[c.id] = _snapForTab(c.id); });
      _tabSnaps['__advanced__'] = _snapForTab('__advanced__');
      _tabSnaps['__sysactions__'] = '';
      _tabSnaps['__notifications__'] = _snapForTab('__notifications__');
      function _isTabDirty(cat) { return _snapForTab(cat) !== _tabSnaps[cat]; }
      function _checkDirty() {
        var dirty = false;
        for (var k in _tabSnaps) { if (_isTabDirty(k)) { dirty = true; break; } }
        S.dirty['settings'] = dirty;
      }
      $w.on('change input', '[name]', _checkDirty);
      $w.on('change input', '.n-email, .n-cat', _checkDirty);

      /* --- Notifications: Add / Delete / Save --- */
      $('#n-add').on('click', function() {
        $('#notif-list').append(_notifRecipientCard({email:'', cats:[]}));
        setTimeout(_checkDirty, 0);
      });
      $w.on('click', '.n-del', function(){ $(this).closest('.notif-card').remove();
        setTimeout(_checkDirty, 0);
      });
      $('#n-save').on('click', function() {
        var parts = [];
        $w.find('.notif-card').each(function() {
          var em = $(this).find('.n-email').val().trim();
          if (!em) return;
          var cats = [];
          $(this).find('.n-cat:checked').each(function(){ cats.push($(this).data('cat')); });
          parts.push(em+'='+cats.join(','));
        });
        Modal.restart(T('Notification settings saved. Service is restarting\u2026'));
        $.ajax({ url: CFG.baseUrl + 'setnotifications', method: 'POST',
          data: { setnotifications: parts.join('&') } });
        _tabSnaps['__notifications__'] = _snapForTab('__notifications__');
        _checkDirty();
      });
    },
    update: function() {}
  },

  /* ========== ADD-ONS ========== */
  addons: {
    cmd: null,
    _data: null,
    _pending: null,
    /* ── Addon Icon System ──────────────────────────────────────
     * Icons are resolved via a 3-step fallback chain:
     *
     *  1. Embedded SVG symbol  — <symbol id="adn-{key}"> injected
     *     by addon-icons.js at startup. Fastest; no extra request.
     *
     *  2. External SVG file    — static/svg/{key}.svg
     *     Drop any SVG into that folder and it is picked up automatically.
     *
     *  3. External PNG file    — static/images/{key}.png
     *     Same idea but for raster icons.
     *
     *  4. Fallback             — The "genmon" gear symbol (always present).
     *
     * The icon key comes from the backend (genserv.py AddOnCfg "icon"
     * field), lowercased with non-alphanumeric chars stripped.
     *
     * TO ADD A NEW ADDON ICON:
     *   - Preferred: add a <symbol id="adn-yourkey"> to addon-icons.js
     *   - Quick:     drop yourkey.svg into static/svg/
     *   - Legacy:    drop yourkey.png into static/images/
     * ──────────────────────────────────────────────────────────── */
    _addonIcon: function(name) {
      /* 1. Embedded symbol (from addon-icons.js) */
      if (document.getElementById('adn-' + name)) {
        return '<svg class="adn-icon"><use href="#adn-' + name + '"></use></svg>';
      }
      /* 2. External SVG file  (drop {key}.svg into static/svg/) */
      /* 3. External PNG file  (drop {key}.png into static/images/) */
      /* On error, cascade: SVG → PNG → embedded genmon gear fallback */
      return '<img class="adn-icon" src="svg/' + encodeURIComponent(name) + '.svg" onerror="'
        + "this.onerror=function(){this.replaceWith(document.createRange().createContextualFragment("
        + "'<svg class=adn-icon><use href=#adn-genmon></use></svg>'))};" 
        + 'this.src="images/' + encodeURIComponent(name) + '.png"' + '">';
    },
    render: function($c) {
      var h = '<div class="page-title">'+icon('addons')+' '+esc(T('Add-Ons'))+'</div>';
      h += '<div class="adn-filters">' +
        '<button class="adn-filter active" data-filter="all">'+esc(T('All'))+'</button>' +
        '<button class="adn-filter" data-filter="active">'+esc(T('Installed'))+'</button>' +
        '<button class="adn-filter" data-filter="available">'+esc(T('Available'))+'</button>' +
        '<div class="adn-search-wrap">' +
        '<svg class="adn-search-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>' +
        '<input class="adn-search" placeholder="'+esc(T('Search add-ons\u2026'))+'" id="adn-q"></div></div>';
      /* Two sections: installed + available */
      h += '<div id="addon-sec-installed" class="adn-section">' +
        '<div class="adn-section-hdr">'+icon('check')+' '+esc(T('Installed'))+'</div>' +
        '<div id="addon-grid-installed" class="adn-grid">' + Pages.addons._skeletons(3) + '</div></div>';
      h += '<div id="addon-sec-available" class="adn-section">' +
        '<div class="adn-section-hdr">'+icon('download')+' '+esc(T('Available'))+'</div>' +
        '<div id="addon-grid-available" class="adn-grid">' + Pages.addons._skeletons(4) + '</div></div>';
      $c.html(h);

      $c.on('click', '.adn-filter', function() {
        $('.adn-filter').removeClass('active');
        $(this).addClass('active');
        Pages.addons._applyFilter();
      });
      $('#adn-q').on('input', function() { Pages.addons._applyFilter(); });

      API.get('get_add_on_settings', 12000).done(function(d){ Pages.addons._build(d); })
        .fail(function() {
          $('.adn-skel').remove();
          $('#addon-grid-installed').html('<div class="text-muted text-center" style="grid-column:1/-1">'+esc(T('Failed to load add-ons.'))+'</div>');
          $('#addon-grid-available').empty();
        });
    },
    _skeletons: function(n) {
      var s = '';
      for (var i = 0; i < n; i++) {
        s += '<div class="adn-tile adn-skel">' +
          '<div class="adn-skel-icon"></div>' +
          '<div class="adn-skel-line adn-skel-title"></div>' +
          '<div class="adn-skel-line adn-skel-desc"></div>' +
          '<div class="adn-skel-line adn-skel-desc2"></div></div>';
      }
      return s;
    },
    _applyFilter: function() {
      var f = $('.adn-filter.active').data('filter') || 'all';
      var q = ($('#adn-q').val() || '').toLowerCase();
      $('#addon-sec-installed').toggle(f === 'all' || f === 'active');
      $('#addon-sec-available').toggle(f === 'all' || f === 'available');
      if (q) {
        $('.adn-tile').each(function() {
          var $t = $(this);
          var name = ($t.data('title') || '').toLowerCase() + ' ' + ($t.data('mod') || '').toLowerCase();
          $t.toggle(name.indexOf(q) >= 0);
        });
      } else {
        $('.adn-tile').show();
      }
    },
    _paramInput: function(mod, key, par) {
      var v = esc(par.value != null ? par.value : '');
      var id = 'addon-p-'+esc(mod)+'-'+esc(key);
      if (par.type === 'boolean' || par.type === 'bool') {
        var ck = (par.value === true || par.value === 'true') ? ' checked' : '';
        return '<label class="toggle"><input type="checkbox" id="'+id+'" data-mod="'+esc(mod)+'" data-pk="'+esc(key)+'"'+ck+'>' +
          '<span class="toggle-slider"></span></label>';
      }
      if (par.type === 'list' && par.bounds) {
        var opts = par.bounds.split(',');
        var s = '<select class="form-select" id="'+id+'" data-mod="'+esc(mod)+'" data-pk="'+esc(key)+'">';
        opts.forEach(function(o) {
          o = o.trim();
          s += '<option value="'+esc(o)+'"'+(o === String(par.value)?' selected':'')+'>'+esc(o)+'</option>';
        });
        return s + '</select>';
      }
      if (par.type === 'password') {
        var pwb = par.bounds ? ' data-bounds="'+esc(par.bounds)+'"' : '';
        return '<input class="form-input" id="'+id+'" type="password" data-mod="'+esc(mod)+'" data-pk="'+esc(key)+'" value="'+v+'"'+pwb+'>';
      }
      if (par.type === 'readonly') {
        return '<div style="display:flex;align-items:center;gap:6px">' +
          '<input class="form-input" id="'+id+'" type="text" value="'+v+'" readonly ' +
          'style="background:#e9ecef;border-color:#ced4da;opacity:.85;cursor:default;user-select:all;color:#495057;flex:1">' +
          '<button type="button" class="btn btn-sm" style="white-space:nowrap;padding:2px 8px;font-size:12px" ' +
          'data-copied="' + esc(T('Copied!')) + '" data-copy="' + esc(T('Copy')) + '" ' +
          'onclick="var i=this.previousElementSibling;i.select();document.execCommand(\'copy\');this.textContent=this.dataset.copied;var b=this;setTimeout(function(){b.textContent=b.dataset.copy;},1500)" ' +
          'title="' + esc(T('Copy to clipboard')) + '">' + esc(T('Copy')) + '</button></div>';
      }
      var tp = (par.type === 'int' || par.type === 'number') ? 'number' : 'text';
      var ab = par.bounds ? ' data-bounds="'+esc(par.bounds)+'"' : '';
      return '<input class="form-input" id="'+id+'" type="'+tp+'" data-mod="'+esc(mod)+'" data-pk="'+esc(key)+'" value="'+v+'"'+ab+'>';
    },
    _buildTile: function(mod, cfg) {
      var enabled = cfg.enable === true || cfg.enable === 'true';
      var title = cfg.title || mod;
      var iconKey = (cfg.icon || 'genmon').toLowerCase().replace(/[^a-z0-9]/g, '');
      var h = '<div class="adn-tile kb-click'+(enabled?' adn-active':'')+'" data-mod="'+esc(mod)+'" data-enabled="'+enabled+'" data-title="'+esc(title)+'"' +
        ' role="button" tabindex="0" aria-label="'+esc(title)+'">';
      h += '<div class="adn-tile-icon">' + Pages.addons._addonIcon(iconKey) + '</div>';
      h += '<div class="adn-tile-name">'+esc(title)+'</div>';
      if (cfg.description) h += '<div class="adn-tile-desc">'+safeHtml(cfg.description)+'</div>';
      if (cfg.url) h += '<a class="adn-tile-doc" href="'+esc(cfg.url)+'" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation()">' +
        '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
        '<path d="M18 13v6a2 2 0 01-2 2H5a2 2 0 01-2-2V8a2 2 0 012-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>' +
        ' '+esc(T('Documentation'))+'</a>';
      if (enabled) h += '<div class="adn-tile-badge">'+esc(T('Active'))+'</div>';
      h += '</div>';
      return h;
    },
    _build: function(data) {
      if (!data || typeof data !== 'object' || Object.keys(data).length === 0) {
        $('#addon-grid-installed').html('<div class="text-muted text-center" style="grid-column:1/-1">'+esc(T('No add-ons found.'))+'</div>');
        return;
      }
      Pages.addons._data = data;
      var self = Pages.addons;
      var installed = [], available = [];
      Object.keys(data).sort(function(a, b) {
        return (data[a].title || a).localeCompare(data[b].title || b);
      }).forEach(function(mod) {
        var cfg = data[mod];
        var en = cfg.enable === true || cfg.enable === 'true';
        (en ? installed : available).push(mod);
      });
      var hi = '', ha = '';
      installed.forEach(function(m){ hi += self._buildTile(m, data[m]); });
      available.forEach(function(m){ ha += self._buildTile(m, data[m]); });
      var $gi = $('#addon-grid-installed').html(hi || '<div class="text-muted text-center" style="grid-column:1/-1">'+esc(T('No installed add-ons.'))+'</div>');
      var $ga = $('#addon-grid-available').html(ha || '<div class="text-muted text-center" style="grid-column:1/-1">'+esc(T('All add-ons are installed!'))+'</div>');
      /* installed tile → open settings directly */
      $gi.on('click', '.adn-tile', function() {
        var mod = $(this).data('mod');
        $('.adn-tile').removeClass('adn-selected');
        $(this).addClass('adn-selected');
        self._openDetail(mod, false);
      });
      /* available tile → install wizard */
      $ga.on('click', '.adn-tile', function() {
        self._installAddon($(this).data('mod'), $(this));
      });
    },
    /* ---- Install wizard for available apps ---- */
    _installAddon: function(mod, $tile) {
      var cfg = Pages.addons._data[mod];
      if (!cfg) return;
      var self = Pages.addons;
      var title = cfg.title || mod;
      Modal.confirm(T('Install {title}', {title: title}),
        Modal.html(TH('Do you want to install {title}?', {title: '<strong>' + esc(title) + '</strong>'}) +
        (cfg.description ? '<br><span style="color:var(--text-2);font-size:.88rem">' + safeHtml(cfg.description) + '</span>' : '')),
        function() {
          /* animate tile out of available */
          $tile.css({transition:'transform .3s,opacity .3s',transform:'scale(.85)',opacity:0});
          setTimeout(function() {
            $tile.detach().removeAttr('style');
            /* promote to installed section */
            $('#addon-grid-installed .text-muted').remove();
            $tile.addClass('adn-active adn-tile-pop').data('enabled',true);
            $tile.find('.adn-tile-badge').remove();
            $tile.append('<div class="adn-tile-badge">' + esc(T('New')) + '</div>');
            $('#addon-grid-installed').append($tile);
            /* rebind click for installed behaviour */
            $tile.off('click').on('click', function() {
              var m = $(this).data('mod');
              $('.adn-tile').removeClass('adn-selected');
              $(this).addClass('adn-selected');
              self._openDetail(m, false);
            });
            setTimeout(function(){ $tile.removeClass('adn-tile-pop'); }, 500);
            /* update available placeholder */
            if (!$('#addon-grid-available .adn-tile').length)
              $('#addon-grid-available').html('<div class="text-muted text-center" style="grid-column:1/-1">'+esc(T('All add-ons are installed!'))+'</div>');
            /* open config panel as new-install wizard */
            $('.adn-tile').removeClass('adn-selected');
            $tile.addClass('adn-selected');
            self._pending = mod;
            self._openDetail(mod, true);
          }, 320);
        }
      );
    },
    /* ---- Cancel a pending (unsaved) install ---- */
    _cancelPending: function(mod) {
      var self = Pages.addons;
      self._pending = null;
      var $tile = $('.adn-tile[data-mod="'+mod+'"]');
      if (!$tile.length) return;
      $tile.removeClass('adn-active adn-selected');
      $tile.find('.adn-tile-badge').remove();
      $tile.data('enabled', false);
      $tile.css({transition:'transform .3s,opacity .3s',transform:'scale(.85)',opacity:0});
      setTimeout(function() {
        $tile.detach().removeAttr('style');
        $('#addon-grid-available .text-muted').remove();
        $tile.addClass('adn-tile-pop');
        $('#addon-grid-available').append($tile);
        $tile.off('click').on('click', function() {
          self._installAddon($(this).data('mod'), $(this));
        });
        setTimeout(function(){ $tile.removeClass('adn-tile-pop'); }, 500);
        if (!$('#addon-grid-installed .adn-tile').length)
          $('#addon-grid-installed').html('<div class="text-muted text-center" style="grid-column:1/-1">'+esc(T('No installed add-ons.'))+'</div>');
      }, 320);
    },
    /* ---- Detail / settings modal ---- */
    _openDetail: function(mod, isNew) {
      var cfg = Pages.addons._data[mod];
      if (!cfg) return;
      var self = Pages.addons;
      var enabled = isNew ? true : (cfg.enable === true || cfg.enable === 'true');
      var title = cfg.title || mod;
      var desc = cfg.description || '';
      var url = cfg.url || '';
      var iconKey = (cfg.icon || 'genmon').toLowerCase().replace(/[^a-z0-9]/g, '');
      var params = cfg.parameters;
      var hasParams = params && typeof params === 'object' && Object.keys(params).length > 0;

      /* Build modal body */
      var h = '<div class="adn-modal-body">';

      /* Hero header inside modal body */
      h += '<div class="adn-detail-header">' +
        '<div class="adn-detail-icon">' + self._addonIcon(iconKey) + '</div>' +
        '<div class="adn-detail-info">' +
          '<div class="adn-detail-title">'+esc(title)+'</div>' +
          '<div class="adn-detail-mod">'+esc(mod)+'</div>' +
        '</div>';
      if (!isNew)
        h += '<label class="toggle adn-detail-toggle"><input type="checkbox" class="addon-tog" data-mod="'+esc(mod)+'"'+(enabled?' checked':'')+'>' +
          '<span class="toggle-slider"></span></label>';
      h += '</div>';

      if (isNew)
        h += '<div class="adn-wizard-hint">'+icon('zap')+' <span>'+TH('Configure the settings below, then click {button} to activate.', {button: '<strong>' + esc(T('Save & Start')) + '</strong>'})+'</span></div>';
      if (desc) h += '<p class="adn-detail-desc">'+safeHtml(desc)+'</p>';
      if (url) h += '<a class="addon-link" href="'+esc(url)+'" target="_blank" rel="noopener">' +
        '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
        '<path d="M18 13v6a2 2 0 01-2 2H5a2 2 0 01-2-2V8a2 2 0 012-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>' +
        ' '+esc(T('Documentation'))+'</a>';

      if (hasParams) {
        h += '<div class="adn-detail-section-title">'+esc(T('Settings'))+'</div>';
        h += '<div class="addon-params">';
        Object.keys(params).forEach(function(pk) {
          var p = params[pk];
          var label = p.display_name || pk;
          var hint = p.description || '';
          h += '<div class="adn-param-row">' +
            '<label class="form-label" for="addon-p-'+esc(mod)+'-'+esc(pk)+'">'+esc(label)+'</label>' +
            self._paramInput(mod, pk, p) +
            (hint ? '<div class="form-hint">'+esc(hint)+'</div>' : '') +
            '</div>';
        });
        h += '</div>';
      }

      h += '</div>'; /* end .adn-modal-body */

      var saveLabel = isNew ? (btnIcon('play')+' '+esc(T('Save & Start'))) : (btnIcon('save')+' '+esc(T('Save & Apply')));

      /* Use Modal.show with custom wider class */
      Modal.show(title, Modal.html(h), [
        {text:T('Cancel'), action:'cancel'},
        {text: isNew ? T('Save & Start') : T('Save & Apply'), cls:'btn-primary', action:'save'}
      ]);

      /* Widen the modal + replace the save button icon */
      var $m = $('#modal-overlay .modal').addClass('adn-settings-modal');
      $m.find('.modal-footer [data-action="save"]').html(saveLabel);

      /* Live bounds validation on addon parameter inputs */
      UI.bindBoundsValidation($m);

      /* Close/cancel cleanup helper */
      var closeCleanup = function() {
        $('.adn-tile').removeClass('adn-selected');
        if (self._pending === mod) self._cancelPending(mod);
        Modal.close();
      };
      /* Override default X-close button to run cleanup */
      $m.find('.modal-close').off('click').on('click', closeCleanup);

      /* toggle (existing installs only) */
      $m.find('.addon-tog').on('change', function() {
        var $tile = $('.adn-tile[data-mod="'+mod+'"]');
        if (this.checked) {
          $tile.addClass('adn-active').data('enabled', true);
          $tile.find('.adn-tile-badge').remove();
          $tile.append('<div class="adn-tile-badge">' + esc(T('Active')) + '</div>');
        } else {
          $tile.removeClass('adn-active').data('enabled', false);
          $tile.find('.adn-tile-badge').remove();
        }
      });

      /* Handle save / cancel via Modal callback */
      Modal.onAction(function(a) {
        if (a === 'save') {
          var payload = {};
          payload[mod] = {};
          payload[mod].enable = isNew ? 'true' : ($m.find('.addon-tog').is(':checked') ? 'true' : 'false');
          var paramVals = {};
          $m.find('.addon-params input, .addon-params select').each(function() {
            var $el = $(this);
            var pk = $el.data('pk');
            if (!pk) return;
            paramVals[pk] = $el.attr('type') === 'checkbox' ? ($el.is(':checked') ? 'true' : 'false') : $el.val();
          });
          if (Object.keys(paramVals).length) payload[mod].parameters = paramVals;
          self._pending = null;
          $('.adn-tile').removeClass('adn-selected');
          Modal.close();
          Pages.addons._data[mod].enable = payload[mod].enable;
          var $tile = $('.adn-tile[data-mod="'+mod+'"]');
          $tile.find('.adn-tile-badge').remove();
          if (payload[mod].enable === 'true') {
            $tile.addClass('adn-active').data('enabled', true);
            $tile.append('<div class="adn-tile-badge">' + esc(T('Active')) + '</div>');
          }
          Modal.restart(T('{title} settings saved. Service is restarting\u2026', {title: title}));
          API.set('set_add_on_settings', JSON.stringify(payload), 15000);
        } else {
          /* cancel */
          closeCleanup();
        }
      });
    },
    update: function() {}
  },

  /* ========== ABOUT ========== */
  about: {
    cmd: null,
    render: function($c) {
      var info = S.startInfo || {};
      var h = '<div class="page-title">'+icon('about')+' '+esc(T('About'))+'</div>';

      /* --- Update available banner --- */
      if (S.updateAvailable) {
        h += '<div class="about-update-banner">' +
          '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>' +
          '<span>' + esc(T('A software update is available!')) + '</span>' +
          '<button class="btn btn-sm about-update-btn" id="a-update-banner">' + esc(T('Update Now')) + '</button>' +
        '</div>';
      }

      /* --- Logo hero + credits --- */
      h += '<div class="about-hero">' +
        '<div class="about-logo-placeholder"></div>' +
        '<div class="about-tagline">' + esc(T('Generator Monitoring & Management')) + '</div>' +
        '<div class="about-version">' + esc(T('Version {version}', {version: info.version || CFG.version})) + '</div>' +
        '<div class="about-credits">' +
          '<span>' + TH('Developed by {author}', {author: '<a href="https://github.com/jgyates" target="_blank" rel="noopener">@jgyates</a>'}) + '</span>' +
          '<span class="about-sep">&middot;</span>' +
          '<span>' + TH('UI by {author}', {author: '<a href="https://github.com/MichaelB2018" target="_blank" rel="noopener">@MichaelB2018</a>'}) + '</span>' +
          '<span class="about-sep">&middot;</span>' +
          '<span>' + TH('Published under the {license}', {license: '<a href="https://www.gnu.org/licenses/old-licenses/gpl-2.0.html" target="_blank" rel="noopener">GNU GPL v2.0</a>'}) + '</span>' +
          '<span class="about-sep">&middot;</span>' +
          '<span>' + TH('Source on {github}', {github: '<a href="https://github.com/jgyates/genmon" target="_blank" rel="noopener">GitHub</a>'}) + '</span>' +
        '</div>' +
        '<div class="about-built">' + esc(T('Built with Python & JavaScript')) + '</div>' +
      '</div>';

      /* --- Software & Info card --- */
      h += '<div class="card mb-2"><div class="card-header">' + icon('cpu') + ' ' + esc(T('Software')) + '</div><div class="card-body">';
      var softRows = '';
      [['Genmon Version', info.version],
       ['Code Hash', info.code_hash],
       ['Python', info.python], ['Platform', info.platform],
       ['OS Architecture', (info.os_bits||'')], ['Install Date', info.install]
      ].forEach(function(f){
        if (f[1]) softRows += UI.kvRow(f[0], f[1]);
      });
      h += UI.kvDl(softRows);
      h += '<div style="margin-top:12px;display:flex;gap:8px;flex-wrap:wrap">' +
        '<button class="btn btn-outline btn-sm" id="a-changelog">'+btnIcon('logs')+' '+esc(T('View Changelog'))+'</button>';
      if (S.writeAccess || !info.LoginActive)
        h += '<button class="btn btn-primary btn-sm" id="a-update">'+btnIcon('refresh')+' '+esc(T('Update Software'))+'</button>';
      h += '</div></div></div>';

      /* --- Generator card --- */
      h += '<div class="card mb-2"><div class="card-header">' + icon('zap') + ' ' + esc(T('Generator')) + '</div><div class="card-body">';
      var genRows = '';
      [['Model', info.model||info.Controller], ['Controller', info.Controller],
       ['Firmware', info.Firmware], ['Hardware', info.Hardware],
       ['Fuel Type', info.fueltype], ['Nominal kW', info.nominalKW],
       ['Nominal RPM', info.nominalRPM], ['Frequency', info.nominalfrequency],
       ['Phase', info.phase]
      ].forEach(function(f){
        genRows += UI.kvRow(f[0], f[1] || '--');
      });
      h += UI.kvDl(genRows) + '</div></div>';

      /* --- Request Help card --- */
      h += '<div class="card mb-2"><div class="card-header">' + icon('mail') + ' ' + esc(T('Request Help')) + '</div><div class="card-body">' +
        '<p style="margin:0 0 10px;font-size:.85rem;color:var(--text-2)">' +
        esc(T('If you are experiencing issues, you can submit your generator registers or log files to the developer for analysis. Outbound email must be configured and working in genmon for these buttons to function.')) + '</p>' +
        '<p style="margin:0 0 10px;font-size:.85rem;color:var(--text-2)">' +
        TH('To raise a support ticket, please open an issue on {issues}. See {issue16} for guidelines on how to submit a helpful report.', {
          issues: '<a href="https://github.com/jgyates/genmon/issues/" target="_blank" rel="noopener noreferrer" ' +
            'style="color:var(--accent)">GitHub Issues</a>',
          issue16: '<a href="https://github.com/jgyates/genmon/issues/16" target="_blank" rel="noopener noreferrer" ' +
            'style="color:var(--accent)">issue #16</a>'}) + '</p>' +
        '<p style="margin:0 0 10px;font-size:.85rem;color:var(--text-2)">' +
        TH('For questions, installation help, or general discussion, visit the {discussions} forum.', {
          discussions: '<a href="https://github.com/jgyates/genmon/discussions" target="_blank" rel="noopener noreferrer" ' +
            'style="color:var(--accent)">GitHub Discussions</a>'}) + '</p>' +
        '<div class="btn-group">' +
        '<button class="btn btn-outline btn-sm" id="a-submit-regs">'+btnIcon('upload')+' '+esc(T('Submit Registers'))+'</button>' +
        '<button class="btn btn-outline btn-sm" id="a-submit-logs">'+btnIcon('upload')+' '+esc(T('Submit Logs'))+'</button></div></div></div>';

      /* --- Actions card --- */
      if (S.writeAccess || !info.LoginActive) {
        h += '<div class="card mb-2"><div class="card-header">' + icon('settings') + ' ' + esc(T('Actions')) + '</div><div class="card-body">' +
          '<div class="btn-group flex-wrap">' +
          '<button class="btn btn-outline btn-sm" id="a-backup">'+btnIcon('archive')+' '+esc(T('Export Configuration'))+'</button>' +
          '<button class="btn btn-outline btn-sm" id="a-restore">'+btnIcon('upload')+' '+esc(T('Import Configuration'))+'</button>' +
          '<input type="file" id="a-restore-file" accept=".tar.gz,.gz" style="display:none">' +
          '<button class="btn btn-outline btn-sm" id="a-logs">'+btnIcon('download')+' '+esc(T('Download Logs'))+'</button>' +
          '<button class="btn btn-danger btn-sm" id="a-restart">'+btnIcon('power')+' '+esc(T('Restart Genmon'))+'</button></div></div></div>';
      }

      $c.html(h);

      /* Clone sidebar logo into the about page */
      var srcSvg = document.querySelector('.sidebar-logo');
      if (srcSvg) {
        var clone = srcSvg.cloneNode(true);
        clone.setAttribute('class', 'about-logo');
        clone.removeAttribute('role');
        clone.removeAttribute('aria-label');
        $c.find('.about-logo-placeholder').replaceWith(clone);
      }

      /* --- Event handlers --- */
      $('#a-update-banner').on('click', function() { $('#a-update').trigger('click'); });

      /* --- Probe for update on About page load (client-side, no server call) --- */
      (function() {
        var curVer = (S.startInfo && S.startInfo.version) || CFG.version || '';
        var url = "https://raw.githubusercontent.com/jgyates/genmon/master/genmonlib/program_defaults.py";
        $.ajax({ dataType: "html", url: url, timeout: 4000,
          error: function() { console.log("Error checking for latest version"); },
          success: function(result) {
            var lines = result.split("\n");
            var match = jQuery.grep(lines, function(a) { return a.indexOf("GENMON_VERSION") >= 0; });
            if (!match.length) return;
            var latest = match[0].split("=")[1].replace(/"/g, '').trim();
            var changed = S.updateAvailable !== (latest !== curVer);
            S.updateAvailable = (latest !== curVer);
            S.updateVersion = latest;
            UI.updatePill();
            if (changed && S.updateAvailable) {
              if (!$('#a-update-banner').length) {
                var ban = '<div class="about-update-banner">' +
                  '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>' +
                  '<span>' + esc(T('A software update is available! (v{version})', {version: S.updateVersion})) + '</span>' +
                  '<button class="btn btn-sm about-update-btn" id="a-update-banner">' + esc(T('Update Now')) + '</button>' +
                '</div>';
                $c.find('.page-title').after(ban);
                $('#a-update-banner').on('click', function() { $('#a-update').trigger('click'); });
              }
            }
          }
        });
      })();
      $('#a-changelog').on('click', function(){
        Pages.about._showChangelog();
      });
      /* genmon answers "OK: ..." (queued for sending) or "Error: ..." (e.g.
         outbound email is not set up); "Retry" or nothing if genmon is not running */
      function submitResult(noAnswer) {
        return function(resp) {
          var msg = String(resp == null ? '' : resp).trim();
          try { var j = JSON.parse(msg); msg = (j == null) ? '' : String(j).trim(); } catch (e) { /* plain text */ }
          if (/^OK\b/i.test(msg)) {
            Modal.alert(T('Submitted'), serverText(msg.replace(/^OK:?\s*/i, '')));
          } else if (!msg || msg === 'Retry') {
            Modal.alert(T('Error'), noAnswer);
          } else {
            Modal.alert(T('Error'), serverText(msg.replace(/^Error:?\s*/i, '')));
          }
        };
      }
      $('#a-submit-regs').on('click', function(){
        Modal.confirm(T('Submit Registers'), T('Send your generator register data to the developer via email?'), function(){
          API.set('sendregisters', '', 15000)
            .done(submitResult(T('Failed to submit register data: genmon did not answer. Check that genmon is running.')))
            .fail(function(){ Modal.alert(T('Error'), T('Failed to submit register data: no answer from the web server.')); });
        });
      });
      $('#a-submit-logs').on('click', function(){
        Modal.confirm(T('Submit Logs'), T('Send your log files to the developer via email? This may take a moment.'), function(){
          API.set('sendlogfiles', '', 30000)
            .done(submitResult(T('Failed to submit log files: genmon did not answer. Check that genmon is running.')))
            .fail(function(){ Modal.alert(T('Error'), T('Failed to submit log files: no answer from the web server.')); });
        });
      });
      $('#a-backup').on('click', function(){ Pages.about._download('backup', T('Export Configuration')); });
      $('#a-restore').on('click', function(){ $('#a-restore-file').val('').click(); });
      $('#a-restore-file').on('change', function() {
        var file = this.files && this.files[0];
        if (!file) return;
        if (!file.name.toLowerCase().endsWith('.tar.gz')) {
          Modal.alert(T('Invalid File'), T('Please select a .tar.gz backup archive (e.g. genmon_backup.tar.gz).')); return;
        }
        if (file.size > 10 * 1024 * 1024) {
          Modal.alert(T('File Too Large'), T('Maximum upload size is 10 MB.')); return;
        }
        Modal.confirm(T('Import Configuration'),
          Modal.html(TH('This will {overwrite} your current genmon configuration files with the contents of {file}.', {
              overwrite: '<strong>' + esc(T('overwrite')) + '</strong>', file: '<em>' + esc(file.name) + '</em>'}) + '<br><br>' +
            TH('You will need to {restart} for the restored settings to take effect.', {
              restart: '<strong>' + esc(T('restart genmon')) + '</strong>'}) + '<br><br>' +
            esc(T('Are you sure you want to continue?'))),
          function() {
            Modal.show(T('Importing'), Modal.html(
              '<div class="restart-modal">' +
                '<div class="restart-spinner"></div>' +
                '<p class="restart-msg">' + esc(T('Uploading & restoring configuration\u2026')) + '</p>' +
              '</div>'), []);
            var fd = new FormData();
            fd.append('file', file);
            fetch('/upload', { method: 'POST', body: fd, headers: { 'X-CSRFToken': CFG.csrfToken } }).then(function(resp) {
              return resp.json();
            }).then(function(data) {
              if (data.status === 'ok') {
                Modal.restart(data.message ? serverText(data.message) : T('Configuration restored. Service is restarting\u2026'));
              } else {
                Modal.close();
                Modal.alert(T('Error'), data.message ? serverText(data.message) : T('Restore failed.'));
              }
            }).catch(function() {
              Modal.close();
              Modal.alert(T('Error'), T('Upload failed. Please try again.'));
            });
          });
      });
      $('#a-logs').on('click', function(){ Pages.about._download('get_logs', T('Download Logs')); });
      $('#a-update').on('click', function(){
        /* Fetch upgrade warnings before confirming */
        var _doUpdate = function(data) {
          if (!data || typeof data !== 'object') data = {};
          /* Support categorized format: {"update": {"ver": "msg"}}
             with backward compat for flat format: {"ver": "msg"} */
          var warnings = (data.update && typeof data.update === 'object')
            ? data.update : data;
          var curVer = (S.startInfo && S.startInfo.version) || CFG.version;
          /* Collect warnings for versions > current version */
          function cmpVer(a, b) {
            var pa = a.split('.'), pb = b.split('.');
            for (var i = 0; i < Math.max(pa.length, pb.length); i++) {
              var na = parseInt(pa[i] || '0', 10), nb = parseInt(pb[i] || '0', 10);
              if (na !== nb) return na - nb;
            }
            return 0;
          }
          var msgs = [];
          Object.keys(warnings).sort(cmpVer).forEach(function(ver) {
            if (cmpVer(ver, curVer) > 0 && warnings[ver]) {
              msgs.push('<b>v' + esc(ver) + ':</b> ' + esc(warnings[ver]));
            }
          });
          var body = T('Download and install the latest version of Genmon? The service will restart automatically when done.');
          if (msgs.length) {
            body = Modal.html(
              '<p>' + esc(body) + '</p>' +
              '<div style="background:var(--bg-2);border-left:3px solid var(--warning);padding:10px 12px;border-radius:var(--radius);margin-top:10px;font-size:.85rem">' +
              '<strong>' + btnIcon('warning', 14) + ' ' + esc(T('Upgrade Notes:')) + '</strong><br>' +
              msgs.join('<br>') +
              '</div>');
          }
          Modal.confirm(T('Update Software'), body,
            function(){
              /* Phase 1: show downloading progress */
              Modal.show(T('Updating'), Modal.html(
                '<div class="restart-modal">' +
                  '<div class="restart-spinner"></div>' +
                  '<p class="restart-msg">' + esc(T('Downloading & installing update\u2026')) + '</p>' +
                  '<p class="restart-countdown" style="font-size:.82rem;color:var(--text-2)">' + esc(T('This may take a minute. Do not close the browser.')) + '</p>' +
                  '<div class="restart-bar-track"><div class="restart-bar-fill" id="upd-bar" style="width:0%"></div></div>' +
                '</div>'), []);
              /* Indeterminate progress animation */
              var updPct = 0, updDir = 1, updTimer = setInterval(function(){
                updPct += updDir * 1.5;
                if (updPct >= 90) updDir = 0.2;
                $('#upd-bar').css('width', Math.min(updPct, 95) + '%');
              }, 300);
              /* Fire update request (timeout: 0 — server restarts before replying) */
              $.ajax({ url: CFG.baseUrl + 'updatesoftware', method: 'POST', dataType: 'json', timeout: 0, cache: false })
                .done(function(resp){
                  /* "OK": the update ran and the restart has started */
                  clearInterval(updTimer);
                  Modal.close();
                  if (resp === 'OK') {
                    Modal.restart(T('Update installed. Service is restarting\u2026'), null, true);
                  } else if (resp && resp.error) {
                    /* the update stopped before changing anything (i.e. the new
                       version needs a newer Python); genmon keeps running */
                    Modal.alert(T('Update Not Installed'), serverText(resp.error));
                  } else {
                    Modal.alert(T('Note'), T('Genmon may not have updated. Please verify manually or try again.'));
                  }
                })
                .fail(function(){
                  /* Expected — server restarted; switch to restart modal */
                  clearInterval(updTimer);
                  Modal.close();
                  Modal.restart(T('Update installed. Service is restarting\u2026'), null, true);
                });
            });
        };
        /* Fetch messages/warnings directly from GitHub (not from genmon) */
        $.ajax({ url: 'https://raw.githubusercontent.com/jgyates/genmon/master/data/messages.json',
          dataType: 'json', timeout: 8000, cache: false
        }).done(function(d) {
          _doUpdate(d || {});
        }).fail(function() {
          _doUpdate({});
        });
      });
      $('#a-restart').on('click', function(){
        Modal.confirm(T('Restart'), T('Restart the genmon service?'), function(){
          $.ajax({ url: CFG.baseUrl + 'restart', method: 'POST', dataType: 'json', timeout: 0, cache: false });
          Modal.restart(T('Service is restarting\u2026'));
        });
      });
    },
    _download: function(cmd, title) {
      Modal.show(title, Modal.html(
        '<div class="restart-modal">' +
          '<div class="restart-spinner"></div>' +
          '<p class="restart-msg">' + esc(T('Preparing download\u2026')) + '</p>' +
        '</div>'), []);
      /* POST with the CSRF token: these commands run a script on the Pi */
      fetch(CFG.baseUrl + cmd, { method: 'POST', headers: { 'X-CSRFToken': CFG.csrfToken } }).then(function(resp) {
        var cd = resp.headers.get('content-disposition') || '';
        if (!resp.ok || cd.indexOf('attachment') < 0) {
          /* no file: refused for a read only login, or an error */
          return resp.text().then(function(text) {
            throw new Error(API._writeDenied(text) ? 'denied' : 'failed');
          });
        }
        var m = cd.match(/filename[^;=\n]*=["']?([^"';\n]+)/);
        var fname = m ? m[1] : cmd.replace(/\//g, '_') + '.bin';
        return resp.blob().then(function(blob) { return { blob: blob, name: fname }; });
      }).then(function(r) {
        var url = URL.createObjectURL(r.blob);
        var a = document.createElement('a');
        a.href = url; a.download = r.name;
        document.body.appendChild(a); a.click();
        document.body.removeChild(a);
        setTimeout(function() { URL.revokeObjectURL(url); }, 5000);
        Modal.close();
      }).catch(function(err) {
        if (err && err.message === 'denied') {
          Modal.alert(T('Denied'), T('Write access required.'));
        } else {
          Modal.alert(T('Error'), T('Download failed. Please try again.'));
        }
      });
    },
    _showChangelog: function(){
      var url = 'https://raw.githubusercontent.com/jgyates/genmon/master/changelog.md';
      Modal.show(T('Changelog'), Modal.html(
        '<div class="changelog-body" role="region" aria-label="' + esc(T('Changelog')) + '" ' +
        'style="padding:8px;font-size:.85rem;color:var(--text-1)">' +
        '<div class="text-muted text-center">' + esc(T('Loading changelog\u2026')) + '</div></div>'), []);
      $.get(url).done(function(md){
        var html = md
          .replace(/^# (.+)$/gm, '<h3 style="margin:16px 0 8px;color:var(--accent)">$1</h3>')
          .replace(/^## (.+)$/gm, '<h4 style="margin:14px 0 6px;color:var(--text-1);border-bottom:1px solid var(--glass-border);padding-bottom:4px">$1</h4>')
          .replace(/^### (.+)$/gm, '<h5 style="margin:10px 0 4px;color:var(--text-2)">$1</h5>')
          .replace(/^- (.+)$/gm, '<div style="padding:2px 0 2px 16px;position:relative"><span style="position:absolute;left:4px;color:var(--accent)">•</span>$1</div>')
          .replace(/\n{2,}/g, '<br>');
        $('.changelog-body').html(html);
      }).fail(function(){
        $('.changelog-body').html('<div style="color:var(--danger)">' + esc(T('Failed to load changelog.')) + '</div>');
      });
    },
    update: function() {}
  },

  /* ========== REGISTERS ========== */
  registers: {
    cmd: null,
    _hist: null, /* { _10m:{bank:{addr:[vals]}}, _60m:..., _24h:... } */
    _tick: 0,    /* poll counter for down-sampling */
    _chartInst: null,

    render: function($c) {
      $c.html('<div class="page-title">'+icon('modbus')+' '+esc(T('Modbus Registers'))+'</div>' +
        '<div class="reg-toolbar">' +
        '<span class="text-muted" style="font-size:.82rem">'+esc(T('Polling every 1 s'))+' &mdash; ' +
        '<span style="color:var(--danger)">&#9632;</span> '+esc(T('just changed'))+' &nbsp;' +
        '<span style="color:var(--warning)">&#9632;</span> '+esc(T('changed recently'))+' &nbsp;' +
        '<span style="color:rgba(96,165,250,.8)">&#9632;</span> '+esc(T('changed since load'))+'</span>' +
        '<span id="reg-stats" class="reg-stats"></span></div>' +
        '<div id="reg-grid" class="reg-grid"><div class="text-muted text-center">'+esc(T('Loading\u2026'))+'</div></div>');
      if (!S.regLabels)
        API.get('getreglabels').done(function(d){ S.regLabels = d||{}; });
      /* Preserve history across page navigations */
      if (!S.regTimestamps) S.regTimestamps = {};
      if (!S.changedRegs) S.changedRegs = {};
      if (!this._hist) this._hist = { _10m:{}, _60m:{}, _24h:{} };
      if (!this._tick) this._tick = 0;

      /* Click handler for register cells — show history chart */
      var self = this;
      $c.off('click.regchart').on('click.regchart', '.reg-cell[data-fk]', function() {
        self._showChart($(this).data('fk'));
      });
    },

    /* Flatten array-of-single-key-objects into a plain object */
    _flatten: function(raw) {
      if (!raw) return null;
      if (Array.isArray(raw)) {
        var obj = {};
        for (var i = 0; i < raw.length; i++) {
          var item = raw[i];
          if (item && typeof item === 'object')
            for (var k in item) { if (item.hasOwnProperty(k)) obj[k] = item[k]; }
        }
        return obj;
      }
      return raw;
    },

    /* Accumulate history at 3 resolutions */
    _record: function(flat) {
      var H = this._hist; if (!H) return;
      this._tick++;
      var do60 = (this._tick % 5 === 0);    /* every 5s  → 720 samples = 1 hr */
      var do24 = (this._tick % 60 === 0);    /* every 60s → 1440 samples = 24 hr */
      ['Holding','Inputs','Coils'].forEach(function(bank) {
        var regs = flat[bank]; if (!regs) return;
        if (!H._10m[bank]) { H._10m[bank]={}; H._60m[bank]={}; H._24h[bank]={}; }
        for (var addr in regs) {
          if (!regs.hasOwnProperty(addr)) continue;
          var val = regs[addr];
          if (!H._10m[bank][addr]) { H._10m[bank][addr]=[]; H._60m[bank][addr]=[]; H._24h[bank][addr]=[]; }
          H._10m[bank][addr].unshift(val);
          if (H._10m[bank][addr].length > 600) H._10m[bank][addr].pop();
          if (do60) { H._60m[bank][addr].unshift(val); if (H._60m[bank][addr].length>720) H._60m[bank][addr].pop(); }
          if (do24) { H._24h[bank][addr].unshift(val); if (H._24h[bank][addr].length>1440) H._24h[bank][addr].pop(); }
        }
      });
    },

    /* Show Chart.js line chart in a modal for a given register */
    _showChart: function(fk) {
      var parts = fk.split(':'), bank = parts[0], addr = parts[1];
      var H = this._hist;
      if (!H || !H._10m[bank] || !H._10m[bank][addr]) return;
      var lbl = (S.regLabels && S.regLabels[bank] && S.regLabels[bank][addr])
        ? S.regLabels[bank][addr] : (S.regLabels && S.regLabels[addr] ? S.regLabels[addr] : '');
      var title = (lbl ? lbl + ' ' : '') + '(' + bank + ':' + addr + ')';
      var body = '<div class="reg-chart-tabs">' +
        '<button class="reg-tab active" data-range="10m">'+esc(T('10 min'))+'</button>' +
        '<button class="reg-tab" data-range="60m">'+esc(T('1 hr'))+'</button>' +
        '<button class="reg-tab" data-range="24h">'+esc(T('24 hr'))+'</button></div>' +
        '<div style="position:relative;height:220px"><canvas id="reg-chart-cv"></canvas></div>';
      Modal.show(title, Modal.html(body), [{text:T('Close'),cls:'btn-outline',action:'close'}]);

      var self = this;
      function buildData(key) {
        /* Sampling intervals: _10m = 1s, _60m = 5s, _24h = 60s
           If the requested buffer has too few points, fall back to finer
           buffers and downsample them to cover the requested timespan. */
        var secPerSample = {
          '10m': 1,    /* 1 sample/sec,  600 samples = 10 min */
          '60m': 5,    /* 1 sample/5s,   720 samples = 60 min */
          '24h': 60    /* 1 sample/60s, 1440 samples = 24 hr  */
        };
        var arr = (H['_'+key]||{})[bank] ? H['_'+key][bank][addr] : [];
        if (!arr) arr = [];

        /* Fall back to finer buffer and downsample when coarser buffer
           doesn't have enough data yet (< 3 points).  This ensures all
           three views are consistent rather than showing sparse snapshots. */
        if (arr.length < 3 && key !== '10m') {
          var finerKey = (key === '24h') ? '60m' : '10m';
          var finerArr = (H['_'+finerKey]||{})[bank] ? H['_'+finerKey][bank][addr] : [];
          if (!finerArr || finerArr.length < 3) {
            finerKey = '10m';
            finerArr = (H['_10m']||{})[bank] ? H['_10m'][bank][addr] : [];
          }
          if (finerArr && finerArr.length >= 3) {
            arr = finerArr;
            secPerSample[key] = secPerSample[finerKey];
          }
        }

        var sps = secPerSample[key];
        var labels = [], vals = [];
        for (var i = arr.length - 1; i >= 0; i--) {
          var dec = parseInt(arr[i], 16);
          if (isNaN(dec)) dec = 0;
          vals.push(dec);
          var minsAgo = -(i * sps / 60);
          labels.push(fmtNum(minsAgo.toFixed(sps < 60 ? 1 : 0)));
        }
        return { labels: labels, vals: vals };
      }

      function renderChart(range) {
        var d = buildData(range);
        var cs = getComputedStyle(document.documentElement);
        var gridC = cs.getPropertyValue('--chart-grid').trim() || 'rgba(148,163,184,.1)';
        var tickC = cs.getPropertyValue('--chart-tick').trim() || '#94a3b8';
        var ctx = document.getElementById('reg-chart-cv');
        if (!ctx) return;
        if (self._chartInst) { self._chartInst.destroy(); self._chartInst = null; }
        self._chartInst = new Chart(ctx, {
          type: 'line',
          data: { labels: d.labels, datasets: [{
            label: 'DEC', data: d.vals, borderColor: '#3b82f6',
            backgroundColor: 'rgba(59,130,246,.1)', tension: .3, fill: true,
            pointRadius: d.vals.length > 100 ? 0 : 2, borderWidth: 1.5
          }]},
          options: {
            responsive: true, maintainAspectRatio: false,
            scales: {
              x: { display: true, grid: {color: gridC},
                title: { display: true, text: T('Minutes ago'), color: tickC, font:{size:10} },
                ticks: { color: tickC, maxTicksLimit: 8, maxRotation: 0, autoSkip: true, font:{size:9} }},
              y: { display: true, grid: {color: gridC}, ticks: { color: tickC, font:{size:9} } }
            },
            plugins: { legend: { display: false } }, animation: { duration: 300 }
          }
        });
      }

      renderChart('10m');
      /* Tab switching */
      $('.reg-chart-tabs').off('click').on('click', '.reg-tab', function() {
        $('.reg-tab').removeClass('active');
        $(this).addClass('active');
        renderChart($(this).data('range'));
      });
    },

    update: function(data) {
      if (!data) return;
      var root = data.Registers || data;
      var now = Date.now(), h = '';

      /* Stats summary */
      if (root['Num Regs'] != null) {
        $('#reg-stats').html(
          '<span><b>'+esc(T('Regs:'))+'</b> '+esc(String(root['Num Regs']))+'</span>' +
          '<span><b>'+esc(T('Changed:'))+'</b> '+esc(String(root['Changed']||0))+'</span>' +
          '<span><b>'+esc(T('Change ratio:'))+'</b> '+esc(fmtNum(String(root['Total Changed']||0)))+'</span>');
      }

      var flat = {};
      var self = this;
      var bankTitle = {Holding: T('Holding Registers'), Inputs: T('Inputs Registers'), Coils: T('Coils Registers')};
      ['Holding','Inputs','Coils'].forEach(function(bank) {
        var regs = self._flatten(root[bank]);
        if (!regs) return;
        flat[bank] = regs;
        h += '<div class="reg-bank-hdr">'+esc(bankTitle[bank])+'</div>';
        for (var addr in regs) {
          if (!regs.hasOwnProperty(addr)) continue;
          var val = regs[addr], fk = bank+':'+addr, cls = 'stale';
          if (S.prevRegData && S.prevRegData[bank] && S.prevRegData[bank][addr] !== val) {
            S.regTimestamps[fk] = now; cls = 'fresh';
            S.changedRegs[fk] = true;
          } else if (S.regTimestamps[fk]) {
            var age = now - S.regTimestamps[fk];
            cls = age < 2000 ? 'fresh' : age < 10000 ? 'recent' : 'stale';
          }
          if (S.changedRegs[fk]) cls += ' changed';
          /* Label from regLabels — check bank-keyed or flat */
          var lbl = '';
          if (S.regLabels) {
            if (S.regLabels[bank] && S.regLabels[bank][addr]) lbl = S.regLabels[bank][addr];
            else if (S.regLabels[addr]) lbl = S.regLabels[addr];
          }
          /* Compute DEC and HI:LO */
          var dec = parseInt(val, 16);
          var decStr = isNaN(dec) ? val : String(dec);
          var hi = isNaN(dec) ? '?' : String((dec >> 8) & 0xff);
          var lo = isNaN(dec) ? '?' : String(dec & 0xff);

          h += '<div class="reg-cell kb-click '+cls+'" data-fk="'+esc(fk)+'" role="button" tabindex="0"' +
            ' aria-label="'+esc(T('{register}, show history', {register: (lbl ? lbl + ' ' : '') + fk + ', ' + val}))+'">' +
            (lbl ? '<div class="reg-label" title="'+esc(lbl)+'">'+esc(lbl)+'</div>' : '<div class="reg-label reg-label-empty">'+esc(T('Register'))+'</div>') +
            '<div class="reg-sub">('+esc(bank)+':'+esc(addr)+')</div>' +
            '<div class="reg-hex">HEX: '+esc(val)+'</div>' +
            '<div class="reg-dec">DEC: '+esc(decStr)+' | HI:LO: '+esc(hi)+':'+esc(lo)+'</div>' +
            '</div>';
        }
      });
      S.prevRegData = flat;
      this._record(flat);
      /* rebuilt on every poll: keep keyboard focus on the same register */
      var focusFk = $(document.activeElement).closest('#reg-grid .reg-cell').data('fk');
      $('#reg-grid').html(h || '<div class="text-muted text-center">'+esc(T('No register data.'))+'</div>');
      if (focusFk) UI.refocus($('#reg-grid .reg-cell').filter(function(){ return $(this).data('fk') === focusFk; }));
    }
  },

  /* ========== ADVANCED SETTINGS (merged into Settings) ========== */
  advanced: {
    cmd: null,
    render: function() { Router.go('settings'); },
    _build: function() {},
    update: function() {}
  }
};

/* ============================================================
   INIT
   ============================================================ */
function init() {
  /* the translations first, once: the pages are drawn with them */
  if (!S.langLoaded) {
    S.langLoaded = true;
    loadLang().always(function() { init(); });
    return;
  }
  Modal.init();
  Store._pull();
  Theme.init();

  /* Flush any pending Store writes when the tab/window closes */
  window.addEventListener('beforeunload', function() { Store._flush(); });

  /* Keyboard activation for non-button elements that act as buttons
     (role="button" tabindex="0" class="kb-click"), e.g. add-on tiles */
  $(document).on('keydown', '.kb-click', function(e) {
    if (e.target !== this) return;   /* e.g. a link inside the tile */
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      if (!e.originalEvent || !e.originalEvent.repeat) $(this).trigger('click');
    }
  });

  $('#menu-toggle').on('click', function(){ Nav.toggleMobile(); });
  $('#sidebar-overlay').on('click', function(){ Nav.closeMobile(); });
  $('#theme-toggle').on('click', function(){ Theme.toggle(); });

  API.get('start_info_json', 10000)
    .done(function(data) {
      if (!data) { Modal.alert(T('Error'), T('Failed to load generator info.')); return; }
      S.startInfo   = data;
      S.writeAccess = data.write_access !== false;

      if (data.sitename) {
        $('#site-name').text(data.sitename);
        document.title = data.sitename + ' \u2014 Genmon';
      }
      if (data.version) $('#footer-version').text('Genmon ' + data.version);

      /* Show logout button when authentication is active */
      if (data.LoginActive) {
        $('#logout-btn').show().on('click', function() {
          window.location.href = window.location.protocol + '//' + window.location.host + '/logout';
        });
      }

      /* 24 hour time for the clocks and the time inputs */
      TimeInput.useStartInfo(data);

      Nav.build(data.pages);
      $('#loader').removeClass('active');
      $('#app').removeClass('hidden');
      Poll.start();
      Router.init();
      UI.connBadge();

      /* Welcome tour for first-time users */
      if (!Store.get('tourSeen')) {
        setTimeout(function() { Tour.start(); }, 800);
      }
    })
    .fail(function() {
      $('.loader-text').text(T('Connection failed. Retrying\u2026'));
      setTimeout(init, 5000);
    });
}

/* ============================================================
   PUBLIC API
   ============================================================ */
window.Genmon = {
  init:  init,
  api:   API,
  modal: Modal,
  store: Store,
  theme: Theme,
  state: S,
  pages: Pages,
  i18n:  I18nDebug,
  fmtNum: fmtNum  /* used by gauges.js for scale numbers */
};

})(jQuery, window);

/* Boot */
$(function() { Genmon.init(); });
