"""🗂 Композиція екранів (перекрій консолі, R2) у Node.

Огляд Майстерні — продовження роботи, а не моніторинг; діагностика — на «Стані
Майстерні»; Бібліотека — одна підписана дія в рядку; Читання — кроки й рядок
наслідку. Майстерня з вигаданими проєктами, справи `TEST/…`.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest
from _front import FRONT_DIR, SHARED_DIR
from test_front_boots import STUB

pytestmark = pytest.mark.skipif(shutil.which("node") is None,
                                reason="node немає — виконати фронт нічим")

PROBE = r"""
import './_stub.js';
globalThis.location.pathname = '/';
globalThis.location.search = '__SEARCH__';
document.body.dataset.token = 'tok';
const stubFetch = globalThis.fetch;
const MINE = '__PID__';
const PROJECTS = { projects: [
  { id: 'sydoruk', name: 'Рід Сидоруків', kind: 'family', color: '#aa3300', glyph: 'С' },
  { id: 'kovalchuk', name: 'Рід Ковальчуків', kind: 'family', color: '#0055aa', glyph: 'К' }],
  current: MINE || null, default: null, hub_only: true, hub_id: '_hub' };
const row = (key, stage, by) => ({ key, shifra: key, title: 'Сповідка', htr_stage: stage,
  searched_by: by, verdict: '', on_disk: true, frames: 9, path: 'data/raw/' + key, fond: '1' });
