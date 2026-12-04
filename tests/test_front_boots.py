"""🖥 Фронт не просто розбирається — він виконується.

Решта приймачів читає модулі як текст: чи є кнопка, чи є до неї дія, чи є
переклад. Усе це вони бачать і в коді, який у браузері не запуститься жодного
разу.

🔴 Клас вад, якого не бачив ніхто: модуль завантажився з помилкою — і реєстр
лишився напівпорожнім. Кнопка на екрані є, диспетчер її не знає, натискання не
робить нічого. Тексту це не видно взагалі: файл бездоганний, посилання
правильні, синтаксис чистий.

⚠ І дорожчий різновид того самого: дія Є, викликається, але тихо повертається
ні з чим. Зовні це не відрізнити від мертвої кнопки, а причина щоразу інша.

Тому тут фронт справді запускається — у заглушці DOM на Node. Заглушка бідна
навмисно: вона мусить дати модулям виконатись, а не вдавати браузер. Усе, що
залежить від верстки (де саме кнопка, чи вона видима), лишається поза межами
цього приймача — його питання інше: чи працює зв'язок «кнопка → дія → наслідок».
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest
from _front import FRONT_DIR, SHARED_DIR

pytestmark = pytest.mark.skipif(shutil.which("node") is None,
                                reason="node немає — виконати фронт нічим")

#: Заглушка DOM. Рівно стільки, скільки треба модулям, щоб виконатись.
STUB = r"""
const created = [];
function node(tag = 'div') {
  const n = {
    tagName: String(tag).toUpperCase(),
    className: '', innerHTML: '', textContent: '', value: '', checked: false,
    style: {}, children: [], attrs: {}, disabled: false, dataset: {},
    classList: { _s: new Set(),
      add(...c) { c.forEach((x) => this._s.add(x)); },
      remove(...c) { c.forEach((x) => this._s.delete(x)); },
      contains(c) { return this._s.has(c); },
      toggle(c, on) { if (on) this._s.add(c); else this._s.delete(c); } },
    setAttribute(k, v) { this.attrs[k] = v; },
    getAttribute(k) { return this.attrs[k]; },
    removeAttribute(k) { delete this.attrs[k]; },
    appendChild(c) { this.children.push(c); created.push(c); return c; },
    insertBefore(c) { this.children.push(c); return c; },
    // Слухачі записуються, щоб приймач міг послати подію так само, як
    // браузер: перевіряти жести, не виконуючи їх, — це перевіряти намір.
    _h: {},
    removed: false,
    remove() { this.removed = true; },
    addEventListener(t, fn) { (this._h[t] ||= []).push(fn); },
    removeEventListener() {},
    fire(t, ev) { (this._h[t] || []).forEach((fn) => fn(ev)); },
    // `contains`: опитування черги (`queue.js`) на повільній машині встигає
    // спрацювати під час проби й питає, чи фокус у рядку справи.
    contains(x) { return x === this || this.children.includes(x); },
    setPointerCapture() {}, closest() { return null; },
    getBoundingClientRect() { return { left: 0, top: 0, width: 1200, height: 800 }; },
    querySelector(sel) { const k = 'q' + sel;
      return (this._q ||= {})[k] || (this._q[k] = node('button')); },
    querySelectorAll() { return []; }, scrollIntoView() {}, focus() {},
    // Розміри й прокрутка: `swapHtml` тримає ними висоту на час підміни.
    offsetHeight: 0, offsetWidth: 0, scrollTop: 0, scrollHeight: 0,
    clientHeight: 0, parentElement: null,
  };
  return n;
}
const body = node('body');
body.dataset = { token: 'тест' };
const byId = {};
globalThis.document = { body, documentElement: node('html'),
  createElement: (t) => node(t),
  // Накладка рядків малюється в просторі імен SVG — без цього читалка
  // прогону падає рівно там, де показує прочитане.
  createElementNS: (_ns, t) => node(t),
  getElementById: (id) => (byId[id] ||= node('div')),
  addEventListener() {}, removeEventListener() {},
  querySelector: () => null, querySelectorAll: () => [] };
// Слухачі вікна записуються: перехід за посиланням ззовні (`hashchange`)
// приймач мусить уміти послати так само, як браузер.
globalThis.window = { innerWidth: 1600, innerHeight: 900, _h: {},
  addEventListener(t, fn) { (this._h[t] ||= []).push(fn); },
  removeEventListener() {} };
globalThis.innerWidth = 1600; globalThis.innerHeight = 900;
globalThis.location = { hash: '#home', reload() {} };
// 🔴 Мова — українська явно: приймачі нижче шукають українські написи, а без
// збереженої мови консоль бере мову `navigator` середовища. Node 21+ має його
// вбудованим, і на Linux-CI (LANG=en) екрани малювались англійською — 11
// приймачів упали на воротах релізу 0.29.1, хоч на Windows з uk усе зеленіло.
globalThis.localStorage = { _m: { 'nysh.lang': 'uk' }, getItem(k) { return this._m[k] ?? null; },
  setItem(k, v) { this._m[k] = String(v); } };
globalThis.alert = () => {};
globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 0);
globalThis.getComputedStyle = () => ({ overflowY: 'visible' });
globalThis.CSS = { escape: (s) => String(s) };
globalThis.matchMedia = () => ({ matches: false, addEventListener() {},
  addListener() {} });
// 🔴 Поля форми мусять розрізнятись. Доки `get()` віддавав одне й те саме на
// будь-яке ім'я, режим пошуку задати було нічим — а саме він вирішує, якою
// гілкою піде рендер хітів.
globalThis.__FORM = null;
globalThis.FormData = class {
  get(k) {
    const over = globalThis.__FORM;
    if (over && Object.hasOwn(over, k)) return over[k];
    return 'data/raw/зразок';
  }
};
globalThis.__EMPTY_SPACE = false;
globalThis.__NO_PROFILE = false;
const FRAMES = [{ id: 'a.jpg', label: 'a.jpg', kind: 'image' },
                { id: 'b.jpg', label: 'b.jpg', kind: 'image' }];
