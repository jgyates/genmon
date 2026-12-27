/* Checks T() and the Genmon.i18n console helpers of static/js/genmon.js
   without a browser: runs the "Translation" block of genmon.js in Node.
   Run by tests/test_lang_files.py; on its own:
       node tests/test_translate.js static/js/genmon.js */
'use strict';
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('var I18N = {};');
const b = src.indexOf('/** Get the translations for the page language');
if (a < 0 || b < a) { console.log('translation block not found'); process.exit(2); }
const store = {};
const window = { sessionStorage: {
  getItem: k => (k in store ? store[k] : null),
  setItem: (k, v) => { store[k] = String(v); },
  removeItem: k => { delete store[k]; }
} };
// eslint-disable-next-line no-new-func
// esc() as in the page (it uses the DOM there)
const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const m = new Function('window', 'esc', src.slice(a, b) +
  '\nreturn { T: T, rowValue: rowValue, weatherText: weatherText, TH: TH, TU: TU, TV: TV, fmtUnit: fmtUnit, serverText: serverText, addonDesc: addonDesc, isChoice: isChoice, parseISOLocal: parseISOLocal, parseEnglishDate: parseEnglishDate, fmtDate: fmtDate, fmtDateLong: fmtDateLong, fmtNum: fmtNum, fmtNumIn: fmtNumIn, parseNumericDate: parseNumericDate, parseLogDate: parseLogDate, logMsg: logMsg, logEntry: logEntry, outageEntry: outageEntry, fmtDateNum: fmtDateNum, altDate: function(v) { I18N_ALTDATE = v; }, chartDate: chartDate, monthName: monthName, weekdayName: weekdayName, dayPeriod: dayPeriod, hour12: function(v) { I18N_HOUR12 = v; }, I18nDebug: I18nDebug, set: function(lang, s) { I18N_LANG = lang; I18N = s; } };')(window, esc);

let fail = 0;
function eq(got, want, what) {
  if (got !== want) { fail++; console.log('FAIL ' + what + ': ' + JSON.stringify(got) + ' != ' + JSON.stringify(want)); }
}
const F = { one: '{n} entry', other: '{n} entries' };

// English: the forms in the code
m.set('en', {});
eq(m.T(F, { n: 1 }), '1 entry', 'en 1');
eq(m.T(F, { n: 0 }), '0 entries', 'en 0');
eq(m.T(F, { n: 5 }), '5 entries', 'en 5');
eq(m.T('Off'), 'Off', 'en text');
eq(m.T('In {d} days', { d: 3 }), 'In 3 days', 'en values');
eq(m.T('{x} stays', {}), '{x} stays', 'unknown placeholder');
eq(m.T(5), 5, 'not a string');
eq(m.T(null), null, 'null');

// Russian: the forms in the language file
m.set('ru', {
  'Off': 'Выкл', 'value|Off': 'Выключен',
  '{n} entries': { one: '{n} запись', few: '{n} записи', many: '{n} записей', other: '{n} записи' },
  '{n} hours': { one: '{n} час', other: '{n} часа' },
  '{n} items': { one: '{n} штука' },
  'In {d} days': 'Через {d} дн.'
});
const ru = { 0: '0 записей', 1: '1 запись', 2: '2 записи', 4: '4 записи', 5: '5 записей', 11: '11 записей',
             21: '21 запись', 22: '22 записи', 25: '25 записей', 111: '111 записей' };
