"""🧰 Установлення: доктор, паки, майстер простору.

Кожна перевірка тут стереже тиху поломку. Гучні себе виявляють самі; ці ні —
вони виглядають як «повільно», «нічого не знайшлось» або «модель зламана».
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from _front import front_js

from nyshporka.setup import doctor, packs, wizard


# ── майстер простору ─────────────────────────────────────────────────────────
def test_plan_does_not_create_anything(tmp_path: Path) -> None:
    """🔴 Простір не з'являється сам.

    Тека, що створилась мовчки, — це дослідження, яке потім не можуть знайти:
    людина шукає скани там, де поклала, а застосунок пише в інше місце.
    """
    target = tmp_path / "простір"
    p = wizard.plan(target)
    assert p.root == target
    assert p.creating
    assert not target.exists()


def test_create_is_idempotent(tmp_path: Path) -> None:
    root = wizard.create(tmp_path / "простір", name="тест")
    marker = root / "nyshporka.toml"
    first = marker.read_text(encoding="utf-8")
    again = wizard.create(root)
    assert again == root
    assert marker.read_text(encoding="utf-8") == first, "маркер переписався"


def test_create_lays_out_the_skeleton(tmp_path: Path) -> None:
    root = wizard.create(tmp_path / "простір")
    for sub in ("data/raw", "data/derived", "data/pages", "reports", "config"):
        assert (root / sub).is_dir(), f"немає {sub}"


def test_cloud_folder_is_flagged_not_refused(tmp_path: Path) -> None:
    """⚠ Тека в хмарі — попередження, а не заборона.

    Заборонити не можна: у частини людей `Documents` перенаправлено в OneDrive
    системно, і відмова лишила б їх без застосунку. Але й змовчати не можна:
    «файли на вимогу» роблять обхід справи мережевим, і 2000 сторінок
    «зависають» без жодної помилки.
    """
    root = tmp_path / "OneDrive" / "Нишпорка"
    root.mkdir(parents=True)
    p = wizard.plan(root)
    assert "хмар" in p.warning.lower()


def test_dangerous_roots_are_refused() -> None:
    from nyshporka.core.workspace import WorkspaceError

    with pytest.raises(WorkspaceError):
        wizard.plan(Path.home())


def test_default_root_avoids_synced_folders(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    (tmp_path / "Documents").mkdir()
    assert not wizard._is_synced(wizard.default_root())


# ── драбина джерел майстра ───────────────────────────────────────────────────
# 🔴 Майстер рахував шлях сам і знав одне джерело з п'яти, які знає резолвер.
# Наслідок бачила кожна людина, що виставила змінну: простір створювався в
# одному місці, а всі інші команди йшли в інше. Ці перевірки стережуть саме
# драбину — те, чого не було видно жодному тесту, бо тестів на неї не існувало.
def test_plan_takes_the_root_from_the_variable(monkeypatch, tmp_path: Path) -> None:
    """Інсталятор кличе `nysh init --yes` без шляху — саме той виклик, який
    ішов повз виставлену змінну."""
    from nyshporka.core.workspace import ENV_WORKSPACE

    target = tmp_path / "дослідження"
    monkeypatch.setenv(ENV_WORKSPACE, str(target))
    p = wizard.plan()
    assert p.root == target
    assert p.origin == f"env:{ENV_WORKSPACE}"


def test_plan_takes_the_root_from_the_marker_above_cwd(monkeypatch, tmp_path: Path) -> None:
    """`nysh init` усередині наявного простору пропонував створити новий."""
    from nyshporka.core.workspace import MARKER

    root = tmp_path / "простір"
    (root / "data" / "raw").mkdir(parents=True)
    (root / MARKER).write_text(
        "[workspace]" + chr(10) + "schema = 1" + chr(10), encoding="utf-8")
    monkeypatch.chdir(root / "data" / "raw")

    p = wizard.plan()
    assert p.root == root
    assert p.creating is False       # він уже є, а не «створимо новий»
    assert p.origin == "marker"


def test_explicit_root_beats_the_variable(monkeypatch, tmp_path: Path) -> None:
    """Названий шлях сильніший за змінну — інакше виправлення перевернуло б
    пріоритет, і людина не могла б покласти простір туди, куди сказала."""
    from nyshporka.core.workspace import ENV_WORKSPACE

    monkeypatch.setenv(ENV_WORKSPACE, str(tmp_path / "зі-змінної"))
    p = wizard.plan(tmp_path / "названий")
    assert p.root == tmp_path / "названий"
    assert p.origin == "explicit"


def test_the_legacy_variable_is_still_honoured(monkeypatch, tmp_path: Path) -> None:
    """Аліас оголошений як «лишений на один реліз» — патч не має права зняти
    його раніше, ніж це зробить сам реліз."""
    from nyshporka.core.workspace import ENV_LEGACY_WORKSPACE

    target = tmp_path / "старий"
    monkeypatch.setenv(ENV_LEGACY_WORKSPACE, str(target))
    p = wizard.plan()
    assert p.root == target
    assert p.origin == f"env:{ENV_LEGACY_WORKSPACE}"


def test_plan_creates_nothing_even_when_the_variable_points_nowhere(
        monkeypatch, tmp_path: Path) -> None:
    """Інваріант «`plan()` нічого не створює» мусить пережити нове джерело."""
    from nyshporka.core.workspace import ENV_WORKSPACE

    target = tmp_path / "ще-немає"
    monkeypatch.setenv(ENV_WORKSPACE, str(target))
    assert wizard.plan().root == target
    assert not target.exists()


def test_a_dangerous_root_in_the_variable_is_refused_and_named(monkeypatch) -> None:
    """🔴 Змінна не обходить перевірку кореня — і повідомлення називає винне
    джерело. Без назви людина читає «корінь диска не може бути простором» і не
    знає, яке з п'яти джерел цей шлях подало."""
    from nyshporka.core.workspace import ENV_WORKSPACE, WorkspaceError

    monkeypatch.setenv(ENV_WORKSPACE, str(Path.home()))
    with pytest.raises(WorkspaceError) as exc:
        wizard.plan()
    assert ENV_WORKSPACE in str(exc.value)