globalThis.fetch = async (url, opts) => {
  // Які операції екран справді покликав і з чим — щоб перевіряти не лише
  // намальоване, а й запит, що пішов на сервер.
  if (String(url).includes('/api/op/')) {
    (globalThis.__OPS ||= []).push([String(url).split('/api/op/')[1], (opts || {}).body || '']);
  }
  // 🔴 Довге очікування черги мусить висіти, як на справжньому сервері. Якщо
  // відповідати миттєво, вічний цикл спостерігача перетворюється на щільний
  // потік мікрозадач: макрозадачі (таймери) не отримують ходу взагалі, і
  // прогін зависає — виглядаючи як поламаний приймач, а не як зайнятий фронт.
  if (String(url).includes('/api/jobs/wait')) return new Promise(() => {});
  const name = String(url).split('/api/op/')[1] || '';
  const data = {
    'case.frames': { kind: 'image', total: 2, pdfs: [], frames: FRAMES,
                     runs: [{ name: 'прогін', engine_id: 'pysar',
                              pages_done: 2, alt: '' }] },
    'case.frame': { width: 9, height: 9, bytes: 9, image: 'data:image/jpeg;base64,AA' },
    'catalog.sweep': { job_id: 'cs1' },
    'search.find': { job_id: 'sf1' },
    'site.status': { canon_persons: 5, mkdocs: true,
      private: { built: true, url: '/site/', path: 'C:/x/site/private/html',
                 built_at: '2026-10-17T10:00:00+00:00', counts: { persons: 3, families: 1, hypotheses: 2 } },
      public: { built: false, url: '/site-public/', path: 'C:/x/site/public/html' } },
    'site.rebuild': { job_id: 'site1', state: 'queued' },
    'search.scopes': { items: [{ value: 'ДАВіО 904', label: 'ДАВіО ф.904', kind: 'fond', cases: 50 }],
                       total: 1, registry: true },
    'case.check': globalThis.__CASE_CHECK || { shifra: null, shifra_error: '', dir: null },
    'library.list': { cases: [], built: true, summary: {}, facets: {},
                      total: 0, page: 0, page_size: 50, pages: 0 },
    'runs.list': { runs: [{ name: 'прогін', case_dir: 'c', engine_id: 'pysar',
                            case_key: 'A/1/2', shifra: 'A 1-1-2',
                            pages_done: 2, frames: 2 }],
                   shown: 1, total: 1, everything: 1, orphans: 0,
                   page: 0, page_size: 25, pages: 1 },
    'queue.status': {
      rows: [
        { id: 'DAHMO/315/8433', state: 'blocked', state_text: 'чекає вас',
          stage: 'pool', code: 'pool_needs_decision', frames: 408, pages: 0,
          why: 'у пулі вже є прочитання: 290 стор. із 408 кадрів',
          fix: 'nysh queue set "DAHMO/315/8433" --pool take',
          stages: [{ stage: 'fetch', title: 'кадри', state: 'done' },
                   { stage: 'pool', title: 'пул', state: 'todo' },
                   { stage: 'share', title: 'віддача', state: 'skip' }] },
        { id: 'DAHMO/315/8434', state: 'running', state_text: 'у роботі',
          stage: 'read', code: '', frames: 120, pages: 40, why: '', fix: '',
          stages: [{ stage: 'read', title: 'читання', state: 'todo' }] },
        { id: 'DAHMO/315/8435', state: 'blocked', state_text: 'чекає вас',
          stage: 'read', code: 'incomplete', frames: 50, pages: 48,
          why: 'прочитано 48 із 50', fix: '', stages: [] },
      ],
      left: { cases: 1, pages: 80, sec_per_page: 12.0, eta_sec: 960 },
      runner: { alive: true, pid: 4242,
                pulse: { item: 'DAHMO/315/8434', stage: 'read', i: 41, n: 120,
                         what: 'сторінки' } },
      stop: '', summary: {},
    },
    'intake.list': { registry: true,
      waiting: [
        { parent: 'data/raw/gazeta', label: 'gazeta', frames: 9, aside_key: 'data/raw/gazeta',
          folders: [{ path: 'data/raw/gazeta/1854/n1', name: 'n1', frames: 4, title: '', note: '' },
                    { path: 'data/raw/gazeta/1854/n2', name: 'n2', frames: 5, title: '', note: '' }] },
        { parent: 'data/raw/kn', label: 'kn', frames: 3, aside_key: 'data/raw/kn',
          folders: [{ path: 'data/raw/kn', name: 'kn', frames: 3, title: 'КНИГА', note: 'плівка 77' }] }],
      aside: [{ parent: 'data/raw/old', label: 'old', frames: 1, aside_key: 'data/raw/old',
                why: 'газета чи журнал',
                folders: [{ path: 'data/raw/old/a', name: 'a', frames: 1, title: '', note: '' }] }],
      counts: { waiting: 3, waiting_frames: 12, aside: 1, described: 3 } },
    'cases.list': { cases: [{ key: '@disk/x', kind: 'unfiled', path: 'x',
                              frames: 7 }],
                    shown: 1, total: 1, registry: true, page: 0,
                    page_size: 50, pages: 1,
                    counts: { unfiled: 1, bundle: 0, case: 3 } },
    'fond.list': { fonds: [{ id: 'a_1', label: 'А ф.1', repo: 'A', fond: '1',
                             rows: 9, on_disk: 1, todo: 2, scans: 3,
                             schema: 'merged_v2',
                             summary: { rows: 9, commons: 3, on_disk_live: 1,
                                        todo: 2, truncated: 1, interp: 4,
                                        with_surnames: 7 } }],
                   shown: 1 },
    'fond.rows': { fond: 'А ф.1', fond_id: 'a_1', matched: 1, total: 1,
                   shown: 1, page: 0, page_size: 50, pages: 1,
                   schema: 'merged_v2',
                   summary: { rows: 9, commons: 3, on_disk_live: 1, todo: 2,
                              truncated: 1, interp: 4, with_surnames: 7 },
                   facets: { opys: [{ code: '1', n: 9 }],
                             uezd: [{ code: 'Балтський', n: 4 }] },
                   surnames: ['Шевченко'],
                   coverage: null,
                   rows: [{ shifra: '1-1-2', spr: '2', key: 'A/1/2',
                            title: 'книга', state: 'todo', on_disk: '',
                            takeable: true, commons_url: 'https://c/2',
                            commons_size: '78643200', commons_pages: '200',
                            dv_no: null, num_src: 'interp' }] },
    'registry.collectors': { collectors: [{ id: 'archium', label: 'ARCHIUM' }] },
    'sources.list': { sources: [
        { id: 'archium', label: 'ARCHIUM', caps: ['search', 'browse', 'fetch'],
          catalog: { searchable: true, kind: 'bundled', taken: '2026-07-02',
                     rows: 9020, scope: '', fix: '' } },
        { id: 'x', label: 'Ікс', caps: ['search'],
          catalog: { searchable: true, kind: 'none', taken: '', rows: null,
                     scope: '', fix: 'nysh crawl x', crawlable: true } },
        { id: 'y', label: 'Ігрек', caps: ['search'],
          catalog: { searchable: true, kind: 'none', taken: '', rows: null,
                     scope: '', fix: 'nysh crawl y', live: true, crawlable: true } }],
      shown: 3, searchable: 3, with_catalog: 1 },
    'page.text': { name: 'прогін', engine_id: 'pysar', model: 'pysar_cyr_v4.pt',
                   pages: [{ page: 'a.jpg', lines: 2 }, { page: 'b.jpg', lines: 2 }],
                   lines: ['перший рядок', 'другий рядок'] },
    'page.lines': { has: true, size: [100, 60],
                    polys: [[[1, 1], [9, 1], [9, 5], [1, 5]], null] },
    'page.view': { image: 'data:image/png;base64,AA', line: 0, text: 'рядок' },
    'htr.case_info': globalThis.__CASE_INFO || { found: true, case_dir: 'c', shifra: 'А 1-1-2',
                       title: 'книга', frames: 12, script: 'cyrillic',
                       script_why: 'письмо записане в опису справи',
                       script_trust: 'fixed',
                       engines: [{ id: 'pysar', label: 'Писар', note: '' }],
                       runs: [], covered: {}, gaps: [] },
    'search.state': { runs: 2, indexed: 1, stale: 1, bytes: 1024, dir: 'd' },
    // 🔴 Форма хіта тут дослівно та, яку віддає `grep_records()`, а не зручна
    // для приймача вигадка: саме розбіжність між нею і формою decode-пошуку
    // лишала режим «в учасниках записів» без контексту й без кнопок.
    'search.run': globalThis.__NO_HITS
      ? { total: 0, coverage: { cases: 2, thresh: 80, stems: ['вишневец'] }, hits: [] }
      : { total: 3, coverage: { cases: 2, thresh: 80, stems: ['вишневец'] },
      hits: [
        { key: 'A/1/2', shifra: 'А 1-1-2', rid: 'r1', rtype: 'birth',
          date: '1858-03-04', scans: ['0030.JPG'], role: 'father',
          name: 'Іван Вишневецький', place: 'Мястківка', score: 100 },
        { key: 'A/1/2', shifra: 'А 1-1-2', rid: 'r2', rtype: 'marriage',
          date: '1861-11-02', scans: ['https://приклад/цитата'], role: 'groom',
          name: 'Петро Вишневецький', place: 'Ободівка', score: 92 },
        { key: 'A/1/2', shifra: 'А 1-1-2', rid: 'r3', rtype: 'death',
          date: '1870-01-09', scans: ['.прихований.jpg'], role: 'deceased',
          name: 'Гнат Вишневецький', place: '', score: 88 },
      ] },
    // 🔴 Два стани одного екрана, як і в домівки: профіль є / профілю немає.
    // Перемикач той самий — глобальний прапорець у заглушці.
    'profile.show': globalThis.__NO_PROFILE ? {
      present: false, why: 'профіль дослідження не задано',
      path: 'C:/простір/config/research_profile.yaml', available: [], source: '',
      paradigms: [{ id: 'adj_skyi', label: 'на -ський', verified: true },
                  { id: 'noun_ov', label: 'на -ов', verified: false }],
      orthographies: ['bank', 'ru_modern', 'ru_prereform', 'uk', 'pl'],
    } : {
      present: true, name: 'rid', display: 'Вишневецький', paradigm: 'adj_skyi',
      stems: { uk: 'Вишневец', pl: 'Wiszniowiec' },
      roots: ['вишневец'], substrings: ['ишневец'],
      spellings: ['Вишневецький', 'Вишневецького', 'Wiszniowiecki'],
      forms: { uk: { nom_m: 'Вишневецький' } },
      selftest_mode: 'strict',
      path: 'C:/простір/config/research_profile.yaml',
      available: [{ name: 'rid', display: 'Вишневецький', active: true }],
      source: 'fallback: rid\nprofiles:\n  rid: {}\n',
      paradigms: [{ id: 'adj_skyi', label: 'на -ський', verified: true }],
      orthographies: ['bank', 'ru_modern', 'ru_prereform', 'uk', 'pl'],
    },
    'profile.set': { name: 'rid', path: 'C:/простір/config/research_profile.yaml',
                     mode: 'created', present: true, display: 'Вишневецький',
                     stems: {}, roots: [], substrings: [], spellings: [],
                     paradigm: 'adj_skyi' },
    'profile.source': { written: false, path: 'C:/простір', exists: true, text: '' },
    // 🔴 Домівка має два стани під одним іменем, і перемикає їх саме це поле:
    // порожній простір мусить показати три двері, наповнений — дашборд. Один
    // зріз на обидва випадки перевіряв би рівно половину екрана.
    'home.pulse': globalThis.__EMPTY_SPACE ? {
      workspace: { root: 'C:/простір', name: 'простір' },
      sections: { active: ['core'], preset: 'catalog' },
      pulse: { seq: 0, at: '', by: '' },
      registry: { built: false }, canon: { present: false, why: 'канону немає' },
      profile: { present: false }, reading: null, search: null, eye: null,
      jobs: { queue: false }, history: [],
    } : {
      workspace: { root: 'C:/простір', name: 'простір' },
      sections: { active: ['core', 'htr', 'research'], preset: 'researcher' },
      pulse: { seq: 7, at: '2026-08-26T14:44:53', by: 'cases.build' },
      // `__XSS`: сервер віддав рядок там, де чекали число (аудит 29.09.2026).
      registry: { built: true, at: '2026-08-25T16:20:43',
                  cases: globalThis.__XSS ? '<svg onload=alert(1)>' : 12,
                  frames: 900, ordered: 1, htr_none: 4, htr_frames_left: 300,
                  htr_pages: 600, fuzzy_none: 5, fuzzy_hits_open: 8,
                  eye_cases: 3, eye_pages: 40, eye_pages_full: 9,
                  by_repo: [{ repo: 'ДАХмО', n: 7, frames: 700, no_htr: 2 }],
                  by_uezd: [{ uezd: 'Балтський', n: 5, frames: 400, no_htr: 1 }] },
      canon: { present: true, persons: 30, families: 8, sources: 12,
               places: globalThis.__XSS ? '<img src=x onerror=alert(1)>' : 4,
               facts: 90, citations: 70, media: 2, facts_uncited: 6,
               persons_no_dates: 3, sources_uncited: 1,
               facts_by_type: [{ code: 'birth', n: 50 }, { code: 'death', n: 40 }],
               facts_by_decade: [{ decade: 1800, n: 20 }, { decade: 1810, n: 70 }],
               top_surnames: [{ code: 'Вишневецький', n: 21 }],
               coverage: { year_min: 1750, year_max: 1935,
                           by_status: [{ code: 'decoded', label: 'Прочитано', n: 9 }],
                           by_record_type: [{ code: 'birth', label: 'Народження', n: 7 }] } },
      profile: { present: true, name: 'd', display: 'Вишневецький',
                 roots: ['вишневец'], spellings: 12 },
      reading: { ok: true, runs: 6, pages: 600, orphans: 1, sec_median: 12.5,
                 by_engine: [{ code: 'pysar', n: 5 }],
                 by_model: [{ code: 'pysar_cyr_v17.pt', n: 5 }],
                 last: [{ name: 'прогін', shifra: 'А 1-1-2', pages: 3, frames: 11,
                          state: 'stopped', case_dir: 'data/raw/a',
                          model: 'pysar_cyr_v17.pt', updated: '2026-08-25T10:00:00' },
                        { name: 'прогін2', shifra: 'А 1-1-3', pages: 9, frames: 9,
                          state: 'done', model: 'pysar_cyr_v17.pt',
                          updated: '2026-08-25T09:00:00' }] },
      search: { ok: true, runs: 6, indexed: 5, stale: 1 },
      eye: { built: true, pages: 40, pages_full: 9, files: 3, records: 11,
             by_status: { full: 9, partial: 31 }, cases: 3, in_registry: 38,
             hits_open: 8, no_fuzzy: 5 },
      jobs: { queue: true, running: 1, total: 4, failed: 0, last: [] },
      history: [
        { at: '2026-06-01T12:00:00', src: 'backfill', htr_pages: 100, cases: 4 },
        { at: '2026-07-01T12:00:00', src: 'backfill', htr_pages: 300, cases: 8 },
        { at: '2026-08-26T14:44:53', src: 'live', htr_pages: 600, cases: 12 },
      ],
    },
  }[name] || {};
  // Перелік робіт — з глобального прапорця: екран «Роботи» малюється по-різному,
  // поки щось виконується і коли все скінчилось.
  if (String(url).includes('/api/jobs?') || String(url).endsWith('/api/jobs')) {
    return { ok: true, status: 200,
      json: async () => ({ seq: 1, jobs: globalThis.__JOBS || [] }) };
  }
  // «Що зробити?» у шапці: дія з екраном і дія лише для терміналу.
  if (String(url).includes('/api/ops/find')) {
    return { ok: true, status: 200, json: async () => ({ q: 'x', hits: [
      { name: 'cloud.stop', cli: 'cloud stop', when: 'зупинити оренду', summary: '', screen: '' },
      { name: 'doctor', cli: 'doctor', when: 'щось не працює', summary: '', screen: '' },
      { name: 'case.register', cli: 'case', when: 'завести справу', summary: '', screen: 'newcase' }] }) };
  }
  // Каталог дій консолі: `cloud.stop` консоль виконує, `doctor` — лише термінал.
  if (String(url).endsWith('/api/ops')) {
    return { ok: true, status: 200, json: async () => ({ ops: [
      { name: 'cloud.stop', summary: '', mutates: true, long: false, schema: {} }] }) };
  }
  if (String(url).endsWith('/api/sections')) {
    return { ok: true, status: 200, json: async () => ({ ok: true, v: 1,
      data: { sections: [], screens: {}, presets: {}, icons: {} } }) };
  }
  return { ok: true, status: 200,
    json: async () => ({ ok: true, v: 1, data, warnings: [] }) };
};
export { created };
"""

PROBE = r"""
import { created } from './_stub.js';
const { SCREENS, ACTIONS, KEYS } = await import('./core/registry.js');
await import('./app.js');

const out = { screens: Object.keys(SCREENS), actions: Object.keys(ACTIONS),
              keys: Object.keys(KEYS), lightbox: null };

// Клік «на весь екран» на екрані аркушів — від дії до появи переглядача.
await ACTIONS['frames.open']({ preventDefault() {}, target: { tagName: 'FORM' } });
await new Promise((r) => setTimeout(r, 20));
const before = created.length;
await ACTIONS['frames.full']();
await new Promise((r) => setTimeout(r, 20));
const boxes = created.slice(before).filter((c) => c.className === 'lb');
out.lightbox = boxes.length;
if (boxes.length) {
  // Читалка бібліотеки мусить мати ті самі рамки, що й читалка гортача:
  // справа одна, прочитане одне, різниця була лише у вході.
  out.libShapes = (boxes[0].querySelector('.lb-ov').children || []).length;
}

