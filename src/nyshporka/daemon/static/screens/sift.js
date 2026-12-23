/** 🔬 Розбір знахідок. */

import { t, LANG } from '../core/strings.js';
import { TOKEN, callOp, SEQ } from '../core/net.js';
import { esc, el, setView, busy, failure, boxError, busyForm,
  renderWarnings, renderCoverage, curGen, alive, maskot, mini } from '../core/view.js';
import { SCREENS, ACTIONS, KEYS } from '../core/registry.js';
import { SECTIONS, NAV_LABEL, show, renderNav,
  refreshJobs } from '../core/nav.js';
import { ST } from '../core/state.js';
import { ic, eng } from '/ui/icons.js';
import { swapHtml, skelRows, skelCards } from '/ui/dom.js';
import { attachCombobox } from '/ui/combobox.js';
import { lightbox } from '/ui/lightbox.js';
import { loadPageFull, readerLabels } from '../core/pageload.js';
import { openEvidence } from './evidence.js';




/**
 * 🔬 Розбір знахідок — те місце, де машина віддає рішення людині.
 *
 * Пошук подає рядки, схожі на запит; чи це справді шукане прізвище, видно лише
 * на самому знімку. Тому картка несе вирізку, а не самий декод: рушій калічить
 * середину слова, і текст, у якому «не той корінь», може бути рівно тим
 * прізвищем, по яке пошук і кликали.
 *
 * 🔴 Два правила стоять НА екрані, а не в документації, бо порушують їх саме
 * тут: вирішує око, і відсівати за коренем не можна.
 */
// Сам стан розбору живе в `core/state.js`: його заповнює пошук, а читає цей
// екран, тож він не належить жодному з двох.

SCREENS.sift = async () => {
  const gen = curGen();
  if (!ST.sift.hits.length) {
    // Нема чого розбирати — це «ще не передали», а не «нічого не знайшлось»:
    // сюди потрапляють до пошуку. Тому маскот із мапою — куди йти далі.
    setView(`
      <div class="porozhno">${maskot('mapa', 130)}<p>${t('sift.empty')}</p>
        <button type="submit" data-act="nav" data-arg="search">${t('nav.search')}</button></div>`);
    return;
  }
  siftDraw();
  if (!alive(gen)) return;
  await siftLoadCrop();
};

/**
 * Канали, якими знахідки прийшли в розбір.
 *
 * 🔴 `text.find` зливає в один список три канали: прізвище, імена роду поруч і
 * ознаки родини в одному записі. Доти картка цього не казала, і рядок без
 * прізвища, що прийшов за іменами, виглядав як хибна знахідка прізвища: збіг
 * якоря нормалізований, тож буквальної підсвітки в рядку немає (відгук
 * порталу №35, 04.12.2026). Хіти інших входів (`search.run`, гіпотеза) каналу
 * не несуть — тоді картка така, як була, без плашки й без фільтра.
 */
const CHANNELS = ['surname', 'anchor', 'record'];

function siftCounts() {
  const n = {};
  for (const h of ST.sift.all || ST.sift.hits) {
    if (h.channel) n[h.channel] = (n[h.channel] || 0) + 1;
  }
  return n;
}

/** Що саме збіглося: написання прізвища, ім'я з по батькові чи ознаки запису. */
function siftTerms(h) {
  if (h.channel === 'record') {
    const same = (h.marks || []).filter((m) => m.line_no === h.line_no);
    return (same.length ? same : h.marks || []).map((m) => m.token || m.term).filter(Boolean);
  }
  return h.matched ? [h.matched] : [];
}

function siftWhy(h) {
  const ch = h.channel;
  if (!CHANNELS.includes(ch)) return '';
  const terms = ch === 'record'
    ? (h.marks || []).map((m) => m.term).filter(Boolean).join(' · ')
    : (h.matched || '');
  const kind = ch === 'surname' && h.match ? ` (${esc(t(`search.match.${h.match}`))})` : '';
  const why = ch === 'surname'
    ? (h.match ? t(`search.match.${h.match}.why`) : '')
    : t(`search.${ch}.why`);
  return `<p title="${esc(why)}">${t('sift.via')}: <b>${esc(t(`sift.ch.${ch}`))}</b>${
    terms ? ` · ${t('sift.matched')}: «${esc(terms)}»${kind}` : ''}</p>`;
}

