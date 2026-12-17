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
  '\nreturn { T: T, TH: TH, TU: TU, TV: TV, fmtUnit: fmtUnit, serverText: serverText, I18nDebug: I18nDebug, set: function(lang, s) { I18N_LANG = lang; I18N = s; } };')(window, esc);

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
eq(m.TV('13.00 V'), '13.00 В', 'TV number and unit');
eq(m.TV('0 kW'), '0 кВт', 'TV integer');
eq(m.TV('-5.5kW'), '-5.5 кВт', 'TV no space');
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

console.log(fail ? fail + ' failed' : 'OK');
process.exit(fail ? 1 : 0);