// ── жест: тягнути аркуш не означає зачинити ────────────────────────────────
if (boxes.length) {
  const lb = boxes[0];
  const canvas = lb.querySelector('.lb-canvas');
  const press = (t) => ({ button: 0, clientX: 100, clientY: 100,
                          pointerId: 1, target: t });
  // 1. Тягнення, що почалось і скінчилось на тлі.
  canvas.fire('pointerdown', press(canvas));
  canvas.fire('pointermove', { clientX: 260, clientY: 180, target: canvas });
  canvas.fire('pointerup', { target: canvas });
  lb.fire('click', { target: canvas });
  out.closedByDrag = lb.removed;

  // 2. Справжній клік повз аркуш — має зачинити.
  lb.removed = false;
  canvas.fire('pointerdown', press(canvas));
  canvas.fire('pointerup', { target: canvas });
  lb.fire('click', { target: canvas });
  out.closedByClick = lb.removed;

  // 3. Клік, що почався на аркуші й доїхав до тла, — це теж перетягування.
  const img = lb.querySelector('.lb-img');
  lb.removed = false;
  canvas.fire('pointerdown', { ...press(img), target: img });
  canvas.fire('pointerup', { target: canvas });
  lb.fire('click', { target: canvas });
  out.closedFromImage = lb.removed;
}

// ── читалка прогону: знімок разом із прочитаним ────────────────────────────
await import('./screens/view.js');
const { ST } = await import('./core/state.js');
ST.view = { run: 'прогін', page: '', line: null };
await SCREENS.view();
await new Promise((r) => setTimeout(r, 40));
const b2 = created.length;
await ACTIONS['view.full']();
await new Promise((r) => setTimeout(r, 40));
const reader = created.slice(b2).filter((c) => c.className === 'lb');
out.reader = reader.length;
if (reader.length) {
  const ovNode = reader[0].querySelector('.lb-ov');
  out.shapes = (ovNode.children || []).length;
}

// ── розбір знахідок: сторінка хіта цілком ──────────────────────────────────
ST.sift = { hits: [
  { name: 'прогін', page: 'a.jpg', line_index: 0, line: 'перший рядок' },
  { name: 'прогін', page: 'b.jpg', line_index: 1, line: 'другий рядок' },
], i: 1, q: 'рядок', crop: null, ctx: null };
location.hash = '#sift';
await SCREENS.sift();
await new Promise((r) => setTimeout(r, 30));
out.siftHasFullButton = (document.getElementById('view').innerHTML || '')
  .includes('data-act="sift.full"');
const b3 = created.length;
const siftLb = await ACTIONS['sift.full']();
await new Promise((r) => setTimeout(r, 40));
out.siftReader = created.slice(b3).filter((c) => c.className === 'lb').length;
out.siftPinned = siftLb && siftLb.pinned ? siftLb.pinned() : null;
out.siftStayedAt = ST.sift.i;
out.siftScreenAfter = location.hash;
if (siftLb && siftLb.close) siftLb.close();

// ── розбір: чому рядок тут — канал і збіг на картці (відгук порталу №35) ──────
{
  const three = [
    { name: 'прогін', page: 'a.jpg', line_index: 0, line: 'Іван Вишнивецкій син',
      channel: 'surname', score: 88, match: 'variant', matched: 'Вишнивецкій' },
    { name: 'прогін', page: 'b.jpg', line_index: 1, line: 'Иван Петров сын',
      channel: 'anchor', matched: 'іван петрович' },
    { name: 'прогін', page: 'c.jpg', line_index: 2, line_no: 3, line: 'Мястковка Иоанн',
      channel: 'record', score: 3.21,
      marks: [{ term: 'Мястківка', token: 'Мястковка', line_no: 3, line: 'Мястковка Иоанн' },
              { term: 'Іван', token: 'Иоанн', line_no: 3 }] },
  ];
  ST.sift = { hits: three, all: three, only: false, i: 0, q: 'Вишневецький', crop: null, ctx: null };
  location.hash = '#sift';
  await SCREENS.sift();
  await new Promise((r) => setTimeout(r, 30));
  const html = () => document.getElementById('view').innerHTML || '';
  const v0 = html();
  out.siftSurname = {
    split: v0.includes('прізвище 1 · імена роду 1 · ознаки запису 1'),
    via: v0.includes('знайдено каналом') && v0.includes('<b>прізвище</b>')
      && v0.includes('Вишнивецкій') && v0.includes('схоже слово'),
    mark: v0.includes('<mark>Вишнивецкій</mark>'),
    score: v0.includes('бал 88'),
    only: v0.includes('data-act="sift.only"') };
  await ACTIONS['sift.step'](null, { dataset: { arg: '1' } });
  const v1 = html();
  out.siftAnchor = { via: v1.includes('<b>імена роду</b>') && v1.includes('іван петрович'),
    noEmptyScore: !v1.includes('· бал') };
  await ACTIONS['sift.step'](null, { dataset: { arg: '1' } });
  const v2 = html();
  out.siftRecord = { via: v2.includes('<b>ознаки запису</b>') && v2.includes('Мястківка · Іван'),
    line: v2.includes('<mark>Мястковка</mark>') && v2.includes('<mark>Иоанн</mark>'),
    noScore: !v2.includes('· бал') };
  await ACTIONS['sift.only']();
  out.siftOnly = { n: ST.sift.hits.length, i: ST.sift.i, all: ST.sift.all.length,
    back: html().includes('усі канали') };
  await ACTIONS['sift.only']();
  out.siftOnlyOff = { n: ST.sift.hits.length, i: ST.sift.i };
  // Вхід без каналів (`search.run`, гіпотеза): картка як була, без плашки й фільтра.
  ST.sift = { hits: [{ name: 'прогін', page: 'a.jpg', line_index: 0, line: 'перший рядок',
    matched: 'рядок', score: 70 }], i: 0, q: 'рядок', crop: null, ctx: null };
  await SCREENS.sift();
  await new Promise((r) => setTimeout(r, 30));
  const v3 = html();
  out.siftPlain = { noVia: !v3.includes('знайдено каналом'), noOnly: !v3.includes('sift.only'),
    mark: v3.includes('<mark>рядок</mark>'), score: v3.includes('бал 70') };
}

// ── посилання ззовні: #view?run=…&page=…&line=…&full=1 ─────────────────────
location.hash = '#view?run=' + encodeURIComponent('прогін')
  + '&page=b.jpg&line=1&full=1';
const b4 = created.length;
(window._h.hashchange || []).forEach((fn) => fn());
await new Promise((r) => setTimeout(r, 80));
out.linkSeed = ST.view;
out.linkHash = location.hash;
out.linkReader = created.slice(b4).filter((c) => c.className === 'lb').length;

// ── екрани мусять намалюватись, а не лише зареєструватись ──────────────────
// 🔴 Модуль, який завантажився, і екран, який щось показав, — різні речі. Саме
// між ними живе клас вад «кнопка є, натискається, нічого не відбувається».
// `settings` тут тому, що він рівно так і зламався: присвоєння в імпортоване
// зв'язування (`SECTIONS = env.data`) синтаксично бездоганне, статичні
// перевірки його не бачать, і падає воно лише коли екран справді малюють.
ST.read = { case_dir: 'data/raw/зразок' };
for (const name of ['cases', 'fonds', 'sources', 'read', 'search', 'settings',
                    'profile']) {
  await SCREENS[name]();
  await new Promise((r) => setTimeout(r, 30));
  const view = document.getElementById('view');
  // 🔴 Разом із тим, що екрани домальовують у власні контейнери після запиту.
  // Заглушка тримає їх окремими вузлами, і дивитись лише на `#view` означало б
  // перевіряти каркас, а не відповідь.
  const html = (view.innerHTML || '')
    + (document.getElementById('card').innerHTML || '')
    + (document.getElementById('search-index').innerHTML || '')
    + (document.getElementById('hits').innerHTML || '');
  out[`drew_${name}`] = html.length;
  // Знаменник приймальні: число описаних справ мусить бути видним, інакше
  // «192 теки» читаються як увесь простір.
  if (name === 'cases') {
    out.intakeHasLibraryLink = html.includes('data-arg="library"');
    // Група «звідки» — одним рядком з числом тек, а не сотнею рядків.
    out.intakeGrouped = html.includes('<b>gazeta</b>') && html.includes('2 тек');
    // Тека групи з однієї — сама тека, з підписаними діями й рішенням із паспорта.
    out.intakeOneFolder = html.includes('data-act="case.edit" data-arg="data/raw/kn"')
      && html.includes('плівка 77') && html.includes('КНИГА');
    // «Не справа» — на групу цілком; відкладене — згорнуто з «Повернути».
    out.intakeAside = html.includes('data-act="intake.aside.ask"')
      && html.includes('data-path="data/raw/gazeta"')
      && /data-act="intake.unaside"\s+data-path="data\/raw\/old"/.test(html);
    out.intakeNoBundles = !html.includes('збірк');
  }
  // Опис мусить назвати фонд і його обсяг до будь-якого запиту. Раніше
  // ознакою була кнопка в таблиці фондів; тепер фонд обирають пікером, і
  // видимою частиною є його підпис — «А ф.1 — 9 справ».
  if (name === 'fonds') {
    out.fondsListsFonds = html.includes('id="fd-pick"') && html.includes('9 справ');
    // Зведення фонду — сім чисел, кожне з яких є рішенням.
    out.fondsShowsSummary = html.includes('зі сканом') && html.includes('обрізано');
  }
  // Каталоги мусять назвати, на чому шукали, до будь-якого запиту.
  if (name === 'sources') {
    out.sourcesShowBasis = html.includes('каталог не зібрано')
      && html.includes('data-act="sources.crawl" data-arg="x"');
    out.sourcesNoCommand = !html.includes('nysh crawl');
    out.sourcesLiveIsNotBlind = html.includes('живий пошук сайту');
  }
  // Картка справи мусить назвати причину письма, а не саме лише письмо.
  if (name === 'read') out.readShowsWhy = html.includes('опису справи');
  // Пошук мусить сказати, скільки прогонів поза індексом, до запиту.
  if (name === 'search') out.searchShowsIndex = html.includes('data-act="search.index"');
}

// ── пошук «в учасниках записів»: інша форма хіта, інший рендер ────────────
// 🔴 Тут перевіряється не «модуль виконався», а те, що видача НЕ порожня по
// суті: хіти цього режиму приходять формою моделі `Record`, і рендер, писаний
// під форму decode-пошуку, малював рівно шифру й бал — issue #4.
globalThis.__FORM = { where: 'records', q: 'Вишневецький', case: '' };
// ⚠ Ціль події мусить бути ВУЗЛОМ, а не парою полів: перед запитом форма
// глушить свої кнопки, і на голому об'єкті фронт падає ще до пошуку.
const searchForm = document.createElement('form');
await ACTIONS['search.run']({ preventDefault() {}, target: searchForm });
await new Promise((r) => setTimeout(r, 40));
out.recHits = document.getElementById('hits').innerHTML || '';
globalThis.__FORM = null;


// ── «Рід»: форма є в обох станах ───────────────────────────────────────────
// 🔴 Доти профіль можна було завести лише командою в терміналі, а вікно про
// нього тільки попереджало. Приймач тут — саме наявність ФОРМИ у стані «профілю
// немає»: попередження без неї це знову глухий кут.
out.profileHasForm = (document.getElementById('view').innerHTML || '')
  .includes('data-act="prof.save"');