const DATA = {
  'home.pulse': { workspace: { root: 'X' }, registry: { built: true, cases: 3, frames: 9, unfiled: 2, bundles: 1 },
    reading: { ok: true, runs: 1, pages: 5, by_engine: [], by_model: [],
      last: [{ shifra: 'ТЕСТ 1-1-1', pages: 5, frames: 9, state: 'done', model: 'm', updated: '2026-10-20T10:00:00' }] },
    search: {}, eye: {}, history: [], pulse: {}, machine: { ok: true, ready: true }, agent: { connected: true } },
  'home.machine': { ok: true, ready: true },
  'project.list': { projects: [
    { id: 'sydoruk', name: 'Рід Сидоруків', kind: 'family', persons: 1, hypotheses: { open: 1 } },
    { id: 'kovalchuk', name: 'Рід Ковальчуків', kind: 'family', persons: 0, hypotheses: {} },
    { id: 'old', name: 'Старе замовлення', kind: 'order', archived: true }] },
  'library.list': { built: true, cases: [
      row('TEST/1/1/1', 'none', {}),
      row('TEST/1/1/2', 'pysar', {}),
      row('TEST/1/1/3', 'pysar', { sydoruk: '2026-10-20T10:00' })],
    shown: 3, total: 3, page: 0, pages: 1, library_total: 3, facets: {},
    summary: { all: 3, has_layers: true }, kinds: {} },
  'htr.case_info': { shifra: 'ТЕСТ 1-1-1', title: 'Сповідка', frames: 9, script: 'cyrillic',
    script_trust: 'fixed', models: {}, engines: [], done: {}, gaps: [] },
  'queue.status': { items: [], runner: null, counts: {} },
  'share.suggest': { rows: [], count: 0, total: 0, summary: {}, refreshing: true },
  'share.pull': { count: 2, of: 9, found: [
    { shifra: 'ТЕСТ 1-1-1', pages: '12', taken: true }, { shifra: 'ТЕСТ 1-1-2', pages: '8', taken: false }] },
  'notices.state': { installed: '0.36.2', latest: '0.37.0', newer: true, badge: 4, logged_in: true,
    settings: { updates: false, supriaha: true }, checked_at: 1792700000,
    releases: [{ version: '0.37.0', title: 'Дзвіночок і оновлення', summary: 'Нова сторінка оновлень.', date: '2026-10-23',
      url: 'https://nyshporka.online/onovlennia/nyshporka-0-37-0', release: '' }],
    models: [{ id: 'pysar-cyr-v28', label: 'Писар v28', size: 300000000, reason: 'update' }],
    supriaha: { unread: 2, items: [{ id: 7, kind: 'novyna', title: 'Вийшла 0.37', url: 'https://nyshporka.online/x',
      count: 1, alert: false, at: '2026-10-23T10:00:00Z', read: false }] } },
  'runs.list': { runs: [{ name: 'tst_pysar', shifra: 'ТЕСТ 1-1-1', title: 'Сповідка 1801', model: 'pysar_cyr_v28.pt',
    pages_done: 12, updated: '2026-10-20T10:00:00', case_key: 'TEST/1/1/1' }], shown: 1, total: 1 },
  'read.plan': { plan: { frames: 9, script: 'cyrillic', model: 'models/pysar_cyr_v19.pt',
    voices: [], out_dir: 'reports/htr/t1' } },
};
globalThis.fetch = async (url, opts) => {
  const u = String(url);
  if (u.includes('/api/jobs/wait')) return new Promise(() => {});
  if (u.endsWith('/api/projects')) return { ok: true, status: 200, json: async () => PROJECTS };
  const name = u.split('/api/op/')[1] || '';
  if (name && Object.hasOwn(DATA, name)) {
    return { ok: true, status: 200, json: async () => ({ ok: true, v: 1, warnings: [], data: DATA[name] }) };
  }
  return stubFetch(url, opts);
};
const tick = (ms = 40) => new Promise((r) => setTimeout(r, ms));
const view = () => document.getElementById('view').innerHTML || '';
const { SCREENS, ACTIONS } = await import('./core/registry.js');
await import('./app.js');
await tick(200);
const nav = await import('./core/nav.js');
nav.setSections({ hub_only: !MINE });
const { ST } = await import('./core/state.js');
const out = {};
if (!MINE) {
  await SCREENS.home(); await tick(120); out.home = view();
  out.cards = document.getElementById('hub-cards').innerHTML || '';
  await SCREENS.status(); await tick(80); out.status = view();
  await SCREENS.projects(); await tick(80); out.projects = view();
  await SCREENS.status(); await tick(80);
  const beforeCheck = view();
  DATA['setup.check'] = { level: 'warn', ready: false, checks: [], sample_case: true, sample_available: false };
  await ACTIONS['home.demo'](); await tick(80);
  out.statusKept = view() === beforeCheck;
  out.checkBox = document.getElementById('dlg-body').innerHTML || '';
}
await SCREENS.library(); await tick(80); out.library = view();
if (MINE) {
  ST.read = { case_dir: 'data/raw/TEST/1/1/1' };
  await SCREENS.read(); await tick(120);
  out.readCard = view();
  await ACTIONS['read.plan']({ preventDefault() {}, target: { querySelector: () => null } });
  await tick(120);
  out.plan = document.getElementById('hits').innerHTML || '';
  await SCREENS.library(); await tick(80);
  await ACTIONS['lib.verdict'](null, { dataset: { arg: 'TEST/1/1/2' } });
  out.verdict = view();
  await SCREENS.queue(); await tick(80);
  out.queue = view();
  const EV = await import('./screens/evidence.js');
  EV.openEvidence({ case: 'TEST/1/1/2', page: '4', line: 3, card: 'I9001' });
  out.evidence = document.getElementById('dlg-body').innerHTML || '';
}
const V = await import('./core/view.js');
const td = { dataset: {} };
const own = { dataset: { l: 'своє' } };
const table = { querySelectorAll: (q) => (q === 'thead th'
  ? [{ textContent: ' Шифра ' }, { textContent: 'Стан' }] : [{ children: [td, own] }]) };
