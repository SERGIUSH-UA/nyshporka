/** Розмітка екрана: підміна вмісту, застереження, покриття, покоління. */
import { ic } from '/ui/icons.js';
import { t, srv, DALI } from './strings.js';
import { screenOfOp } from './registry.js';
import { swapHtml, skelRows } from '/ui/dom.js';

/**
 * Покоління показу.
 *
 * 🔴 Кожен екран малює себе після `await`, і за цей час людина могла піти на
 * інший. Тоді повільніша відповідь домальовує свою таблицю поверх чужого
 * екрана — при тому, що підсвітка в шапці показує новий. Виглядає це як
 * «застосунок показує не те, що я відкрив», і ніяк не як помилка.
 *
 * Лічильник екрана (напр. `_libSeq` у бібліотеці) захищає лише від обігнаної
 * відповіді В межах одного екрана; це — спільний лічильник на перехід між ними.
 */
let SCREEN_GEN = 0;

/**
 * 🔴 Покоління екрана рухає лише навігація, а читають його всі екрани.
 * Доступ функціями, бо імпортована змінна для того, хто її імпортував,
 * доступна тільки на читання: пряме `SCREEN_GEN += 1` з іншого модуля
 * мовчки не спрацювало б, і жоден екран більше не скасовував би свій
 * застарілий запит.
 */
export const curGen = () => SCREEN_GEN;
export const bumpGen = () => { SCREEN_GEN += 1; };

const alive = (my) => my === SCREEN_GEN;