Object.keys(ru).forEach(n => eq(m.T(F, { n: +n }), ru[n], 'ru ' + n));
eq(m.T(F, { n: 1.5 }), '1.5 записи', 'ru 1.5: "other"');
eq(m.T({ one: '{n} hour', other: '{n} hours' }, { n: 5 }), '5 часа', 'missing "many" falls back to "other"');
eq(m.T({ one: '{n} item', other: '{n} items' }, { n: 5 }), '5 items', 'no "other" in the file: English');
eq(m.T('Off'), 'Выкл', 'ru text');
eq(m.T('Off', 'value'), 'Выключен', 'ru context');
eq(m.T('Off', 'label'), 'Выкл', 'ru context without its own key');
eq(m.T('Off             '), 'Выкл', 'ru padded value');
eq(m.T('  Off', 'value'), 'Выключен', 'ru padded value with context');
eq(m.T('Not here   '), 'Not here   ', 'padded text without a translation stays as it is');
eq(m.T('In {d} days', { d: 3 }), 'Через 3 дн.', 'ru values');
eq(m.T('{n} entries'), '{n} entries', 'plural key without n');

// Missing strings
eq(m.I18nDebug.missing().length, 0, 'debug off');
m.T('Not here');
eq(m.I18nDebug.missing().length, 0, 'debug off records nothing');
m.I18nDebug.debug(true);
['Not here', 'Off', '230 V', '12/15/2026', 'V', 'Other text', 'Not here'].forEach(s => m.T(s));
eq(JSON.stringify(m.I18nDebug.missing()), '["Not here","Other text"]', 'missing');
eq(store.genmon_i18n_debug, '1', 'debug kept for the tab');
eq(JSON.parse(m.I18nDebug.dump()).strings['Other text'], '', 'dump');
m.I18nDebug.debug(false);
eq(m.I18nDebug.missing().length, 0, 'debug(false) clears');
eq(store.genmon_i18n_debug, undefined, 'debug(false) forgets');
m.set('en', {});
m.I18nDebug.debug(true);
m.T('English page');
eq(m.I18nDebug.missing().length, 0, 'nothing is missing in English');
m.I18nDebug.debug(false);

// TH(): the translation is escaped, the {name} values are HTML
m.set('ru', { 'Click {button} <now>': 'Нажмите {button} <сейчас>' });
eq(m.TH('Click {button} <now>', { button: '<b>OK</b>' }), 'Нажмите <b>OK</b> &lt;сейчас&gt;', 'TH ru');
eq(m.TH('Other {x}', { x: '<i>y</i>' }), 'Other <i>y</i>', 'TH fallback');

// TU() / TV(): units only through their own "unit|" key, the number stays
m.set('ru', { 'unit|V': 'В', 'unit|kW': 'кВт', 'value|Stopped': 'Остановлен', 'A': 'А-плюс' });
eq(m.TU('V'), 'В', 'TU');
eq(m.TU('A'), 'A', 'TU ignores a plain key');
eq(m.TV('13.00 V'), '13,00 В', 'TV number and unit');
eq(m.TV('0 kW'), '0 кВт', 'TV integer');
eq(m.TV('-5.5kW'), '-5,5 кВт', 'TV no space');
eq(m.TV('12 A'), '12 A', 'TV unknown unit');
eq(m.TV('Stopped'), 'Остановлен', 'TV value');
eq(m.TV('Over 13 V'), 'Over 13 V', 'TV text with a number');
eq(m.TV(5), 5, 'TV not a string');

// fmtUnit(): the browser's own short time units
m.set('en', {});
eq(m.fmtUnit(24, 'hour'), '24h', 'fmtUnit en');
m.set('ru', {});
eq(m.fmtUnit(24, 'hour'), '24 ч', 'fmtUnit ru');

// serverText(): whole server texts, and a known prefix with the tail as {error}
m.set('ru', { 'Not receiving data.': 'Нет данных.', 'Error sending test email: {error}': 'Ошибка: {error}' });
eq(m.serverText('Not receiving data.'), 'Нет данных.', 'serverText whole');
eq(m.serverText('Error sending test email : timed out'), 'Ошибка: timed out', 'serverText prefix');
eq(m.serverText('Something else'), 'Something else', 'serverText unknown');