V.labelCells({ querySelectorAll: (q) => (q === 'table.tbl-cards' ? [table] : []) });
out.labels = [td.dataset.l, own.dataset.l];
const BT = await import('./core/bits.js');
const refs = { I9001: 'Іван Сидорук', PL9001: 'Городківка' };
out.named = BT.named('Чоловік I9001, [[PL9001]], [[I9002|Петро]], **важливо**, I9999', refs);
out.namedTwice = BT.named('[[I9001]] — це I9001', refs);
out.namedRest = BT.named('дочка Никити I9036, а свідок I9001, син Никити [[I9036]]', { I9036: 'Никита Леонтійович Сидорук', I9001: 'Іван Сидорук' });
out.day = [BT.fmtDay('2026-07-23T00:00:00Z'), BT.fmtDay('1993-08-28'), BT.fmtDay('1850')];
out.rels = BT.fieldValue('child_relations', { I9001: { father: 'birth', mother: 'step' },
  I9002: { father: 'adopted', mother: 'adopted' }, I9036: { father: 'unknown', mother: 'birth' } });
out.relsNamed = BT.named(out.rels, refs);
out.forms = BT.fieldValue('name_variants', [{ form: 'Городківка' }, { form: 'Городковка' }]);
out.models = ['logofet_ro_v9.safetensors', 'regent_v2.safetensors', 'pysar_x18_v1.pt', 'pysar_cyr_v28.pt+diak_v10.mlmodel', 'other_thing_v3.pt'].map((m) => BT.modelName(m));
out.md = BT.mdLite(['Вступ', '', '| Справа | Сторінок |', '|---|---|', '| [[I9001]] | 12 |', '',
  'Кінець'].join(String.fromCharCode(10)), refs);
{ const asked = []; const f0 = globalThis.fetch;
  globalThis.fetch = async (url, opts) => { if (String(url).includes('runs.list')) asked.push(JSON.parse(opts.body || '{}')); return f0(url, opts); };
  await import('./screens/view.js'); ST.view = null; await SCREENS.view(); await tick(60);
  out.viewEmpty = (document.getElementById('view-recent') || {}).innerHTML || ''; out.runsAsked = asked.slice();
  asked.length = 0; await import('./screens/runs.js'); await SCREENS.runs(); await tick(40);
  await ACTIONS['runs.filter'](); await ACTIONS['runs.filter'](); await tick(40);
  out.runsAskedScreen = asked.slice(); globalThis.fetch = f0; }
{ const BL = await import('./core/bell.js'); await BL.bellLoad(); await tick(20);
  out.bellN = (document.getElementById('bell-n') || {}).textContent || '';
  out.bellHidden = !!(document.getElementById('bell-n') || {}).hidden;
  out.bellMenu = BL.bellMenu();
  await import('./screens/update.js'); await SCREENS.update(); await tick(60); out.update = view(); }
{ const UP = await import('./screens/update.js');
  let n = 0; const f0 = globalThis.fetch;
  globalThis.fetch = async (url, opts) => {
    if (String(url).includes('/api/health')) {
      n += 1;
      if (n === 1) throw new Error('консоль закрита');
      return { ok: true, status: 200, json: async () => ({ ok: true, version: '0.36.1' }) };
    }
    return f0(url, opts);
  };
  out.reloaded = false;
  globalThis.location.reload = () => { out.reloaded = true; };
  UP.updating({ from: '0.36.1', to: '0.36.2', log: 'x.log' }, { every: 5 });
  await tick(1800);
  globalThis.fetch = f0; out.healthAsked = n; }
{ const asked = []; const f0 = globalThis.fetch;
  globalThis.fetch = async (url, opts) => {
    if (String(url).includes('feedback.send')) {
      const b = JSON.parse(opts.body || '{}'); asked.push(b);
      const data = b.confirm ? { id: 41, files: 0, url: 'https://nyshporka.online/kabinet/moi-vidhuky', sent: true }
        : { kind: b.kind, text: b.text, diag: b.diag ? { version: '0.37.0', os: 'Windows 11' } : {},
          files: [], logged_in: false, to: 'https://api.nyshporka.online/v1', sent: false };
      return { ok: true, status: 200, json: async () => ({ ok: true, v: 1, data, warnings: [], error: '' }) };
    }
    return f0(url, opts);
  };
  await import('./screens/feedback.js'); await SCREENS.feedback(); await tick(20);
  out.fbCompose = view();
  document.getElementById('fb-text').value = 'Гортач не відкривається';
  const sev = { prevented: false, preventDefault() { this.prevented = true; } };
  await ACTIONS['fb.preview'](sev); await tick(20); out.fbPrevented = sev.prevented;
  out.fbPreview = view();
  await ACTIONS['fb.send'](); await tick(20);
  out.fbDone = view(); out.fbAsked = asked.slice(); globalThis.fetch = f0; }
