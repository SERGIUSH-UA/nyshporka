/**
 * Нишпорка — браузерне обличчя.
 *
 * 🔴 реєстр дій, а не глобали й інлайн-onclick. У попередньому конвеєрі 26
 * файлів клали функції у `window` і вішали `onclick="doThing()"` прямо в
 * розмітці. Колізія імен між двома файлами не видна ні в дифі, ні в консолі:
 * пізніший просто перекриває раніший, і кнопка починає робити чуже. Тут кнопка
 * несе `data-act="ім'я"`, а обробники живуть у `ACTIONS`; невідома дія —
 * гучна помилка, а не тиша.
 *
 * 🔴 без збирача, і це рішення, а не лінощі. Збирач у застосунку, який ставлять
 * подвійним кліком, означає Node у складі релізу або зібраний бандл у git.
 * Три речі, заради яких він був потрібен, вирішені інакше: хеші імен — версією
 * у запиті (її дає сам сервер), переклад — словником нижче, типи форм — тим,
 * що фронт бере схеми операцій із `/api/ops`, а не переписує поля руками.
 * Останнє сильніше за згенеровані типи: переписане може протухнути, взяте з
 * сервера — ні.
 *
 * Компоненти, спільні з консоллю приватного конвеєра, приходять із `/ui/**` —
 * теки, яку сервер монтує з пакета. Це не «бібліотека для гарного вигляду»:
 * доти обидві морди мали власні значки, власний перемикач теми й власні
 * контролі, і розходились вони тихо.
 */
import { initTheme, cycleTheme } from '/ui/theme.js';
import { LANG, LANGS, ENABLED, setLang, t } from './core/strings.js';
import { esc, el, setView, curGen, alive, labelCells } from './core/view.js';
import { ACTIONS, KEYS, SCREENS, PAGERS, screenOfOp } from './core/registry.js';
import { ST } from './core/state.js';
import { SECTIONS, loadSections, show, goto,
  refreshJobs, watchJobs, foldGroup, currentScreen, sideBtnState } from './core/nav.js';

// 🔴 Міст до файлової системи ставиться ДО екранів: він реєструє дію кнопки
// вибору шляху, а екрани цю кнопку вже малюють. Порядок тут значення не має
// (реєстри наповнюються на завантаженні), але рядок стоїть явно з тієї самої
// причини, що й екрани нижче: без нього кнопка є, а натискати нічого.
import './core/paths.js';
import { fillHeader } from './core/header.js';

// 🔴 Екрани імпортуються заради реєстрації: кожен модуль дописує себе в
// `SCREENS`/`ACTIONS`. Без цього рядка екран існує у файлі й не існує в
// застосунку — рівно та тиша, проти якої зроблено реєстр.
import './screens/home.js';
import './screens/profile.js';
import './screens/sources.js';
import './screens/cases.js';
import './screens/library.js';
import './screens/frames.js';
import './screens/geog.js';
import './screens/fonds.js';
import './screens/search.js';
import './screens/sift.js';
import './screens/eye.js';
import './screens/view.js';
import './screens/read.js';
import './screens/runs.js';
import './screens/queue.js';
import './screens/export.js';
import './screens/site.js';
import './screens/sets.js';
import './screens/label.js';
import './screens/jobs.js';
import './screens/settings.js';
import './screens/update.js';
import './screens/feedback.js';
import './screens/welcome.js';
import './screens/adopt.js';
import './screens/project.js';
import './screens/canon.js';
import './screens/hyp.js';
import './screens/research.js';
import './screens/history.js';
import './screens/cloud.js';
import './screens/share.js';
import './screens/evidence.js';