// Dates and numbers through Intl: local time as given, no time zone shift
eq(JSON.stringify(m.parseISOLocal('2026-12-17T20:10:46')), JSON.stringify({y: 2026, mo: 12, d: 17, h: 20, mi: 10, s: 46, hasSeconds: true}), 'parseISOLocal');
eq(m.parseISOLocal('2020-07-08T13:18').hasSeconds, false, 'parseISOLocal no seconds');
eq(m.parseISOLocal('2026-12-17T20:10:46+02:00'), null, 'parseISOLocal offset');
eq(m.parseISOLocal(''), null, 'parseISOLocal empty');
eq(m.parseEnglishDate('Wednesday July 8, 2020 13:18').mo, 7, 'parseEnglishDate');
eq(m.parseEnglishDate('Thursday December 17, 2026 20:10:46').s, 46, 'parseEnglishDate seconds');
eq(m.parseEnglishDate('07/08/20 13:18:46'), null, 'parseEnglishDate numeric date is not read');
eq(m.parseEnglishDate('Mayday 3, 2026 10:00'), null, 'parseEnglishDate unknown month');
const P = m.parseISOLocal('2026-12-17T20:10:46');
m.set('en', {}); m.hour12(null);
eq(m.fmtNum('13.00'), '13.00', 'fmtNum en');
eq(m.TV('13.00 V'), '13.00 V', 'TV en unchanged');
eq(m.TV('Thursday December 17, 2026 20:10:46'), 'Thursday December 17, 2026 20:10:46', 'TV en date unchanged');
eq(m.monthName(1, 'short'), 'Jan', 'monthName en');
eq(m.weekdayName(1, 'short'), 'Mon', 'weekdayName en');
eq(m.dayPeriod(13), 'PM', 'dayPeriod en');
eq(m.fmtDate(P, {weekday: 'long', month: 'short', day: 'numeric'}), 'Thursday, Dec 17', 'fmtDate en clock line');
m.set('ru', { 'unit|V': 'В' }); m.hour12(false);
eq(m.fmtNum('13.00'), '13,00', 'fmtNum ru');
eq(m.fmtNum('3601'), '3601', 'fmtNum whole number unchanged');
eq(m.fmtNum('0012345678'), '0012345678', 'fmtNum leading zeros kept');
eq(m.fmtNum('12345678901234567890'), '12345678901234567890', 'fmtNum long number kept');
eq(m.fmtNum('-0.5'), '-0,5', 'fmtNum negative');
eq(m.TV('13.00 V'), '13,00 В', 'TV ru number and unit');
eq(m.TV('1.03'), '1.03', 'TV ru number without a unit unchanged (versions)');
eq(m.TV('3601 V'), '3601 В', 'TV ru whole number with a unit');
eq(m.TV('Thursday December 17, 2026 20:10:46'), m.fmtDateLong(P), 'TV ru date');
eq(/20:10:46/.test(m.fmtDateLong(P)), true, 'ru 24-hour time as given');
eq(/декабря/.test(m.fmtDateLong(P)), true, 'ru month name');
m.set('ru', {}); m.hour12(true);
eq(/8:10/.test(m.fmtDate(P, {hour: '2-digit', minute: '2-digit'})), true, 'ru 12-hour when the setting is off');
m.hour12(null);

// Numbers without a unit and chart dates
const CD = new Date(2026, 10, 19, 8, 5);
m.set('en', {});
eq(m.fmtNumIn('119.84°F'), '119.84°F', 'fmtNumIn en');
eq(m.chartDate(CD, '11/19'), '11/19', 'chartDate en keeps the chart text');
m.set('ru', {});
eq(m.fmtNumIn('119.84°F'), '119,84°F', 'fmtNumIn ru');
eq(m.fmtNumIn('-3.5 °C'), '-3,5 °C', 'fmtNumIn ru negative');
eq(m.fmtNumIn('Sunny'), 'Sunny', 'fmtNumIn text');
eq(m.chartDate(CD, '11/19'), '19.11', 'chartDate ru');