const SH = await import('./screens/share.js');
{ const t0 = Date.now(); await SCREENS.give(); out.giveMs = Date.now() - t0; }
{ const F0 = globalThis.FormData; globalThis.FormData = class { get() { return 'ТЕСТ'; } };
  await SCREENS.pull();
  await ACTIONS['pull.find']({ preventDefault() {}, target: { querySelector: () => null } });
  out.pullBox = document.getElementById('pull-box').innerHTML || ''; globalThis.FormData = F0; }
out.card = SH.cardRows({ title: 'Сповідка', years: [1801, 1803], places: ['Городківка', 'Липівка'],
  doc_type: 'confession', scans: { label: 'Зйомка М. Сидорука', url: 'https://example.org/x' } },
  { total: 120, source: 'бібліотека' });
out.cardNone = SH.cardRows({ frames_unknown: 'опису немає', scans: { label: '', url: 'javascript:alert(1)' } }, {});
console.log('@@' + JSON.stringify(out));
process.exit(0);
"""


def _run(tmp_path_factory, search: str, pid: str) -> dict:
    root = tmp_path_factory.mktemp("front-compose")
    shutil.copytree(FRONT_DIR, root, dirs_exist_ok=True)
    shutil.copytree(SHARED_DIR, root / "ui", dirs_exist_ok=True)
    for p in root.rglob("*.js"):
        depth = len(p.relative_to(root).parts) - 1
        prefix = "./" if depth == 0 else "../" * depth
        s = p.read_text(encoding="utf-8")
        s2 = re.sub(r"from '/ui/", f"from '{prefix}ui/", s)
        if s2 != s:
            p.write_text(s2, encoding="utf-8")
    (root / "_stub.js").write_text(STUB, encoding="utf-8")
    (root / "_probe.mjs").write_text(
        PROBE.replace("__SEARCH__", search).replace("__PID__", pid), encoding="utf-8")
    res = subprocess.run(["node", "--input-type=module", "-e",
                          f"await import({json.dumps((root / '_probe.mjs').as_uri())})"],
                         capture_output=True, cwd=root, encoding="utf-8", errors="replace",
                         timeout=120)
    line = next((x for x in res.stdout.splitlines() if x.startswith("@@")), "")
    assert line, "фронт не виконався:\n" + (res.stderr or res.stdout)[:3000]
    return json.loads(line[2:])


@pytest.fixture(scope="module")
def hub(tmp_path_factory) -> dict:
    return _run(tmp_path_factory, "", "")


@pytest.fixture(scope="module")
def proj(tmp_path_factory) -> dict:
    return _run(tmp_path_factory, "?p=sydoruk", "sydoruk")


def test_hub_overview_is_about_continuing_work(hub) -> None:
    """Проєкти → головні інструменти → числа → останні прогони; діагностики немає."""
    home = hub["home"]
    assert home.index('id="hub-cards"') < home.index('class="tools"'), "спершу проєкти"
    assert "Продовжити дослідження" in hub["cards"] and "Рід Сидоруків" in hub["cards"]
    assert 'class="tools"' in home and 'data-arg="read"' in home and 'data-arg="newcase"' in home
    assert 'data-arg="status"' in home, "діагностика — посиланням на «Стан Майстерні»"
    assert "ТЕСТ 1-1-1" in home, "останні прогони видно"
    assert "dash.reading.engines" not in home and "Рушії" not in home
    # Реєстр рахує ще нові теки й збірки — під плиткою «справ» видно, звідки різниця.
    assert "+ нових тек: 2 · збірок: 1" in home


def test_status_screen_carries_the_diagnostics(hub) -> None:
    assert "ТЕСТ 1-1-1" in hub["status"] and 'class="tools"' not in hub["status"]


def test_projects_screen_lists_all_and_archived_apart(hub) -> None:
    pj = hub["projects"]
    assert "Рід Ковальчуків" in pj and 'class="pj-arch"' in pj and "Старе замовлення" in pj


def test_library_row_has_one_labelled_action_and_more(hub, proj) -> None:
    lib = hub["library"]
    def row(html: str, key: str) -> str:
        return html[html.index(f'data-arg="{key}"'):].split("</tr>")[0]

    one, two = row(lib, "TEST/1/1/1"), row(lib, "TEST/1/1/2")
    assert 'data-act="lib.read"' in one and 'data-act="lib.find"' not in one, "непрочитану — читати"
    assert 'data-act="lib.find"' in two, "прочитану — шукати"
    assert 'data-act="lib.more"' in one and "⋯" in one
    # Вердикти проєктні: у Майстерні колонки немає.
    assert ">вердикт<" not in lib.split("</thead>")[0]
    assert ">вердикт<" in proj["library"].split("</thead>")[0]
    plib = proj["library"]
    three = row(plib, "TEST/1/1/3")
    assert 'data-act="lib.find"' not in three, "уже прошукане для роду — не «шукати»"
    assert 'id="lib-scope"' in plib and 'aria-pressed="true"' in plib


def test_reading_shows_steps_and_where_the_result_lands(proj) -> None:
    assert 'class="rd-step"' in proj["readCard"]
    plan = proj["plan"]
    assert plan.count('class="rd-step"') == 2, "кроки 3 і 4 — у плані"
    assert 'class="consequence"' in plan and "спільний матеріал" in plan and "Рід Сидоруків" in plan
    assert "<details" in plan.split("reports/htr/t1")[0], "тека результату — у подробицях плану"
    assert 'data-act="read.cloud"' in plan, "хмара — поруч із запуском, як вибір де читати"


def test_writing_actions_say_where_the_result_lands(proj) -> None:
    """Вердикт — для роду; доказ — у канон роду; черга — у спільне з підписом."""
    assert 'class="consequence"' in proj["verdict"] and "для «Рід Сидоруків»" in proj["verdict"]
    assert 'class="consequence"' in proj["evidence"] and "канон «Рід Сидоруків»" in proj["evidence"]
    assert 'class="consequence"' in proj["queue"] and "Замовник: Рід Сидоруків" in proj["queue"]


def test_cases_tile_leads_to_the_library(hub) -> None:
    """Плитка «справ» вела в «Нові теки» — там «нових тек немає» проти числа 3."""
    assert 'data-arg="library"' in hub["status"]
    assert 'data-arg="cases"' not in hub["status"].split('class="tiles"')[1].split("</div></div>")[0]


def test_machine_check_opens_over_the_status_screen(hub) -> None:
    assert hub["statusKept"], "перевірка машини замінила «Стан Майстерні»"
    assert "Читання поки не запуститься" in hub["checkBox"]


def test_verdict_form_without_a_verdict_does_not_offer_to_clear(proj) -> None:
    f = proj["verdict"]
    assert "оберіть рішення" in f and "зняти вердикт" not in f
    assert 'class="fld-l"' in f, "поля форми підписані"


def test_phone_cards_take_field_labels_from_the_table_head(hub) -> None:
    """Таблиця-картка на телефоні: підпис поля — з заголовка колонки, своє лишається."""
    assert hub["labels"] == ["Шифра", "своє"]


def test_canon_text_names_ids_and_renders_marks(hub) -> None:
    """ID → ім'я з `refs` (ID у підказці), вікі-посилання, жирне; невідомий ID лишається."""
    html = hub["named"]
    assert 'title="I9001">Іван Сидорук</span>' in html and "Городківка" in html and "Петро" in html
    assert "<b>важливо</b>" in html and "I9999" in html and "[[" not in html
    # 🔴 Той самий id у `[[…]]` і голим: друга заміна не сміє лізти в атрибут
    # першої (у назвах гіпотез проступав сирий HTML, QA 23.10.2026).
    twice = hub["namedTwice"]
    assert twice.count("<span") == 2 and "&gt;" not in twice and 'title="<' not in twice
    assert hub["day"] == ["23.07.2026", "28.08.1993", "1850"]
    assert hub["forms"] == "Городківка, Городковка", "варіанти назв, а не «записів: 2»"
    assert hub["rels"] == ("I9001 — мачуха; I9002 — усиновлювач, усиновлювачка; "
                           "I9036 — батько: зв'язок не встановлено"), "тип словами, рідний бік мовчить"
    assert "Іван Сидорук" in hub["relsNamed"] and "мачуха" in hub["relsNamed"]