function siftDraw() {
  const h = ST.sift.hits[ST.sift.i] || {};
  const counts = siftCounts();
  const several = Object.keys(counts).length > 1;
  const split = several
    ? CHANNELS.filter((c) => counts[c]).map((c) => `${t(`sift.ch.${c}`)} ${counts[c]}`).join(' · ')
    : '';
  const only = several && counts.surname
    ? `<button class="ghost" data-act="sift.only">${
      ST.sift.only ? t('sift.all') : t('sift.only')}</button>`
    : '';
  // Бал прізвища й записів — різні шкали (0–100 проти ваги ознак), а в якорів
  // його немає зовсім: показуємо лише бал прізвища, порожнього «бал» не буває.
  const score = h.score !== undefined && h.score !== null && h.score !== ''
    && h.channel !== 'record' && h.channel !== 'anchor'
    ? ` · ${t('sift.score')} ${esc(h.score)}` : '';
  // 🔴 Бейдж робиться з `engine_id` (ідентичність моделі: Писар · Дяк ·
  // Скриба), а не з `engine` (вид рушія: kraken · parseq). Доти тут стояв
  // вид — а таблиця бейджів ключована ідентичністю, тож збігу не було ніколи
  // й бейдж не з'являвся жодного разу. `<use>` на неіснуючий символ мовчить,
  // тому вада виглядала як «тут просто нічого не показують».
  const badge = h.engine_id ? eng(h.engine_id, true, LANG, t(`engine.${h.engine_id}.role`)) : '';
  const pos = t('sift.togo').replace('{i}', ST.sift.i + 1).replace('{n}', ST.sift.hits.length);
  // Збіг підсвічується в рядку, але не вирізається з нього: сусідні слова —
  // це роль і відмінок, тобто половина того, за чим упізнають запис.
  // Якоря нормалізовані, тож буквально вони в рядку не трапляються — тоді
  // рядок без підсвітки, а причину каже плашка над ним.
  let lit = esc(h.line || '');
  for (const term of siftTerms(h)) {
    const e = esc(term);
    if (e && lit.includes(e)) lit = lit.replace(e, `<mark>${e}</mark>`);
  }
  setView(`
    <div class="row view-nav">
      <button data-act="sift.step" data-arg="-1"${ST.sift.i ? '' : ' disabled'}>
        ${ic('arrow-left', 'ic-sm')} ${t('sift.prev')}</button>
      <span class="muted">${esc(pos)}</span>
      <button data-act="sift.step" data-arg="1"${
        ST.sift.i + 1 < ST.sift.hits.length ? '' : ' disabled'}>${t('sift.next')}</button>
      ${split ? `<span class="muted" id="sift-split">${esc(split)}</span>` : ''}
      ${only}
    </div>
    <div class="warn empty-mini">${mini('syto', 48)}<div>${t('sift.rule')}</div></div>
    <p class="mono">${esc(h.shifra || h.case_key || h.name || '')} · ${t('common.page')} ${esc(h.page || '')}
       · ${badge}${score}</p>
    <div id="sift-why">${siftWhy(h)}</div>
    <div id="sift-crop"><p class="muted">${t('sift.crop.load')}…</p></div>
    <p class="mono">${lit}</p>
    <div id="sift-ctx"></div>
    <p class="muted">${ic('alert', 'ic-sm')} ${t('sift.stem')}</p>
    <div class="row">
      <button data-act="sift.full" title="${esc(t('view.page.why'))}">
        ${ic('expand', 'ic-sm')} ${t('view.page')}</button>
      <button data-act="sift.view">${ic('eye', 'ic-sm')} ${t('sift.view')}</button>
      <button data-act="sift.note">${ic('pencil-line', 'ic-sm')} ${t('sift.note')}</button>
      <button data-act="sift.canon" title="${esc(t('sift.canon.why'))}">${t('sift.canon')}</button>
    </div>
    <div class="row" id="sift-verdict">
      ${['other-surname', 'noise', 'unreadable'].map((v) => `<button class="ghost"
        data-act="sift.verdict" data-arg="${v}">${t(`sift.v.${v}`)}</button>`).join('')}
      ${h.verdict ? `<span class="muted">${esc(t('sift.v.done').replace('{v}', t(`sift.v.${h.verdict}`)))}</span>` : ''}
    </div>
    <p class="dim">${t('sift.keys')}</p>`);
}