Object.assign(ACTIONS, {
  nav: (_ev, elm) => show(elm.dataset.arg),

  /**
   * Порада конверта «→ далі»: перейти туди, де цю операцію роблять.
   *
   * 🔴 Кнопка веде, а не виконує. Половина порад називає операції, які без
   * аргументів виконати неможливо (`geog.card` без картки, `read.plan` без
   * теки), і кнопка, що мовчки падає, гірша за її відсутність: вона обіцяє
   * дію й забирає хід.
   */
  next: (_ev, elm) => {
    const scr = screenOfOp(elm.dataset.arg);
    if (!scr) return undefined;
    // Порада, що знає запит, відкриває екран уже з ним (`data-seed`).
    let seed;
    try { seed = elm.dataset.seed ? JSON.parse(elm.dataset.seed) : undefined; } catch { seed = undefined; }
    return seed ? goto(scr, seed) : show(scr);
  },

  /**
   * Гортання будь-якого списку. Який саме — вирішує відкритий екран.
   *
   * 🔴 Смуга сторінок однакова скрізь, тож дія теж одна. Своя дія на кожен
   * список означала б рядок реєстрації, який можна забути, — а забута дія
   * мовчить, і мовчання читається як поламана кнопка.
   */
  page: (_ev, elm) => {
    const fn = PAGERS[(location.hash || '').slice(1)];
    return fn ? fn(Number(elm.dataset.arg)) : undefined;
  },

  /** Група бічного меню: розкрити чи згорнути. Розкриті пам'ятаються. */
  'side.fold': (_ev, elm) => foldGroup(elm.dataset.arg),

  /** ☰ на телефоні: висунути меню чи сховати (тінь поруч теж ховає). */
  'side.toggle': () => {
    const cl = document.body.classList;
    if (cl.contains('side-open')) cl.remove('side-open'); else cl.add('side-open');
    sideBtnState();
  },

  /** Тема: авто → світла → темна → авто. Значок показує поточний режим. */
  'theme.cycle': () => cycleTheme(),

  /** Мова: перелік мов порталу, без вимкнених (`DISABLED` у strings.js). */
  'lang.set': (_ev, elm) => {
    if (!ENABLED.includes(elm.value) || elm.value === LANG) return;
    setLang(elm.value);
    location.reload();
  },
});

// Перемикач мов. Перелік — із strings.js, а не з розмітки: там же лежать
// словники, і мова без словника в перемикач не потрапить.
function fillLangs() {
  const sel = el('lang-sel');
  if (!sel) return;
  const gear = document.querySelector('header [data-arg="settings"]');
  if (gear) gear.title = t('nav.settings');
  sel.title = t('lang.choose');
  sel.setAttribute('aria-label', t('lang.choose'));
  sel.innerHTML = LANGS.filter(([c]) => ENABLED.includes(c)).map(([c, name]) =>
    `<option value="${c}"${c === LANG ? ' selected' : ''}>${esc(name)}</option>`).join('');
}

// Одна точка входу на всі кліки й сабміти. `data-act` — єдиний спосіб повісити
// поведінку; інлайн-onclick у розмітці немає ніде.
function dispatch(ev) {
  const elm = ev.target.closest('[data-act]');
  if (!elm) return;
  // 🔴 Форма реагує тільки на `submit`. Без цієї межі будь-яка подія з поля
  // всередині `<form data-act="…">` спливала б до самої форми й кликала її
  // дію — а та бере `new FormData(ev.target)`, де `ev.target` уже поле, не
  // форма: `TypeError: parameter 1 is not of type 'HTMLFormElement'`.
  //
  // ⚠ Той самий шлях через `click` мав наслідок, гірший за виняток: клік по
  // чекбоксу «узяти теку під облік» діставав `ev.preventDefault()` від дії
  // форми, і браузер скасовував перемикання — галочку неможливо було
  // поставити взагалі, і виглядало це як мертвий чекбокс, а не як помилка.
  if (ev.type !== 'submit' && elm.tagName === 'FORM') return;
  // 🔴 Те саме для полів: їхня подія — `change` (або `input` із `data-live`),
  // а не `click`. Диспетчер висить на обох, тож клік по `<select>`/чекбоксу
  // давав два проходи: один зі старим значенням (у момент кліку), другий зі
  // свіжим. Клік у текстове поле просто щоб поставити каретку теж запускав
  // повний прохід по бібліотеці. Видимої вади не було — її ховав `_libSeq`, —
  // зате кожна взаємодія коштувала вдвічі, а на 1200 справах це відчутно.
  if (ev.type === 'click'
      && ['INPUT', 'SELECT', 'TEXTAREA', 'OPTION'].includes(elm.tagName)) return;
  const name = elm.dataset.act;
  const fn = ACTIONS[name];
  if (!fn) {
    // 🔴 Гучно. Мовчазний «нічого не сталось» — це та сама вада, що й колізія
    // глобалів: кнопка є, натискається, і не робить нічого.
    console.error(`невідома дія: ${name}`);
    alert(`невідома дія: ${name}`);
    return;
  }
  // ⏳ Дія, що вже йде, вдруге не запускається. Доти більшість кнопок
  // (черга, хмара, корені, розділи) приймали друге натискання, поки летів
  // перший запит, — і операція виконувалась двічі. `aria-busy`, а не
  // `disabled`: частина обробників свідомо лишає кнопку вимкненою після
  // успіху, і зняти чужу вимкненість тут означало б зламати їм це.
  if (elm.getAttribute('aria-busy') === 'true') { ev.preventDefault(); return; }
  const res = fn(ev, elm);
  if ((ev.type === 'click' || ev.type === 'submit') && res && typeof res.then === 'function') {
    elm.setAttribute('aria-busy', 'true');
    const done = () => elm.removeAttribute('aria-busy');
    res.then(done, (err) => { done(); throw err; });
  }
}
document.addEventListener('click', dispatch);
document.addEventListener('submit', dispatch);
// Селекти й чекбокси клік не диспетчить: `change` — це їхня подія. Без цього
// фільтр із випадним списком виглядає робочим і мовчки нічого не міняє.
document.addEventListener('change', dispatch);