def test_report_tables_are_tables(hub) -> None:
    md = hub["md"]
    assert '<table class="md-table">' in md and "<th>Справа</th>" in md and "Іван Сидорук" in md
    assert "---" not in md and "<p>Кінець</p>" in md


def test_supriaha_card_shows_labelled_fields(hub) -> None:
    """Картка Супряги у вікні — підписи полів, не сирі ключі й JSON (провтик 22.10.2026)."""
    c = hub["card"]
    assert "<dt>Назва</dt>" in c and "<dt>Жанр</dt>" in c and "сповідний розпис" in c
    assert "1801–1803" in c and "Городківка, Липівка" in c and "120" in c
    assert 'href="https://example.org/x"' in c and "Зйомка М. Сидорука" in c
    assert "doc_type" not in c and "{" not in c and "scans" not in c
    none = hub["cardNone"]
    assert "невідомо" in none and "опису немає" in none and "javascript" not in none


def test_give_does_not_wait_for_the_fresh_list(hub) -> None:
    """`refreshing: true` — екран повертається одразу, свіже дотягується без `await`.

    Показ екрана чекає, доки його функція завершиться; з очікуванням опитування
    «Віддати» не пускало на інший екран до 15 с (замір 23.10.2026).
    """
    assert hub["giveMs"] < 2000