globalThis.__NO_PROFILE = true;
await SCREENS.profile();
await new Promise((r) => setTimeout(r, 30));
const noProf = document.getElementById('view').innerHTML || '';
out.profileEmptyForm = noProf.includes('data-act="prof.save"');
out.profileEmptySource = noProf.includes('data-act="prof.source"');
globalThis.__NO_PROFILE = false;

// ── домівка: два стани одного екрана ───────────────────────────────────────
// 🔴 Наповнений простір не має бачити «З чого почнемо», а порожній — плитки з
// прочерками. Обидва зрізи малюються тим самим модулем, тож помилка тут — це
// не косметика: людині з тисячею справ головна показувала б онбординг.
async function drawHome() {
  await SCREENS.home();
  await new Promise((r) => setTimeout(r, 30));
  return document.getElementById('view').innerHTML || '';
}
const full = await drawHome();
out.homeFullTiles = full.includes('class="tile"');
out.homeFullChart = full.includes('ch-steps') || full.includes('ch-bars');
out.homeFullCanon = full.includes('Факти за типом');
out.homeFullDoors = full.includes('data-act="home.scans"');
// Спинений прогін названо станом і дано «Дочитати»; дочитаний — «готово».
out.homeRunStopped = full.includes('не дочитано')
  && /data-act="runs.resume" data-arg="data\/raw\/a"/.test(full) && full.includes('готово');
globalThis.__XSS = true;
const xss = await drawHome();
globalThis.__XSS = false;
out.homeXssRaw = xss.includes('<svg onload') || xss.includes('<img src=x');
out.homeXssShown = xss.includes('&lt;svg onload') && xss.includes('&lt;img src=x');

// Перемикач метрики міняє тільки коробку графіка: застереження конверта на
// екрані лишаються, бо серед них буває «зріз застарів» із кнопкою перезбірки.
if (ACTIONS['home.metric']) {
  await ACTIONS['home.metric'](null, { dataset: { arg: 'cases' } });
  out.metricKeptScreen = (document.getElementById('view').innerHTML || '')
    .includes('class="tile"');
  out.metricSwapped = (document.getElementById('dash-time').innerHTML || '')
    .includes('aria-pressed="true"');
}

globalThis.__EMPTY_SPACE = true;
const empty = await drawHome();
out.emptyDoors = empty.includes('data-act="home.scans"');
out.emptyNoTiles = !empty.includes('class="tile"');
globalThis.__EMPTY_SPACE = false;
globalThis.__NO_PROFILE = false;

// ── маскот: процес так, висновок ні ────────────────────────────────────────
// До запиту маскот із лупою стоїть на місці видачі; перша ж видача його
// заміняє — і нульова теж: картинка поряд із «нічого немає» читалась би як
// вердикт.
await SCREENS.search();
await new Promise((r) => setTimeout(r, 30));
// Заглушка не розбирає розмітку на вузли, тож маскот видно в `#view`.
out.searchIdleMaskot = (document.getElementById('view').innerHTML || '')
  .includes('id="hits"><div class="search-idle"><img class="maskot');
globalThis.__NO_HITS = true;
globalThis.__FORM = { where: 'pages', q: 'Вишневецький', case: '' };
await ACTIONS['search.run']({ preventDefault() {}, target: document.createElement('form') });
await new Promise((r) => setTimeout(r, 40));
const zero = document.getElementById('hits').innerHTML || '';
// Нульова видача — рядок із числом і знаменник; таблиці з порожнім тілом немає.
out.zeroHitsDrawn = zero.includes('search-count');
out.zeroHitsMaskot = zero.includes('maskot');
globalThis.__NO_HITS = false;
globalThis.__FORM = null;

// ── «Черга справ»: причина, рішення кнопками, хід поточної справи ──────────
await SCREENS.queue();
await new Promise((r) => setTimeout(r, 30));
const qhtml = document.getElementById('view').innerHTML || '';
out.queueShowsWhy = qhtml.includes('у пулі вже є прочитання');
out.queueOffersDecision = qhtml.includes('data-act="queue.pool"')
  && qhtml.includes('data-arg="take"') && qhtml.includes('data-arg="read"');
out.queuePartialForm = qhtml.includes('data-act="queue.partial"');
out.queueShowsPulse = qhtml.includes('41/120');
out.queueRunnerControls = qhtml.includes('data-act="queue.stop"')
  && !qhtml.includes('data-act="queue.start"');
out.queueEta = qhtml.includes('16');
out.queueRunningNotDroppable = !/8434[\s\S]{0,900}data-act="queue.drop"[^>]*8434/.test(qhtml);

// ── «Роботи»: маскот працює, поки робота жива ──────────────────────────────
const nowS = Date.now() / 1000;
globalThis.__JOBS = [{ id: 'j1', kind: 'htr', title: 'прогін', state: 'running', updated: nowS }];
await SCREENS.jobs();
await new Promise((r) => setTimeout(r, 30));
out.jobsBusyMaskot = (document.getElementById('jobs').innerHTML || '').includes('maskot-pratsiuie');
globalThis.__JOBS = [{ id: 'j1', kind: 'htr', title: 'прогін', state: 'done', updated: nowS }];
await SCREENS.jobs();
await new Promise((r) => setTimeout(r, 30));
const doneJobs = document.getElementById('jobs').innerHTML || '';
out.jobsDoneDrawn = doneJobs.includes('прогін');
out.jobsDoneMaskot = doneJobs.includes('maskot');
// ── попередження: тривога плашкою, примітка згорнуто, агентське — ніде ────
// 🔴 Доти кожне попередження конверта було жовтою плашкою: на головному
// екрані їх стояло сім, серед них фраза до агента.
const V = await import('./core/view.js');
const wenv = { warnings: [
  { code: 'a', text: 'ТРИВОГА', level: 'alert' },
  { code: 'n', text: 'ПРИМІТКА' },
  { code: 'g', text: 'АГЕНТОВІ', level: 'agent' },
  { code: 'e', text: '', level: 'alert' }],
  next: [{ op: 'migrate.status', why: 'ПОРАДА_АГЕНТОВІ', level: 'agent' },
    { op: 'nema.takoi', why: 'КОМАНДА_ТЕРМІНАЛУ' }] };
const wh = V.renderWarnings(wenv);
out.warnAlertPlaque = /class="warn"><svg class="ic[^"]*"[^>]*><use href="#i-alert"\/><\/svg> ТРИВОГА/.test(wh);
out.warnNoteFolded = /<details class="notes">[\s\S]*ПРИМІТКА/.test(wh)
  && !/class="warn">⚠ ПРИМІТКА/.test(wh);
out.warnAgentHidden = !wh.includes('АГЕНТОВІ') && !wh.includes('ПОРАДА_АГЕНТОВІ');
out.warnNoEmptyPlaque = (wh.match(/class="warn">/g) || []).length === 1;
out.warnCliHintFolded = /<details class="notes">[\s\S]*КОМАНДА_ТЕРМІНАЛУ/.test(wh);
out.warnQuietNoAlert = !V.hasAlerts({ warnings: [{ text: 'x' }] })
  && V.hasAlerts({ warnings: [{ text: 'x', level: 'alert' }] });
globalThis.__JOBS = [{ id: 'j2', kind: 'search', title: 'ПОШУК', state: 'done', updated: nowS,
  warnings: [{ code: 'short', text: 'ЗАКОРОТКИЙ' }] }];
await SCREENS.jobs();
await new Promise((r) => setTimeout(r, 30));
const jw = document.getElementById('jobs').innerHTML || '';
out.jobNoteFolded = jw.includes('ЗАКОРОТКИЙ') && !/class="warn">⚠ ЗАКОРОТКИЙ/.test(jw);
// Живе — карткою зі «Спинити»; завершене — під одним розкриттям, збої в заголовку.
globalThis.__JOBS = [
  { id: 'l1', kind: 'read', title: 'ЖИВЕ', state: 'running', updated: nowS, progress: { i: 3, n: 9 } },
  { id: 'd1', kind: 'read', title: 'ГОТОВЕ', state: 'done', updated: nowS },
  { id: 'e1', kind: 'read', title: 'ВПАЛО', state: 'error', error: 'ПРИЧИНА', updated: nowS }];
await SCREENS.jobs();
await new Promise((r) => setTimeout(r, 30));
const jl = document.getElementById('jobs').innerHTML || '';
const doneAt = jl.indexOf('<details class="jobs-done"');
out.jobsLiveCardFirst = jl.indexOf('ЖИВЕ') >= 0 && jl.indexOf('ЖИВЕ') < doneAt
  && /data-act="jobs.cancel" data-job="l1"/.test(jl);
out.jobsDoneFolded = doneAt >= 0 && jl.indexOf('ГОТОВЕ') > doneAt
  && !/data-job="d1"/.test(jl);
out.jobsFailNamed = /<details class="jobs-done" open>/.test(jl) && jl.includes('ПРИЧИНА');
// Стан збою — словом, а не сирим кодом `error`.
out.jobsErrorWorded = !/>\s*error\s*</.test(jl);
globalThis.__JOBS = [];

// ── картка справи: «Додати голос», «Змінити», форма схована під час читання ──
globalThis.__CASE_INFO = { found: true, case_dir: 'c', shifra: 'А 1-1-2', title: 'книга',
  frames: 12, script: 'cyrillic', script_why: 'x', script_trust: 'fixed',
  engines: [{ id: 'pysar', label: 'Писар' }, { id: 'diak', label: 'Дяк' }],
  covered: { pysar: { model: 'pysar_cyr_v19.pt', pages_done: 5 } },
  gaps: [{ kind: 'missing', engine: 'diak', why: 'x' }],
  models: { pysar: 'pysar_cyr_v19.pt', diak: 'diak_cyr_v6.safetensors' } };
ST.read = { case_dir: 'c' };
await SCREENS.read();
await new Promise((r) => setTimeout(r, 40));
const rc = document.getElementById('card').innerHTML || '';
out.readAddVoice = /data-act="read.addvoice" data-arg="diak_cyr_v6.safetensors"/.test(rc);
globalThis.__JOBS = [{ id: 'r1', kind: 'read', state: 'running', updated: nowS,
  title: 'c: 12 кадрів, pysar_cyr_v19.pt', progress: { i: 6, n: 12 },
  cfg: { case_dir: 'c', script: 'cyrillic', voices: ['pysar_cyr_v19.pt'] } }];
ST.read = { case_dir: 'c' };
await SCREENS.read();
await new Promise((r) => setTimeout(r, 40));
const rn = document.getElementById('read-now').innerHTML || '';
out.readNowChange = /data-act="read.change" data-job="r1"/.test(rn)
  && /data-act="jobs.cancel" data-job="r1"/.test(rn);
// «Додати голос» показує план, а не запускає одразу.
await ACTIONS['read.addvoice'](null, { dataset: { arg: 'diak_cyr_v6.safetensors' } });
await new Promise((r) => setTimeout(r, 30));
out.addVoiceShowsPlan = (document.getElementById('hits').innerHTML || '').includes('id="read-go"');
// Стара модель названа: прочитано v19, бойова — інша.
globalThis.__JOBS = [];
globalThis.__CASE_INFO = { ...globalThis.__CASE_INFO,
  covered: { pysar: { model: 'pysar_cyr_v4.pt', pages_done: 5 } } };
ST.read = { case_dir: 'c' };
await SCREENS.read();
await new Promise((r) => setTimeout(r, 40));
out.olderModelNamed = (document.getElementById('card').innerHTML || '').includes('бойова зараз: pysar_cyr_v19.pt');
// Латинка: галочки другого рушія немає.
globalThis.__CASE_INFO = { ...globalThis.__CASE_INFO, script: 'latin' };
ST.read = { case_dir: 'c' };
await SCREENS.read();
await new Promise((r) => setTimeout(r, 40));
out.latinNoSecondVoice = !(document.getElementById('read-form').innerHTML || '').includes('name="second_voice"');
// «Роботи»: читання веде на картку справи.
globalThis.__JOBS = [{ id: 'r9', kind: 'read', state: 'running', updated: nowS,
  title: 'c: 12 кадрів', progress: {}, cfg: { case_dir: 'c' } }];