/**
 * Набір у полі — окремо, і завжди з паузою.
 *
 * ⚠ Без дебаунса кожна натиснута клавіша — окремий запит: десять символів
 * прізвища дають десять проходів по бібліотеці, і останній не обов'язково
 * повертається останнім. Пауза прибирає більшість, порядок відповідей
 * стереже лічильник на боці екрана.
 *
 * Реагують лише поля з `data-live`: решта чекає на `change`, тобто на те, що
 * людина закінчила вводити.
 */
let _liveTimer = null;
document.addEventListener('input', (ev) => {
  const elm = ev.target.closest('[data-act][data-live]');
  if (!elm) return;
  clearTimeout(_liveTimer);
  const gen = curGen();
  _liveTimer = setTimeout(() => {
    // 🔴 За 250 мс людина могла піти з екрана. Тоді поле вже від'єднане, але
    // `data-act` на ньому лишився — дія викликалась і читала `(el('lib-q') ||
    // {}).value`, тобто порожньо, і мовчки скидала збережений фільтр
    // бібліотеки. Наступний вхід у бібліотеку показував «нічого не набрано».
    if (!alive(gen) || !document.contains(elm)) return;
    dispatch(ev);
  }, 250);
});

// ── клавіші ──────────────────────────────────────────────────────────────────
/**
 * Гарячі клавіші розбору.
 *
 * 🔴 Свій роутер, а не спільний із консоллю: там він знає про лабораторні
 * вкладки (банк розмітки, синтетику) і тягне їх за собою імпортом. Спільним
 * шаром він стати не може, і копіювати його сюди означало б привезти
 * півсотні прив'язок до екранів, яких тут немає.
 *
 * ⚠ Клавіші діють лише там, де не вводять текст. Інакше «н» у полі прізвища
 * гортало б знахідки замість того, щоб набиратись, — і виглядало б це як
 * поламане поле, а не як гаряча клавіша.
 */

document.addEventListener('keydown', (ev) => {
  const tag = (ev.target.tagName || '').toLowerCase();
  if (tag === 'input' || tag === 'textarea' || tag === 'select'
      || ev.target.isContentEditable) return;
  if (ev.ctrlKey || ev.altKey || ev.metaKey) return;
  const screen = (location.hash || '#home').slice(1);
  const fn = (KEYS[screen] || {})[ev.key];
  if (!fn) return;
  ev.preventDefault();
  fn();
});