def test_taken_case_is_marked_in_the_take_window(hub) -> None:
    """«Взяти з Супряги»: позначка — лише на взятій; кнопка лишається на обох.

    Журнал не знає тек, прибраних руками, тож забирати кнопку він не має права.
    """
    first, second = hub["pullBox"].split('<div class="lrow">')[1:]
    assert "ТЕСТ 1-1-1" in first and '<span class="tag ok">Уже взято</span>' in first
    assert "ТЕСТ 1-1-2" in second and "Уже взято" not in second
    assert all('data-act="pull.take"' in x for x in (first, second))


def test_hash_listener_is_set_before_the_first_screen() -> None:
    """Слухач адреси — до першого показу: повільний перший екран не блокує «Назад»."""
    app = (FRONT_DIR / "app.js").read_text(encoding="utf-8")
    assert app.index("addEventListener('hashchange'") < app.index("await show(routeHash());")


def test_empty_states_carry_a_miniature() -> None:
    """Порожній СТАН — з мініатюрою речі; видача пошуку («нічого не знайдено») — без."""
    want = {"screens/hyp.js": "emptyMini('lupa', t('hyp.none'))",
            "screens/queue.js": "emptyMini('lotok', t('queue.empty'))",
            "screens/project.js": "emptyMini('hodynnyk', t('ov.new.none'))",
            "screens/label.js": "emptyMini('kolba', t('sets.none'))",
            "core/nav.js": "emptyMini('derevo', t('project.none'))",
            "screens/fonds.js": "mini('arkhiv', 72)",
            "screens/cloud.js": "emptyMini('povitrulia', t('cloud.none.live'))",
            "screens/settings.js": "leadMini('kliuch', t('sect.why'))",
            "screens/sources.js": "leadMini('arkhiv', t('sources.why'))",
            "screens/canon.js": "emptyMini('kartky', t('canon.none'))",
            "screens/research.js": "emptyMini('sviy', t('rs.none'))",
            "screens/sift.js": "mini('syto', 48)",
            "screens/site.js": "mini('hata', 48)",
            "screens/runs.js": "mini('knyha', 72)"}
    for rel, s in want.items():
        assert s in (FRONT_DIR / rel).read_text(encoding="utf-8"), rel
    share = (FRONT_DIR / "screens/share.js").read_text(encoding="utf-8")
    assert "emptyMini('" not in share.split("t('pull.none')")[0].rsplit("\n", 1)[-1]