// Maintenance values: dates with numbers, service due, units of two words
m.set('en', {}); m.altDate(false);
eq(m.TV('171 hrs or 03/25/2021'), '171 hrs or 03/25/2021', 'TV en service due unchanged');
eq(m.TV('03/28/2021'), '03/28/2021', 'TV en date unchanged');
m.set('ru', { '{hours} hrs or {date}': '{hours} ч или {date}', 'unit|cubic feet': 'фут³', 'unit|h': 'ч' });
eq(m.TV('03/28/2021'), '28.03.2021', 'TV ru date month first');
eq(m.TV('171 hrs or 03/25/2021'), '171 ч или 25.03.2021', 'TV ru service due');
eq(m.TV('11.90 cubic feet'), '11,90 фут³', 'TV ru unit of two words');
eq(m.TV('0.17 h'), '0,17 ч', 'TV ru hours');
eq(m.TV('2/23/21'), '2/23/21', 'TV ru two-digit year left as sent');
eq(m.parseNumericDate('25/03/2021'), null, 'month 25 is not read');
m.altDate(true);
eq(m.TV('28/03/2021'), '28.03.2021', 'TV ru date day first (Alternate Date Format)');
eq(m.TV('03/28/2021'), '03/28/2021', 'TV ru date that does not fit the setting stays');
m.altDate(false);

// Log lines and the outage log
const LOGRU = { 'Overcrank': 'Не запустился (OVERCRANK)', 'Low Battery': 'Батарея разряжена', 'Running - Manual': 'Запущен вручную',
  '{alarm} — warning': '{alarm} — предупреждение', '{alarm} — alarm code {code}': '{alarm} — авария, код {code}',
  '{date}, Duration: {duration}': '{date}, длительность {duration}',
  '{date}, Duration: {duration}, Estimated Fuel: {fuel}': '{date}, длительность {duration}, топлива ≈ {fuel}', 'unit|gal': 'гал.',
  'System in outage since {date}': 'Отключение электросети с {date}',
  'Last outage occurred at {date} and lasted {duration}.': 'Последнее отключение: {date}, длительность {duration}.',
  '{n} days, {time}': { one: '{n} день {time}', few: '{n} дня {time}', many: '{n} дней {time}', other: '{n} дня {time}' } };
m.set('en', {}); m.altDate(false); m.hour12(null);
eq(m.TV('07/08/20 13:18:46 Overcrank : Alarm Code: 1100'), '07/08/20 13:18:46 Overcrank : Alarm Code: 1100', 'TV en log line unchanged');
eq(m.outageEntry('12-21-2026 14:00:00, Duration: 0:05:02'), '12-21-2026 14:00:00, Duration: 0:05:02', 'outageEntry en unchanged');
eq(m.outageEntry('12-21-2026 14:00:00, Duration: 1 day, 2:03:04, Estimated Fuel: 14.80 gal'), '12-21-2026 14:00:00, Duration: 1 day, 2:03:04, Estimated Fuel: 14.80 gal', 'outageEntry en over a day unchanged');
eq(m.TV('Last outage occurred at 2026-12-21 14:00:00 and lasted 2 days, 0:10:00.'), 'Last outage occurred at 2026-12-21 14:00:00 and lasted 2 days, 0:10:00.', 'TV en last outage over a day unchanged');
eq(m.logEntry('07/08/20 13:18:46 Overcrank').time, '07/08/20 13:18:46', 'logEntry en keeps the date');
m.set('ru', LOGRU); m.hour12(false);
eq(m.logMsg('Overcrank : Alarm Code: 1100'), 'Не запустился (OVERCRANK) — авария, код 1100', 'logMsg alarm with code');
eq(m.logMsg('Low Battery : Alarm Code: 0000'), 'Батарея разряжена — предупреждение', 'logMsg warning (code 0000)');
eq(m.logMsg('Overcrank: Alarm Code 1100'), 'Не запустился (OVERCRANK) — авария, код 1100', 'logMsg Power Zone form');
eq(m.logMsg('Running-Manual'), 'Запущен вручную', 'logMsg Running-Manual');
eq(m.logMsg('Running Manual'), 'Запущен вручную', 'logMsg Running Manual');
/* Joined states, unknown alarms, mail test answers */
m.set('en', {});
eq(m.TV('Running, Fuel Relay Open'), 'Running, Fuel Relay Open', 'TV en joined states unchanged');
eq(m.TV('UNKNOWN ALARM: 00000099'), 'UNKNOWN ALARM: 00000099', 'TV en unknown alarm unchanged');
m.set('ru', { 'Running': 'Работает', 'Fuel Relay Open': 'Топливное реле разомкнуто', 'Running, no Alarms': 'Работает, аварий нет',
  'UNKNOWN ALARM: {code}': 'Неизвестная авария: {code}' });