def test_default_root_ignores_the_variable(monkeypatch, tmp_path: Path) -> None:
    """Розподіл ролей: драбина живе в `core`, а «типове місце» — питання про
    машину. Якби `default_root()` читала середовище, полагодженим виявився б
    один щабель із трьох, а сусідній тест про хмарні теки тихо став би
    тавтологією."""
    from nyshporka.core.workspace import ENV_WORKSPACE

    monkeypatch.setenv(ENV_WORKSPACE, str(tmp_path / "зі-змінної"))
    assert wizard.default_root() != tmp_path / "зі-змінної"


# ── паки ─────────────────────────────────────────────────────────────────────
def test_catalog_lists_the_three_production_models() -> None:
    ids = {p.id for p in packs.catalog()}
    assert {"pysar-cyr-v17", "diak-cyr-v4", "skryba-f792-v6"} <= ids


def test_versions_are_in_the_filenames() -> None:
    """🔴 «Найновіша» не означає «найкраща».

    Бойовими лишаються ті версії, що виграли на голдовому зрізі, а не останні
    натреновані. Пак, який зветься `latest`, це рішення, ухвалене за
    дослідника — і ухвалене неправильно.
    """
    for p in packs.catalog():
        assert "latest" not in p.filename
        assert any(ch.isdigit() for ch in p.filename), p.filename


def test_pack_without_hash_is_never_considered_whole(tmp_path, monkeypatch) -> None:
    """🔴 Головна перевірка цього файлу.

    Обірвана закачка лишає файл, який виглядає як модель. `torch.load` на ньому
    падає десь усередині, повідомленням про формат тензора, — тобто причину
    («не докачалось») доводиться здогадувати. Тому «немає хеша» = «не цілий»,
    а не «пропустимо перевірку».
    """
    monkeypatch.setattr(packs, "target_dir", lambda kind: tmp_path)
    pack = packs.Pack(id="x", kind="model", filename="x.pt", sha256="",
                      size=3, release="r")
    (tmp_path / "x.pt").write_bytes(b"abc")
    assert not packs.verify(pack)
    with pytest.raises(RuntimeError, match="sha256"):
        packs.fetch(pack)


def test_verify_catches_a_truncated_file(tmp_path, monkeypatch) -> None:
    import hashlib

    monkeypatch.setattr(packs, "target_dir", lambda kind: tmp_path)
    body = "ваги моделі".encode() * 100
    good = packs.Pack(id="x", kind="model", filename="x.pt",
                      sha256=hashlib.sha256(body).hexdigest(), size=len(body),
                      release="r")
    (tmp_path / "x.pt").write_bytes(body)
    assert packs.verify(good)
    (tmp_path / "x.pt").write_bytes(body[:-10])
    assert not packs.verify(good), "обрізаний файл прийнято за цілий"


def test_packs_live_in_cache_not_in_the_research_space(tmp_path) -> None:
    """🔴 Ваги — у кеш, а не в простір.

    У просторі вони і дублювались би на кожен архів, і потрапляли б у резервну
    копію дослідження, де їм не місце: це відтворюваний файл, а не знахідка.
    """
    d = packs.target_dir("model")
    assert "ache" in str(d) or "Cache" in str(d), d


def test_state_separates_absent_from_broken(tmp_path, monkeypatch) -> None:
    """«Немає» лікується завантаженням, «зіпсоване» — повторним; плутати їх
    означає радити не те."""
    monkeypatch.setattr(packs, "target_dir", lambda kind: tmp_path)
    rows = packs.as_dict()["packs"]
    # Замінений пак, якого немає, — не «бракує»: качати його ніхто не мусить.
    assert {r["state"] for r in rows if not r["superseded"]} == {"absent"}
    assert {r["state"] for r in rows if r["superseded"]} <= {"superseded"}
    first = packs.catalog()[0]
    (tmp_path / first.filename).write_bytes("недокачано".encode())
    assert any(r["state"] == "broken" for r in packs.as_dict()["packs"])