def test_empty_viewer_offers_recent_runs(hub) -> None:
    """Порожній Гортач — картки нещодавно прочитаного; підказки — порцією, не весь перелік."""
    v = hub["viewEmpty"]
    assert "Нещодавно прочитане" in v and 'data-act="view.pick"' in v and 'data-arg="tst_pysar"' in v
    assert "ТЕСТ 1-1-1" in v and "сторінок: 12" in v and "20.10.2026" in v
    assert hub["runsAsked"] and all(a.get("page_size") for a in hub["runsAsked"]), hub["runsAsked"]


def test_name_before_an_id_is_not_repeated(hub) -> None:
    """«Никити I9036» → «Никити Леонтійович Сидорук», а не «Никити Никита Леонтійович…»."""
    r = hub["namedRest"]
    assert ">Леонтійович Сидорук</span>" in r and "Никита" not in r.split("title=")[0]
    assert 'title="Никита Леонтійович Сидорук · I9036"' in r
    assert ">Іван Сидорук</span>" in r, "ім'я не стоїть перед ID — повністю"
    assert r.count(">Леонтійович Сидорук</span>") == 2, "і в `[[ID]]` так само"


def test_runs_screen_asks_for_a_page_of_groups_and_hints_in_portions(hub) -> None:
    """Прогони — сторінка груп із сервера (не 16 тис. рядків); підказки прогону — порцією."""
    asked = hub["runsAskedScreen"]
    assert len(asked) == 3 and all(a.get("grouped") and a.get("page_size") for a in asked), asked
    for rel in ("screens/sets.js", "screens/view.js"):
        assert "callOp('runs.list', {})" not in (FRONT_DIR / rel).read_text(encoding="utf-8"), rel


def test_runs_screen_paints_the_last_list_first() -> None:
    """Прогони — 15 тис. рядків; повторне відкриття малює минулий перелік одразу."""
    src = (FRONT_DIR / "screens/runs.js").read_text(encoding="utf-8")
    body = src[src.index("SCREENS.runs = async"):src.index("async function runsLoad(")]
    assert "await runsLoad(true)" in body
    load = src[src.index("async function runsLoad("):src.index("async function runsPaint(")]
    assert "staleThenFresh('runs.list', runsArgs()" in load


def test_runs_screen_does_not_wait_for_the_case_list() -> None:
    """Вибір справи для нічиїх дозаповнюється: екран не чекає `library.list` (1 с)."""
    src = (FRONT_DIR / "screens/runs.js").read_text(encoding="utf-8")
    paint = src[src.index("async function runsPaint("):src.index("function bindOptions(")]
    assert "await callOp('library.list'" not in paint and "bindCasesLater(live)" in paint


def test_specialists_are_named_in_the_console(hub) -> None:
    """Спеціалісти — іменами (рішення дослідника 23.10.2026); Писар XVIII — не просто «Писар»."""
    assert hub["models"] == ["Логофет v9", "Регент v2", "Писар XVIII v1", "Писар v28 + Дяк v10", "other thing · v3"]