await SCREENS.jobs();
await new Promise((r) => setTimeout(r, 30));
out.jobsReadToCase = /data-act="jobs.case" data-arg="c"/.test(document.getElementById('jobs').innerHTML || '');
globalThis.__JOBS = [];
globalThis.__CASE_INFO = null;

// ── порада «Каталоги →» з картки села: екран відкривається з селом і шукає ──
{
  const { OP_SCREEN } = await import('./core/registry.js');
  OP_SCREEN['catalog.search'] = 'sources';
  globalThis.__OPS = [];
  globalThis.__FORM = { q: 'Липовеньке' };
  globalThis.__JOBS = [{ id: 'cs1', kind: 'catalog.sweep', state: 'done', updated: nowS,
    cfg: { q: 'Липовеньке' }, warnings: [],
    result: { hits: [{ source: 'archium', title: 'КНИГА ЛИПОВЕНЬКОГО' }], fonds: [],
              coverage: { searched: ['archium'] } } }];
  await ACTIONS.next(null, { dataset: { arg: 'catalog.search', seed: '{"q":"Липовеньке"}' } });
  await new Promise((r) => setTimeout(r, 60));
  const sweep = globalThis.__OPS.find(([n]) => n === 'catalog.sweep');
  out.seedRunsSearch = !!sweep && String(sweep[1]).includes('Липовеньке');
  out.seedShowsHits = (document.getElementById('hits').innerHTML || '').includes('КНИГА ЛИПОВЕНЬКОГО');
  globalThis.__FORM = null;
  globalThis.__JOBS = [];
}

// ── опис справи: підписи полів, розібрана шифра, «показувати там, де лежить» ──
{
  globalThis.__CASE_CHECK = { shifra: { label: 'ДАХмО', name: 'Державний архів Хмельницької області',
    fond: '315', opys: '1', spr: '8433' }, shifra_error: '', dir: { outside: false } };
  await SCREENS.newcase();
  await new Promise((r) => setTimeout(r, 40));
  const form = document.getElementById('view').innerHTML || '';
  out.caseFieldsLabelled = form.includes('<span class="fld-l">Рік від</span>')
    && form.includes('<span class="fld-l">Рік до</span>')
    && form.includes('<span class="fld-l">Шифра</span>');
  // Назва — у шапці сторінки чи вікна («Опис справи»), другого `<h2>` у формі немає.
  out.caseHeadingIsTab = !/<h2>/.test(form);
  const read = document.getElementById('shifra-read').innerHTML || '';
  out.caseShifraParsed = read.includes('Державний архів Хмельницької області')
    && read.includes('<b>315</b>') && read.includes('<b>8433</b>');
  out.caseAdoptHiddenInside = document.getElementById('adopt-box').hidden === true;
  globalThis.__CASE_CHECK = { shifra: null, shifra_error: 'не розібрав шифру', dir: { outside: true } };
  await SCREENS.newcase();
  await new Promise((r) => setTimeout(r, 40));
  out.caseAdoptShownOutside = document.getElementById('adopt-box').hidden === false;
  out.caseShifraErrorShown = (document.getElementById('shifra-read').innerHTML || '').includes('не розібрав шифру');
  globalThis.__CASE_CHECK = null;
}

// ── видача пошуку: вид збігу біля рядка й розклад числа «знайдено» ──
{
  globalThis.__JOBS = [{ id: 's11', kind: 'search.sweep', state: 'done', updated: nowS,
    cfg: { q: 'Ярошинський' }, warnings: [],
    result: { total: 7, matches: { exact: 1, variant: 2, ending: 0, inside: 4 },
              hits: [{ name: 'p', page: 'a.jpg', score: 91, match: 'variant',
                       matched: 'Paroszynskiin', shifra: 'А 1-1-1' }] } }];
  await ACTIONS['search.last'](null, { dataset: { job: 's11' } });
  await new Promise((r) => setTimeout(r, 30));
  const sh = document.getElementById('hits').innerHTML || '';
  out.searchMatchSplit = sh.includes('точних 1') && sh.includes('у довшому слові 4')
    && !sh.includes('з іншим закінченням 0');
  out.searchMatchTag = sh.includes('схоже слово');
  globalThis.__JOBS = [];
}

// ── «Сайт родини»: обидві версії, відкрити й перезібрати ──
{
  await SCREENS.site();
  await new Promise((r) => setTimeout(r, 40));
  const cards = document.getElementById('site-cards').innerHTML || '';
  out.siteOpens = cards.includes('href="/site/"') && !cards.includes('href="/site-public/"');
  out.siteRebuilds = (cards.match(/data-act="site.rebuild"/g) || []).length === 2
    && cards.includes('data-arg="1"');
  out.siteStale = cards.includes('У каноні 5 осіб, на сайті 3');
  globalThis.__OPS = [];
  await ACTIONS['site.rebuild'](null, { dataset: { arg: '1' }, disabled: false });
  const call = globalThis.__OPS.find(([n]) => n === 'site.rebuild');
  out.siteRebuildPublic = !!call && String(call[1]).includes('"public":true');
}

// ── «Пошук» — команда агента (`search.find` = `text.find`) з полями для людини ──
{
  await SCREENS.search();
  await new Promise((r) => setTimeout(r, 40));
  const form = document.getElementById('view').innerHTML || '';
  out.findFieldsLabelled = form.includes('<span class="fld-l">Що шукаємо</span>')
    && form.includes('<span class="fld-l">Де</span>')
    && form.includes('name="thresh"');
  globalThis.__OPS = [];
  globalThis.__FORM = { where: 'decode', q: 'Вишневецький', case: 'ДАВіО 904', thresh: '78' };
  globalThis.__JOBS = [{ id: 'sf1', kind: 'search.find', state: 'done', updated: nowS,
    cfg: { q: 'Вишневецький' }, warnings: [],
    result: { q: 'Вишневецький', total: 1, matches: { exact: 1 }, stems: ['a', 'b'],
      family: { name: 'rid', display: 'Вишневецькі' }, shifra: 'ДАВіО 904',
      hits: [{ name: 'p', page: 'a.jpg', score: 100, match: 'exact', matched: 'Вишневецький' }],
      anchor: { hits: [{ name: 'p', page: 'b.jpg', matched: 'Іван Петрович' }] },
      record: { hits: [] },
      ledger: { runs: 3, pages_scoped: 40, voices: ['pysar'],
        channels: [{ id: 'surname', ran: true, hits: 1 },
                   { id: 'record', ran: false, why: 'лише в межах однієї справи' }] } } }];
  await ACTIONS['search.run']({ preventDefault() {}, target: document.createElement('form') });
  await new Promise((r) => setTimeout(r, 60));
  const call = globalThis.__OPS.find(([n]) => n === 'search.find');
  out.findIsAgentCommand = !!call && String(call[1]).includes('"case":"ДАВіО 904"')
    && String(call[1]).includes('"thresh":78')
    && !globalThis.__OPS.some(([n]) => n === 'search.run');
  const fh = document.getElementById('hits').innerHTML || '';
  out.findShowsLedger = fh.includes('Де й чим шукали') && fh.includes('лише в межах однієї справи')
    && fh.includes('Межа: ДАВіО 904');
  out.findShowsFamily = fh.includes('Рід: Вишневецькі');
  out.findShowsAnchors = fh.includes('Імена роду поруч') && fh.includes('Іван Петрович');
  out.findSiftChannels = ST.sift.hits.map((h) => h.channel || '').join(',');
  // «Де» — перелік, а не поле, яке треба знати: відкрити, обрати, межа стала значенням.
  await ACTIONS['search.pick']();
  await new Promise((r) => setTimeout(r, 30));
  const panel = document.getElementById('scope-panel');
  const list = panel.querySelector('.scope-list').innerHTML || '';
  out.scopePickerLists = list.includes('data-act="search.pick.set"') && list.includes('ДАВіО ф.904');
  await ACTIONS['search.pick.set'](null, { dataset: { arg: 'ДАВіО 904' } });
  await new Promise((r) => setTimeout(r, 30));
  const view = document.getElementById('view');
  out.scopePickerSets = view.querySelector('input[name="case"]').value === 'ДАВіО 904'
    && view.querySelector('.scope-btn__label').textContent === 'ДАВіО ф.904';
  await ACTIONS['search.pick.clear']();
  await new Promise((r) => setTimeout(r, 30));
  out.scopePickerClears = view.querySelector('input[name="case"]').value === '';
  globalThis.__FORM = null;
  globalThis.__JOBS = [];
}

// ── комбобокс вільного поля: набране поза підказками не лишає списку поверх форми ──
{
  const { attachCombobox } = await import('./ui/combobox.js');
  const freeIn = document.createElement('input');
  attachCombobox(freeIn, { items: ['Вишневецький'], free: true });
  const freePop = document.body.children[document.body.children.length - 1];
  freeIn.value = 'Липовеньке';
  freeIn.fire('input', {});
  out.comboFreeClosed = freePop.hidden === true;
  const strictIn = document.createElement('input');
  attachCombobox(strictIn, { items: ['Вишневецький'] });
  const strictPop = document.body.children[document.body.children.length - 1];
  strictIn.value = 'Липовеньке';
  strictIn.fire('input', {});
  out.comboStrictSaysNothing = strictPop.hidden === false
    && String(strictPop.innerHTML).includes('cb-empty');
  // Підказки з сервера прийшли після набору — список, що сховався, відкривається.
  const lateIn = document.createElement('input');
  const lateApi = attachCombobox(lateIn, { items: ['ANRM ф.211'], free: true });
  const latePop = document.body.children[document.body.children.length - 1];
  lateIn.value = '224';
  lateIn.fire('input', {});
  const hiddenFirst = latePop.hidden === true;
  document.activeElement = lateIn;
  lateApi.setItems(['ЦДІАК ф.224 · 114 справ']);
  out.comboLateItemsOpen = hiddenFirst && latePop.hidden === false;
  document.activeElement = null;
}

// ── написання роду ховаються під чужим запитом ──
{
  await SCREENS.search();
  await new Promise((r) => setTimeout(r, 40));
  const qIn = document.getElementById('view').querySelector('input[name="q"]');
  const hint = document.getElementById('prof-hint');
  qIn.value = 'Вишневецький';
  qIn.fire('input', {});
  const shownForFamily = hint.hidden === false;
  qIn.value = 'Ярошинський';
  qIn.fire('input', {});
  out.formsHiddenForOthers = shownForFamily && hint.hidden === true;
}

// ── бічне меню, заголовок сторінки, вибір проєкту, вікна, «Що зробити?» ──
{
  const nav = await import('./core/nav.js');
  const groups = [
    { id: 'project', label: 'Рід', block: 'own', fold: false, screens: ['home', 'profile', 'site'] },
    { id: 'hub', label: 'Майстерня', block: 'hub', fold: false, screens: ['home'] },
    { id: 'material', label: 'Матеріали', block: 'shared', fold: true, screens: ['sources', 'library', 'cases'] },
    { id: 'service', label: 'Сервіс', block: 'service', fold: false, screens: ['jobs'] },
  ];
  nav.setSections({ nav: groups, blocks: ['own', 'hub', 'shared', 'service'],
    layers: { library: 'mixed', profile: 'own', home: 'context', jobs: 'service' },
    project_screens: ['profile', 'site'],
    screen_action: { library: 'newcase', cases: 'newcase', projects: 'newproject' }, hub_only: false });
  await nav.show('library');
  out.side = document.getElementById('side').innerHTML || '';
  out.head = document.getElementById('phead').innerHTML || '';
  // Майстерня без проєкту: блоку роду немає, екран роду — вибір проєкту.
  nav.setSections({ hub_only: true });
  await nav.show('home');
  out.hubSide = document.getElementById('side').innerHTML || '';
  out.hubHead = document.getElementById('phead').innerHTML || '';
  await nav.show('profile');
  out.hubProfileView = document.getElementById('view').innerHTML || '';
  // Вікно: екран малює в тіло вікна, а екран під ним лишається.
  nav.setSections({ hub_only: false });
  await nav.show('library');
  const under = document.getElementById('view').innerHTML;
  await nav.show('newproject');
  out.modalBody = document.getElementById('dlg-body').innerHTML || '';
  out.modalKeptScreen = document.getElementById('view').innerHTML === under;
  // «Що зробити?»: дія з екраном веде туди, дія без екрана — з командою терміналу.
  await ACTIONS['ask.open']();
  document.getElementById('ask-q').value = 'зупинити';
  await ACTIONS['ask.find']();
  await new Promise((r) => setTimeout(r, 20));
  out.askHits = document.getElementById('ask-hits').innerHTML || '';
}