def test_manifest_is_valid_json_with_sizes() -> None:
    raw = json.loads(packs.manifest_path().read_text(encoding="utf-8"))
    assert raw["schema"] == 1
    assert raw["packs"]


# ── доктор ───────────────────────────────────────────────────────────────────
def test_doctor_never_raises() -> None:
    """Доктора кличуть саме тоді, коли щось зламано — падати він не має права."""
    checks = doctor.run()
    assert checks
    assert all(c.level in ("ok", "warn", "fail") for c in checks)


def test_doctor_checks_the_silent_failures() -> None:
    """Перелік перевірок — це перелік тихих поломок, і він мусить бути повним."""
    names = {c.name for c in doctor.run()}
    assert {"Прискорення (GPU)", "Хмарна синхронізація", "Місце на диску",
            "Рушії читання", "Моделі письма"} <= names


def _engine_state(monkeypatch, **kw) -> None:
    """Підставити огляд середовища рушіїв, не збираючи його."""
    from nyshporka.htr.env import EnvReport

    monkeypatch.setattr(doctor, "_engine_report",
                        lambda: EnvReport(ok=True, python=Path("py"), **kw))


def test_gpu_check_reports_availability_not_presence(monkeypatch) -> None:
    """🔴 CPU-torch не падає — він рахує вп'ятеро довше.

    Тому «torch встановлено» не є відповіддю: різниця між картою й процесором
    інакше виглядає як «сьогодні гальмує».
    """
    _engine_state(monkeypatch, torch="2.13.0+cpu", cuda=False)
    assert doctor._torch().level == "warn"

    _engine_state(monkeypatch, torch="2.13.0+cu126", cuda=True, capability="7.5")
    got = doctor._torch()
    assert got.level == "ok" and "7.5" in got.detail


def test_gpu_check_asks_the_environment_that_actually_reads(monkeypatch) -> None:
    """🔴 Порада не має повертатись у себе.

    Доти перевірка дивилась torch у процесі САМОГО застосунку, а радила
    `nysh htr install`, який ставить його в інший інтерпретатор — тобто людина,
    виконавши пораду, бачила той самий рядок. Читання йде в середовищі рушіїв,
    і питання осмислене лише про нього.
    """
    _engine_state(monkeypatch, torch="", cuda=False)
    got = doctor._torch()
    assert got.level == "warn" and "руші" in got.detail
    assert "htr install" in got.fix


def test_the_engine_environment_is_inspected_once_per_run(monkeypatch, tmp_path) -> None:
    """Огляд середовища — це десяток запусків чужого інтерпретатора.

    Його питають дві перевірки (рушії й прискорення), тож без спільного огляду
    доктор платив би цю ціну двічі за прогін.
    """
    from nyshporka.htr import env as henv

    calls: list[Path] = []
    monkeypatch.setattr(doctor, "engine_venv", lambda: tmp_path)
    monkeypatch.setattr(henv, "inspect",
                        lambda venv: calls.append(venv) or henv.EnvReport(ok=True))
    doctor._engine_report.cache_clear()
    doctor._engine_report()
    doctor._engine_report()
    assert calls == [tmp_path]
    # 🔴 …але рівно один ПРОГІН: у демоні процес живе тижнями, і кеш, що пережив
    # прогін, відповідав би «рушіїв немає» тому, хто щойно їх поставив.
    doctor.run()
    doctor._engine_report()
    doctor._engine_report.cache_clear()
    assert len(calls) > 1


def test_cuda_tag_comes_from_the_manifest() -> None:
    """Матриця sm→cu живе в маніфесті: зашитий тег зробив би застосунок
    непрацездатним на половині заліза, і мовчки."""
    assert doctor.cuda_tag("7.5") == "cu126"
    assert doctor.cuda_tag("9.0") == "cu128"
    assert doctor.cuda_tag("не число") is None