eq(m.TV('Running, Fuel Relay Open'), 'Работает, Топливное реле разомкнуто', 'TV ru joined states');
eq(m.TV('Running, no Alarms'), 'Работает, аварий нет', 'TV ru whole key before its parts');
eq(m.TV('Running, HUIO-1 Config 12'), 'Running, HUIO-1 Config 12', 'TV ru joined, one part unknown: unchanged');
eq(m.TV('UNKNOWN ALARM: 00000099'), 'Неизвестная авария: 00000099', 'TV ru unknown alarm');
m.set('ru', LOGRU);
/* Weather: English unchanged, the text found in either case, unknown text kept */
m.set('en', {});
eq(m.weatherText('Broken Clouds'), 'Broken Clouds', 'weatherText en unchanged');
eq(m.TV('NW (315 Degrees), 3.6 mph'), 'NW (315 Degrees), 3.6 mph', 'TV en wind unchanged');
m.set('ru', { 'weather|broken clouds': 'Облачно с прояснениями', 'wind|NW': 'СЗ', 'unit|mph': 'миль/ч',
  '{direction} ({degrees} Degrees), {speed}': '{direction} ({degrees}°), {speed}' });
eq(m.weatherText('broken clouds'), 'Облачно с прояснениями', 'weatherText lower case');
eq(m.weatherText('Broken Clouds'), 'Облачно с прояснениями', 'weatherText title case');
eq(m.weatherText('Frogs Falling'), 'Frogs Falling', 'weatherText unknown kept');
eq(m.TV('NW (315 Degrees), 3.6 mph'), 'СЗ (315°), 3,6 миль/ч', 'TV ru wind');
m.set('ru', LOGRU);
eq(m.logMsg('Some New Event'), 'Some New Event', 'logMsg unknown stays');
/* H-100 and ComAp compound lines: unchanged without the sentences, then with them */
eq(m.logMsg('Shutdown Overcrank(Low )'), 'Shutdown Overcrank(Low )', 'logMsg H-100 without a translation');
eq(m.logMsg('Gen V L1-N Level 2 : confirmed'), 'Gen V L1-N Level 2 : confirmed', 'logMsg ComAp without a translation');
m.set('ru', Object.assign({}, LOGRU, {
  '{alarm} ({limit}) — shutdown': '{alarm} ({limit}) — аварийная остановка',
  '{alarm} ({limit}) — warning': '{alarm} ({limit}) — предупреждение',
  '{alarm}, level {level}: {state}': '{alarm}, уровень {level}: {state}',
  '{alarm}, sensor failure: {state}': '{alarm}, неисправность датчика: {state}',
  'h100|BATTERY VOLTS': 'Напряжение батареи', 'limit|Low': 'низк.', 'limit|High': 'выс.',
  'alarm state|confirmed': 'подтверждена' }));