// ── розмітка ─────────────────────────────────────────────────────────────────
const esc = (s) => String(s ?? '').replace(/[&<>"']/g,
  (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

/**
 * Посилання з ЧУЖИХ даних → `href` або порожньо.
 *
 * 🔴 `esc()` екранує лапки, але не схему: `javascript:…` з рядка реєстру,
 * зібраного з HTML архівного сайту, або з картки каталогу виконався б в origin
 * консолі з її токеном. Дозволено лише http(s).
 */
const safeHref = (u) => {
  const s = String(u ?? '').trim();
  return /^https?:\/\//i.test(s) ? esc(s) : '';
};

const el = (id) => document.getElementById(id);

/**
 * Попередження за рівнем (`level` із сервера): тривога, примітка, для агента.
 *
 * 🔴 Доти кожне попередження конверта ставало жовтою плашкою, і на головному
 * екрані їх стояло сім — облік, поради новачкові, фраза до агента. Плашка, яка
 * горить завжди, вчить не читати жодної. Тепер плашкою — лише тривога; решта
 * — один згорнутий рядок «Примітки», а агентське консоль не показує зовсім.
 * Без рівня (старий сервер, робота з журналу) — примітка.
 */
function splitWarnings(list) {
  const alerts = [];
  const notes = [];
  for (const w of list || []) {
    const level = w.level || 'note';
    if (level === 'agent' || !String(w.text || '').trim()) continue;
    (level === 'alert' ? alerts : notes).push(srv(w.text));
  }
  return { alerts, notes };
}

/** Примітки — одним згорнутим рядком. */
function notesBlock(notes) {
  if (!notes.length) return '';
  return `<details class="notes"><summary>ℹ ${t('notes.title')} (${notes.length})</summary>
    ${notes.map((n) => `<p>${n}</p>`).join('')}</details>`;
}

/** Чи є в конверті те, що людина мусить побачити негайно. */
function hasAlerts(env) {
  return Boolean((env.stale && env.stale.is) || splitWarnings(env.warnings).alerts.length);
}

/** Попередження конверта: тривоги плашками, решта — згорнутими примітками. */
function renderWarnings(env) {
  const bits = [];
  if (env.stale && env.stale.is) {
    // 🔴 Виправлення поруч із застереженням, а не в підказці «наберіть у
    // терміналі». Той, хто працює формами, інакше лишається із застереженням
    // і без способу його зняти — тобто змушений вірити застарілому зрізу.
    // Тихим рядком, а не жовтим банером: реєстр відстає після кожного
    // прогону й кожного занесеного аркуша, і банер, що стоїть «на кожен
    // пчих», перестають читати (дослідник, 22.10.2026). Причина й кнопка —
    // на місці; агент і термінал і далі отримують це в конверті.
    bits.push(`<div class="stale-line">${ic('clock', 'ic-sm')} ${esc(t('stale.line'))}: ${esc(env.stale.reasons.map(srv).join('; '))}
      <button class="ctl-sm" data-act="cases.build">${t('stale.refresh')}</button></div>`);
  }
  const { alerts, notes } = splitWarnings(env.warnings);
  for (const a of alerts) bits.push(`<div class="warn">${ic('alert', 'ic-sm')} ${esc(a)}</div>`);
  const next = renderNext(env);
  return bits.join('') + next.rows
    + notesBlock([...notes.map(esc), ...next.notes]);
}

/**
 * Порада конверта «→ далі» — кнопкою, а не текстом.
 *
 * 🔴 Поле `next` їхало у відповіді від початку, і командний рядок із агентом
 * друкують його рядком «→ далі: <операція> — <чому>». Браузер не читав його
 * ніде: з трьох облич одне лишалось глухим саме там, де порада найдешевша —
 * бо тут її можна не переказати, а виконати.
 *
 * Куди веде кнопка, вирішує мапа з сервера (`OP_SCREEN`), і саме тому дія
 * називається операцією, а не екраном: другий перелік екранів у браузері
 * розходився б із сервером тихо.
 *
 * ⚠ Порада, чийого екрана в цьому просторі немає (секція вимкнена, операція
 * лише для агента), лишається текстом. Сховати її означало б приховати від
 * людини те, що система вже знає про її наступний крок.
 */
/**
 * З чим іти на наступний екран — атрибутом кнопки поради.
 *
 * 🔴 Порада, що знає запит («пошукати, де взяти справи Липовенького»), а
 * кнопка відкриває порожнє поле, змушує набирати вдруге те, що система вже
 * сказала. Екран сам вирішує, що робити з запитом (`ST[екран]`).
 */
function seedAttr(n) {
  return n && n.args ? ` data-seed="${esc(JSON.stringify(n.args))}"` : '';
}

/** Поради, які консоль виконує на місці роботою (`check.fix`), без екрана. */
const FIX_HERE = ['htr.install', 'models.get'];

function renderNext(env) {
  const steps = (env.next || []).filter((n) => (n.level || 'note') !== 'agent');
  const notes = [];
  if (!steps.length) return { rows: '', notes };
  const here = (location.hash || '').slice(1);
  const rows = steps.map((n) => {
    const scr = screenOfOp(n.op);
    // 🔴 «Зібрати реєстр» уже стоїть кнопкою «Оновити» у смузі «Реєстр
    // відстав». Порада малювалась поруч переходом «Нові теки →» з підписом
    // «зібрати реєстр справ» — і нічого не збирала: на порожньому просторі
    // людина бачила три кнопки однієї дії (прохід новачка 23.10.2026).
    if (n.op === 'cases.build' && env.stale && env.stale.is) return '';
    // ⚠ Порада «йди туди, де ти вже є» не показується зовсім. Кнопка нікуди не
    // веде, а сам текст без неї стає порожньою смугою серед справжніх
    // застережень — тобто відбирає увагу рівно в тих, які щось означають.
    // Засіб, про який вона каже, і так на цьому екрані.
    if (scr && scr === here) return '';
    // Рушії й моделі ставляться з консолі на місці (`check.fix` на Огляді):
    // кнопка поруч із відмовою, а не команда терміналу в примітках.
    if (!scr && FIX_HERE.includes(n.op)) {
      return `<div class="warn next"><span><button data-act="check.fix" data-arg="${esc(n.op)}">`
        + `${esc(t(`fix.${n.op}`))}</button></span> <span>${esc(srv(n.why))}</span></div>`;
    }
    // Порада без екрана — команда терміналу: людині з консолі її нема куди
    // натиснути, тож вона йде в примітки, а не окремою смугою.
    if (!scr) {
      notes.push(`<span class="mono">${esc(n.op)}</span> — ${esc(srv(n.why))}`);
      return '';
    }
    return `<div class="warn next"><button data-act="next" data-arg="${esc(n.op)}"${seedAttr(n)}>`
      + `${esc(t(`nav.${scr}`))} ${DALI}</button> <span>${esc(srv(n.why))}</span></div>`;
  });
  return { rows: rows.join(''), notes };
}

/**
 * Покриття конверта — ДЕ саме шукали і якого воно зрізу.
 *
 * 🔴 Друга половина правила «нуль мусить щось означати». Перша — відмова
 * джерела, яке шукати не може; ця — про джерела, які змогли: порожня видача без
 * переліку переглянутого не відрізняється на екрані від «ніде не шукали», а
 * коштує ця плутанина напряму пошуку, закритого назавжди.
 */
function renderCoverage(env) {
  const cov = env.coverage || [];
  if (!cov.length) return '';
  const bits = cov.map((c) => {
    const taken = c.taken ? `, зріз ${esc(c.taken)}` : '';
    const scope = c.scope ? ` — ${esc(c.scope)}` : '';
    return `${esc(c.source)}${taken}${scope}`;
  });
  return `<p class="muted cov">${ic('search', 'ic-sm')} ${t('cov.searched')}: ${bits.join('; ')}</p>`;
}

/**
 * Замінити вміст екрана.
 *
 * ⚠ Через `swapHtml`, а не присвоєнням `innerHTML`: голе присвоєння схлопує
 * контейнер у нульову висоту на один кадр, і сторінка під ним підстрибує —
 * найпомітніше на довгих таблицях, де око вже стоїть на потрібному рядку.
 * `keepScroll: false` тут навмисно: зміна екрана мусить починатись згори.
 */
/** Скільки разів малювали екран: перехід дивиться, чи новий екран уже щось показав. */
let PAINTS = 0;
export const paints = () => PAINTS;
/** `keep` — та сама сторінка, свіжіші дані: прокрутка лишається, де була. */
function setView(html, keep = false) { PAINTS += 1; swapHtml(el(VIEW_ID), html, { keepScroll: !!keep }); }

/**
 * Куди малює `setView`: екран (`view`) чи тіло вікна (`dlg-body`).
 *
 * Екран, відкритий у вікні (опис справи, новий проєкт, налаштування), лишається
 * тим самим модулем, що й був: він кличе `setView`, а вміст лягає у вікно.
 * Другої копії форми під вікно немає — дві розходилися б тихо.
 */
let VIEW_ID = 'view';
const setViewTarget = (id) => { VIEW_ID = id || 'view'; };

/**
 * Стан завантаження.
 *
 * 🔴 Скелетон, а не рядок «завантаження…»: текстова заглушка має іншу висоту за
 * дані, тож у момент їх приходу вміст стрибає. Скелетон тримає приблизно ту
 * саму висоту, і сторінка лишається на місці.
 */
function busy(rows = 8) {
  setView(`<table><tbody>${skelRows(rows, 4)}</tbody></table>`);
}

function failure(env) {
  // 🔴 Разом із застереженнями й порадою «далі». Відмова часто несе саме той
  // знаменник, без якого її текст читається як «нічого немає» замість «ми не
  // дивились», а `next` називає єдину дію, якою це лагодиться. Доти обидва
  // поля мовчки викидались — тобто половина відповіді не доїжджала до людини
  // рівно тоді, коли вона найпотрібніша.
  // ⚠ Саме `renderWarnings`, і без окремого `renderNext`: перший уже
  // завершується другим (див. його кінець). Дві виклики поспіль малювали б
  // кнопку «→ далі» ДВІЧІ на кожній відмові, що несе пораду.
  setView(`<div class="warn err">${t('common.error')}: ${humanError(env.error, env.raw)}</div>`
    + renderWarnings(env));
}

/**
 * Відмова людською мовою: відомі випадки — реченням зі словника, а сирий
 * текст (виняток, шлях, прапорці терміналу) — згорнутим під ним.
 *
 * 🔴 «text.crop: FileNotFoundError: T:\…	ext_store.sqlite» людина не
 * розшифрує, а саме так відмовляє кроп справи без прочитаного. Слова
 * причини лишаються доступні — для агента й для звіту про ваду.
 */
const KNOWN_ERRORS = [
  [/text_store\.sqlite|no such table|прочитаного .* немає/i, 'err.no_text'],
  [/FileNotFoundError|No such file/i, 'err.no_file'],
  [/Extra inputs are not permitted|validation error/i, 'err.schema'],
  [/^refused:|вкажіть письмо/i, 'err.cloud_refused'],
];

function humanError(said, raw = said) {
  const text = String(said || '?');
  const hit = KNOWN_ERRORS.find(([re]) => re.test(String(raw || '')));
  if (!hit) return esc(srv(text));
  return `${esc(t(hit[1]))}<details class="raw"><summary>${esc(t('err.details'))}</summary>`
    + `<pre>${esc(text)}</pre></details>`;
}

/**
 * Помилка В межах екрана — у власну коробку, а не через `setView`.
 *
 * 🔴 `failure()` замінює весь `main#view`, тобто зносить форму разом із
 * набраним текстом. А половина відмов тут — рівня описки («немає прогону
 * «X»», «не розпізнана шифра», «по справі ще нічого не занесено»): саме після
 * них форма й потрібна, а замість неї лишався один рядок помилки й похід у
 * вкладку заново. Зразок правильної поведінки в файлі вже був — `case.save`.
 */
function boxError(id, env) {
  const box = el(id);
  if (!box) return failure(env);   // немає куди покласти — краще екраном
  // 🔴 Те саме, що у `failure`, і з тієї самої причини. Цим шляхом ідуть
  // відмови десяти екранів («Рід», «Читання», «Пошук», «Каталоги», «Око»,
  // «Вивантаження», «Налаштування»), і на жодному з них порада конверта «→
  // далі» не показувалась ЖОДНОГО разу: `next` малюється лише в успішній
  // гілці. Тобто система знала наступний крок і мовчала саме там, де людина
  // стоїть перед стіною.
  box.innerHTML = `<div class="warn err">${humanError(env.error, env.raw)}</div>`
    + renderWarnings(env);
  return undefined;
}

/**
 * Підписи клітинок для карток на телефоні: заголовок колонки → `data-l`.
 *
 * Таблиця з класом `tbl-cards` на вузькому екрані стає картками (`app.css`), і
 * кожне поле мусить мати підпис. Береться з `<thead>`, щоб не дублювати назви
 * колонок у кожному рядку кожного екрана; явний `data-l` лишається.
 */
function labelCells(root) {
  if (!root || !root.querySelectorAll) return;
  for (const tbl of root.querySelectorAll('table.tbl-cards')) {
    const heads = [...tbl.querySelectorAll('thead th')].map((th) => (th.textContent || '').trim());
    for (const tr of tbl.querySelectorAll('tbody tr')) {
      [...tr.children].forEach((td, i) => {
        if (heads[i] && td.dataset && !td.dataset.l) td.dataset.l = heads[i];
      });
    }
  }
}

/** Заблокувати кнопки форми на час запиту; повертає, як розблокувати. */
function busyForm(form) {
  const btns = form && form.tagName === 'FORM'
    ? [...form.querySelectorAll('button')].filter((b) => !b.disabled) : [];
  btns.forEach((b) => { b.disabled = true; });
  return () => btns.forEach((b) => { b.disabled = false; });
}

/**
 * 🦦 Маскот — пози й розміри, як на порталі.
 *
 * 🔴 Пози описують ПРОЦЕС, а не ВИСНОВОК: вітає, шукає, чекає, що дадуть. Пози
 * «нічого не знайшов» тут немає й бути не може — картинка, яка каже «немає»,
 * бреше саме там, де хибне «немає» закриває напрям пошуку назавжди. Тому
 * маскот не стоїть на видачі пошуку взагалі, і на нульовій теж.
 *
 * Перелік закритий: невідома поза не малюється, а не падає на биту картинку.
 * Розміри — справжні пропорції файлів, щоб верстка не стрибала, поки картинка
 * їде.
 */
const MASKOT = {
  vitaie: [420, 508], lupa: [560, 647], pratsiuie: [420, 394],
  mapa: [420, 445], kliuch: [420, 420], 'z-doslidnytseiu': [480, 480],
  // Оновлення й сповіщення (23.10.2026): вийшла версія, ставиться, чекає,
  // оновлено, дзвонить, пошта — теж процеси й стани, не висновки.
  vyishlo: [420, 377], onovliuie: [420, 326], chekaie: [420, 379],
  onovleno: [420, 356], dzvonyt: [420, 316], poshta: [420, 360],
};

function maskot(pose, width = 150, cls = '') {
  const wh = MASKOT[pose];
  if (!wh) return '';
  const h = Math.round((width * wh[1]) / wh[0]);
  return `<img class="maskot${cls ? ` ${cls}` : ''}" src="/ui/img/maskot-${pose}.webp"`
    + ` alt="" width="${width}" height="${h}" loading="lazy" decoding="async">`;
}

/**
 * 🎒 Мініатюри речей маскота — мальовані в його манері (сумка, лупа, перо,
 * в'язка справ, печатка, скриня…), квадрат 320 px з прозорим тлом.
 * 🔴 Мальовані, а не 3D-рендер: глянцевий перший набір дослідник замінив
 * (23.10.2026, «Я не хочу 3Д»).
 *
 * Стоять там, де є місце й де без них були б «сухі букви»: картки «Головного»
 * на Огляді, показники роду, порожні стани. 🔴 Порожній стан — це СТАН
 * («нічого не виконується», «усе віддано»), а не висновок пошуку: на видачі
 * пошуку й «нічого не знайдено» мініатюри немає з тієї ж причини, що й
 * маскота (див. `MASKOT`). Перелік закритий: невідома назва не малюється.
 */
const MINI = ['sumka', 'lupa', 'pero', 'viazka', 'teka', 'derevo', 'pechatka', 'mapa',
  'hodynnyk', 'shukhliada', 'zshyvok', 'skrynia',
  // друга дюжина (23.10.2026): повітряна куля — Хмара, лоток — Черга, книга —
  // прочитане, коробка — каталоги й описи, сито — розбір, ключ — налаштування,
  // картки — канон і Супряга, хата — сайт родини, сувій — звіти, листи з пером —
  // експорт, колба — Лабораторія.
  'povitrulia', 'lotok', 'knyha', 'arkhiv', 'syto', 'kliuch', 'kartky', 'hata', 'sviy', 'lysty', 'kolba',
  // про запас і для дзвіночка: ліхтар — «новин немає», телескоп — нова версія.
  'globus', 'teleskop', 'fotos', 'lihtar', 'pazl', 'chashka'];

function mini(name, size = 48, cls = '') {
  if (!MINI.includes(name)) return '';
  return `<img class="mini${cls ? ` ${cls}` : ''}" src="/ui/img/mini-${name}.webp"`
    + ` alt="" width="${size}" height="${size}" loading="lazy" decoding="async">`;
}

/** Вступ екрана з мініатюрою ліворуч — там, де під заголовком лише речення. */
function leadMini(name, html) {
  return `<div class="lead-mini">${mini(name, 56)}<p class="muted">${html}</p></div>`;
}

/** Порожній стан із мініатюрою: річ, а під нею — що це означає й що робити. */
function emptyMini(name, html) {
  return `<div class="empty-mini">${mini(name, 72)}<div class="muted">${html}</div></div>`;
}

/**
 * Поле форми з підписом НАД ним; `cls` — ширина («narrow» для років).
 *
 * 🔴 Підписом поля не може бути підказка в ньому: вона зникає, щойно поле
 * заповнене, і в заповненій формі не видно, що де (холодний прохід
 * 07.10.2026: «1854» і «1854» без «від» і «до»).
 */
function fld(label, control, cls = '') {
  return `<label class="fld${cls ? ` ${cls}` : ''}"><span class="fld-l">${esc(label)}</span>${control}</label>`;
}

export { mini, emptyMini, leadMini };
export { esc, safeHref, el, renderWarnings, renderCoverage, setView, setViewTarget, busy, fld,
  splitWarnings, notesBlock, hasAlerts, seedAttr,
  failure, boxError, busyForm, alive, maskot, MASKOT, humanError, labelCells };