# ── 📖 зразкова справа ───────────────────────────────────────────────────────
def test_sample_deploys_a_working_chain(tmp_path: Path, monkeypatch) -> None:
    """🔴 Приймач зразка — не «файли скопіювались», а ланцюг, що на них працює.

    Зразок існує заради одного питання новачка: «чи воно взагалі щось робить».
    Відповідь дає не наявність кадрів, а те, що після розгортання гортач
    показує рядок, а пошук його знаходить. Тому тест іде тим самим шляхом, що
    й людина: розгорнув — подивився — знайшов.
    """
    from nyshporka.core.workspace import Workspace
    from nyshporka.setup import sample as S

    root = wizard.create(tmp_path / "простір", name="проба")
    ws = Workspace(root=root, name="проба")

    assert not S.installed(ws), "на щойно створеному просторі зразка бути не може"
    got = S.install(ws)
    assert S.installed(ws)
    assert got["case_key"] == S.CASE_KEY
    assert len(got["frames"]) >= 3
    assert S.RUN_MAIN in got["runs"] and S.RUN_SIDE in got["runs"]

    # 🔴 Шлях у меті — відносний. Абсолютний пережив би переїзд простору на
    # інший диск лише до першого відкриття гортача; саме на цьому й горять
    # хмарні прогони, у яких лишається тека орендованого боксу.
    meta = json.loads((ws.htr_reports / S.RUN_MAIN / "_htr_meta.json")
                      .read_text(encoding="utf-8"))
    assert meta["case_dir"] == f"data/raw/{S.CASE_DIR}"
    assert not Path(meta["case_dir"]).is_absolute()

    monkeypatch.setenv("NYSHPORKA_WORKSPACE", str(root))
    import nyshporka.htr_store as HS

    monkeypatch.setattr(HS, "case_base", lambda: root)
    monkeypatch.setattr(HS, "htr_root", lambda: ws.htr_reports)
    monkeypatch.setattr(HS, "_case_roots", lambda: [ws.raw])

    # 1. пошук у декоді знаходить прізвище, заради якого справу й брали
    found = HS.search("Долищинский", limit=10)
    assert found["hits"], "декод зразка не шукається"
    hit = next(h for h in found["hits"] if "Долищинскій" in h["line"])

    # 2. гортач показує цей саме рядок — і не сторінку цілком.
    # 🔴 Індекс беремо з хіта (`line_index`), а не константою: номер залежить
    # від сегментації, і прибитий цвяхом «line=1» ламався б від будь-якого
    # перескладання зразка, хоча ланцюг лишався б робочим.
    from nyshporka.htr import view as V

    shot = V.shot(S.RUN_MAIN, hit["page"], line=hit["line_index"])
    assert shot.region == "line", shot.note
    assert shot.png[:4] == b"\x89PNG"
    assert "Долищинскій" in shot.text, shot.text
    # Кроп рядка мусить бути дешевшим за сторінку — на цьому тримається вся
    # економіка перегляду (виміряно: 15 КБ проти 1.1 МБ).
    page = V.shot(S.RUN_MAIN, hit["page"], region="page")
    assert len(shot.png) < len(page.png)


def test_sample_install_is_idempotent(tmp_path: Path) -> None:
    """Двічі розгорнутий зразок не має ні падати, ні дублюватись."""
    from nyshporka.core.workspace import Workspace
    from nyshporka.setup import sample as S

    root = wizard.create(tmp_path / "простір")
    ws = Workspace(root=root, name="проба")
    first = S.install(ws)
    again = S.install(ws)
    assert first["frames"] == again["frames"]
    assert len(list((ws.raw / S.CASE_DIR).glob("*.jpg"))) == len(first["frames"])


def test_search_hit_carries_both_line_numbers(tmp_path: Path, monkeypatch) -> None:
    """🔴 Номер рядка для людини і індекс рамки для гортача — різні числа.

    Пошук нумерує рядки з одиниці (так їх читає людина в таблиці хітів), а
    гортач адресує рамку в `.lines.json`, тобто з нуля. Доти, доки поле було
    одне, кнопка 👁 передавала людський номер туди, де ждали індекс, — і око
    бачило сусідній рядок, маючи всі підстави вірити, що бачить знайдений.
    Тест закріплює саме різницю: зійдуться назад в одне число — впаде тут, а не
    в дослідника посеред звірки.
    """
    from nyshporka.core.workspace import Workspace
    from nyshporka.setup import sample as S

    root = wizard.create(tmp_path / "простір")
    ws = Workspace(root=root, name="проба")
    S.install(ws)

    import nyshporka.htr_store as HS

    monkeypatch.setattr(HS, "case_base", lambda: root)
    monkeypatch.setattr(HS, "htr_root", lambda: ws.htr_reports)
    monkeypatch.setattr(HS, "_case_roots", lambda: [ws.raw])

    hit = next(h for h in HS.search("Долищинский", limit=10)["hits"]
               if "Долищинскій" in h["line"])
    assert hit["line_index"] == hit["line_no"] - 1

    # І приймач по суті: рядок, названий індексом, справді той самий.
    text = HS.read_page_text(S.RUN_MAIN, hit["page"])["lines"]
    assert text[hit["line_index"]] == hit["line"]

    # А кнопка 👁 у фронті мусить передавати саме індекс, не людський номер.
    js = front_js()
    eye = js[js.index('data-act="hit.eye"'):]
    eye = eye[:eye.index("</button>")]
    assert "h.line_index" in eye, "кнопка 👁 знову передає людський номер рядка"


# ── 🔎 канал контексту: вікно замість рядка ──────────────────────────────────
def test_search_hit_carries_a_sliding_window(tmp_path: Path, monkeypatch) -> None:
    """🔴 Рядок-хіт не розрізняє прізвищ зі спільним коренем.

    Заміряно на метриках одного села: 78 кандидатів верхівки розклались на три
    різні роди з тим самим коренем плюс причт — і за самим рядком вони
    зливаються в купу однаково правдоподібних хітів. Розрізняє їх сусідство:
    географія стоїть рядком вище, а перенесена половина слова — нижче.
    """
    from nyshporka.core.workspace import Workspace
    from nyshporka.setup import sample as S

    root = wizard.create(tmp_path / "простір")
    ws = Workspace(root=root, name="проба")
    S.install(ws)

    import nyshporka.htr_store as HS

    monkeypatch.setattr(HS, "case_base", lambda: root)
    monkeypatch.setattr(HS, "htr_root", lambda: ws.htr_reports)
    monkeypatch.setattr(HS, "_case_roots", lambda: [ws.raw])

    plain = HS.search("Долищинский", limit=3)
    assert plain["hits"] and "context" not in plain["hits"][0], (
        "контекст має бути явним: вікно подвоює обсяг відповіді")

    got = HS.search("Долищинский", limit=3, context=1)
    hit = got["hits"][0]
    assert hit["context"]["before"] or hit["context"]["after"], "вікно порожнє"
    # Рядок сам по собі і рядок у вікні — різні обсяги знання.
    assert len(" ".join(hit["context"]["after"])) > 0