eq(m.logMsg('Warning BATTERY VOLTS(Low )'), 'Напряжение батареи (низк.) — предупреждение', 'logMsg H-100 warning');
eq(m.logMsg('Shutdown NEW INPUT (High)'), 'NEW INPUT (выс.) — аварийная остановка', 'logMsg H-100 unknown name stays');
eq(m.logMsg('Alarm BATTERY VOLTS(Low )'), 'Alarm BATTERY VOLTS(Low )', 'logMsg H-100 without the alarm sentence');
eq(m.logMsg('Gen V L1-N Level 2 : confirmed'), 'Gen V L1-N, уровень 2: подтверждена', 'logMsg ComAp');
eq(m.logMsg('Low Water Sensor Failure: confirmed'), 'Low Water, неисправность датчика: подтверждена', 'logMsg ComAp sensor');
m.set('ru', LOGRU);
eq(m.logEntry('07/08/20 13:18:46 Overcrank').time, '08.07.2020, 13:18:46', 'logEntry ru date, two-digit year');
eq(m.logEntry('01-14-2020 13:18:46 Overcrank').time, '14.01.2020, 13:18:46', 'logEntry ru date with dashes');
eq(m.TV('07/08/20 13:18:46 Overcrank : Alarm Code: 1100'), '08.07.2020, 13:18:46 Не запустился (OVERCRANK) — авария, код 1100', 'TV ru log line');
eq(m.outageEntry('12-21-2026 14:00:00, Duration: 0:05:02'), '21.12.2026, 14:00:00, длительность 0:05:02', 'outageEntry ru');
eq(m.outageEntry('12-21-2026 14:00:00, Duration: 0:05:02, Estimated Fuel: 1.20 gal'), '21.12.2026, 14:00:00, длительность 0:05:02, топлива ≈ 1,20 гал.', 'outageEntry ru with fuel');
eq(m.TV('System in outage since 2026-12-21 14:00:00'), 'Отключение электросети с 21.12.2026, 14:00:00', 'TV ru outage status');
eq(m.outageEntry('12-21-2026 14:00:00, Duration: 1 day, 2:03:04'), '21.12.2026, 14:00:00, длительность 1 день 2:03:04', 'outageEntry ru over a day');
eq(m.outageEntry('12-21-2026 14:00:00, Duration: 5 days, 2:03:04, Estimated Fuel: 14.80 gal'), '21.12.2026, 14:00:00, длительность 5 дней 2:03:04, топлива ≈ 14,80 гал.', 'outageEntry ru over a day with fuel');
eq(m.TV('Last outage occurred at 2026-12-21 14:00:00 and lasted 2 days, 0:10:00.'), 'Последнее отключение: 21.12.2026, 14:00:00, длительность 2 дня 0:10:00.', 'TV ru last outage over a day');
m.altDate(true);
eq(m.logEntry('08/07/20 13:18:46 Overcrank').time, '08.07.2020, 13:18:46', 'logEntry ru day first');
m.altDate(false); m.hour12(null);

// Monitor page values
m.set('en', {});
eq(m.TV('Generator Monitor running for 2 days, 3:04:05.'), 'Generator Monitor running for 2 days, 3:04:05.', 'TV en run time unchanged');
eq(m.TV('0.25 MB of 5.00 MB'), '0.25 MB of 5.00 MB', 'TV en log size unchanged');
eq(m.TV('1 day, 14:15:15'), '1 day, 14:15:15', 'TV en system uptime unchanged');
m.set('ru', { 'Generator Monitor': 'Genmon', '{program} running for {time}.': '{program} работает {time}.',
  '{n} days, {time}': {one: '{n} день {time}', few: '{n} дня {time}', many: '{n} дней {time}', other: '{n} дня {time}'},
  '{used} MB of {max} MB': '{used} из {max} МБ', 'Has occurred.': 'Было.', 'Undervoltage Detected.': 'Пониженное питание сейчас.' });