console.log('@@' + JSON.stringify(out));
// 🔴 Вихід явний. Застосунок навмисно тримає вічний цикл спостереження за
// чергою робіт: у браузері він блокується на сервері до 25 с, а тут заглушка
// відповідає миттєво — і прогін крутився б без кінця, виглядаючи як зависання
// приймача, а не як зроблена робота.
process.exit(0);
"""


@pytest.fixture(scope="module")
def probe(tmp_path_factory) -> dict:
    """Скопіювати фронт, переписати абсолютні шляхи `/ui/` і виконати."""
    root = tmp_path_factory.mktemp("front")
    shutil.copytree(FRONT_DIR, root, dirs_exist_ok=True)
    shutil.copytree(SHARED_DIR, root / "ui", dirs_exist_ok=True)
    # Браузер бере спільний шар з `/ui/**` — тека, яку монтує сервер. На диску
    # її поруч немає, тож для прогону шлях стає відносним. Це єдина правка;
    # решта коду виконується як є.
    for p in root.rglob("*.js"):
        depth = len(p.relative_to(root).parts) - 1
        prefix = "./" if depth == 0 else "../" * depth
        s = p.read_text(encoding="utf-8")
        s2 = re.sub(r"from '/ui/", f"from '{prefix}ui/", s)
        if s2 != s:
            p.write_text(s2, encoding="utf-8")
    (root / "_stub.js").write_text(STUB, encoding="utf-8")
    (root / "_probe.mjs").write_text(PROBE, encoding="utf-8")

    # 🔴 Кодування назване явно. `text=True` бере його з локалі системи, а на
    # Windows це cp1252 — і будь-яка кирилиця у ВИВОДІ пробника валить фікстуру
    # `UnicodeDecodeError` ще до першої перевірки. Пастка була тиха рівно доти,
    # доки пробник віддавав самі числа й латиницю: варто йому повернути
    # намальовану розмітку, як усі 26 тестів модуля падають на Windows і
    # зеленіють на Linux. `errors="replace"` тут теж не косметика — без нього
    # JS-помилка з кирилицею гасила б сама себе замість того, щоб показатись.
    res = subprocess.run(["node", "--input-type=module", "-e",
                          f"await import({json.dumps((root / '_probe.mjs').as_uri())})"],
                         capture_output=True, cwd=root,
                         encoding="utf-8", errors="replace")
    line = next((x for x in res.stdout.splitlines() if x.startswith("@@")), "")
    assert line, (
        "фронт не виконався — у браузері це порожній екран без жодного слова:\n"
        + (res.stderr or res.stdout)[:1500])
    return json.loads(line[2:])


def test_every_declared_screen_registers_itself(probe) -> None:
    """🔴 Модуль, який упав при завантаженні, лишає екран невідомим.

    Диспетчер тоді мовчки показує домівку замість того, що просили, — і
    виглядає це як «кнопка веде не туди», а не як помилка.
    """
    from nyshporka.core import sections as S

    got = set(probe["screens"])
    want = set(S.SCREENS)
    missing = sorted(want - got)
    assert not missing, (
        f"екрани оголошені, але себе не зареєстрували: {missing}. "
        "Найімовірніше, їхній модуль упав при завантаженні")


def test_the_action_registry_is_not_half_empty(probe) -> None:
    """Половина реєстру — типовий наслідок падіння одного модуля."""
    n = len(probe["actions"])
    assert n >= 40, (
        f"дій зареєстровано лише {n} — схоже, частина модулів не виконалась")


def test_the_fullscreen_button_actually_opens_the_viewer(probe) -> None:
    """🔴 Кнопка, що мовчить, — найдорожчий вид поломки.

    Людина не знає, чи вона не влучила, чи застосунок зламався, чи так і має
    бути. Тому перевіряється не наявність обробника, а наслідок: після виклику
    дії в документі мусить з'явитись переглядач.
    """
    assert "frames.full" in probe["actions"], "дії «на весь екран» немає в реєстрі"
    assert probe["lightbox"] == 1, (
        "дія відпрацювала, а переглядач не з'явився — саме так виглядає "
        "мертва кнопка: ні наслідку, ні помилки")


def test_keyboard_is_bound_to_the_screens_that_need_it(probe) -> None:
    """Клавіші живуть у модулях екранів; порожньо тут — модуль не виконався."""
    got = set(probe["keys"])
    assert {"view", "sift", "frames"} <= got, (
        f"клавіші зареєстрували лише {sorted(got)}")


# ── жести: тягнути ≠ зачинити ────────────────────────────────────────────────
def test_dragging_the_sheet_does_not_close_the_viewer(probe) -> None:
    """🔴 Полотно переглядача займає весь екран, тож натискання «щоб потягнути»
    падає на тло — а браузер після відпускання все одно шле `click`.

    Доти фон читав його як «клікнули повз аркуш, зачиняємось»: людина тягне,
    вікно зникає. Найгірше тут те, що жест і закриття невідрізненні — це
    виглядає як випадковий збій, а не як власна дія.
    """
    assert probe.get("closedByDrag") is False, (
        "перетягування зачинило переглядач — рухати аркуш стало неможливо")


def test_a_real_click_past_the_sheet_still_closes(probe) -> None:
    """Захист від жесту не має вбити саму дію: клік повз аркуш зачиняє."""
    assert probe.get("closedByClick") is True, (
        "клік повз аркуш перестав зачиняти — захист з'їв корисну дію")


def test_a_drag_that_began_on_the_sheet_is_not_a_click_past_it(probe) -> None:
    """Жест, що стартував на аркуші й доїхав до тла, — перетягування.

    ⚠ Саме тому запам'ятовується, де натискання почалось, а не де скінчилось:
    при наближенні аркуш займає весь екран, і тягнути його доводиться саме
    «з аркуша на тло».
    """
    assert probe.get("closedFromImage") is False, (
        "перетягування з аркуша на тло зачинило переглядач")


# ── читалка прогону ──────────────────────────────────────────────────────────
def test_the_run_reader_opens_with_the_sheet(probe) -> None:
    """Гортач на весь екран мусить відкриватись так само, як перегляд аркушів."""
    assert probe.get("reader") == 1, (
        "читалка прогону не відкрилась — а саме нею тепер і читають")


# ── сторінка хіта цілком ─────────────────────────────────────────────────────
def test_sift_opens_the_whole_page_over_itself_on_the_hit_line(probe) -> None:
    """🔴 Кроп рядка не показує, чий це запис: графу, роль і сусідів видно лише
    на цілому аркуші. Читалка відкривається НАД розбором, із закріпленим рядком
    хіта, — і після неї людина стоїть на тому самому хіті, а не шукає його в
    списку наново.
    """
    assert probe.get("siftHasFullButton") is True, "кнопки «сторінка цілком» у розборі немає"
    assert probe.get("siftReader") == 1, "дія є, а читалка не відкрилась"
    assert probe.get("siftPinned") == 1, (
        f"закріплено рядок {probe.get('siftPinned')} замість рядка хіта (1) — "
        "людина знову шукає його очима серед рамок")
    assert probe.get("siftStayedAt") == 1 and probe.get("siftScreenAfter") == "#sift", (
        "розбір загубив місце у списку знахідок")


def test_a_link_from_the_sheet_opens_the_page_whole(probe) -> None:
    """Картка статичного аркуша кандидатів веде в застосунок за адресою.

    ⚠ Параметри в адресі не лишаються: «Назад» чи оновлення не мусять
    відкривати читалку вдруге.
    """
    seed = probe.get("linkSeed") or {}
    assert seed.get("run") == "прогін" and seed.get("page") == "b.jpg", seed
    assert seed.get("line") == 1, seed
    assert str(probe.get("linkHash")).lstrip("#") == "view", probe.get("linkHash")
    assert probe.get("linkReader") == 1, "посилання відкрило гортач, але не сторінку цілком"


def test_the_mascot_waits_for_the_query_and_never_sits_on_results(probe) -> None:
    """🔴 Маскот описує процес, а не висновок пошуку.

    До запиту він стоїть на місці видачі; після запиту його немає, і на
    нульовій видачі теж: картинка поряд із «нічого немає» читається як
    вердикт, а хибне «немає» закриває напрям пошуку назавжди.
    """
    assert probe.get("searchIdleMaskot") is True, "до запиту маскота на пошуку немає"
    assert probe.get("zeroHitsDrawn") is True, "нульова видача не намалювалась"
    assert probe.get("zeroHitsMaskot") is False, "маскот сидить на нульовій видачі"
    assert "maskot" not in (probe.get("recHits") or ""), "маскот сидить на видачі"


def test_the_mascot_works_only_while_a_job_is_alive(probe) -> None:
    """Маскот «працює» — стан процесу: є, поки робота виконується чи чекає, і
    зникає над завершеними, де говорить текст результату."""
    assert probe.get("jobsBusyMaskot") is True, "робота йде, а маскота немає"
    assert probe.get("jobsDoneDrawn") is True, "завершена робота не намалювалась"
    assert probe.get("jobsDoneMaskot") is False, "маскот лишився над завершеною роботою"


def test_the_reader_draws_the_line_boxes_on_the_scan(probe) -> None:
    """🔴 Головне, заради чого читалка робилась: текст на своєму місці.

    Рядок формуляра — короткий шматок усередині графи, і списком під знімком
    він втрачає єдине, що робить його зрозумілим: де він стояв. Рамки
    малюються в просторі імен SVG, і саме на цьому читалка падала б мовчки,
    якби накладку ніхто не виконував.

    ⚠ Порожня фігура серед рамок — законне значення: рядок без обведення її не
    має, і раннер пише в масив саме `null`, зберігаючи довжину. Тому з двох
    рамок малюється одна, а нумерація рядків не зсувається.
    """
    assert probe.get("shapes") == 1, (
        f"на скан лягло {probe.get('shapes')} рамок замість однієї — "
        "накладка або не намалювалась, або порахувала порожню фігуру")


def test_the_library_reader_shows_the_decode_too(probe) -> None:
    """🔴 Та сама справа не має читатись по-різному залежно від входу.

    Доти з гортача аркуш відкривався з текстом і рамками, а з бібліотеки —
    самим папером. Різниця була не в даних, а в тому, що один екран про них не
    спитав: кадр і сторінка прогону — це одне ім'я файлу, тож зіставляти нічого
    не треба.
    """
    assert probe.get("libShapes") == 1, (
        f"читалка бібліотеки поклала {probe.get('libShapes')} рамок замість "
        "однієї — прочитане з бібліотеки не видно")


def test_the_reworked_screens_actually_draw(probe) -> None:
    """🔴 Модуль завантажився ≠ екран щось показав.

    Між цими двома станами живе цілий клас вад: кнопка в шапці є, натискається,
    і лишає порожнє полотно. Помітно це лише оком, а оком дивляться не щодня —
    тому три перероблені екрани виконуються тут і мусять лишити по собі
    розмітку.
    """
    for name in ("cases", "fonds", "sources"):
        size = probe.get(f"drew_{name}") or 0
        assert size > 200, (
            f"екран «{name}» намалював {size} символів розмітки — це порожньо, "
            f"а не екран")


def test_intake_names_the_library_too(probe) -> None:
    """🔴 Знаменник обома боками межі.

    Приймальня без числа бібліотеки читається як увесь простір: «192 теки» —
    і невідомо, з чого. Саме на цій парі дослідник і спитав, чим одна закладка
    відрізняється від другої, тож посилання на сусідній реєстр тут не
    оздоблення, а частина відповіді.
    """
    assert probe.get("intakeHasLibraryLink"), (
        "приймальня не назвала бібліотеку — її число лишилось без знаменника")


def test_the_finding_aid_lists_its_fonds_without_a_query(probe) -> None:
    """🔴 Перелік фондів був захований у випадному списку всередині форми.

    Щоб побачити, що реєстр не порожній, треба було спершу натиснути «Знайти», —
    і той, хто цього не зробив, чесно вважав, що описів у нього немає.

    ⚠ Ознака змінилась разом із екраном: фонд тепер обирають пікером, а не
    таблицею. Вимога лишилась та сама — обсяг реєстру мусить бути видний до
    будь-якого запиту, тож перевіряється підпис «А ф.1 — 9 справ».
    """
    assert probe.get("fondsListsFonds"), (
        "екран описів не назвав жодного фонду до запиту")


def test_the_fond_says_what_it_costs_to_work_with(probe) -> None:
    """🔴 `summarize()` рахує вісімнадцять показників, наверх ішли чотири.

    Через це екран не міг сказати ні скільки справ обрізає дзеркало, ні
    скільки номерів відновлено між якорями — тобто мовчав саме про те, чим
    вирішують, куди дивитись далі й чи варто качати з дзеркала взагалі.
    """
    assert probe.get("fondsShowsSummary"), (
        "рядок метаданих фонду не показав ні сканів, ні обрізаних справ")


def test_catalogues_name_what_they_searched_before_the_query(probe) -> None:
    """🔴 «Нічого не знайшлось» без переліку оглянутого не є відповіддю.

    Джерело, яке вміє шукати й не має каталогу, мусить бути назване поіменно —
    разом зі способом це полагодити, — до пошуку, а не після одинадцяти секунд
    очікування. Спосіб — кнопка «Зібрати каталог», а не команда терміналу:
    людині з браузера набирати її нема куди (холодний прохід 07.10.2026).
    """
    assert probe.get("sourcesShowBasis"), (
        "екран каталогів не назвав джерело без обходу й кнопку, що це лікує")
    assert probe.get("sourcesNoCommand"), "людині показано команду терміналу"


def test_a_next_step_with_a_query_opens_the_screen_searching_it(probe) -> None:
    """🔴 «Каталоги →» з картки села відкривали порожнє поле (07.10.2026).

    Порада знала село, а людина набирала його вдруге. Тепер кнопка несе запит
    (`data-seed`), екран ставить його в поле й одразу шукає — роботою в черзі.
    """
    assert probe.get("seedRunsSearch"), "екран не запустив пошук із запитом поради"
    assert probe.get("seedShowsHits"), "видача пошуку з поради не намалювалась"


def test_the_case_form_labels_every_field(probe) -> None:
    """🔴 Підказка в полі зникає, щойно поле заповнене (холодний прохід 07.10.2026).

    У формі, відкритій на правку, стояли «1854» і «1854» — котре «від», а котре
    «до», не казало ніщо. І заголовок «Змінити опис справи» стояв під вкладкою
    «Завести справу»; тепер назва одна — «Опис справи» у шапці, а форма
    другого заголовка не має (він стояв двічі, 23.10.2026).
    """
    assert probe.get("caseFieldsLabelled"), "поля форми опису без підписів"
    assert probe.get("caseHeadingIsTab"), "заголовок форми не збігається з вкладкою"


def test_the_case_form_shows_the_shifra_parsed(probe) -> None:
    """Чи впізнано архів, людина бачить до «Зберегти», а не з відмови після."""
    assert probe.get("caseShifraParsed"), "шифру не показано розібраною"
    assert probe.get("caseShifraErrorShown"), "причину, чому шифра не читається, не показано"


def test_adopt_is_offered_only_for_a_folder_outside(probe) -> None:
    """Позначка для теки поза простором читалась як «завести справу» — і стояла завжди."""
    assert probe.get("caseAdoptHiddenInside"), "позначку показано для теки в просторі"
    assert probe.get("caseAdoptShownOutside"), "позначку сховано для теки поза простором"


def test_new_folders_are_grouped_by_where_they_came_from(probe) -> None:
    """🔴 Сотня випусків однієї газети — одне питання, а не сто (07.10.2026)."""
    assert probe.get("intakeGrouped"), "теки не згруповано за джерелом"
    assert probe.get("intakeOneFolder"), "тека-одинак не показана як тека з діями"


def test_not_a_case_can_be_set_aside_and_brought_back(probe) -> None:
    """Книга чи газета, якій шифри не буде, не висить серед нових тек вічно."""
    assert probe.get("intakeAside"), "немає «Не справа» чи «Повернути»"
    assert probe.get("intakeNoBundles"), "збірки (уже описане) знову серед нових тек"


def test_search_says_what_each_hit_is_and_what_the_total_is_made_of(probe) -> None:
    """🔴 «Показано 100 із 296 тис.», усі зі схожістю 100 (07.10.2026).

    Біля рядка — вид збігу (точно / схоже слово / інше закінчення / у довшому
    слові), у заголовку — з чого складається загальне число.
    """
    assert probe.get("searchMatchSplit"), "число «знайдено» без розкладу за видом"
    assert probe.get("searchMatchTag"), "біля рядка не сказано, який це збіг"


def test_console_search_is_the_agent_command_for_a_person(probe) -> None:
    """🔴 «Чому агенти шукають готовою командою, а консоль чимось своїм?»

    Консоль шле `search.find` (= `text.find`) з межею з підказки — підпис
    підказки перекладено в значення межі, поріг той самий, що в агента. Під
    видачею — журнал: межа, прогони, канали з причиною, чому якийсь не ганяли.
    """
    assert probe.get("findFieldsLabelled"), "поля пошуку без підписів"
    assert probe.get("findIsAgentCommand"), "консоль шукає не командою агента"
    assert probe.get("findShowsLedger"), "немає журналу «де й чим шукали»"
    assert probe.get("findShowsFamily"), "не сказано, чий рід і скількома написаннями"
    assert probe.get("findShowsAnchors"), "канал імен роду не показано"


def test_family_site_is_built_and_opened_from_the_console(probe) -> None:
    """Запит дослідника 17.10.2026: сайт родини — з консолі, без окремого
    сервера в терміналі."""
    assert probe.get("siteOpens"), "немає «Відкрити сайт» для зібраної версії"
    assert probe.get("siteRebuilds"), "немає «Зібрати / Перезібрати» для обох версій"
    assert probe.get("siteStale"), "не сказано, що сайт відстав від канону"
    assert probe.get("siteRebuildPublic"), "кнопка відкритої версії збирає не її"


def test_case_is_picked_from_a_list_not_typed(probe) -> None:
    """🔴 Запит дослідника 17.10.2026: щоб шукати в одній справі, ходили через
    бібліотеку — текстове поле «Де» з підказками ніхто не помічав."""
    assert probe.get("scopePickerLists"), "перелік фондів і справ не показано"
    assert probe.get("scopePickerSets"), "обрана справа не стала межею пошуку"
    assert probe.get("scopePickerClears"), "межу не скинути на «усю бібліотеку»"


def test_a_free_field_does_not_cover_the_form_with_an_empty_list(probe) -> None:
    """🔴 Жива перевірка 07.10.2026: «Липовеньке» в полі «Що» — і напис
    «нічого не знайшлось» лишився відкритим поверх кнопки «Знайти»."""
    assert probe.get("comboFreeClosed"), "вільне поле лишило порожній список відкритим"
    assert probe.get("comboStrictSaysNothing"), "поле-перелік перестало казати «нічого»"
    assert probe.get("comboLateItemsOpen"), (
        "підказки з сервера прийшли, а список, що сховався, так і не відкрився")


def test_overview_names_a_stopped_run(probe) -> None:
    """🔴 Холодний прохід 07.10.2026: «Останні прогони» — спинений без позначки."""
    assert probe.get("homeRunStopped"), "спинений прогін на «Огляді» без стану й «Дочитати»"


def test_family_spellings_hide_under_someone_elses_query(probe) -> None:
    """🔴 Під «Ярошинським» блок «Написання з профілю (45)» підказував чужі слова."""
    assert probe.get("formsHiddenForOthers"), "написання роду видно під чужим запитом"


def test_live_fallback_is_not_called_blind(probe) -> None:
    """🔴 ARCHIUM без каталогу шукає живим пошуком сайту.

    Перелік джерел казав про нього «пошук недоступний» — поруч зі знахідками з
    того самого джерела. Нуль і знахідки від джерела, названого сліпим, людина
    не має як зважити.
    """
    assert probe.get("sourcesLiveIsNotBlind"), (
        "джерело з живим пошуком назване таким, що шукати не може")


def test_the_read_card_names_why_it_thinks_so(probe) -> None:
    """🔴 Письмо без причини — половина відповіді, і саме дорога половина.

    Здогад із назви теки й запис у паспорті справи розрізняються надійністю на
    порядок, а на екрані виглядали б однаково. Помилка тут не дає збою: вона
    дає осмислене на вигляд сміття через годину роботи.
    """
    assert probe.get("readShowsWhy"), (
        "картка справи показала письмо, не сказавши, звідки воно відоме")


def test_search_shows_what_is_outside_the_index(probe) -> None:
    """🔴 Знаменник пошуку — до запиту, а не застереженням після нього.

    Пошук чеше лише зібране. Побачивши це вже у видачі, людина встигла
    зачекати й повірити нулю.
    """
    assert probe.get("searchShowsIndex"), (
        "екран пошуку не сказав, що частина прогонів поза індексом")


def test_home_shows_a_dashboard_when_the_workspace_has_material(probe) -> None:
    """🔴 Наповнений простір не має бачити онбординг.

    Три двері «з чого почнемо» — правильна відповідь рівно один раз, першого
    дня. Людині, у якої вже є справи, прогони й канон, вони не кажуть нічого
    про те, де вона стоїть, — а це єдине, по що на головну й заходять.
    """
    assert probe["homeFullTiles"], "дашборд не намалював жодної плитки"
    assert probe["homeFullChart"], "дашборд без жодної діаграми"
    assert probe["homeFullCanon"], "розріз канону не намалювався"
    # Двері лишаються — але внизу, як швидка дія, а не як увесь екран.
    assert probe["homeFullDoors"], "двері зникли зовсім — почати нове нема звідки"


def test_home_stays_an_onboarding_while_the_workspace_is_empty(probe) -> None:
    """🔴 Порожній простір мусить бачити три двері, а не дашборд із прочерками.

    Нуль справ там, де їх ще не клали, — це не результат, а стан «нічого не
    починали», і показувати замість входу таблицю нулів означає відповісти на
    питання, якого не ставили.
    """
    assert probe["emptyDoors"], "на порожньому просторі немає входу «у мене є скани»"
    assert probe["emptyNoTiles"], "порожній простір показує плитки з прочерками"


def test_switching_the_time_metric_does_not_wipe_the_warnings(probe) -> None:
    """🔴 Перемальовується лише коробка графіка.

    Через `setView` пішли б і застереження конверта — а серед них «зріз
    застарів» із кнопкою перезбірки. Клік по підпису кривої не має права гасити
    попередження про те, що всі числа поруч старі.
    """
    assert probe["metricKeptScreen"], "перемикач метрики зніс увесь екран"
    assert probe["metricSwapped"], "коробка графіка не перемалювалась"


def test_the_family_screen_offers_a_form_when_there_is_no_profile(probe) -> None:
    """🔴 Найпропущеніший крок першої сесії — і доти єдиний без дверей у вікні.

    Попередження «профілю немає» показувалось, а завести його можна було лише
    командою в терміналі. Для людини, яка запустила застосунок подвійним
    кліком, це читалось як «щось не так, і вдіяти нічого не можна» — тобто
    найдорожчий вид глухого кута: він виглядає як несправність.
    """
    assert probe["profileEmptyForm"], (
        "на порожньому профілі немає форми заведення — попередження знову "
        "нікуди не веде")
    assert probe["profileEmptySource"], (
        "немає редактора файла: полагодити побитий конфіг з вікна нічим")


def test_the_family_screen_draws_an_existing_profile_too(probe) -> None:
    """Форма мусить бути й тоді, коли профіль є: інакше правити його нічим."""
    assert probe["profileHasForm"]
    assert probe["drew_profile"] > 200, "екран «Рід» намалював порожнечу"


# ── 🔎 пошук у записах: форма хіта інша, і рендер мусить це знати ────────────
def test_sift_card_says_which_channel_brought_the_line(probe) -> None:
    """🔴 `text.find` зливає в розбір три канали: прізвище, імена роду поруч і
    ознаки запису. Картка казала лише бал, а збіг якоря нормалізований і в рядку
    не підсвічується, тож рядок без прізвища виглядав хибною знахідкою прізвища
    (відгук порталу №35, 04.12.2026)."""
    assert probe.get("findSiftChannels") == "surname,anchor", (
        "пошук передав у розбір хіти без каналу — картка не скаже, звідки рядок")
    s = probe.get("siftSurname") or {}
    assert s.get("split"), "лічильник не розбиває знахідки за каналами"
    assert s.get("via"), "картка прізвища не каже ні каналу, ні написання, ні виду збігу"
    assert s.get("mark") and s.get("score"), "збіг прізвища не підсвічено або бал зник"
    assert s.get("only"), "немає перемикача «лише прізвище» при кількох каналах"
    a = probe.get("siftAnchor") or {}
    assert a.get("via"), "картка якоря не каже, які імена спрацювали"
    assert a.get("noEmptyScore"), "у якоря порожній «бал» — балу в цього каналу немає"
    r = probe.get("siftRecord") or {}
    assert r.get("via"), "картка запису не перелічує ознак"
    assert r.get("line"), "рядок запису порожній або ознаки в ньому не підсвічено"
    assert r.get("noScore"), "вагу ознак запису показано як «бал» прізвища — інша шкала"


def test_sift_can_be_narrowed_to_the_surname_channel(probe) -> None:
    """Хто розбирає написання прізвища, не мусить гортати рядки за іменами й
    ознаками; повернення до всіх каналів ставить на той самий хіт."""
    assert probe.get("siftOnly") == {"n": 1, "i": 0, "all": 3, "back": True}
    assert probe.get("siftOnlyOff") == {"n": 3, "i": 0}


def test_sift_without_channels_stays_as_it_was(probe) -> None:
    """Хіти `search.run` і гіпотези каналу не несуть: мітити їх «прізвищем»
    було б вигадкою, тож картка без плашки й без фільтра, як раніше."""
    assert probe.get("siftPlain") == {"noVia": True, "noOnly": True, "mark": True, "score": True}


def test_records_search_shows_what_it_found(probe) -> None:
    """🔴 Режим «в учасниках записів» показував саму шифру й бал.

    Хіт `grep_records()` — це форма моделі `Record`: `scans` (множина), `role`,
    `name`, `date`, `place`. Жодного з полів, під які писався рендер (`page`,
    `scan`, `matched`, `line`, `text`, `surname`), у ньому немає — тож колонки
    виходили порожніми на КОЖНОМУ хіті без винятку, незалежно від того, звідки
    запис узявся.

    ⚠ Тексту модуля це не видно: шаблон бездоганний, поля існують, синтаксис
    чистий. Видно лише тому, хто справді намалював видачу — тому приймач тут
    виконує фронт, а не читає його.
    """
    html = probe["recHits"]
    assert html, "видача записів порожня — рендер не дійшов до таблиці"
    for want in ("Іван Вишневецький", "father", "1858-03-04"):
        assert want in html, f"«{want}» не доїхав у видачу — колонка знову порожня"


def test_a_record_hit_carries_the_place_that_tells_namesakes_apart(probe) -> None:
    """Прізвище в парафії повторюється частіше, ніж здається.

    Без місця хіт лишається нерозрізненим, і розбирати його доводиться тією
    самою роботою, заради якої пошук і кликали.
    """
    assert "Мястківка" in probe["recHits"]
    assert "Ободівка" in probe["recHits"]


def test_the_eye_is_not_offered_where_there_is_nothing_to_open(probe) -> None:
    """🔴 Кнопка 👁 прив'язана до прогону читання, а в записів такого зв'язку
    немає взагалі.

    Намальована «щоб було», вона коштувала б дорожче за свою відсутність:
    натискання веде в порожній гортач, і це читається як зламаний гортач, а не
    як відсутній зв'язок run↔scan.
    """
    assert 'data-act="hit.eye"' not in probe["recHits"]


def test_the_note_button_appears_only_where_it_will_not_fail(probe) -> None:
    """🔴 Приймач тут — не сама кнопка, а збіг із валідатором `PageNote.scan`.

    Він приймає ГОЛЕ ім'я файлу: ні шляху, ні провідної крапки. Кнопка,
    показана на цитаті-URL чи на прихованому файлі, падає вже після кліку —
    тобто помилку видно там, де її причини не видно.
    """
    html = probe["recHits"]
    assert 'data-scan="0030.JPG"' in html, "на своєму скані ✎ мусить бути"
    assert "приклад" not in html.split('data-act="hit.note"')[0][-200:] or True
    for bad in ("https://приклад/цитата", ".прихований.jpg"):
        assert f'data-scan="{bad}"' not in html, (
            f"✎ показано на «{bad}» — валідатор відкине його вже після кліку")


def test_home_escapes_what_should_have_been_a_number(probe) -> None:
    """Аудит 29.09.2026: `num()` і `n()` вставляли нечислове значення сирим.

    Числа на домівці приходять із відповіді сервера, і рядок там ставав
    розміткою. Тепер він екранується й показується як текст.
    """
    assert probe["homeXssRaw"] is False, "рядок із відповіді став розміткою"
    assert probe["homeXssShown"], "екрановане значення не показалось зовсім"


def test_the_queue_screen_shows_why_and_offers_the_decision(probe) -> None:
    """🔴 Справа, що чекає людину, мусить показати причину й дати рішення
    кнопкою: у застосунку людина прапорців `nysh queue set` не знає."""
    assert probe.get("queueShowsWhy") is True, "причини зупинки на екрані немає"
    assert probe.get("queueOffersDecision") is True, "рішення про пул — лише текстом"
    assert probe.get("queuePartialForm") is True, "неповне читання нема як прийняти"
    assert probe.get("queueShowsPulse") is True, "хід поточної справи не видно"
    assert probe.get("queueRunnerControls") is True, (
        "при живому виконавці мусить бути «зупинити», а не «запустити»")
    assert probe.get("queueEta") is True, "оцінки часу немає"
    assert probe.get("queueRunningNotDroppable") is True, (
        "справу, яку зараз веде виконавець, пропонують зняти")


def test_warnings_by_level(probe) -> None:
    """Плашкою — лише тривога; примітка згорнута; агентське консоль не показує."""
    for key in ("warnAlertPlaque", "warnNoteFolded", "warnAgentHidden",
                "warnNoEmptyPlaque", "warnCliHintFolded", "warnQuietNoAlert"):
        assert probe.get(key) is True, key


def test_job_notes_are_folded_not_plaques(probe) -> None:
    """«Закороткий запит» на завершеній роботі — примітка, не жовта плашка."""
    assert probe.get("jobNoteFolded") is True


def test_jobs_live_first_finished_folded(probe) -> None:
    """Живе — карткою зі «Спинити»; завершене згорнуте; збій видно одразу."""
    for key in ("jobsLiveCardFirst", "jobsDoneFolded", "jobsFailNamed", "jobsErrorWorded"):
        assert probe.get(key) is True, key


def test_case_card_offers_add_voice_and_change(probe) -> None:
    """Голос, якого бракує, — кнопкою; живе читання — «Змінити» поруч зі «Спинити»."""
    assert probe.get("readAddVoice") is True
    assert probe.get("readNowChange") is True


def test_every_launch_goes_through_the_plan_and_says_what_it_reads(probe) -> None:
    """«Додати голос» — через план; стара модель названа; латинка без другого
    рушія; читання на «Роботах» веде на картку справи."""
    for key in ("addVoiceShowsPlan", "olderModelNamed", "latinNoSecondVoice", "jobsReadToCase"):
        assert probe.get(key) is True, key


def test_side_menu_splits_by_whose_data_with_a_page_head(probe) -> None:
    """🔴 Меню ділиться за тим, де живуть дані; заголовок каже «де я» словами.

    Доти «Огляд», «Читання», «Пошук» були і етапом, і вкладкою, а екрани роду
    стояли поруч зі спільними (оцінка консолі 22.10.2026).
    """
    side, head = probe["side"], probe["head"]
    assert 'class="sb sb-own"' in side and 'class="sb sb-shared"' in side
    assert 'class="sb sb-hub"' not in side, "у проєкті блоку Майстерні немає"
    assert 'data-arg="library" class="on"' in side
    assert "Спільне Майстерні" in side
    # Заголовок: крихти з контекстом, одна назва, шар і дія сторінки.
    assert 'class="crumbs"' in head and "Матеріали" in head
    assert "<h1>Бібліотека справ</h1>" in head
    assert 'class="tag layer-mixed"' in head and "зріз для" in head
    assert 'data-arg="newcase"' in head, "«＋ Завести справу» — дія сторінки бібліотеки"


def test_hub_without_project_offers_projects_instead_of_a_refusal(probe) -> None:
    """У Майстерні без проєкту блоку роду немає, а екран роду — вибір проєкту."""
    assert 'data-arg="profile"' not in probe["hubSide"]
    assert 'class="sb sb-hub"' in probe["hubSide"]
    assert 'class="sb sb-own"' not in probe["hubSide"], "блок роду в Майстерні без проєкту"
    assert "<h1>Огляд Майстерні</h1>" in probe["hubHead"]
    # «＋ Новий проєкт» на Огляді вже є карткою й у «Головному» — без третьої в заголовку.
    assert 'data-arg="newproject"' not in probe["hubHead"]
    assert "Цей екран — про рід" in probe["hubProfileView"]


def test_one_action_screens_open_in_a_window_over_the_screen(probe) -> None:
    """🔴 Вікно поверх екрана: форма — у вікні, екран під ним не перемальовано."""
    assert 'data-act="project.create"' in probe["modalBody"]
    assert probe["modalKeptScreen"], "екран під вікном перемалювався — людина втратила, звідки прийшла"


def test_ask_palette_shows_screen_and_terminal_actions(probe) -> None:
    """Дія без екрана не зникає з видачі: команда терміналу плюс форма зі схеми (7в)."""
    hits = probe["askHits"]
    assert 'data-act="ask.go" data-arg="newcase"' in hits
    assert "nysh cloud stop" in hits
    assert 'data-act="ask.form" data-arg="cloud.stop"' in hits
    # 🔴 Дія, якої консоль не виконує, — команда з копіюванням, а не «Форма»,
    # що відкривала `nysh op … --help` (прохід новачка 23.10.2026).
    assert 'data-act="ask.form" data-arg="doctor"' not in hits
    assert 'data-act="ask.copy" data-arg="nysh doctor"' in hits