def test_context_is_sliding_not_fixed(tmp_path: Path, monkeypatch) -> None:
    """⚠ Огризок контекстом не вважається.

    Сусідній рядок «на», «и», «3» не пояснює нічого, тож вікно розсувається
    далі. Без цього «контекст» на щільних формулярах виявляється порожнім рівно
    там, де він найпотрібніший — між колонками таблиці.
    """
    from nyshporka.core.workspace import Workspace

    root = wizard.create(tmp_path / "простір")
    ws = Workspace(root=root, name="проба")
    run = ws.htr_reports / "прогін"
    case = ws.raw / "справа"
    run.mkdir(parents=True)
    case.mkdir(parents=True)
    (run / "0001.txt").write_text("и\n3\nна\nтут нарешті змістовний рядок тексту\n"
                                  "шуканий Ярошинський\n", encoding="utf-8")
    (run / "_htr_meta.json").write_text(json.dumps({
        "version": 1, "case_dir": "data/raw/справа",
        "pages": {"0001.jpg": {"orient": 0, "lines": 5}}}), encoding="utf-8")

    import nyshporka.htr_store as HS

    monkeypatch.setattr(HS, "case_base", lambda: root)
    monkeypatch.setattr(HS, "htr_root", lambda: ws.htr_reports)
    monkeypatch.setattr(HS, "_case_roots", lambda: [ws.raw])

    win = HS.line_window("прогін", "0001.jpg", 4, side=1)
    joined = " ".join(win["before"])
    assert "змістовний" in joined, (
        f"вікно спинилось на огризках і не дійшло до змісту: {win['before']}")
    assert len(win["before"]) <= HS.MAX_CTX_LINES, "вікно з'їло півсторінки"


def test_second_voice_travels_with_the_hit(tmp_path: Path, monkeypatch) -> None:
    """🔑 Збіг голосів = надійне читання; розбіжність = ознака в пікселях.

    Другий рушій судить кадри умовно незалежно, тож калічить локально,
    зберігаючи корінь, тоді як рушій із мовною моделлю підставляє правдоподібне
    слово. Розбіжність саме на прізвищі означає, що вирішувати має око.
    """
    from nyshporka.core.workspace import Workspace
    from nyshporka.setup import sample as S

    root = wizard.create(tmp_path / "простір")
    ws = Workspace(root=root, name="проба")
    S.install(ws)

    import nyshporka.htr_store as HS

    monkeypatch.setattr(HS, "case_base", lambda: root)
    monkeypatch.setattr(HS, "htr_root", lambda: ws.htr_reports)
    monkeypatch.setattr(HS, "_case_roots", lambda: [ws.raw])

    assert HS.voice_pair(S.RUN_MAIN) == S.RUN_SIDE
    hit = HS.search("Долищинский", limit=3, context=1)["hits"][0]
    assert hit.get("alt"), "другий голос не доїхав до хіта"
    assert hit["alt"]["run"] == S.RUN_SIDE
    assert hit["alt"]["line"] != hit["line"], (
        "голоси збіглись побуквенно — тоді це той самий прогін, а не другий")


def test_create_remembers_the_workspace_for_the_next_command(tmp_path: Path,
                                                             last_used_state) -> None:
    """`remember()` була написана рівно під цей випадок і не викликалась
    жодного разу — тобто гілка «останній відкритий простір» у резолвері була
    недосяжна за побудовою: файл читали, але ніхто його не писав."""
    from nyshporka.core import workspace as W

    root = wizard.create(tmp_path / "простір", preset="catalog")
    assert last_used_state.is_file(), "простір не запам'ятався"

    W.reset()
    assert W._load_last_used() == root


# ── шлях до рушіїв рахують в одному місці ────────────────────────────────────
def test_engine_venv_is_named_in_one_place() -> None:
    """🔴 Дві гілки кликали `doctor.engine_venv()`, третя рахувала шлях руками —
    і через це операція `htr.env` не бачила ні змінної `NYSHPORKA_HTR_VENV`, ні
    наявної `.venv_kraken`. Та сама машина відповідала по-різному залежно від
    того, хто питає, а виглядало це як «в агента зламане середовище»."""
    import nyshporka

    src = Path(nyshporka.__file__).parent
    guilty = [
        p.relative_to(src).as_posix()
        for p in src.rglob("*.py")
        if p.name != "doctor.py" and ".venv_htr" in p.read_text(encoding="utf-8",
                                                                errors="replace")
    ]
    assert not guilty, f"назва теки рушіїв дублюється: {guilty}"