eq(m.TV('Generator Monitor running for 0:00:19.'), 'Genmon работает 0:00:19.', 'TV ru run time');
eq(m.TV('Generator Monitor running for 5 days, 3:04:05.'), 'Genmon работает 5 дней 3:04:05.', 'TV ru run time with days');
eq(m.TV('0.25 MB of 5.00 MB'), '0,25 из 5,00 МБ', 'TV ru log size');
eq(m.TV('1 day, 14:15:15'), '1 день 14:15:15', 'TV ru system uptime');
eq(m.TV('3 days, 0:01:02'), '3 дня 0:01:02', 'TV ru system uptime, days');
eq(m.TV('14:15:15'), '14:15:15', 'TV ru uptime under a day unchanged');
eq(m.TV('Has occurred. Undervoltage Detected. '), 'Было. Пониженное питание сейчас.', 'TV ru Pi throttling');

// Service Journal: printed entry count
m.set('ru', {'{n} entries': {one: '{n} запись', few: '{n} записи', many: '{n} записей', other: '{n} записи'}});
eq(m.T({one: '{n} entry', other: '{n} entries'}, {n: 21}), '21 запись', 'T ru 21 entries');
eq(m.T({one: '{n} entry', other: '{n} entries'}, {n: 5}), '5 записей', 'T ru 5 entries');
m.set('en', {});
eq(m.T({one: '{n} entry', other: '{n} entries'}, {n: 1}), '1 entry', 'T en 1 entry');

// Add-Ons: the title is filled raw (Modal escapes it once), or as HTML through TH()
m.set('ru', {'Install {title}': 'Установка дополнения {title}', 'Do you want to install {title}?': 'Установить {title}?'});
eq(m.T('Install {title}', {title: 'Gen & Co'}), 'Установка дополнения Gen & Co', 'T ru add-on title raw');
eq(m.TH('Do you want to install {title}?', {title: '<strong>Gen &amp; Co</strong>'}), 'Установить <strong>Gen &amp; Co</strong>?', 'TH ru add-on install');
m.set('en', {});
eq(m.TH('Do you want to install {title}?', {title: '<strong>X</strong>'}), 'Do you want to install <strong>X</strong>?', 'TH en add-on install');

// Monitor page, Kohler RDC2 connection
for (const v of ['Controller: 12, Cloud: 9', '120 messages, 2 files (/var/log/kohler_rdc_captures)', '2026-12-24 21:05:11']) eq(m.TV(v), v, 'Kohler connection en');
m.set('ru', {'Controller: {received}, Cloud: {sent}': 'Контроллер: {received}, облако: {sent}',
  '{messages} messages, {files} files ({folder})': 'Сообщений: {messages}, файлов: {files} ({folder})', 'unit|days': 'дн.'});
eq(m.TV('Controller: 12, Cloud: 9'), 'Контроллер: 12, облако: 9', 'Kohler packet count ru');
eq(m.TV('120 messages, 2 files (/var/log/kohler_rdc_captures)'), 'Сообщений: 120, файлов: 2 (/var/log/kohler_rdc_captures)', 'Kohler capture ru');
eq(m.TV('2026-12-24 21:05:11').slice(0, 10), '24.12.2026', 'last message ru');
eq(m.TV('180 days'), '180 дн.', 'days ru');
m.set('ru', {'unit|cubic meters': 'м³', '{date}, Duration: {duration}, Estimated Fuel: {fuel}': '{date}, длительность {duration}, топлива ≈ {fuel}'});
eq(m.outageEntry('12-26-2026 01:38:38, Duration: 1:07:58, Estimated Fuel: 1.45 cubic meters'), '26.12.2026, 01:38:38, длительность 1:07:58, топлива ≈ 1,45 м³', 'outage log, natural gas in metric');
eq(m.TV('M: 4440, S: 4439'), 'M: 4440, S: 4439', 'packet count without a translation');
m.set('ru', {'M: {sent}, S: {received}': 'отправлено {sent}, получено {received}'});
eq(m.TV('M: 4440, S: 4439'), 'отправлено 4440, получено 4439', 'packet count ru');
m.set('ru', {'Unknown': 'Неизвестно', 'unit|kW': 'кВт'});
eq(m.TV('Unknown kW'), 'Неизвестно', 'rating not set ru');
eq(m.TV('Unknown Event'), 'Unknown Event', 'not a unit');
m.set('en', {});
eq(m.TV('Unknown kW'), 'Unknown kW', 'rating not set en');

