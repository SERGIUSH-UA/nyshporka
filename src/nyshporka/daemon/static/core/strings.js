/** Мови застосунку і поточна мова.
 *
 *  Словник кожної мови — окремий файл у `strings/`: усі мови в одному файлі
 *  давали б понад сім тисяч рядків, у яких забутий ключ ніхто не помітить.
 *  Забуте ловить приймач (`test_translations_cover_every_key_in_every_language`):
 *  набір ключів кожної мови мусить збігатися з українським.
 *
 *  Перелік мов — той самий, що на порталі (`nyshporka-online/app/i18n.py`,
 *  `KATALOHY`); `DISABLED` — дзеркало тамтешнього `VYMKNENI`. Вимкнена мова
 *  перекладена й перевіряється, але її немає в перемикачі й вона не
 *  вибирається сама за мовою браузера.
 */
import uk from './strings/uk.js';

// ── i18n ─────────────────────────────────────────────────────────────────────
// 🔴 Вантажиться лише українська (запасна для кожного ключа) і ПОТОЧНА мова,
// а не всі сім: словники важать 80–110 КБ кожен, і сім разом — понад
// 650 КБ на кожне відкриття консолі, з телефона по Wi-Fi теж (замір 23.10.2026).
// Поточна мова довантажується верхньорівневим `await` нижче: модулі, що
// імпортують `t`, чекають на неї самі, тож перший рядок інтерфейсу вже
// перекладений, а не мигає українською.
const STRINGS = { uk };

/** Код і власна назва мови — у порядку перемикача. */
const LANGS = [
  ['uk', 'Українська'],
  ['en', 'English'],
  ['pl', 'Polski'],
  ['ro', 'Română'],
  ['fr', 'Français'],
  ['de', 'Deutsch'],
  ['it', 'Italiano'],
  ['es', 'Español'],
  ['he', 'עברית'],
  ['ru', 'Русский'],
];
const DISABLED = ['ru'];
const ENABLED = LANGS.map(([c]) => c).filter((c) => !DISABLED.includes(c));

// Сховище може кинути виняток (приватне вікно, заблоковані дані сайту) —
// тоді мова просто не запам'ятовується, а застосунок працює.
function stored() {
  try { return localStorage.getItem('nysh.lang'); } catch (_e) { return null; }
}

/** Мова, коли людина ще не вибирала: перша з мов браузера, яку ми маємо. */
function fromBrowser() {
  const prefs = (typeof navigator !== 'undefined'
    && (navigator.languages || [navigator.language])) || [];
  for (const p of prefs) {
    const code = String(p || '').toLowerCase().split('-')[0];
    if (ENABLED.includes(code)) return code;
  }
  return 'uk';
}

const saved = stored();
const LANG = saved && ENABLED.includes(saved) ? saved : fromBrowser();
if (LANG !== 'uk') {
  try { STRINGS[LANG] = (await import(`./strings/${LANG}.js`)).default; } catch (_e) { /* лишається українська */ }
}
const t = (key) => (STRINGS[LANG] && STRINGS[LANG][key]) || STRINGS.uk[key] || key;

/** Переклад, якщо він є саме в поточній мові, інакше — те, що дав сервер.
 *  Для назв, які сервер віддає лише українською й англійською (секції). */
const tOr = (key, fallback) => (STRINGS[LANG] && STRINGS[LANG][key]) || fallback;

/** Мови з письмом справа наліво. Верстка залежить від напрямку лише через логічні
 *  властивості CSS (`margin-inline-start`, `text-align: start`), окремих стилів
 *  «для івриту» немає; що мусить лишитись зліва направо — блок `dir=rtl` у base.css. */
const RTL = ['he'].includes(LANG);

/** Стрілки «далі» й «назад» у написах, які складає код, а не словник. */
const DALI = RTL ? '←' : '→';
const NAZAD = RTL ? '→' : '←';

if (typeof document !== 'undefined') {
  document.documentElement.lang = LANG;
  document.documentElement.dir = RTL ? 'rtl' : 'ltr';
}

/** Число з відмінком: «1 особа · 3 особи · 393 осіб» замість «393 осіб» на все.
 *  Ключ має форми `.one/.few/.many/.other` у кожній мові (приймач вимагає
 *  однакового набору); категорію дає `Intl.PluralRules` мови, відсутню — `.other`. */
const PLURAL = new Intl.PluralRules(LANG);
const tn = (key, n) => {
  const form = t(`${key}.${PLURAL.select(n)}`);
  return (form.startsWith(key) ? t(`${key}.other`) : form).replace('{n}', n);
};

export { STRINGS, LANG, LANGS, DISABLED, ENABLED, RTL, DALI, NAZAD, t, tOr, tn };