def test_htr_env_op_looks_where_doctor_looks(monkeypatch, tmp_path: Path) -> None:
    """Операція й доктор мусять дивитись в одну теку — інакше «рушіїв немає»
    означає різне для браузера, командного рядка й агента."""
    from nyshporka.core import workspace as W
    from nyshporka.htr import env as E

    root = wizard.create(tmp_path / "простір", preset="researcher")
    (root / ".venv_kraken").mkdir()

    seen: list[Path] = []

    def _spy(venv: Path, *a: object, **k: object) -> E.EnvReport:
        seen.append(venv)
        return E.EnvReport(ok=False)

    monkeypatch.setattr(E, "inspect", _spy)
    from nyshporka import ops as O

    try:
        # 1. змінна середовища сильніша за все
        engines = tmp_path / "рушії"
        monkeypatch.setenv("NYSHPORKA_HTR_VENV", str(engines))
        O.call("htr.env", {})
        assert seen[-1] == engines

        # 2. без змінної — наявна тека простору, у тому числі стара `.venv_kraken`
        monkeypatch.delenv("NYSHPORKA_HTR_VENV")
        O.call("htr.env", {})
        assert seen[-1] == root / ".venv_kraken"
    finally:
        W.reset()


def test_pak_bilshyi_za_rozmir_z_manifestu_obryvaietsia(tmp_path, monkeypatch) -> None:
    """🔴 Розмір пака — стеля качання (аудит 29.09.2026): підмінена чи
    зациклена відповідь не заповнює диск до звірки sha256."""
    import httpx

    monkeypatch.setattr(packs, "target_dir", lambda kind: tmp_path)
    monkeypatch.setattr(packs, "PACK_SIZE_SLACK", 0)
    served: list[int] = []

    class _Endless(httpx.SyncByteStream):
        def __iter__(self):  # type: ignore[no-untyped-def]
            # Порції по 1 МБ, як читає `Fetcher.download`: стеля звіряється
            # на кожній порції.
            for _ in range(1000):
                served.append(1)
                yield b"x" * (1 << 20)

    _net(monkeypatch, lambda req: (httpx.Response(404)
                                   if str(req.url).startswith(packs.COUNTER_URL)
                                   else httpx.Response(200, stream=_Endless())))
    pack = packs.Pack(id="x", kind="model", filename="x.pt", sha256="0" * 64,
                      size=250, release="r")
    with pytest.raises(RuntimeError, match="понад 250"):
        packs.fetch(pack)
    assert len(served) < 10, "качання не обірвалось на стелі"
    assert not list(tmp_path.iterdir())


def _net(monkeypatch, handler) -> list[object]:
    """Мережа Нишпорки — двійником: `sources.http.transport` віддає
    MockTransport. Через нього ж ідуть і лічильник, і байти пака, тож тест
    бачить те, що бачив би проксі. Повертає перелік проксі, з якими
    просили транспорт."""
    import httpx

    from nyshporka.sources import http as H

    asked: list[object] = []

    def _transport(proxy=None):
        asked.append(proxy)
        return httpx.MockTransport(handler)

    monkeypatch.setattr(H, "transport", _transport)
    monkeypatch.setattr(H.time, "sleep", lambda s: None)
    return asked


#: Заголовки, які httpx ставить сам; лічильник їх не «чує» від нас.
_HTTPX_OWN = {"host", "accept", "accept-encoding", "connection", "content-length"}


def _ours(req) -> dict[str, str]:
    return {k.decode(): v.decode() for k, v in req.headers.raw
            if k.decode().lower() not in _HTTPX_OWN}


# ── лічильник завантажень ваг ────────────────────────────────────────────────

_BODY = b"vahy modeli" * 50


def _counted(tmp_path, monkeypatch, counter):
    """Пак із каталогу в tmp, мережа «увімкнена», стрім віддає тіло, а
    `counter(url, headers)` — відповідь лічильника або виняток."""
    import hashlib

    import httpx

    monkeypatch.delenv("NYSHPORKA_NO_NETWORK", raising=False)
    monkeypatch.delenv("NYSH_CI", raising=False)
    monkeypatch.setattr(packs, "target_dir", lambda kind: tmp_path)
    new = packs.Pack(id="pysar-cyr-v99", kind="model", filename="pysar_cyr_v99.pt",
                     sha256=hashlib.sha256(_BODY).hexdigest(), size=len(_BODY),
                     release="weights-v9", script="cyrillic", engine="parseq")
    old = packs.Pack(id="pysar-cyr-v50", kind="model", filename="pysar_cyr_v50.pt",
                     sha256="0" * 64, size=1, release="weights-v5",
                     script="cyrillic", engine="parseq", superseded=True)
    other = packs.Pack(id="diak-cyr-v50", kind="model", filename="diak_cyr_v50.pt",
                       sha256="0" * 64, size=1, release="weights-v5",
                       script="cyrillic", engine="kraken")
    monkeypatch.setattr(packs, "catalog", lambda: [new, old, other])
    log: dict[str, list] = {"get": [], "stream": []}

    def handler(req: httpx.Request) -> httpx.Response:
        url, mine = str(req.url), _ours(req)
        if url.startswith(packs.COUNTER_URL):
            # третє поле — «чи пішов клієнт лічильника за редиректом»
            log["get"].append([url, mine, False])
            return counter(url, mine)
        if any(k.startswith("X-Nysh") for k in mine) and log["get"]:
            log["get"][-1][2] = True        # байти з заголовками лічильника
        log["stream"].append((url, {k: v for k, v in mine.items()
                                    if k.startswith("X-Nysh")}))
        return httpx.Response(200, content=_BODY)

    _net(monkeypatch, handler)
    return new, old, other, log