// A decimal without a unit in a key/value row, but not a version number
eq(m.rowValue('Coolant Temperature', '46.58'), '46.58', 'rowValue en');
m.set('ru', {'Open': 'Открыт'});
eq(m.rowValue('Coolant Temperature', '46.58'), '46,58', 'rowValue ru');
eq(m.rowValue('Total Run Hours', ' 94.90 '), '94,90', 'rowValue ru padded');
eq(m.rowValue('Firmware Version', '1.07'), '1.07', 'rowValue ru version');
eq(m.rowValue('Controller Firmware', '7.04'), '7.04', 'rowValue ru firmware');
eq(m.rowValue('Breaker', 'Open'), 'Открыт', 'rowValue ru text');
eq(m.rowValue('Count', 5), 5, 'rowValue ru number');

// The Intl formatters are kept: another language or option gets its own
eq(m.fmtNum('13.00'), '13,00', 'kept ru');
eq(m.fmtNum('13.0'), '13,0', 'kept ru decimals');
m.set('ja', {});
eq(m.fmtNum('13.00'), '13.00', 'kept ja');

// English stays exactly as it is sent: every value of the simulator snapshots
m.set('en', {});
const path = require('path');
const dir = path.join(__dirname, 'sim', 'captures', 'snapshots');
let values = 0;
function same(key, v) {
  if (v && typeof v === 'object') { for (const k of Object.keys(v)) same(Array.isArray(v) ? key : k, v[k]); return; }
  if (typeof v !== 'string') return;
  values++;
  eq(m.TV(v), v, 'en snapshot value');
  eq(m.rowValue(key, v), v, 'en snapshot row ' + key);
}
for (const f of fs.readdirSync(dir)) if (f.endsWith('.json')) same('', JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8')));
if (!values) { fail++; console.log('FAIL no snapshot values'); }
// Add-on descriptions: the text and each note genserv adds are looked up apart
const NOTE = "<br/><font color='red'>1-wire is not enabled but is required</font>";
m.set('ru', {'Read a sensor': 'Чтение датчика', '1-wire is not enabled but is required': 'Шина 1-wire не включена'});
eq(m.addonDesc('Read a sensor' + NOTE), "Чтение датчика<br/><font color='red'>Шина 1-wire не включена</font>", 'addonDesc ru with note');
eq(m.addonDesc('Read a sensor'), 'Чтение датчика', 'addonDesc ru');
eq(m.addonDesc('Not in the file' + NOTE), "Not in the file<br/><font color='red'>Шина 1-wire не включена</font>", 'addonDesc ru text missing');
eq(m.addonDesc(''), '', 'addonDesc empty');
m.set('en', {});
eq(m.addonDesc('Read a sensor' + NOTE), 'Read a sensor' + NOTE, 'addonDesc en unchanged');

// Add-on list settings: the conf file value in any case selects its choice
eq(['Quiet', 'Normal', 'Transfer'].filter(o => m.isChoice(o, 'normal')).join(), 'Normal', 'isChoice other case');
eq(['Quiet', 'Normal', 'Transfer'].filter(o => m.isChoice(o, 'Normal')).join(), 'Normal', 'isChoice same case');
eq(m.isChoice('Quiet', null), false, 'isChoice no value');
eq(m.isChoice('1', 1), true, 'isChoice number');

console.log(fail ? fail + ' failed' : 'OK');
process.exit(fail ? 1 : 0);