/** Перемкнути мову. Пише лише сховище: сама змінна не переживає
 *  перезавантаження, а воно тут і відбувається. */
export function setLang(next) {
  try { localStorage.setItem('nysh.lang', next); } catch (_e) { /* див. stored() */ }
}

/**
 * Фраза сервера мовою вікна.
 *
 * Сервер пише застереження, назви перевірок і рядки історії українською — їх
 * читають агент і термінал. Ключ `srv.*` в `uk.js` тримає точний текст сервера,
 * `{x}` у ньому — змінну частину; збіг дає переклад того самого ключа, а змінні
 * частини перекладаються так само (назва шару в «каталог справ змінено …»).
 * Незнайома фраза лишається як є: краще українською, ніж зникнути.
 *
 * 🪤 «після {y}» без межі ловить будь-яку пораду, що починається з «після», тож
 * рік, версія моделі, дата `{when}`, числа `{n1}`, `{n2}`, імена `{run}` і
 * `{shyfra}` мають свій вигляд, а довший сталий текст пробується першим. Без цього
 * «у прогоні {a}» перекладав два перші слова чужого речення й лишав решту.
 * `{list}` — перелік через кому, `{slist}` — через крапку з комою: кожна частина
 * перекладається окремо. `{tail}` і `{nar}` — уривки, яких у фразі може й не бути.
 */
let SRV = null;
const SRV_NUM = '-?[\\d.,]*\\d';
const SRV_SHAPE = { y: '\\d{4}', y1: '\\d{4}', y2: '\\d{4}', ver: '(?:PP)?v\\d+',
  n1: SRV_NUM, n2: SRV_NUM, when: '\\d[\\d.:, ]*', run: '\\S+', shyfra: '\\S+(?: [^\\s,:]*\\d\\S*)*',
  tail: '.*?', nar: '(?:, (?:роль|тип запису|фільтр) «.+?»)*' };
/** Чим ділити перелік і чим складати переклад назад. */
const SRV_SPLIT = { list: [', ', ', '], slist: ['; ', '; '],
  nar: [/(?=, (?:роль|тип запису|фільтр) «)/, ''] };
const CYRILLIC = /[а-яіїєґ]/i;
/** Українське речення, а не назва («ДАХмО», «оп.5», «Писар»). */
const SRV_WORDS = /(?:^|\s)[а-яіїєґ’']{3,}/;
function srvPatterns() {
  if (SRV) return SRV;
  SRV = Object.entries(STRINGS.uk).filter(([k]) => k.startsWith('srv.')).map(([k, v]) => {
    const names = [];
    const src = String(v).split(/(\{\w+\})/).map((bit) => {
      const m = /^\{(\w+)\}$/.exec(bit);
      if (m) { names.push(m[1]); return `(${SRV_SHAPE[m[1]] || '.+?'})`; }
      return bit.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    }).join('');
    const firm = String(v).split(/\{\w+\}/);
    // Найдовший сталий шматок: немає його — регулярний вираз не ганяємо.
    const hint = firm.reduce((a, b) => (b.length > a.length ? b : a), '');
    return { key: k, re: new RegExp(`^${src}$`, 's'), names, hint, len: firm.join('').length };
  }).sort((a, b) => b.len - a.len);
  return SRV;
}

export function srv(text) {
  const whole = String(text ?? '');
  if (LANG === 'uk' || !CYRILLIC.test(whole)) return whole;
  const s = whole.trim();
  for (const p of srvPatterns()) {
    const m = s.includes(p.hint) ? p.re.exec(s) : null;
    if (!m) continue;
    let out = t(p.key);
    p.names.forEach((n, i) => {
      const by = SRV_SPLIT[n];
      const part = by ? m[i + 1].split(by[0]).map(srv).join(by[1]) : srv(m[i + 1]);
      out = out.split(`{${n}}`).join(part);
    });
    // Пробіли на краях — від сусіднього речення, до якого уривок приклеєно.
    return whole.replace(s, () => out);
  }
  // «12: чого збирач не взяв», «Писар v32: чому рушій не підходить» — число чи
  // назва стоїть перед фразою. Ділимо, лише коли саму фразу впізнано, а перед
  // нею не лишилось українських слів: наполовину перекладене читається гірше.
  const lead = /^([^:]{1,80}): (.+)$/s.exec(s);
  const head = lead ? srv(lead[1]) : '';
  const rest = lead && !SRV_WORDS.test(head.replace(/[«“„].*?[»”“]/g, '')) ? srv(lead[2]) : '';
  if (rest && rest !== lead[2]) return whole.replace(s, () => `${head}: ${rest}`);
  // Кілька застережень одним рядком сервер зводить через « · ».
  return s.includes(' · ') ? whole.split(' · ').map(srv).join(' · ') : whole;
}