def _redirect(url, headers):
    import httpx

    rel, name = url.rsplit("/", 2)[-2:]
    return httpx.Response(302, headers={"location": f"{packs.BASE_URL}/{rel}/{name}"})


@pytest.mark.parametrize("fail", ["dns", "timeout", "503", "200", "chuzhyi"])
def test_lichylnyk_nedostupnyi_vstanovlennia_ide(tmp_path, monkeypatch, fail) -> None:
    """🔴 Лічильник ніколи не ламає встановлення: домен ліг, 5xx, таймаут,
    дивна відповідь — пак качається з GitHub напряму й звіряється."""
    import httpx

    def counter(url, headers):
        if fail == "dns":
            raise httpx.ConnectError("getaddrinfo failed")
        if fail == "timeout":
            raise httpx.ReadTimeout("5 s")
        if fail == "503":
            return httpx.Response(503)
        if fail == "200":
            return httpx.Response(200, text="ok")
        return httpx.Response(302, headers={"location": "https://evil.example/x.pt"})

    new, _, _, log = _counted(tmp_path, monkeypatch, counter)
    assert packs.fetch(new) == tmp_path / new.filename
    assert packs.verify(new)
    assert [u for u, _ in log["stream"]] == [new.url], "байти не з GitHub"


def test_lichylnyk_pytaiut_bez_redyrektu_i_z_korotkym_taimautom(tmp_path, monkeypatch) -> None:
    new, _, _, log = _counted(tmp_path, monkeypatch, _redirect)
    packs.fetch(new)
    url, _, follow = log["get"][0]
    assert url == f"{packs.COUNTER_URL}/weights-v9/pysar_cyr_v99.pt"
    assert follow is False
    # байти — з GitHub і без жодного X-Nysh: подію чує лише лічильник
    assert log["stream"] == [(new.url, {})]
    assert packs.COUNTER_TIMEOUT <= 5


def test_prychyna_install_update_repair(tmp_path, monkeypatch) -> None:
    new, old, other, log = _counted(tmp_path, monkeypatch, _redirect)

    def reason_of(*, keep: bool = False, force: bool = False):
        log["get"].clear()
        if not keep:
            (tmp_path / new.filename).unlink(missing_ok=True)
        packs.fetch(new, force=force)
        return log["get"][0][1]

    # інша модель того ж письма, але іншого рушія — не попередник
    (tmp_path / other.filename).write_bytes(b"x")
    h = reason_of()
    assert h["X-Nysh-Reason"] == "install" and "X-Nysh-From" not in h

    # лежить замінена версія тієї ж моделі → update, from = її реліз
    (tmp_path / old.filename).write_bytes(b"x")
    h = reason_of()
    assert h["X-Nysh-Reason"] == "update" and h["X-Nysh-From"] == "weights-v5"

    # той самий файл битий → repair
    (tmp_path / new.filename).write_bytes(b"obirvano")
    h = reason_of(keep=True)
    assert h["X-Nysh-Reason"] == "repair" and "X-Nysh-From" not in h

    # цілий, але force → repair
    h = reason_of(keep=True, force=True)
    assert h["X-Nysh-Reason"] == "repair"


def test_lichylnyk_ne_chuie_nichoho_ponad_perelik(tmp_path, monkeypatch) -> None:
    """🔴 Жодного ID встановлення, хешу машини, шляху чи контакту."""
    import sys

    monkeypatch.setenv("NYSHPORKA_CONTACT", "kontakt-doslidnyka")
    new, old, _, log = _counted(tmp_path, monkeypatch, _redirect)
    (tmp_path / old.filename).write_bytes(b"x")
    monkeypatch.setenv("NYSH_CI", "1")
    packs.fetch(new)
    _, headers, _ = log["get"][0]
    assert set(headers) <= packs.COUNTER_HEADERS
    assert set(headers) == {"User-Agent", "X-Nysh-Reason", "X-Nysh-From", "X-Nysh-CI"}
    assert headers["X-Nysh-CI"] == "1"
    ua = headers["User-Agent"]
    assert "kontakt-doslidnyka" not in ua
    assert str(tmp_path) not in " ".join(headers.values())
    assert ua.startswith("nyshporka/")
    assert ua.endswith(f" py{sys.version_info.major}.{sys.version_info.minor}")
    assert ua.split()[-2] in {"windows", "linux", "macos", "other"}


def test_bez_ci_zaholovka_ci_nemaie(tmp_path, monkeypatch) -> None:
    new, _, _, log = _counted(tmp_path, monkeypatch, _redirect)
    packs.fetch(new)
    assert set(log["get"][0][1]) == {"User-Agent", "X-Nysh-Reason"}