/**
 * Вирізка поточного рядка. Окремим кроком: сторінка коштує ~1.1 МБ, рядок 15 КБ.
 *
 * 🔴 Лічильник обов'язковий. Кожен крок гортача шле два запити (нарізка
 * зображення на сервері й текст сторінки), і порядок відповідей не
 * гарантований: на утриманій «→» (автоповтор ~30/с) контекст від хіта N−1
 * лягав під вирізку хіта N. Це не косметика — саме за сусідніми рядками
 * виносять вердикт «наш / не наш», і вони мовчки належали чужому запису.
 */
let _siftSeq = 0;

async function siftLoadCrop() {
  const seq = ++_siftSeq;
  const h = ST.sift.hits[ST.sift.i] || {};
  if (!el('sift-crop') || !h.name) return;
  const env = await callOp('page.view', {
    run: h.name, page: h.page, line: h.line_index, region: 'line',
  });
  // Вузли резолвимо після кожного await і лише коли крок ще актуальний:
  // захоплений до await `box` — вже від'єднаний, і запис у нього не видно.
  if (seq !== _siftSeq) return;
  const box = el('sift-crop');
  if (!box) return;
  if (!env.ok || !(env.data || {}).image) {
    box.innerHTML = `<p class="muted">${t('sift.crop.fail')}</p>`;
    return;
  }
  box.innerHTML = `<img src="${esc(env.data.image)}" alt="${esc(t('sift.crop'))}"
    style="max-width:100%;background:var(--paper);border:1px solid var(--paper-edge);
           border-radius:var(--r-m)">`;
  siftCtx(h);
}

/**
 * Сусідні рядки й читання другого голосу — З того самого конверта.
 *
 * 🔴 Доти тут стояв другий запит (`page.text` на всю сторінку) заради ±1
 * рядка, які пошук уже приніс: `search.run` має поле `context` і повертає
 * вікно на кожен хіт, а разом із ним — прочитання того самого рядка другим
 * рушієм. Фронт просто не просив контексту, тож платив зайвим читанням
 * сторінки на кожен крок гортання й будував вікно сам — ±1 рядок замість
 * розсувного, який пропускає огризки («на», «и», «3») і шукає змістовне.
 *
 * 🔴 Другий голос тут не прикраса: збіг двох рушіїв означає надійне читання,
 * а розбіжність саме на прізвищі означає, що ознака в пікселях — і судити має
 * око, а не третій алгоритм.
 */
function siftCtx(h) {
  const cbox = el('sift-ctx');
  if (!cbox) return;
  const ctx = h.context || {};
  const near = [...(ctx.before || []), h.line || '', ...(ctx.after || [])];
  const alt = h.alt
    ? `<p class="muted">${esc(t('sift.alt'))}</p><pre class="alt">${esc(h.alt.line)}</pre>`
    : '';
  cbox.innerHTML = (ctx.before || ctx.after)
    ? `<p class="muted">${t('sift.context')}</p><pre>${near
        .map((l) => esc(l)).join('\n')}</pre>${alt}`
    : alt;
}