// ── старт ────────────────────────────────────────────────────────────────────
/**
 * Екран з адреси — разом із посівом, якщо адреса його несе.
 *
 * `#view?run=…&page=…&line=…&full=1` — посилання ззовні застосунку: так
 * картка статичного аркуша кандидатів (`nysh text sheet`) відкриває сторінку
 * хіта цілком. Файл лежить на диску й сам сканів не несе — важив би десятки
 * мегабайт, — тож за сторінкою він іде сюди.
 *
 * Посів іде в `ST`, а в адресі лишається голе ім'я екрана (`show()` його
 * переписує): «Назад» і оновлення сторінки не відкривають читалку вдруге.
 */
function routeHash() {
  const raw = (location.hash || '#home').slice(1);
  const [screen, query] = raw.split('?');
  if (screen === 'view' && query) {
    const q = new URLSearchParams(query);
    const line = q.get('line');
    ST.view = {
      run: q.get('run') || '',
      page: q.get('page') || '',
      line: line !== null && line !== '' && !Number.isNaN(Number(line)) ? Number(line) : null,
      full: q.get('full') === '1',
    };
  }
  return screen || 'home';
}

async function boot() {
  document.querySelectorAll('[data-i18n]').forEach((n) => {
    n.textContent = t(n.dataset.i18n);
  });
  // Кнопки-значки (☰, ⚙): підказка й ім'я для читалки екрана — зі словника.
  document.querySelectorAll('[data-i18n-title]').forEach((n) => {
    n.title = t(n.dataset.i18nTitle);
    n.setAttribute('aria-label', n.title);
  });
  // Тема — перед мережею: вона малює кнопку в шапці й вішає слухач системної
  // налаштованості, і затримка тут дала б видимий стрибок вигляду вже після
  // того, як сторінка намальована.
  const theme = (mode) => `${t('set.theme')}: ${t(`wc.theme.${mode}`)}`;
  initTheme({ auto: theme('auto'), light: theme('light'), dark: theme('dark'),
              next: t('set.theme.next') });
  fillLangs();
  // Шапка: проєкт, «Що зробити?», «Працює N», профіль Супряги (`core/header.js`).
  fillHeader();
  // Спершу довідка про секції, і лише потім екран: інакше перший показ ішов би
  // з порожнім переліком, тобто пускав би на екран, якого в цьому просторі немає.
  await loadSections();
  // 🔴 «Назад» браузера мусить вести назад. `show()` пише в
  // `location.hash` при кожному переході, тобто історія накопичується —
  // а слухача не було жодного, і кнопка змінювала адресу, лишаючи на
  // екрані те саме. Адресний рядок при цьому починав описувати не той
  // екран, що показано, і за ним ішли гортання сторінок (`data-act=page`)
  // та гарячі клавіші — обидва читають хеш.
  //
  // ⚠ Порівняння з `currentScreen()` — це захист від рекурсії: власний
  // запис `show()` у хеш теж збуджує подію, і без нього кожен перехід
  // викликав би себе вдруге.
  //
  // ⚠ Посів (`ST[screen]`, див. `goto`) в адресу не потрапляє, тож екран,
  // відкритий кнопкою «Назад», малюється зі свого порожнього стану — як
  // при переході за посиланням ззовні.
  //
  // ⚠ Слухач стоїть ДО першого показу: показ чекає, доки екран домалюється,
  // і повільний перший екран («Віддати», що дотягує свіжий перелік) доти
  // не пускав ні за адресою, ні «Назад» (замір 23.10.2026).
  window.addEventListener('hashchange', () => {
    const raw = (location.hash || '#home').slice(1);
    const want = routeHash();
    if (want && (want !== currentScreen() || raw.includes('?'))) show(want);
  });
  await show(routeHash());
  // Таблиці-картки на телефоні дістають підписи з заголовків, хоч би як екран
  // перемальовувався (повністю чи лише рядки — `swapHtml`).
  if (typeof MutationObserver === 'function') {
    for (const id of ['view', 'dlg-body']) {
      const root = document.getElementById(id);
      if (root && root.nodeType) {
        new MutationObserver(() => labelCells(root)).observe(root, { childList: true, subtree: true });
      }
    }
  }
  watchJobs();
}
boot();