def test_bez_merezhi_lichylnyk_movchyt(tmp_path, monkeypatch) -> None:
    new, _, _, log = _counted(tmp_path, monkeypatch, _redirect)
    monkeypatch.setenv("NYSHPORKA_NO_NETWORK", "1")
    packs.fetch(new)
    assert log["get"] == []


# ── прискорення в Docker: порада про команду запуску ─────────────────────────

def _docker(monkeypatch, image: str, card, err: str = "") -> object:
    from nyshporka.htr import gpu

    _engine_state(monkeypatch, torch="2.10.0+cu126", cuda=False)
    monkeypatch.setenv(doctor.ENV_DOCKER_IMAGE, image)
    monkeypatch.setattr(gpu, "detect_card", lambda *a, **k: card)
    monkeypatch.setattr(doctor, "_cuda_init_error", lambda _py: err)
    return doctor._torch()


def _card():
    from nyshporka.htr import gpu

    return gpu.Card(name="NVIDIA GeForce GTX 1050 Ti", capability="6.1", driver="561.09")


def test_docker_cpu_image_with_a_card_names_the_cuda_tag(monkeypatch) -> None:
    got = _docker(monkeypatch, "cpu", _card())
    assert got.level == "warn" and ":cuda" in got.fix and "--gpus all" in got.fix
    assert "htr install" not in got.fix, "у контейнері порада зникла б з --rm"


def test_docker_cuda_image_without_gpus_flag(monkeypatch) -> None:
    got = _docker(monkeypatch, "cu126", None)
    assert "--gpus all" in got.fix and "htr install" not in got.fix


def test_docker_old_desktop_with_driver_555_is_named(monkeypatch) -> None:
    """🔴 Чат 02.10.2026: `Error 500: named symbol not found` — це Docker
    Desktop старший за 4.31, а не карта і не образ."""
    got = _docker(monkeypatch, "cu126", _card(),
                  err="RuntimeError: Unexpected error from cudaGetDeviceCount(). "
                      "Error 500: named symbol not found")
    assert "Docker Desktop" in got.fix and "4.31" in got.fix
    assert "named symbol" in got.detail


def test_docker_other_cuda_failure_keeps_the_error(monkeypatch) -> None:
    got = _docker(monkeypatch, "cu126", _card(), err="RuntimeError: щось інше")
    assert "щось інше" in got.detail and "4.31" not in got.fix


def test_outside_docker_the_advice_is_unchanged(monkeypatch) -> None:
    from nyshporka.htr import gpu

    _engine_state(monkeypatch, torch="2.10.0+cpu", cuda=False)
    monkeypatch.delenv(doctor.ENV_DOCKER_IMAGE, raising=False)
    monkeypatch.setattr(gpu, "detect_card", lambda *a, **k: _card())
    got = doctor._torch()
    assert "htr install" in got.fix and "cu126" in got.fix


def test_pak_ide_cherez_proksi_nyshporky_i_dochytuie_obryv(tmp_path, monkeypatch) -> None:
    """🔴 Пак качався власним `httpx.stream`: повз `NYSHPORKA_PROXY_URL` і
    «спершу IPv4», без повторів і дочитування — обрив на 80 МБ зі 100
    починав усе з нуля."""
    import hashlib

    import httpx

    monkeypatch.delenv("NYSHPORKA_NO_NETWORK", raising=False)
    monkeypatch.setenv("NYSHPORKA_PROXY_URL", "http://proksi.example:3128")
    monkeypatch.setattr(packs, "target_dir", lambda kind: tmp_path)
    body = bytes(range(256)) * (3 * 4096)               # 3 МБ
    pack = packs.Pack(id="x", kind="model", filename="x.pt",
                      sha256=hashlib.sha256(body).hexdigest(), size=len(body),
                      release="r")
    ranges: list[str] = []
    half = 1 << 20          # `download` пише порціями по 1 МБ — дочитує з межі порції

    class _Cut(httpx.SyncByteStream):
        def __iter__(self):  # type: ignore[no-untyped-def]
            yield body[: half + 1000]
            raise httpx.ReadError("обрив")

    def handler(req: httpx.Request) -> httpx.Response:
        if str(req.url).startswith(packs.COUNTER_URL):
            return httpx.Response(404)
        rng = req.headers.get("Range", "")
        ranges.append(rng)
        if not rng:
            return httpx.Response(200, headers={"Content-Length": str(len(body))},
                                  stream=_Cut())
        start = int(rng.split("=")[1].rstrip("-"))
        return httpx.Response(206, content=body[start:], headers={
            "Content-Range": f"bytes {start}-{len(body) - 1}/{len(body)}"})

    proxies = _net(monkeypatch, handler)
    assert packs.fetch(pack) == tmp_path / "x.pt"
    assert packs.verify(pack)
    assert ranges == ["", f"bytes={half}-"], "друга спроба дочитує, а не з нуля"
    assert proxies and set(proxies) == {"http://proksi.example:3128"}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["x.pt"]