def test_progress_is_drawn_not_only_counted() -> None:
    """Покриття прогону й кадри хмари — смужкою; інциденти хмари — без сирого JSON."""
    runs = (FRONT_DIR / "screens/runs.js").read_text(encoding="utf-8")
    cloud = (FRONT_DIR / "screens/cloud.js").read_text(encoding="utf-8")
    assert "ratioBar(r.pages_done || 0, n)" in runs
    assert "ratioBar(r.pages_done || 0, r.frames_total)" in cloud and "JSON.stringify(x)" not in cloud


def test_every_miniature_named_in_code_has_its_file() -> None:
    """Кожна назва з `MINI` має файл `mini-<назва>.webp`, і кожен файл — назву в `MINI`."""
    import re

    from _front import SHARED_DIR

    src = (FRONT_DIR / "core/view.js").read_text(encoding="utf-8")
    block = src[src.index("const MINI = ["):src.index("];", src.index("const MINI = ["))]
    names = set(re.findall(r"'([a-z]+)'", block))
    files = {p.stem.removeprefix("mini-") for p in (SHARED_DIR / "img").glob("mini-*.webp")}
    assert names == files and len(names) == 29, (names ^ files, len(names))


def test_bell_counts_and_lists_the_news(hub) -> None:
    """Дзвіночок: число новин, нова версія, моделі, непрочитане Супряги; що вимкнено — рядком."""
    assert hub["bellN"] == "4" and hub["bellHidden"] is False
    m = hub["bellMenu"]
    assert "Вийшла Нишпорка 0.37.0" in m and "у вас 0.36.2" in m and 'data-arg="update"' in m
    assert "Нові моделі: 1" in m and "Писар v28" in m
    assert 'data-act="bell.open"' in m and "Вийшла 0.37" in m and "unread" in m
    assert "Перевірка оновлень вимкнена" in m and 'data-arg="settings"' in m


def test_feedback_window_previews_before_sending(hub) -> None:
    """Відгук: форма з видом і вкладеннями; перегляд — без confirm; без входу кнопка неактивна."""
    c = hub["fbCompose"]
    assert 'data-act="fb.preview"' in c and 'name="kind"' in c and 'id="fb-file"' in c
    assert ".txt,.log,.json" in c and "image/png" in c
    p = hub["fbPreview"]
    assert "Гортач не відкривається" in p and "nysh share login" in p
    assert 'data-act="fb.send" disabled' in p, "без входу «Надіслати» неактивна"
    first = hub["fbAsked"][0]
    assert first["confirm"] is False and first["text"] == "Гортач не відкривається"
    assert hub["fbAsked"][-1]["confirm"] is True
    assert "maskot-poshta" in hub["fbDone"] and "41" in hub["fbDone"]
    assert hub["fbPrevented"], "форма не скасувала власну відправку — вікно закриється"


def test_update_screen_shows_versions_notes_models_and_switches(hub) -> None:
    v = hub["update"]
    assert "maskot-vyishlo" in v, "вийшла нова версія — маскот «вийшло»"
    assert "0.36.2" in v and "0.37.0" in v and 'data-act="up.apply"' in v
    assert "Дзвіночок і оновлення" in v and 'href="https://nyshporka.online/onovlennia/nyshporka-0-37-0"' in v
    assert "Писар v28" in v and 'data-act="up.models"' in v
    assert 'data-act="net.set" data-arg="updates"' in v and 'data-arg="supriaha" checked' in v
    assert 'data-arg="archives">' in v and 'data-act="net.archives"' in v
    assert "api.nyshporka.online" in v


def test_failed_update_still_reloads_to_show_the_log(hub) -> None:
    """Сервер зник і повернувся ТІЄЮ САМОЮ версією (оновлення впало) — сторінка
    перезавантажується, щоб показати журнал, а не чекає вічно (рев'ю 23.10.2026)."""
    assert hub["healthAsked"] >= 2 and hub["reloaded"] is True