Object.assign(ACTIONS, {
  /** Вхід у розбір із видачі пошуку. */
  'sift.open': () => show('sift'),

  /**
   * Лише канал прізвища ↔ усі канали. Людина, що розбирає саме написання
   * прізвища, гортала доти й рядки за іменами та ознаками запису (відгук №35).
   * Стоїмо на тому самому хіті, якщо він лишився в списку.
   */
  'sift.only': async () => {
    const all = ST.sift.all || ST.sift.hits;
    const cur = ST.sift.hits[ST.sift.i];
    ST.sift.all = all;
    ST.sift.only = !ST.sift.only;
    ST.sift.hits = ST.sift.only ? all.filter((h) => h.channel === 'surname') : all;
    ST.sift.i = Math.max(0, ST.sift.hits.indexOf(cur));
    siftDraw();
    await siftLoadCrop();
  },

  'sift.step': async (_ev, elm) => {
    const next = ST.sift.i + Number(elm.dataset.arg || 0);
    if (next < 0 || next >= ST.sift.hits.length) return;
    ST.sift.i = next;
    siftDraw();
    await siftLoadCrop();
  },

  /**
   * Сторінка хіта цілком — НАД розбором, а не замість нього.
   *
   * 🔴 Вирізка показує рядок, але не те, чий це запис: графу, роль, сусідів
   * по формуляру видно лише на цілому аркуші. Доти по нього доводилось іти в
   * гортач прогону, і розбір губив місце у списку знахідок — на сотнях хітів
   * це означало гортати до свого місця наново. Читалка закривається, і
   * людина стоїть на тому самому хіті.
   */
  'sift.full': () => {
    const h = ST.sift.hits[ST.sift.i] || {};
    if (!h.name) return null;
    return lightbox({
      count: 1,
      labels: readerLabels(),
      load: () => loadPageFull(h.name, h.page),
      focus: Number.isInteger(h.line_index) ? h.line_index : null,
    });
  },

  /** У гортач — на ту саму сторінку й той самий рядок. */
  'sift.view': () => {
    const h = ST.sift.hits[ST.sift.i] || {};
    ST.view = { run: h.name, page: h.page, line: h.line_index };
    return show('view');
  },

  /**
   * Наш → у канон: вікно доказу з цим рядком. Кроп ляже в стор, а факт у
   * картку внесе агент за дорученням (консоль канон не править).
   */
  'sift.canon': () => {
    const h = ST.sift.hits[ST.sift.i] || {};
    if (!h.name) return null;
    return openEvidence({ case: h.case_key || h.shifra || h.name, page: h.page,
      line: Number.isInteger(h.line_index) ? h.line_index + 1 : '', text: h.line || '' });
  },

  /**
   * ✋ Відкинути кандидата — вердикт людини в облік сторінок, і далі.
   *
   * 🔴 Доти Розбір умів лише «Наш → у канон», і сотня знахідок гортались без
   * сліду: наступна сесія розбирала б їх наново (прохід новачка 23.10.2026).
   */
  'sift.verdict': async (_ev, elm) => {
    const h = ST.sift.hits[ST.sift.i] || {};
    if (!h.name || !Number.isInteger(h.line_index)) return undefined;
    const v = elm.dataset.arg;
    const env = await callOp('text.verdict', { case: h.case_key || h.shifra || h.name,
      run: h.name, page: h.page, line_no: h.line_index + 1, verdict: v,
      q: ST.sift.q || '', source: 'console' });
    if (!env.ok) { boxError('sift-verdict', env); return undefined; }
    h.verdict = v;
    if (ST.sift.i + 1 < ST.sift.hits.length) {
      ST.sift.i += 1;
      siftDraw();
      await siftLoadCrop();
    } else siftDraw();
    return undefined;
  },

  /** В облік — зі справою й сканом уже підставленими. */
  'sift.note': () => {
    const h = ST.sift.hits[ST.sift.i] || {};
    // 🔴 Ключ справи, а не ім'я теки прогону. Доти, доки хіт ключа не ніс,
    // сюди летіло `h.name` — і облік відповідав нормативною відмовою «не
    // розпізнав справу «sample-315-159»», хоч підставила це значення сама
    // морда. Ланка «Пошук → Розбір → Око» не працювала жодного разу.
    const case_ = h.case_key || h.shifra || '';
    ST.eye = { ...(ST.eye || {}), case: case_, scan: h.page };
    return show('eye');
  },
});

// Гортання знахідок клавішами: розбір — це сотні кроків поспіль, і мишею їх
// не роблять.
Object.assign(KEYS, {
  sift: {
    ArrowRight: () => ACTIONS['sift.step'](null, { dataset: { arg: '1' } }),
    ArrowLeft: () => ACTIONS['sift.step'](null, { dataset: { arg: '-1' } }),
    ' ': () => ACTIONS['sift.step'](null, { dataset: { arg: '1' } }),
    e: () => ACTIONS['sift.view'](),
    f: () => ACTIONS['sift.full'](),
    n: () => ACTIONS['sift.note'](),
    x: () => ACTIONS['sift.verdict'](null, { dataset: { arg: 'noise' } }),
  },
});
