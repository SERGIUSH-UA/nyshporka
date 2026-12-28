"""🛰 Наглядацький шлях — без мережі, без грошей і без справжнього наглядача.

Наглядач тут підроблений: маленький скрипт, який відповідає тими самими
формами, що й `gpurunner htr …`. Перевіряється не він, а те, що ми йому
віддаємо й що робимо з його відповіддю, — тобто рівно ті місця, кожне з яких
у дослідницькому конвеєрі вже одного разу коштувало грошей або роботи:

* архів ассетів іменується за ВМІСТОМ: інший раннер — інше ім'я;
* у плані, який поїде на машину, `case_dir` — ОРИГІНАЛЬНА тека кадрів;
* облік після забору дописуємо ми, бо наглядач не знає про наш простір;
* кошторис береться в того, хто орендуватиме, і рішення про гроші — наше;
* сухий прогін, брак балансу й стеля автозапуску не доходять до оренди;
* повторна команда при живому наглядачі не бере другої машини.
"""
from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from test_cloud_go import Rent, _make_case
from test_cloud_run import FakeSession

from nyshporka.cloud import go as GO
from nyshporka.cloud import money as M
from nyshporka.cloud import run as RUN
from nyshporka.cloud import state as ST
from nyshporka.cloud import supervised as SUP

pytest.importorskip("PIL.Image")

#: Підроблений наглядач: ті самі підкоманди й ті самі форми відповіді.
FAKE = r'''
import json, sys
from pathlib import Path

args = sys.argv[1:]
log = Path(sys.argv[0]).with_name("calls.jsonl")
with log.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(args, ensure_ascii=False) + "\n")
cfg = json.loads(Path(sys.argv[0]).with_name("cfg.json").read_text("utf-8"))


def opt(name, default=""):
    return args[args.index(name) + 1] if name in args else default


def opts(name):
    """УСІ входження прапорця, у порядку: справи й параметри йдуть списками."""
    return [args[i + 1] for i, a in enumerate(args) if a == name and i + 1 < len(args)]


if args[:2] == ["htr", "plan"]:
    if "--no-upload" in args and cfg.get("no_upload_unknown"):
        print("No such option: --no-upload", file=sys.stderr)
        sys.exit(2)
    out = Path(opt("--out"))
    out.parent.mkdir(parents=True, exist_ok=True)
    cases, keys = opts("--case"), opts("--case-key")
    names, seeds = opts("--name"), opts("--seed-seg")
    reuses = opts("--reuse-key")
    # 🔴 Фейк відмовляє там само, де справжній наглядач: інакше тест на
    # порядок списків пройшов би на дублі, який цього правила не знає.
    for label, got in (("--case-key", keys), ("--name", names), ("--seed-seg", seeds),
                       ("--reuse-key", reuses)):
        if got and len(got) != len(cases):
            print(f"{label}: {len(got)} проти {len(cases)} справ", file=sys.stderr)
            sys.exit(2)
    if any(seeds) and opt("--transport", "auto") == "box":
        print("--seed-seg потребує сховища: склад на машині з'являється "
              "аж після оренди", file=sys.stderr)
        sys.exit(2)
    # Як справжній наглядач ≥ 0.6: вимоги рушіїв — з архіву ассетів у план.
    params = opts("-p")
    if opt("--assets") and not cfg.get("old_supervisor"):
        import tarfile
        with tarfile.open(opt("--assets")) as tf:
            try:
                reqs = tf.extractfile("scripts/engine_requirements.txt").read().decode()
            except KeyError:
                reqs = ""
        if reqs:
            params.append("engine_requirements=" + reqs)
    out.write_text(json.dumps({
        "cases": [{"case_dir": c,
                   "case_key": keys[i] if keys else "",
                   "name": names[i] if names else "",
                   "seed_seg": seeds[i] if seeds else "",
                   "reuse_key": reuses[i] if reuses else "",
                   "out_dir": opt("--out-root")} for i, c in enumerate(cases)],
        "model": opt("--model"), "voices": opt("--voices"),
        "assets": opt("--assets"), "disk_gb": opt("--disk"),
        "transport": opt("--transport", "auto"), "params": params,
        **({"staged": False} if "--no-upload" in args else {}),
        # як наглядач ≥ 0.8: план друку несе позначку можливості
        **({"print_engine": 1} if "engine=paddle_vl" in params else {}),
        # як наглядач, що везе рішення справи про клітинки (`form_cells` у її params)
        **({} if cfg.get("old_cells") else {"form_cells_case": 1}),
        **({} if cfg.get("old_vertical") else {"vertical_case": 1}),
        # як наглядач, що везе на бокс `form_watch` справи й уміє `htr cells`
        **({} if cfg.get("old_cells") or cfg.get("old_watch") else {"form_watch_case": 1}),
        # як наглядач, що виконує `on_exit` плану на виході
        **({} if cfg.get("old_exit") else {"on_exit_hooks": 1}),
    }, ensure_ascii=False), encoding="utf-8")
    sys.exit(0)

if args[:2] == ["htr", "preflight"]:
    sys.exit(cfg.get("preflight_rc", 0))

if args[:2] == ["htr", "supervise"] and "--dry-run" in args:
    print(json.dumps(cfg["estimate"]))
    sys.exit(0)

if args[:2] == ["htr", "supervise"]:
    sys.exit(cfg.get("detach_rc", 0))

if args[:2] == ["htr", "state"]:
    state = cfg.get("state")
    if state is None:
        sys.exit(1)
    print(json.dumps(state, ensure_ascii=False, indent=1))
    sys.exit(0)

if args[:2] == ["htr", "cells"]:
    print(cfg.get("cells_say") or "клітинки попросили")
    sys.exit(cfg.get("cells_rc", 0))

if args[:2] in (["htr", "stop"], ["htr", "wrap-up"]):
    print(cfg.get("stop_say") or "зупиняю")
    sys.exit(cfg.get("stop_rc", 0))

sys.exit(9)
'''

@pytest.fixture
def space(tmp_path: Path, monkeypatch):
    """Простір дослідження — увесь у тимчасовій теці."""
    from nyshporka.core import workspace as W
    from nyshporka.setup import packs

    monkeypatch.setattr(W, "_override",
                        W.Workspace(root=tmp_path, name="тест", origin="test"))
    monkeypatch.setattr(packs, "target_dir", lambda kind: tmp_path / "_cache")
    return tmp_path


ESTIMATE = {"credit": 25.0, "pages": 3, "lines_per_page": 24.0, "empty": False,
            "candidates": 7,
            "best": {"gpu": "RTX 3090", "num_gpus": 1, "dph": 0.10,
                     "pages_per_hour": 900, "hours": 0.5, "cost": 0.40,
                     "usd_per_1000": 0.11}}


@pytest.fixture
def fake_gpurunner(tmp_path: Path, monkeypatch):
    """Підроблений наглядач + спосіб міняти його відповіді з тесту."""
    home = tmp_path / "fake_gr"
    home.mkdir()
    script = home / "gr.py"
    script.write_text(FAKE, encoding="utf-8")
    cfg = home / "cfg.json"

    class Fake:
        def __init__(self) -> None:
            self.set(estimate=ESTIMATE)

        def set(self, **kw: Any) -> None:
            cfg.write_text(json.dumps(kw, ensure_ascii=False), encoding="utf-8")

        @property
        def calls(self) -> list[list[str]]:
            log = home / "calls.jsonl"
            if not log.is_file():
                return []
            return [json.loads(x) for x in log.read_text("utf-8").splitlines() if x]

        def called(self, *head: str) -> list[list[str]]:
            return [c for c in self.calls if c[:len(head)] == list(head)]

    fake = Fake()
    monkeypatch.setattr(SUP, "gpurunner_cmd", lambda: [sys.executable, str(script)])
    return fake


def _wire(space: Path, monkeypatch, **kw: Any) -> tuple[Path, Rent]:
    """Справа, бойові ваги й бекенд, що «орендує», — усе фейкове."""
    from nyshporka.htr import run as R

    case = _make_case(space)
    model = space / "data" / "spotter" / "models" / "model_v1.pt"
    model.parent.mkdir(parents=True, exist_ok=True)
    model.write_bytes(b"\0" * 16)
    monkeypatch.setattr(R, "pick_model", lambda script, second_voice=True: (model, None))
    monkeypatch.setattr(R, "case_key_for", lambda d: ("ARCH/1/2", "тест"))
    backend = Rent(space / "box", FakeSession(space / "box"), **kw)
    monkeypatch.setattr(RUN, "_backend", lambda name: backend)
    return case, backend


def _go(case: Path | str | list[str], **kw: Any) -> GO.GoResult:
    kw.setdefault("backend", "fake")
    kw.setdefault("script", "cyrillic")
    if isinstance(case, (str, Path)):
        return GO.go(str(case), **kw)
    return GO.go([str(c) for c in case], **kw)


def _plan_of(fake: Any) -> dict[str, Any]:
    """План, як його склав фейк, — без службових вимог рушіїв серед `-p`."""
    call = fake.called("htr", "plan")[0]
    plan = json.loads(Path(call[call.index("--out") + 1]).read_text("utf-8"))
    plan["params"] = [p for p in plan["params"] if not p.startswith("engine_requirements=")]
    return plan


def test_an_old_supervisor_is_refused_before_any_rent(space: Path, monkeypatch,
                                                      fake_gpurunner) -> None:
    """🔴 Наглядач, що не везе середовища рушіїв, лишив би бокс зі старим kraken —
    і раннер на ньому не стартував би вже після оплаченого холодного старту."""
    fake_gpurunner.set(old_supervisor=True)
    case, _ = _wire(space, monkeypatch)
    res = _go(case, script="cyrillic", dry_run=True)
    assert res.verdict == "refused" and "застарий" in res.why, res.why
    assert not fake_gpurunner.called("htr", "preflight"), "дійшло до передпольоту"
    assert not fake_gpurunner.called("htr", "supervise"), "дійшло до оренди"


# ── архів ассетів ────────────────────────────────────────────────────────────
def test_assets_name_follows_content_not_version(tmp_path: Path) -> None:
    """🔴 Ім'я за вмістом: старий раннер на боксі колись зробив флот утричі
    повільнішим, і жодна версія моделі цього не показувала."""
    model = tmp_path / "model_v1.pt"
    model.write_bytes(b"\x01\x02")
    runner = tmp_path / "runner.py"
    runner.write_text("стара версія", encoding="utf-8")
    items = [("models/model_v1.pt", model), ("scripts/htr_case_run.py", runner)]
    first = SUP.assets_name(items, stem="model_v1")

    assert SUP.assets_name(items, stem="model_v1") == first, "той самий вміст — те саме ім'я"
    runner.write_text("нова версія", encoding="utf-8")
    assert SUP.assets_name(items, stem="model_v1") != first, \
        "інший раннер мусить дати інше ім'я — інакше на боксі опиниться старий"


def test_assets_built_once_and_reused(tmp_path: Path) -> None:
    model = tmp_path / "m.pt"
    model.write_bytes(b"1")
    items = [("models/m.pt", model)]
    dest = tmp_path / "out"
    first = SUP.build_assets(items, dest, stem="m")
    stamp = first.stat().st_mtime_ns
    again = SUP.build_assets(items, dest, stem="m")
    assert again == first and again.stat().st_mtime_ns == stamp, \
        "готовий архів не перезбирається"
    assert not list(dest.glob("*.part")), "недозбираних хвостів не лишається"


def test_missing_weights_are_named(tmp_path: Path) -> None:
    with pytest.raises(SUP.SupervisorMissing) as got:
        SUP.build_assets([("models/m.pt", tmp_path / "нема.pt")], tmp_path, stem="m")
    assert "нема.pt" in str(got.value)


# ── що саме віддаємо наглядачеві ─────────────────────────────────────────────
def test_the_rent_ceiling_reaches_the_supervisor_only_when_asked(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """Стеля невдалих оренд: на ринку, де хости не пускають по SSH, трьох мало."""
    case, _ = _wire(space, monkeypatch)
    _go(case, max_rents=8)
    launch = next(c for c in fake_gpurunner.called("htr", "supervise") if "--detach" in c)
    assert launch[launch.index("--max-rents") + 1] == "8"


def test_without_the_flag_the_supervisor_keeps_its_default(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    _go(case)
    launch = next(c for c in fake_gpurunner.called("htr", "supervise") if "--detach" in c)
    assert "--max-rents" not in launch


def test_detached_launch_hands_over_plan_and_remembers_session(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    res = _go(case)

    assert res.verdict == "detached" and res.exit_code == 0
    assert fake_gpurunner.called("htr", "preflight"), "передполіт — до оренди"
    launches = [c for c in fake_gpurunner.called("htr", "supervise")
                if "--detach" in c]
    assert len(launches) == 1, "рівно один пуск наглядача"
    assert "--budget" in launches[0] and "--max-hours" in launches[0], \
        "обидві стелі їдуть наглядачеві: без них він не спиниться ні на чому"

    st = ST.load(res.run_id)
    assert st is not None and st.supervisor, "захід записано як відчеплений"
    assert not st.box and not st.needs_release, \
        "машини в нашому записі немає — її бере й гасить наглядач"
    assert Path(st.supervisor_plan).is_file(), "план лишається на диску"


def test_plan_points_at_original_frames_and_carries_bookkeeping(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 `case_dir` — оригінал: кроп зі стиснутої копії вдвічі дрібніший, а
    дивиться на нього око. Облік дописуємо ми: наглядач про наш простір не знає."""
    case, _ = _wire(space, monkeypatch)
    monkeypatch.setattr(SUP, "nysh_exe", lambda: str(space / "nysh"))
    _go(case)

    plan = _plan_of(fake_gpurunner)
    assert plan["cases"][0]["case_dir"] == str(case.resolve())
    hooks = plan["post_fetch"]
    assert [h["cmd"][1:] for h in hooks] == [["cases", "build"],
                                             ["text", "index", "--case", case.name],
                                             ["cloud", "drop-frames", case.name]]
    assert all(Path(h["cmd"][0]).is_absolute() for h in hooks), \
        "відчеплений процес не має ні нашого PATH, ні нашої робочої теки"


def test_plan_asks_the_supervisor_to_settle_our_record_on_exit(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 24.11.2026: 2277 завершених заходів стояли «читає» — запис закривав
    лише той, хто питав. Наглядач, що вміє `on_exit`, закриває його сам, однією
    командою на сесію; адресу наглядача везе прапорець, бо відчеплений процес
    `NYSH_GPURUNNER` не успадковує."""
    case, _ = _wire(space, monkeypatch)
    monkeypatch.setattr(SUP, "nysh_exe", lambda: str(space / "nysh"))
    monkeypatch.setenv("NYSH_GPURUNNER", "C:/gr/gpurunner.exe")
    _go(case)

    hooks = _plan_of(fake_gpurunner)["on_exit"]
    assert len(hooks) == 1
    assert hooks[0]["cmd"][1:] == ["cloud", "settle", "--session", "{session}",
                                   "--gpurunner", "C:/gr/gpurunner.exe"]
    assert Path(hooks[0]["cwd"]).is_absolute()


def test_old_supervisor_gets_no_on_exit_key(space: Path, monkeypatch,
                                            fake_gpurunner) -> None:
    """Старий наглядач назвав би ключ «невідомий — НЕ ДІЄ»: без позначки не кладемо."""
    case, _ = _wire(space, monkeypatch)
    fake_gpurunner.set(estimate=ESTIMATE, old_exit=True)
    monkeypatch.setattr(SUP, "nysh_exe", lambda: str(space / "nysh"))
    _go(case)
    assert "on_exit" not in _plan_of(fake_gpurunner)


def test_settle_session_closes_only_its_own_runs(space: Path, monkeypatch) -> None:
    """`cloud settle --session` — лише записи цієї сесії, і без закриття за віком."""
    from typer.testing import CliRunner

    from nyshporka.cloud import cli as C

    for rid, sess in (("a", "htr-mine"), ("b", "htr-mine"), ("c", "htr-other")):
        ST.save(ST.RunState(run_id=rid, case_dir="/x", backend="fake",
                            supervisor=sess, phase="running", started=1.0))
    asked: list[str] = []
    done = {"phase": "finished", "verdict": "ok", "why": "прогнано повністю",
            "budget": {"spent_usd": 0.03}}
    monkeypatch.setattr(SUP, "state_of_session",
                        lambda s, **kw: asked.append(s) or (done if s == "htr-mine" else {}))
    got = CliRunner().invoke(C.app, ["settle", "--session", "htr-mine"])
    assert got.exit_code == 0, got.output
    assert asked == ["htr-mine"]
    assert {ST.load(r).phase for r in ("a", "b")} == {"done"}
    assert ST.load("a").box.get("spent_usd") == 0.03
    assert ST.load("c").phase == "running", "чужа сесія і стара — не наша справа"


def test_case_key_and_run_name_go_to_the_supervisor(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """Без шифри прогін стає «нічиїм», а без імені — лягає в теку з іншої теки."""
    case, _ = _wire(space, monkeypatch)
    res = _go(case)

    call = fake_gpurunner.called("htr", "plan")[0]
    assert call[call.index("--case-key") + 1] == "ARCH/1/2"
    assert call[call.index("--name") + 1] == Path(res.out_dir).name
    assert Path(call[call.index("--out-root") + 1]) == Path(res.out_dir).parent
    # 🔴 Планка ядер — 16, а не типові для наглядача 64: машини на 64 ядра на
    # ринку може не бути взагалі, і захід стоїть у марному чеканні.
    assert float(call[call.index("--prefer-cores") + 1]) == 16.0
    assert call[call.index("--expect-script") + 1].startswith(SUP.RUNNER_ARCNAME + "="), \
        "раннер в архіві звіряється з локальним побайтно"


# ── гроші: рішення наше, кошторис — того, хто орендує ────────────────────────
def test_dry_run_never_reaches_the_supervisor(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    res = _go(case, dry_run=True)

    assert res.verdict == "dry_run" and res.exit_code == 0
    assert res.fork_low == 0.40, "вилка порахована з кошторису наглядача"
    # Рішення словом: без нього вікно «У хмару» не давало запустити (22.10.2026).
    assert res.launch == "ok"
    assert not [c for c in fake_gpurunner.called("htr", "supervise")
                if "--detach" in c], "сухий прогін не орендує"


def test_second_estimate_from_the_same_app_says_wait(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """Вікно «У хмару» закрили посеред кошторису й одразу відкрили нове.

    Перший кошторис ще тримає замок справи в тому самому процесі: відмова
    мусить казати «зачекайте», а не «веде інший процес (pid застосунку)»
    (прохід консолі 22.10.2026).
    """
    import os

    case, _ = _wire(space, monkeypatch)

    @contextlib.contextmanager
    def busy(run_id: str):
        raise ST.OwnerBusy(run_id, os.getpid())
        yield

    monkeypatch.setattr(ST, "owned", busy)
    res = _go(case, dry_run=True)

    assert "ще рахується" in res.why, res.why
    assert "інший процес" not in res.why


def test_above_ceiling_waits_for_a_human(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    fake_gpurunner.set(estimate={**ESTIMATE,
                                 "best": {**ESTIMATE["best"], "cost": 4.0}})
    res = _go(case)

    assert res.verdict == "needs_confirm" and res.exit_code == 10
    assert not [c for c in fake_gpurunner.called("htr", "supervise")
                if "--detach" in c]

    res2 = _go(case, confirm=True)
    assert res2.verdict == "detached", "дозвіл людини знімає стелю автозапуску"


def test_no_credit_stops_before_rent(space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    fake_gpurunner.set(estimate={**ESTIMATE, "credit": 0.10})
    res = _go(case, confirm=True)

    assert res.verdict == "no_credit" and res.exit_code == 8
    assert not [c for c in fake_gpurunner.called("htr", "supervise")
                if "--detach" in c], "на порожній рахунок машини не беруть"


def test_empty_market_is_not_a_crash(space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    fake_gpurunner.set(estimate={"empty": True, "reason": "усе дорожче за стелю",
                                 "credit": 25.0})
    res = _go(case)

    assert res.verdict == "market_empty" and res.exit_code == 6
    assert "дорожче" in res.why


def test_exhausted_search_quota_is_not_called_an_empty_market(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 06.10.2026 вичерпана денна квота пошуку Vast друкувалась як «ринок
    порожній» — і людина шукала, яку стелю підняти. Ринок ніхто не дивився."""
    import time as _t

    case, _ = _wire(space, monkeypatch)
    fake_gpurunner.set(estimate={
        "empty": True, "reason": "квота", "credit": 25.0,
        "quota": {"limit": 20000, "remaining": 0, "retry_after": 8181,
                  "reset_at": _t.time() + 8181}})
    res = _go(case)

    assert res.verdict == "search_quota" and res.exit_code == 12, res.why
    assert "квота пошуку" in res.why and "ринок порожній" not in res.why
    assert not [c for c in fake_gpurunner.called("htr", "supervise") if "--detach" in c]


def test_the_engine_card_floor_reaches_the_supervisor(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 Мінімум архітектури з маніфесту рушіїв керованим шляхом не їхав:
    наглядач 06.10.2026 узяв два GTX 1080 (6.1), OCR не почався."""
    from nyshporka.htr import manifest as HM

    case, _ = _wire(space, monkeypatch)
    _go(case, dry_run=True)
    floor = HM.active().rent_floor()
    assert floor, "у маніфесті немає мінімуму оренди — тест нічого не доводить"
    assert f"min_compute_cap={floor:g}" in _plan_of(fake_gpurunner)["params"]


def test_preflight_failure_stops_before_rent(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    fake_gpurunner.set(estimate=ESTIMATE, preflight_rc=1)
    res = _go(case)

    assert res.verdict == "refused" and res.exit_code == 2
    assert not [c for c in fake_gpurunner.called("htr", "supervise") if "--detach" in c], \
        "після провального передполіту наглядача не пускають"


# ── кошторис ДО заливки ──────────────────────────────────────────────────────
def _plans(fake: Any) -> list[bool]:
    """Кожен виклик складача: True — доставлений план, False — для кошторису."""
    return ["--no-upload" not in c for c in fake.called("htr", "plan")]


def _order(fake: Any) -> list[str]:
    out = []
    for c in fake.calls:
        if c[:2] == ["htr", "plan"]:
            out.append("plan" if "--no-upload" not in c else "plan-estimate")
        elif c[:2] == ["htr", "preflight"]:
            out.append("preflight")
        elif c[:2] == ["htr", "supervise"]:
            out.append("estimate" if "--dry-run" in c else "detach")
    return out


def test_a_dry_run_uploads_nothing(space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 05.10.2026: сухий прогін партії ДАЖО 1-78 95 с заливав 2 ГБ кадрів і
    ассетів у сховище, перш ніж назвати ціну."""
    case, _ = _wire(space, monkeypatch)
    res = _go(case, dry_run=True)

    assert res.verdict == "dry_run" and res.fork_low == 0.40
    assert _order(fake_gpurunner) == ["plan-estimate", "estimate"]
    assert "не заливались" in res.why


def test_a_staged_dry_run_delivers_the_plan(space: Path, monkeypatch, fake_gpurunner) -> None:
    """`--stage`: план сухого прогону придатний для `supervise --machine`."""
    case, _ = _wire(space, monkeypatch)
    res = _go(case, dry_run=True, stage=True)

    assert res.verdict == "dry_run"
    assert _order(fake_gpurunner) == ["plan", "preflight", "estimate"]


def test_pack_dir_and_upload_jobs_reach_the_plan_builder(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """Порада складача при повному TEMP — `--pack-dir`/`--upload-jobs 1`: вони
    мусять дійти до `htr plan` і в кошторисному, і в доставленому плані."""
    case, _ = _wire(space, monkeypatch)
    res = _go(case, pack_dir="E:/pack", upload_jobs=1)

    assert res.verdict == "detached", res.why
    plans = fake_gpurunner.called("htr", "plan")
    assert len(plans) == 2
    for cmd in plans:
        assert cmd[cmd.index("--pack-dir") + 1] == "E:/pack"
        assert cmd[cmd.index("--upload-jobs") + 1] == "1"


def test_batch_hands_pack_options_to_every_queue_plan(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    other = _second_case(space, "справа-2")
    res = _go([str(case), str(other)], boxes=2, dry_run=True, pack_dir="E:/pack",
              upload_jobs=1)
    assert res.launch in {"ok", "needs_confirm"}, "партія теж називає рішення словом"
    plans = fake_gpurunner.called("htr", "plan")
    assert plans
    assert all(c[c.index("--pack-dir") + 1] == "E:/pack" for c in plans)


def test_without_pack_options_the_builder_keeps_its_defaults(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    _go(case)
    for cmd in fake_gpurunner.called("htr", "plan"):
        assert "--pack-dir" not in cmd and "--upload-jobs" not in cmd


def test_the_start_uploads_after_the_estimate(space: Path, monkeypatch,
                                              fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    res = _go(case)

    assert res.verdict == "detached", res.why
    assert _order(fake_gpurunner) == ["plan-estimate", "estimate", "plan", "preflight",
                                      "detach"]
    # Доставлений план — тією самою командою, лише без `--no-upload`.
    first, second = fake_gpurunner.called("htr", "plan")
    assert [a for a in first if a != "--no-upload"] == second
    plan = json.loads(Path(second[second.index("--out") + 1]).read_text("utf-8"))
    assert "staged" not in plan
    assert all(c["case_dir"] for c in plan["cases"]), "доставлений план теж поправлено"


def test_a_refused_launch_uploads_nothing(space: Path, monkeypatch, fake_gpurunner) -> None:
    """Рішення «не стартувати» (понад стелю без `--confirm`) — без жодного байта аплінка."""
    case, _ = _wire(space, monkeypatch)
    fake_gpurunner.set(estimate={**ESTIMATE, "best": {**ESTIMATE["best"], "cost": 4.0}})
    res = _go(case)

    assert res.verdict == "needs_confirm"
    assert _plans(fake_gpurunner) == [False]


def test_an_old_supervisor_uploads_first_but_still_works(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """Наглядач без `--no-upload`: як доти (заливка до кошторису), з поясненням."""
    case, _ = _wire(space, monkeypatch)
    fake_gpurunner.set(estimate=ESTIMATE, no_upload_unknown=True)
    said: list[str] = []
    res = GO.go(str(case), backend="fake", script="cyrillic",
                on_event=lambda kind, text, **kw: said.append(text))

    assert res.verdict == "detached", res.why
    assert _order(fake_gpurunner) == ["plan-estimate", "plan", "preflight", "estimate",
                                      "detach"]
    assert any("gpuhire" in s and "ДО кошторису" in s for s in said)


def test_unclear_detach_leaves_the_run_accountable(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 «Не стартував» означає лише, що наглядач не доповів вчасно, — процес
    при цьому може бути живий і піти орендувати машину. Видалений запис зробив
    би таку оренду невидимою для `state`, `stop` і наступного `go`."""
    case, _ = _wire(space, monkeypatch)
    fake_gpurunner.set(estimate=ESTIMATE, detach_rc=3)
    res = _go(case)

    assert res.verdict == "refused"
    assert "rent status" in res.why, "людині сказано, чим перевірити машину"
    st = ST.load(res.run_id)
    assert st is not None and st.supervisor, "захід лишається підзвітним"
    assert st.phase == "running", "закрита фаза ховає захід від наступного go"
    assert any(i.get("kind") == "detach_unclear" for i in st.incidents)

    # 🔴 Повтор — звична дія після відмови. Наглядач мовчить, а мовчання — не
    # «заходу немає»: другої машини під ту саму справу не беремо.
    fake_gpurunner.set(estimate=ESTIMATE)
    again = _go(case)
    assert again.verdict == "refused", again.why
    assert len([c for c in fake_gpurunner.called("htr", "supervise")
                if "--detach" in c]) == 1, "другий наглядач пішов орендувати"

    # Людина перевірила оренду й закрила захід сама — справа звільняється.
    from typer.testing import CliRunner

    from nyshporka.cloud import cli as C

    got = CliRunner().invoke(C.app, ["stop", res.run_id, "--force"])
    assert got.exit_code in (0, 2), got.output
    closed = ST.load(res.run_id)
    assert closed is not None and closed.phase == "failed"
    assert SUP.find_live([res.run_id]) is None


# ── повторний виклик і стан ──────────────────────────────────────────────────
def test_second_call_does_not_rent_a_second_machine(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 Повторити команду після обриву термінала — звична дія. Друга машина
    під ту саму справу коштує рівно стільки ж, скільки перша."""
    case, _ = _wire(space, monkeypatch)
    first = _go(case)
    fake_gpurunner.set(estimate=ESTIMATE,
                       state={"session": "s", "phase": "running", "why": "читає"})

    second = _go(case)
    assert second.verdict == "refused"
    assert "наглядач" in second.why
    assert len([c for c in fake_gpurunner.called("htr", "supervise")
                if "--detach" in c]) == 1
    assert ST.load(first.run_id) is not None


def test_finished_supervisor_frees_the_case(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    first = _go(case)
    was = ST.load(first.run_id)
    assert was is not None
    fake_gpurunner.set(estimate=ESTIMATE,
                       state={"session": "s", "phase": "done", "verdict": "ok",
                              "why": "готово"})

    # Спершу — сам розбір: завершений наглядач мусить закрити НАШ запис, інакше
    # він вічно виглядав би як «читає» в кожному `nysh cloud state`.
    assert SUP.find_live([first.run_id]) is None
    closed = ST.load(first.run_id)
    assert closed is not None and closed.phase == "done"

    second = _go(case, rerun=True)
    assert second.verdict == "detached", "завершений захід більше не тримає справу"
    now = ST.load(second.run_id)
    assert now is not None and now.supervisor != was.supervisor, \
        "це вже інший наглядач, а не підхоплений старий"


def test_state_and_stop_ask_the_supervisor(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    res = _go(case)
    st = ST.load(res.run_id)
    assert st is not None

    fake_gpurunner.set(estimate=ESTIMATE,
                       state={"session": st.supervisor, "phase": "running",
                              "why": "читає", "budget": {"spent_usd": 0.03,
                                                         "budget_usd": 0.60}})
    data = SUP.state_of(st)
    assert data["phase"] == "running", "багаторядковий JSON наглядача теж читається"

    got = SUP.stop(st)
    assert got.ok and "зупиняю" in got.said
    assert fake_gpurunner.called("htr", "wrap-up"), "згортає саме наглядач"


def test_cli_state_shows_what_the_supervisor_says(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 Прохання наглядача до людини мусить бути видно ОДРАЗУ: поки воно
    лежить у журналі, машина тарифікується."""
    from typer.testing import CliRunner

    from nyshporka.cloud import cli as C

    case, _ = _wire(space, monkeypatch)
    res = _go(case)
    fake_gpurunner.set(estimate=ESTIMATE, state={
        "session": "s", "phase": "running", "why": "читає",
        "budget": {"cap_usd": 0.5, "spent_usd": 0.03, "max_hours": 4.0,
                   "elapsed_h": 0.2},
        "cases": [{"case": "c", "pages_done": 3, "n_pages_expected": 5,
                   "pages_per_hour": 640.0, "status": "running"}],
        "box": {"gpu": "RTX 3060", "label": "nysh-1"},
        "human_action_required": True, "human_action": "поповнити баланс"})

    got = CliRunner().invoke(C.app, ["state", res.run_id])
    assert got.exit_code == 0, got.output
    assert "3 з 5" in got.output and "RTX 3060" in got.output
    assert "$0.03 з $0.50" in got.output
    assert "потрібна людина" in got.output and "поповнити баланс" in got.output


def test_state_names_the_missing_package_instead_of_blaming_the_supervisor(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 «Нема чим спитати» НЕ те саме, що «наглядач не відповідає».

    Заміряно 21.09.2026: `nysh` із середовища без пакета оренди (сусідній
    проєкт кличе Нишпорку обгорткою) казав «наглядач не відповідає: він міг
    завершитись або впасти» про захід, який цієї миті читав справу. Людина
    півгодини вважала, що 812 сторінок читаються, поки захід стояв. Хибна
    тривога тут дорожча за відсутню: за нею йде рішення платити за оренду ще
    раз.
    """
    from typer.testing import CliRunner

    from nyshporka.cloud import cli as C

    case, _ = _wire(space, monkeypatch)
    res = _go(case)

    def no_supervisor() -> list[str]:
        raise SUP.SupervisorMissing(
            'наглядача немає. Поставте: `pip install "nyshporka[rent]"`')

    monkeypatch.setattr(SUP, "gpurunner_cmd", no_supervisor)
    got = CliRunner().invoke(C.app, ["state", res.run_id])

    assert got.exit_code == 1, got.output
    assert "спитати наглядача нічим" in got.output
    assert "не відповідає" not in got.output, "наглядач тут ні в чому не винен"
    # 🔴 Набір у квадратних дужках мусить дожити до екрана: rich читає їх як
    # розмітку й лишає `pip install "nyshporka"` — команду, яка ставить усе,
    # крім потрібного.
    assert "nyshporka[rent]" in got.output
    assert "gpurunner htr state --session" in got.output, "чим спитати вручну"


def test_state_of_does_not_swallow_a_missing_supervisor(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """Порожній словник з `state_of` означає рівно одне — наглядача спитали."""
    case, _ = _wire(space, monkeypatch)
    st = ST.load(_go(case).run_id)
    assert st is not None

    def no_supervisor() -> list[str]:
        raise SUP.SupervisorMissing("нема чим")

    monkeypatch.setattr(SUP, "gpurunner_cmd", no_supervisor)
    with pytest.raises(SUP.SupervisorMissing):
        SUP.state_of(st)


def test_thin_path_stays_available(space: Path, monkeypatch, fake_gpurunner) -> None:
    """`--thin` не ходить до наглядача взагалі — інакше своя машина по SSH
    вимагала б пакета оренди."""
    case, backend = _wire(space, monkeypatch, cost=None, balance=None)
    res = _go(case, thin=True, dry_run=True)

    assert res.verdict != "detached"
    assert not fake_gpurunner.calls, "тонкий шлях наглядача не турбує"
    assert backend.estimates == 1, "кошторис для нього питається в бекенда"


def test_prepare_refuses_to_rent_a_machine(space: Path, monkeypatch) -> None:
    """🔴 `acquire` на орендному бекенді — це ОРЕНДА, а гасити її в `prepare`
    нічим: команда закінчується, а лічильник іде."""
    from typer.testing import CliRunner

    from nyshporka.cloud import cli as C
    from nyshporka.cloud import registry as REG

    backend = Rent(space / "box", FakeSession(space / "box"))
    backend.id = "vast"
    monkeypatch.setattr(REG, "load", lambda: REG.Registry(backends={"vast": backend}))
    monkeypatch.setattr(RUN, "_backend", lambda name: backend)

    got = CliRunner().invoke(C.app, ["prepare", "будь-яка", "-b", "vast"])
    assert got.exit_code == 2, got.output
    assert backend.acquired == 0, "машини навіть не торкнулись"
    assert "cloud go" in got.output, "людині сказано, як зробити те, що вона хотіла"


def test_start_refuses_to_rent_a_machine(space: Path, monkeypatch) -> None:
    """🔴 `start` на орендному бекенді брав машину без кошторису, стелі
    автозапуску й `--confirm`, а гасив її лише таймер самознищення — до
    дев'яти оплачених годин. Оренду веде `go` (аудит 29.09.2026)."""
    from typer.testing import CliRunner

    from nyshporka.cloud import cli as C
    from nyshporka.cloud import registry as REG

    backend = Rent(space / "box", FakeSession(space / "box"))
    backend.id = "vast"
    monkeypatch.setattr(REG, "load", lambda: REG.Registry(backends={"vast": backend}))
    monkeypatch.setattr(RUN, "_backend", lambda name: backend)

    got = CliRunner().invoke(C.app, ["start", str(space), "-b", "vast"])
    assert got.exit_code == 2, got.output
    assert backend.acquired == 0, "машини навіть не торкнулись"
    assert "cloud go" in got.output


# ── згортання відчепленого заходу ────────────────────────────────────────────
def test_stop_asks_the_supervisor_to_finish_not_to_die(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 Убити наглядача — означає лишити машину горіти без нікого, хто її
    погасить: гасити її нам нічим, бо в нашому записі її немає. Тому типово ми
    спиняємо РОБОТУ, а захід він доводить до кінця сам."""
    case, _ = _wire(space, monkeypatch)
    res = _go(case)
    st = ST.load(res.run_id)
    assert st is not None
    fake_gpurunner.set(estimate=ESTIMATE,
                       state={"session": st.supervisor, "phase": "running",
                              "box": {"instance_id": "777"}})

    got = SUP.stop(st)
    assert got.ok and not got.killed
    assert fake_gpurunner.called("htr", "wrap-up"), \
        "просимо ЗГОРНУТИ захід, а не вбити наглядача"
    assert not fake_gpurunner.called("htr", "stop")
    assert got.machine == "777", "машину треба назвати людині"

    forced = SUP.stop(st, force=True)
    assert forced.ok and forced.killed
    assert fake_gpurunner.called("htr", "stop")


def test_stop_does_not_swallow_the_warning_about_a_live_machine(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 Попередження наглядача багаторядкове, і останнім рядком у ньому йде
    порада про чекпоінти — зрізання хвоста викидало саме те речення, заради
    якого команду й читають."""
    from typer.testing import CliRunner

    from nyshporka.cloud import cli as C

    case, _ = _wire(space, monkeypatch)
    res = _go(case)
    st = ST.load(res.run_id)
    assert st is not None
    fake_gpurunner.set(estimate=ESTIMATE,
                       state={"session": st.supervisor, "phase": "running",
                              "box": {"instance_id": "777"}},
                       stop_say="⚠ бокс machine 42 міг лишитись живим\n"
                                "  gpurunner htr fetch-ckpt --plan <план>")

    got = CliRunner().invoke(C.app, ["stop", res.run_id, "--force"])
    assert "міг лишитись живим" in got.output, "попередження мусить дійти цілим"
    assert "rent status" in got.output, "людині сказано, чим перевірити"
    assert "777" in got.output, "і який саме інстанс шукати"


def test_fetch_and_verify_refuse_on_a_detached_run(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 `verify` поверх живого відчепленого заходу ставив йому вирок
    `incomplete` → фаза `failed` → захід зникав з усіх переліків, і наступний
    `go` брав ДРУГУ машину під ту саму справу."""
    from typer.testing import CliRunner

    from nyshporka.cloud import cli as C

    case, _ = _wire(space, monkeypatch)
    res = _go(case)
    runner = CliRunner()

    for cmd in (["verify", res.run_id], ["fetch", res.run_id]):
        got = runner.invoke(C.app, cmd)
        assert got.exit_code == 2, got.output
        assert "наглядач" in got.output

    st = ST.load(res.run_id)
    assert st is not None and st.phase == "running", \
        "захід лишається живим — інакше наступний go візьме другу машину"


def test_silent_supervisor_is_not_taken_for_an_absent_one(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 Мовчання не означає «заходу немає»: наглядач міг саме перезаписувати
    стан, а машина працює. Друга оренда коштує рівно стільки ж, що й перша."""
    case, _ = _wire(space, monkeypatch)
    first = _go(case)
    fake_gpurunner.set(estimate=ESTIMATE)      # `state` немає → наглядач мовчить

    second = _go(case, rerun=True)
    assert second.verdict == "refused"
    assert "мовчить" in second.why and "rent status" in second.why
    assert len([c for c in fake_gpurunner.called("htr", "supervise")
                if "--detach" in c]) == 1, "другої машини не взято"
    assert ST.load(first.run_id) is not None


def test_our_detached_machine_is_not_reported_as_a_stranger(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 Машини відчепленого заходу в нашому записі немає — її тримає
    наглядач. Доти вона звітувала як «не з заходів цього простору», тобто
    власний живий захід виглядав чужою забутою орендою — найгірша з можливих
    неправд у команді, яку читають саме щоб вирішити, що гасити."""
    from typer.testing import CliRunner

    from nyshporka.cloud import cli as C
    from nyshporka.cloud import registry as REG

    case, backend = _wire(space, monkeypatch)
    backend.id = "vast"
    monkeypatch.setattr(REG, "load", lambda: REG.Registry(backends={"vast": backend}))
    res = _go(case)
    st = ST.load(res.run_id)
    assert st is not None
    fake_gpurunner.set(estimate=ESTIMATE,
                       state={"session": st.supervisor, "phase": "running",
                              "box": {"instance_id": "777"}})
    backend.status_data["burning"] = [{"instance_id": "777", "dph_total": 0.16,
                                       "label": "htr_case", "gpu_name": "V100",
                                       "status": "running"}]

    got = CliRunner().invoke(C.app, ["rent", "status"])
    assert "НЕ з заходів цього простору" not in got.output, got.output
    assert res.run_id in got.output, "машина названа своїм заходом"
    assert got.exit_code == 0, "своя машина — не привід для тривоги"


def test_rent_status_admits_it_could_not_ask_who_owns_the_machine(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 Не спитавши наглядача, машину заходу не можна називати чужою.

    Власника відчепленої машини знає лише наглядач. Коли спитати його нічим
    (середовище без пакета оренди), мовчазний пропуск лишав машину в рядку
    «НЕ з заходів цього простору» — тобто команда радила гасити ВЛАСНИЙ живий
    захід. Неповноту треба називати, як уже названо невідоме `burning`.
    """
    from typer.testing import CliRunner

    from nyshporka.cloud import cli as C
    from nyshporka.cloud import registry as REG

    case, backend = _wire(space, monkeypatch)
    backend.id = "vast"
    monkeypatch.setattr(REG, "load", lambda: REG.Registry(backends={"vast": backend}))
    res = _go(case)
    backend.status_data["burning"] = [{"instance_id": "777", "dph_total": 0.16,
                                       "label": "htr_case", "gpu_name": "V100",
                                       "status": "running"}]

    def no_supervisor() -> list[str]:
        raise SUP.SupervisorMissing("нема чим")

    monkeypatch.setattr(SUP, "gpurunner_cmd", no_supervisor)
    got = CliRunner().invoke(C.app, ["rent", "status"])

    assert "чиї машини — неповно" in got.output, got.output
    assert res.run_id in got.output, "названо, ЯКИЙ захід лишився невідомим"


def test_rent_status_does_not_ask_supervisors_when_nothing_strange_burns(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 20.10.2026 `rent status` «висів без виводу»: він питав наглядача про
    КОЖЕН незакритий захід простору (тисячі після 130 тис. сторінок, ~1 с на
    процес). Коли не горить нічого невпізнаного, питати нікого не треба."""
    from typer.testing import CliRunner

    from nyshporka.cloud import cli as C
    from nyshporka.cloud import registry as REG

    case, backend = _wire(space, monkeypatch)
    backend.id = "vast"
    monkeypatch.setattr(REG, "load", lambda: REG.Registry(backends={"vast": backend}))
    _go(case)
    backend.status_data["burning"] = []
    asked: list[str] = []
    monkeypatch.setattr(SUP, "state_of_session",
                        lambda s, **kw: asked.append(s) or {})

    got = CliRunner().invoke(C.app, ["rent", "status"])
    assert "тарифікується: нічого" in got.output, got.output
    assert asked == []


def test_rent_status_survives_a_supervisor_that_never_answers(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """Наглядач, що не відповідає, — «спитати не вдалось», а не зависла команда."""
    import subprocess

    from typer.testing import CliRunner

    from nyshporka.cloud import cli as C
    from nyshporka.cloud import registry as REG

    case, backend = _wire(space, monkeypatch)
    backend.id = "vast"
    monkeypatch.setattr(REG, "load", lambda: REG.Registry(backends={"vast": backend}))
    res = _go(case)
    backend.status_data["burning"] = [{"instance_id": "777", "dph_total": 0.16,
                                       "label": "htr_case", "gpu_name": "V100",
                                       "status": "running"}]
    seen: list[float] = []

    def hangs(session: str, *, timeout: float | None = None) -> dict[str, Any]:
        seen.append(float(timeout or 0))
        raise subprocess.TimeoutExpired(["gpurunner"], timeout or 0)

    monkeypatch.setattr(SUP, "state_of_session", hangs)
    got = CliRunner().invoke(C.app, ["rent", "status"])
    assert seen and all(0 < t <= C.ASK_ONE_SUPERVISOR_SEC for t in seen), seen
    assert "чиї машини — неповно" in got.output, got.output
    assert res.run_id in got.output
    assert got.exit_code == 3


# ── параметри роботи, які їдуть на машину ────────────────────────────────────
def test_the_script_of_the_plan_always_reaches_the_box(space: Path, monkeypatch,
                                                       fake_gpurunner) -> None:
    """🔴 Письмо доїжджає до машини, а не лишається вдома.

    Раннер на боксі бере письмо з параметра роботи, і без нього чесно ставить
    «cyrillic». Тобто `--script latin` мінявся лише в нашому плані: на машину
    їхали правильні ваги, а в меті прогону писалось не те письмо — і на цю
    мету дивиться і розмітка, і відбір корпусу, і людина, що потім гадає, чому
    латинська справа позначена кирилицею. Знайдено 21.09.2026 при перенесенні.
    """
    case, _ = _wire(space, monkeypatch)
    _go(case, script="latin", dry_run=True)
    assert "script=latin" in _plan_of(fake_gpurunner)["params"]


def _no_floor(params: list[str]) -> list[str]:
    """Параметри без мінімуму архітектури карти — його кладемо завжди (з маніфесту)."""
    return [p for p in params if not p.startswith("min_compute_cap=")]


def test_a_user_param_overrides_the_one_we_computed(space: Path, monkeypatch,
                                                    fake_gpurunner) -> None:
    """Наш параметр — здогад, людський — рішення. Наглядач збирає `-p` у
    словник, тож переможе останній: наші йдуть першими, і саме тому людський
    їх перекриває, а не навпаки."""
    case, _ = _wire(space, monkeypatch)
    _go(case, script="cyrillic", dry_run=True, params=["script=mixed", "shards=6"])
    params = _no_floor(_plan_of(fake_gpurunner)["params"])
    assert params == ["script=mixed", "shards=6"], (
        "обчислений параметр не сміє дублювати людський: у словнику виграв би "
        "один із них, і який саме — залежало б від порядку")


def test_params_travel_in_the_order_they_were_given(space: Path, monkeypatch,
                                                    fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    _go(case, script="cyrillic", dry_run=True,
        params=["shards=6", "max_endpoints=600", "vram_gb_per_shard=3.0"])
    params = _no_floor(_plan_of(fake_gpurunner)["params"])
    assert params[0] == "script=cyrillic"
    assert params[1:] == ["shards=6", "max_endpoints=600", "vram_gb_per_shard=3.0"]


# ── перечитування через хмару: засів сегментації ─────────────────────────────
def _seed_ready(space: Path, case: Path, *, covered: int | None = None) -> Path:
    """Кеш сегментації першого прогону — придатний до засіву."""
    import gzip

    from nyshporka.htr import seg as SEG
    from nyshporka.htr.run import seg_cache_dir

    frames = SEG.frames_of(case)
    d = seg_cache_dir(case, space / "data" / "derived")
    d.mkdir(parents=True, exist_ok=True)
    for f in frames[:covered if covered is not None else len(frames)]:
        with gzip.open(d / f"{f.stem}.c400.seg.json.gz", "wt", encoding="utf-8") as fh:
            json.dump({"key": {**SEG.EXPECTED_KEY, "kraken": SEG.EXPECTED_LINEAGE[0]},
                       "lines": []}, fh)
    return d


def _named_model(space: Path, monkeypatch, name: str = "skryba_f792_v6.mlmodel") -> Path:
    from nyshporka.htr import run as R

    weights = space / "data" / "spotter" / "models" / name
    weights.parent.mkdir(parents=True, exist_ok=True)
    weights.write_bytes(b"\0" * 16)
    monkeypatch.setattr(R, "resolve_model", lambda spec: (weights, "latin"))
    return weights


def test_a_reread_hands_the_ready_segmentation_to_the_box(space: Path, monkeypatch,
                                                          fake_gpurunner) -> None:
    """💰 Сегментація — найдорожча частина сторінки. Коли вона вже порахована,
    везти її на машину означає читати вдвічі дешевше (18.4 → 9.1 с/стор).

    🔴 Засів їде ПЕРШИМ ЧЕКПОІНТОМ, а чекпоінти живуть у сховищі, тож транспорт
    тут мусить бути названий явно: на самій машині складу ще немає, бо немає
    машини.
    """
    case, _ = _wire(space, monkeypatch)
    _named_model(space, monkeypatch)
    seed = _seed_ready(space, case)

    _go(case, model="skryba_f792_v6.mlmodel", dry_run=True)
    plan = _plan_of(fake_gpurunner)
    assert plan["cases"][0]["seed_seg"] == str(seed)
    assert plan["transport"] == "r2"
    assert plan["cases"][0]["name"].endswith("-skryba_v6"), (
        "перечитування мусить лягти у СВОЮ теку: у теці першого прогону вже "
        "лежать тексти, і забір їх не перезаписує")


def test_a_full_cache_makes_the_fleet_denser(space: Path, monkeypatch,
                                             fake_gpurunner) -> None:
    """Шард без геометрії й sato бере вдвічі менше ядер — але тільки якщо
    сегментація є майже на всіх сторінках."""
    from nyshporka.htr import seg as SEG

    case, _ = _wire(space, monkeypatch)
    _named_model(space, monkeypatch)
    _seed_ready(space, case)

    _go(case, model="skryba_f792_v6.mlmodel", dry_run=True)
    params = _plan_of(fake_gpurunner)["params"]
    assert f"cores_per_shard={SEG.CORES_PER_SHARD_SEEDED}" in params
    assert f"vram_gb_per_shard={SEG.GB_PER_SHARD_SEEDED}" in params


def test_a_thin_cache_never_makes_the_fleet_denser(space: Path, monkeypatch,
                                                   fake_gpurunner) -> None:
    """🔴 Сторінка, якої в кеші немає, рахує геометрію повністю. Щільний флот
    на рідкому кеші душив би сам себе — тобто ми платили б за повільніше."""
    case, _ = _wire(space, monkeypatch)
    _named_model(space, monkeypatch)
    _seed_ready(space, case, covered=1)          # 1 із 3 — 33%

    _go(case, model="skryba_f792_v6.mlmodel", dry_run=True)
    params = _plan_of(fake_gpurunner)["params"]
    assert not [p for p in params if p.startswith("cores_per_shard=")]
    assert _plan_of(fake_gpurunner)["cases"][0]["seed_seg"], "сам засів лишається"


def test_the_same_model_is_seeded_too(space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 Догін, повтор після обриву, нова бойова модель у ту саму теку — це не
    «перечитування» за планом, але сегментація та сама. Доти засів жив лише під
    перечитуванням ІНШОЮ моделлю, і всі ці заходи коштували вдвічі
    (23.09.2026: п'ять перезапусків до обходу через `gpurunner htr plan`)."""
    case, _ = _wire(space, monkeypatch)
    seed = _seed_ready(space, case)

    _go(case, dry_run=True)
    assert _plan_of(fake_gpurunner)["cases"][0]["seed_seg"] == str(seed)


def test_a_fresh_case_without_a_cache_says_nothing_about_the_price(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """Справа, яку ніхто не читав, сегментується вперше — це не втрата, і ціна
    «вдвічі дорожче» тут була б неправдою на кожній новій справі."""
    case, _ = _wire(space, monkeypatch)

    got = _go(case, dry_run=True)
    assert not _plan_of(fake_gpurunner)["cases"][0]["seed_seg"]
    assert not any("ВДВІЧІ" in n for n in got.notes), got.notes


def test_without_a_bucket_the_reread_goes_unseeded_and_says_the_price(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 Сховища немає — це не привід відмовляти, але й не привід мовчати.

    Засів без сховища неможливий за побудовою, тож захід їде без нього — і
    мусить сказати ЦІНУ: сторінка коштуватиме ще й сегментацію. Мовчазний
    відкат виглядав би як «усе гаразд», а рахунок прийшов би вдвічі більший.
    """
    case, _ = _wire(space, monkeypatch)
    _named_model(space, monkeypatch)
    _seed_ready(space, case)

    got = _go(case, model="skryba_f792_v6.mlmodel", dry_run=True, transport="box")
    assert got.verdict == "dry_run", got.why
    plan = _plan_of(fake_gpurunner)
    assert not plan["cases"][0]["seed_seg"]
    assert any("без засіву" in n for n in got.notes), got.notes


# ── черга справ на одній машині ──────────────────────────────────────────────
def _second_case(space: Path, name: str = "друга") -> Path:
    """Ще одна справа поруч із першою — з власним іменем теки."""
    import os
    import time

    from PIL import Image

    case = space / name
    case.mkdir(parents=True, exist_ok=True)
    old = time.time() - 3600
    for i in range(3):
        p = case / f"{i:04d}.jpg"
        Image.new("L", (40, 60), 200).save(p, "JPEG")
        os.utime(p, (old, old))
    return case


def test_a_batch_travels_as_one_plan_to_one_supervisor(space: Path, monkeypatch,
                                                       fake_gpurunner) -> None:
    """💰 Черга справ на одній машині дешевша за чергу машин: холодний старт —
    ~5 хвилин оренди плюс час на ринку, і платити його двічі немає за що.

    🔴 Ключ, ім'я прогону й засів зв'язуються зі справою ЛИШЕ за позицією, тож
    порядок списків перевіряється тут: зсув на одну позицію дав би справі чужу
    шифру, і виглядало б це як прочитана книга не тієї парафії.
    """
    first, _ = _wire(space, monkeypatch)
    second = _second_case(space)

    got = _go([str(first), str(second)], dry_run=True)
    assert got.verdict == "dry_run", got.why

    plan = _plan_of(fake_gpurunner)
    assert [c["case_dir"] for c in plan["cases"]] == [str(first), str(second)]
    assert [c["name"] for c in plan["cases"]] == [first.name, "druha"]  # slug, як його робить наглядач
    assert all(c["case_key"] == "ARCH/1/2" for c in plan["cases"])
    # один виклик плану, один наглядач, одна машина
    assert len(fake_gpurunner.called("htr", "plan")) == 1
    assert len(fake_gpurunner.called("htr", "supervise")) == 1


def test_a_batch_reports_every_case_and_leaves_the_top_fields_empty(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 Верхні `run_id`/`out_dir` на партії ПОРОЖНІ.

    «Перша справа» на їхньому місці читається як відповідь про весь захід:
    агент подивився б в одну теку й вирішив, що решта загубилась. Порожнє поле
    ламається голосно й одразу, а правда лежить у `cases[]`.
    """
    first, _ = _wire(space, monkeypatch)
    second = _second_case(space)

    got = _go([str(first), str(second)], dry_run=True)
    assert (got.run_id, got.out_dir, got.case_dir, got.case_key) == ("", "", "", "")
    assert [c.case_dir for c in got.cases] == [str(first), str(second)]
    assert all(c.run_id for c in got.cases), "кожна справа має свій ідентифікатор"
    assert len({c.run_id for c in got.cases}) == 2
    assert got.pages_total == 6, "сторінки заходу — сума по справах"
    payload = got.as_dict()
    assert payload["run_ids"] == [c.run_id for c in got.cases]


def test_one_case_keeps_the_answer_it_always_had(space: Path, monkeypatch,
                                                 fake_gpurunner) -> None:
    """🔴 Одна справа мусить відповідати рівно так, як до появи партій.

    На ці поля спирається і скіл у пакеті, і пам'ять агентів, і
    `nysh cloud state <run_id>`. Партія — додавання, а не зміна.
    """
    case, _ = _wire(space, monkeypatch)
    got = _go(case, dry_run=True)
    assert got.run_id and got.out_dir and got.case_dir
    assert len(got.cases) == 1
    one = got.cases[0]
    assert (one.run_id, one.out_dir, one.case_dir) == (got.run_id, got.out_dir,
                                                       got.case_dir)


def test_two_cases_with_the_same_folder_name_are_refused_before_shrinking(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 Колізія імен НЕ падає сама собою: вона тихо зливає кадри в один
    префікс сховища й перезаписує чужий декод.

    Наглядач її теж ловить — але вже після заливки, а на партії з тисяч кадрів
    це чверть години стискання й доставки перед відмовою. Тому перевірка тут,
    до першого байта.
    """
    first, _ = _wire(space, monkeypatch)
    twin = _second_case(space / "інший-архів", first.name)

    got = _go([str(first), str(twin)], dry_run=True)
    # Відмова, а не збій: помилку людини ми вміємо назвати, і вердикт має
    # казати саме це (`refused`, код 2).
    assert (got.verdict, got.exit_code) == ("refused", 2), got.why
    assert "спільне ім'я прогону" in got.why or "спільну теку" in got.why
    assert not fake_gpurunner.called("htr", "plan"), "плану не складали — і не везли"


def test_an_already_read_case_drops_out_and_the_rest_still_go(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """💰 Прочитана справа випадає з черги, а не валить захід.

    🔴 Відмовити всій партії тут було б пасткою: агент, який дістав «відмова»
    на черзі з трьох справ, де готова одна, майже напевно повторить команду з
    `--rerun` — і перечитає прочитане за гроші.
    """
    first, _ = _wire(space, monkeypatch)
    second = _second_case(space)
    from nyshporka.core.workspace import workspace

    done = workspace().htr_reports / first.name
    done.mkdir(parents=True, exist_ok=True)
    (done / "_htr_meta.json").write_text(json.dumps({
        "model": "model_v1.pt",
        "pages": {f"{i:04d}.jpg": {"lines": 20} for i in range(3)}}),
        encoding="utf-8")

    got = _go([str(first), str(second)], dry_run=True)
    assert got.verdict == "dry_run", got.why
    assert [c.case_dir for c in got.cases] == [str(second)]
    assert any("уже прочитано" in n for n in got.notes), got.notes
    # 🔴 Читач `--json` бачить випалу справу полем, а не лише в тексті нотаток:
    # 23.09.2026 черга з 12 справ спланувала 8, і в `cases[]` про решту не було
    # ні слова.
    assert [d["case"] for d in got.as_dict()["dropped"]] == [str(first)]
    assert "уже прочитано" in got.dropped[0]["why"]


def test_a_batch_where_everything_is_already_read_is_refused(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """Коли випали всі — це відмова заходу, а не мовчазний успіх."""
    from nyshporka.core.workspace import workspace

    case, _ = _wire(space, monkeypatch)
    done = workspace().htr_reports / case.name
    done.mkdir(parents=True, exist_ok=True)
    (done / "_htr_meta.json").write_text(json.dumps({
        "model": "model_v1.pt",
        "pages": {f"{i:04d}.jpg": {"lines": 20} for i in range(3)}}),
        encoding="utf-8")
    second = _second_case(space)
    done2 = workspace().htr_reports / second.name
    done2.mkdir(parents=True, exist_ok=True)
    (done2 / "_htr_meta.json").write_text(json.dumps({
        "model": "model_v1.pt",
        "pages": {f"{i:04d}.jpg": {"lines": 20} for i in range(3)}}),
        encoding="utf-8")

    got = _go([str(case), str(second)], dry_run=True)
    assert (got.verdict, got.exit_code) == ("refused", 2)
    assert not fake_gpurunner.called("htr", "plan")


def test_the_thin_path_refuses_more_than_one_case(space: Path, monkeypatch,
                                                  fake_gpurunner) -> None:
    """🔴 Тонкий шлях тримає ОДНЕ з'єднання, один віддалений каталог і один
    pid. Відмова безплатна: оренди ще не було."""
    first, _ = _wire(space, monkeypatch)
    second = _second_case(space)

    got = _go([str(first), str(second)], dry_run=True, thin=True)
    assert (got.verdict, got.exit_code) == ("refused", 2)
    assert "одну справу" in got.why


def test_every_case_of_a_batch_knows_its_siblings(space: Path, monkeypatch,
                                                  fake_gpurunner) -> None:
    """🔴 Наглядач і машина в партії одні на всіх: спинивши «цю справу», людина
    спиняє всю чергу. Запис мусить це знати, інакше сказати правду нічим."""
    from nyshporka.cloud import state as ST

    first, _ = _wire(space, monkeypatch)
    second = _second_case(space)
    _go([str(first), str(second)])

    runs = {s.run_id: s for s in ST.all_runs()}
    assert len(runs) == 2
    for run_id, st in runs.items():
        assert st.siblings == [i for i in runs if i != run_id]
        assert st.supervisor, "у кожної справи той самий наглядач"
    assert len({s.supervisor for s in runs.values()}) == 1


def test_the_plan_gets_every_original_frames_dir(space: Path, monkeypatch,
                                                 fake_gpurunner) -> None:
    """🔴 `case_dir` у меті — ОРИГІНАЛ кожної справи. Підставити один оригінал
    усій партії означало б різати кропи з чужої книги."""
    first, _ = _wire(space, monkeypatch)
    second = _second_case(space)
    _go([str(first), str(second)], dry_run=True)

    plan = _plan_of(fake_gpurunner)
    assert [c["case_dir"] for c in plan["cases"]] == [str(first), str(second)]


def test_bookkeeping_indexes_every_case_and_rebuilds_once(space: Path, monkeypatch,
                                                          fake_gpurunner) -> None:
    """Пропущена справа партії — це «декоду немає» про щойно прочитану книгу,
    тобто рівно той хибний нуль, проти якого гачки й написані."""
    first, _ = _wire(space, monkeypatch)
    second = _second_case(space)
    _go([str(first), str(second)], dry_run=True)

    hooks = _plan_of(fake_gpurunner).get("post_fetch") or []
    if not hooks:                      # `nysh` поруч немає — гачків не буває
        pytest.skip("у цьому середовищі немає програми nysh")
    builds = [h for h in hooks if h["cmd"][1:] == ["cases", "build"]]
    indexes = [h["cmd"][-1] for h in hooks if "index" in h["cmd"]]
    assert len(builds) == 1
    assert indexes == [first.name, "druha"]


def test_absorb_takes_this_cases_row_not_the_largest(space: Path, monkeypatch) -> None:
    """🔴 Запис справи мусить показувати ЇЇ поступ.

    Доти сюди йшов `max(pages_done)` по всіх справах наглядача. На одній справі
    це те саме число, а на черзі запис справи A показував би сторінки справи C —
    і людина забирала б результат за чужим лічильником.
    """
    from nyshporka.cloud import state as ST

    st = ST.RunState(run_id="r1", case_dir=str(space / "перша"),
                     out_dir=str(space / "out" / "перша"), backend="fake",
                     supervisor="htr-q2", frames_total=100)
    data = {"verdict": "ok", "cases": [
        {"case": "чужа", "out_dir": str(space / "out" / "чужа"), "pages_done": 900},
        {"case": "перша", "out_dir": str(space / "out" / "перша"), "pages_done": 12},
    ]}
    got = SUP.absorb(st, data)
    assert got.pages_done == 12, "узято чужий лічильник"


def test_absorb_takes_rent_times_from_the_supervisor(space: Path) -> None:
    """06.10.2026: у керованих заходів `rent_started/rent_ended/run_started` = 0
    або мить відчеплення й забору — тривалість оренди з запису не читалась."""
    from nyshporka.cloud import state as ST

    st = ST.RunState(run_id="r1", case_dir=str(space / "перша"),
                     out_dir=str(space / "out" / "перша"), backend="fake",
                     supervisor="htr-q2", frames_total=100)
    data = {"verdict": "ok", "budget": {
        "rent_started": "2026-10-06T21:00:00+00:00",
        "rent_ended": "2026-10-06T21:15:00+00:00"}}
    got = SUP.absorb(st, data)
    assert got.rent_ended - got.rent_started == 900
    assert got.run_started == got.rent_started


def test_the_script_survives_the_shrink(space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 Письмо визначається ОДИН раз — по теці з описом справи.

    Спіймано 21.09.2026 на живому заході: кадри стискаються в робочу теку, де
    жодного опису немає, і другий здогад чесно казав «не знаю» — справа падала
    вже ПІСЛЯ стискання, хоч письмо було відоме з першого разу. На партії це
    виглядало як «справа випала», на одній — як відмова після чверті години
    роботи.
    """
    case, _ = _wire(space, monkeypatch)
    # робимо кадри «важкими», щоб захід пішов через стискання
    monkeypatch.setattr(F := __import__("nyshporka.cloud.frames", fromlist=["x"]),
                        "SHRINK_MEDIAN_MB", 0.0)
    calls: list[str] = []
    real = F.check_frames

    def heavy(d, **kw):
        rep = real(d, **kw)
        calls.append(str(d))
        return rep

    monkeypatch.setattr(F, "check_frames", heavy)

    got = _go(case, script="latin", dry_run=True)
    assert got.verdict == "dry_run", got.why
    assert "script=latin" in _plan_of(fake_gpurunner)["params"], (
        "письмо не доїхало: другий здогад по стиснутій копії його загубив")


def test_an_explicit_supervisor_path_wins(monkeypatch, tmp_path: Path) -> None:
    """⚙ Коли Нишпорку кличуть із чужого простору, адресу наглядача знає лише
    той, хто кличе: там він живе у власному середовищі поруч, а не в нашому.

    🪤 Другу половину тесту не можна писати як просту нерівність: на машині БЕЗ
    gpurunner звичайний пошук чесно відмовляє замість повернути команду. Саме
    така машина в CI, а на машині розробника наглядач стоїть — тож тест був
    зелений локально й червоний на всіх чотирьох платформах одразу (21.09.2026).
    Перевіряємо те, що тест і мав перевіряти: явна адреса більше не діє.
    """
    monkeypatch.setenv("NYSH_GPURUNNER", str(tmp_path / "gr.exe"))
    assert SUP.gpurunner_cmd() == [str(tmp_path / "gr.exe")]
    monkeypatch.delenv("NYSH_GPURUNNER")
    with contextlib.suppress(SUP.SupervisorMissing):
        assert SUP.gpurunner_cmd() != [str(tmp_path / "gr.exe")]


def test_a_dropped_seed_takes_the_dense_fleet_with_it(space: Path, monkeypatch,
                                                      fake_gpurunner) -> None:
    """🔴🔴 Найдорожча помилка з можливих: машина читає з ПОВНОЮ сегментацією,
    а флот їй дали як для готової.

    Щільніший флот (0.5 ядра на шард) правдивий рівно доти, доки сегментація
    справді їде. Коли засів знято — людина назвала `--transport box` або
    сховища немає, — сторінка знову рахує геометрію повністю, і шарди душаться
    на вдвічі менших ядрах. Платимо за це погодинно.

    Знайдено рев'ю 21.09.2026 на двох шляхах одразу: параметри складались
    окремо від рішення про засів.
    """
    case, _ = _wire(space, monkeypatch)
    _named_model(space, monkeypatch)
    _seed_ready(space, case)

    _go(case, model="skryba_f792_v6.mlmodel", dry_run=True, transport="box")
    plan = _plan_of(fake_gpurunner)
    assert not plan["cases"][0]["seed_seg"], "засів мав бути знятий"
    assert not [p for p in plan["params"] if p.startswith(("cores_per_shard=",
                                                           "vram_gb_per_shard="))], (
        "флот лишився щільним без засіву: машина читатиме з повною "
        "сегментацією на вдвічі менших ядрах — і це оплачувані години")


def test_a_params_flag_with_thin_is_refused(space: Path, monkeypatch,
                                            fake_gpurunner) -> None:
    """🔴 Тонкий шлях складає команду раннера сам і каналу для параметрів не
    має. Прийняти `-p` і не передати означало б дати людині думати, що вона
    керує прогоном, який іде з дефолтами."""
    case, _ = _wire(space, monkeypatch)
    got = _go(case, thin=True, dry_run=True, params=["shards=6"])
    assert (got.verdict, got.exit_code) == ("refused", 2)
    assert "-p" in got.why


def test_a_case_key_with_a_batch_is_refused(space: Path, monkeypatch,
                                            fake_gpurunner) -> None:
    """Шифра — властивість ОДНІЄЇ справи. Мовчки відкинути те, що людина щойно
    набрала, не можна; підписати нею всю чергу — тим паче."""
    first, _ = _wire(space, monkeypatch)
    second = _second_case(space)
    got = _go([str(first), str(second)], dry_run=True, case_key="ARCH/1/9")
    assert (got.verdict, got.exit_code) == ("refused", 2)
    assert "--case-key" in got.why


def test_one_case_result_tells_the_truth_after_the_run(space: Path, monkeypatch,
                                                       fake_gpurunner) -> None:
    """🔴 `cases[]` — не знімок до роботи, а підсумок. Скіл учить агента читати
    саме його, і «0 сторінок, вердикту немає» при `ok` угорі читалося б як
    непочатий захід."""
    case, _ = _wire(space, monkeypatch)
    got = _go(case, dry_run=True)
    assert len(got.cases) == 1
    assert got.cases[0].verdict == got.verdict == "dry_run"


def test_stopping_one_case_of_a_batch_says_it_wraps_the_whole_queue(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 Наглядач і машина в партії ОДНІ на всіх: спинивши «цю справу», людина
    спиняє чергу. Не сказавши цього, ми дали б їй погасити роботу, про яку вона
    зараз навіть не думає."""
    from typer.testing import CliRunner

    from nyshporka.cloud import cli as C

    first, _ = _wire(space, monkeypatch)
    second = _second_case(space)
    res = _go([str(first), str(second)])
    run_id = res.cases[0].run_id
    st = ST.load(run_id)
    assert st is not None and st.siblings, "запис мусить знати сусідів"
    fake_gpurunner.set(estimate=ESTIMATE,
                       state={"session": st.supervisor, "phase": "running"})

    got = CliRunner().invoke(C.app, ["stop", run_id])
    assert "ще 1" in got.output and "чергу" in got.output, got.output


def test_bookkeeping_hooks_carry_the_workspace_root(space: Path, monkeypatch,
                                                    fake_gpurunner) -> None:
    """🔴🔴 Простір визначається за РОБОЧОЮ ТЕКОЮ, а відчеплений наглядач живе
    своєю.

    Спіймано живим заходом 21.09.2026: реєстр перебудувався, а `text index
    --case <справа>` упав для обох справ черги з порадою про формат шифри —
    він шукав їх у чужому просторі. Тобто пошук по щойно прочитаному дав би
    нуль, а захід при цьому рапортував `ok`.
    """
    first, _ = _wire(space, monkeypatch)
    second = _second_case(space)
    _go([str(first), str(second)], dry_run=True)

    hooks = _plan_of(fake_gpurunner).get("post_fetch") or []
    if not hooks:
        pytest.skip("у цьому середовищі немає програми nysh")
    assert all(h.get("cwd") == str(space) for h in hooks), (
        "гачок без робочої теки шукає справу в чужому просторі")


# ── щільність: гроші беруть максимум, машина — типове ────────────────────────


def _conv(*pairs: tuple[float, int]):
    """Захід, у якому важать лише щільність і обсяг справ.

    Конвой перевіряє унікальність імен і спільний корінь виводу, тож підробка
    мусить давати і те, і те — інакше тест упаде на перевірці, до якої йому
    діла немає.
    """
    from pathlib import Path as P
    from types import SimpleNamespace

    from nyshporka.cloud import convoy as CV

    legs = []
    for i, (lines, frames) in enumerate(pairs):
        plan = SimpleNamespace(lines_per_page=lines, frames=frames, pages_left=None,
                               out_dir=P(f"/space/out/spr-{i}"), run_id=f"r{i}",
                               backend="vast")
        legs.append(SimpleNamespace(plan=plan, name=f"spr-{i}",
                                    source=P(f"/space/frames/spr-{i}")))
    return CV.Convoy(tuple(legs), ())


def test_the_queue_is_measured_by_its_typical_page_not_its_densest() -> None:
    """🔴🔴 Максимум по черзі коштував трьох порожніх ринків поспіль.

    Машина читає ВСІ сторінки черги, тож час — це сума по сторінках, а не
    «сторінок × найгустіша». Заміряно 23.09.2026 на черзі 237 справ / 5115
    сторінок: зважене середнє 38.9 рядків/стор, максимум 251 — і той максимум
    давали ДВІ справи. Прогноз часу через це завищувався в 3.7 раза, а на
    живому ринку зі 142 машин проходило 11 замість 87.
    """
    conv = _conv((36, 5000), (251, 100), (40, 15))

    assert conv.lines_per_page == 251, "для ГРОШЕЙ максимум лишається"
    typical = conv.lines_per_page_typical
    assert typical is not None and 36 <= typical <= 45, typical
    assert typical < conv.lines_per_page / 3, "типове мусить бути далеко від піку"


def test_a_uniform_queue_gives_the_same_number_either_way() -> None:
    """Там, де справи однакові, обидва числа збігаються — і це теж приймач."""
    conv = _conv((50, 100), (50, 300))
    assert conv.lines_per_page == 50
    assert conv.lines_per_page_typical == 50


def test_the_machine_is_chosen_by_the_typical_density() -> None:
    """Саме це число йде в `-p lines_per_page=`, тобто у вибір машини."""
    from pathlib import Path as P

    from nyshporka.cloud import supervised as S

    src = P(S.__file__).read_text(encoding="utf-8")
    i = src.index("lines_per_page={")
    window = src[max(0, i - 700):i + 120]
    assert "lines_per_page_typical" in window, (
        "у вибір машини знову йде максимум по черзі — ринок виглядатиме порожнім")


# ── аудит 29.09.2026: стелі доїжджають до наглядача без округлення ─────────
def test_a_fractional_hours_ceiling_is_not_rounded_to_zero(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """`--max-hours 0.4` їхав як «0», а 0 наглядач читає як «стелі плану»."""
    case, _ = _wire(space, monkeypatch)
    res = _go(case, max_hours=0.4, budget=0.37)
    assert res.verdict == "detached"
    launch = next(c for c in fake_gpurunner.called("htr", "supervise") if "--detach" in c)
    assert float(launch[launch.index("--max-hours") + 1]) == 0.4
    assert float(launch[launch.index("--budget") + 1]) == 0.37


def test_the_estimate_measures_the_market_with_the_human_ceilings(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 Кошторис міряє ринок стелями ПЛАНУ. План складався без `--budget` і з
    `MAX_HOURS_CAP`, тож машини оцінювались за $3 і 14 год, хоч людина назвала
    інше, — придатні відкидались ще до оренди."""
    case, _ = _wire(space, monkeypatch)
    _go(case, dry_run=True, budget=7.5, max_hours=20.0)
    call = fake_gpurunner.called("htr", "plan")[0]
    assert float(call[call.index("--budget") + 1]) == 7.5
    assert float(call[call.index("--max-hours") + 1]) == 20.0


def test_without_human_ceilings_the_plan_keeps_its_defaults(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    _go(case, dry_run=True)
    call = fake_gpurunner.called("htr", "plan")[0]
    assert "--budget" not in call, "бюджет плану — типовий наглядача"
    assert float(call[call.index("--max-hours") + 1]) == SUP.MAX_HOURS_CAP


@pytest.mark.parametrize("kw", [{"budget": 0.0}, {"budget": -1.0},
                                {"max_hours": 0.0}, {"max_hours": -2.0}])
def test_a_zero_or_negative_ceiling_is_refused_before_anything(
        space: Path, monkeypatch, fake_gpurunner, kw) -> None:
    """`--budget 0` проходив автозапуск ($0 ≤ стелі) і орендував з бюджетом плану."""
    case, _ = _wire(space, monkeypatch)
    res = _go(case, **kw)
    assert res.verdict == "refused" and res.exit_code == 2
    assert "додатним" in res.why
    assert not fake_gpurunner.called("htr", "supervise"), "наглядача навіть не питали"
    assert not res.rented


# ── лише датацентри ──────────────────────────────────────────────────────────
def test_datacenter_only_reaches_the_supervisor_as_a_param(space: Path, monkeypatch,
                                                           fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    fake_gpurunner.set(estimate={**ESTIMATE, "datacenter_only": True})
    res = _go(case, dry_run=True, datacenter_only=True)
    assert res.verdict != "refused", res.why
    assert "datacenter_only=true" in _plan_of(fake_gpurunner)["params"]


def test_a_supervisor_that_does_not_echo_the_filter_is_refused(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 Старий наглядач ручки не знає й мовчки орендував би домашній хост."""
    case, _ = _wire(space, monkeypatch)
    res = _go(case, datacenter_only=True)          # ESTIMATE без відлуння
    assert res.verdict == "refused" and "датацентр" in res.why
    assert not [c for c in fake_gpurunner.called("htr", "supervise")
                if "--dry-run" not in c], "до оренди не дійшло"


def test_a_users_param_wins_over_the_flag(space: Path, monkeypatch,
                                          fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    _go(case, dry_run=True, datacenter_only=True, params=["datacenter_only=false"])
    params = _plan_of(fake_gpurunner)["params"]
    assert [p for p in params if p.startswith("datacenter_only")] == [
        "datacenter_only=false"]


@pytest.mark.parametrize(("params", "want"), [
    (["datacenter_only=true"], True), (["datacenter_only=так"], True),
    (["datacenter_only=true", "datacenter_only=0"], False), ([], False),
])
def test_wants_datacenter_reads_the_last_word(params: list[str], want: bool) -> None:
    assert SUP.wants_datacenter(params) is want


def test_thin_path_carries_the_filter_into_the_need(space: Path, monkeypatch,
                                                   fake_gpurunner) -> None:
    """Тонкий шлях `-p` не приймає — фільтр їде полем потреби бекенду."""
    case, backend = _wire(space, monkeypatch)
    needs: list = []
    real = backend.estimate

    def estimate(need, **kw):
        needs.append(need)
        return real(need, **kw)

    backend.estimate = estimate
    res = _go(case, thin=True, dry_run=True, datacenter_only=True)
    assert res.verdict != "refused", res.why
    assert needs and all(n.datacenter_only for n in needs)
    assert not fake_gpurunner.calls


# ── доставка кадрів з дому: свідомий ризик ──────────────────────────────────
#: Кошторис наглядача для 25 ГБ на каналі 1 МБ/с (10.10.2026, сторонній
#: користувач без сховища): машина годинами приймала б кадри, а не читала.
SLOW_DELIVERY = {
    "bytes": 25_000_000_000, "mb_per_sec": 1.0,
    "source": "попередні доставки з цього комп'ютера", "hours": 6.944,
    "read_hours": 2.5, "share": 0.735, "usd": 1.04, "max_share": 0.25,
    "too_costly": True, "fits_bytes": 3_000_000_000, "accepted": False,
    "human": "доставка 25.0 ГБ при ~1.0 МБ/с — ~6 год 57 хв оренди без читання "
             "(~$1.04 за $0.150/год); читання ~2 год 30 хв, тобто на перевезення "
             "піде 74% оплаченого часу",
    "advice": "бакет R2 …"}


def test_a_delivery_that_would_eat_the_rent_is_refused_before_renting(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    fake_gpurunner.set(estimate={**ESTIMATE, "delivery": SLOW_DELIVERY})
    res = _go(case)
    assert res.verdict == "slow_uplink" and res.exit_code == 13
    assert "Оренди не було" in res.why
    assert "nysh cloud rent storage" in res.why, "сховище — перший вихід"
    assert "~3.0 ГБ на захід" in res.why, "порція, що вкладається, — числом"
    assert "--accept-slow-delivery" in res.why
    assert not [c for c in fake_gpurunner.called("htr", "supervise")
                if "--dry-run" not in c], "до оренди не дійшло"
    assert not res.rented


def test_consent_to_slow_delivery_reaches_the_supervisor(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    fake_gpurunner.set(estimate={**ESTIMATE,
                                 "delivery": {**SLOW_DELIVERY, "accepted": True}})
    res = _go(case, dry_run=True, accept_slow_delivery=True)
    assert res.verdict != "slow_uplink", res.why
    assert "accept_slow_delivery=true" in _plan_of(fake_gpurunner)["params"]
    assert res.estimate["delivery"]["share"] == 0.735, "агент бачить ціну доставки"


def test_a_paid_delivery_is_in_the_budget_and_the_hours(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """🔴 Інакше згода вела б на бюджет чи дедлайн посеред читання: читання
    $0.40 і 0.5 год, доставка ще $1.04 і ~7 год."""
    case, _ = _wire(space, monkeypatch)
    fake_gpurunner.set(estimate={**ESTIMATE,
                                 "delivery": {**SLOW_DELIVERY, "accepted": True}})
    res = _go(case, accept_slow_delivery=True, confirm=True)
    assert res.verdict == "detached", res.why
    launch = next(c for c in fake_gpurunner.called("htr", "supervise") if "--detach" in c)
    assert float(launch[launch.index("--budget") + 1]) >= 1.44
    assert float(launch[launch.index("--max-hours") + 1]) == M.max_hours_for(0.5) + 7


def test_a_cheap_delivery_is_shown_not_refused(space: Path, monkeypatch,
                                               fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    cheap = {**SLOW_DELIVERY, "too_costly": False, "share": 0.08}
    fake_gpurunner.set(estimate={**ESTIMATE, "delivery": cheap})
    res = _go(case, dry_run=True)
    assert res.verdict == "dry_run", res.why
    assert res.estimate["delivery"]["share"] == 0.08


def test_thin_path_does_not_pretend_to_weigh_the_delivery(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    res = _go(case, thin=True, accept_slow_delivery=True)
    assert res.verdict == "refused" and "--accept-slow-delivery" in res.why


def test_slow_uplink_has_its_own_exit_code() -> None:
    codes = dict(GO.EXIT_CODES)
    mine = codes.pop("slow_uplink")
    assert mine not in codes.values()


# ── ручки оренди: режим, підлога, закріплена машина ─────────────────────────
def test_rent_knobs_reach_the_supervisor_as_params(space: Path, monkeypatch,
                                                   fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    fake_gpurunner.set(estimate={**ESTIMATE, "machine_id": 150661})
    res = _go(case, dry_run=True, pace="cheap", min_pph=1500, machine=150661)
    assert res.verdict != "refused", res.why
    params = _plan_of(fake_gpurunner)["params"]
    assert {"pace=cheap", "min_pages_per_hour=1500", "machine_id=150661"} <= set(params)


def test_a_supervisor_that_does_not_pin_the_machine_is_refused(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    res = _go(case, machine=150661)                 # ESTIMATE без відлуння машини
    assert res.verdict == "refused" and "150661" in res.why
    assert not [c for c in fake_gpurunner.called("htr", "supervise")
                if "--dry-run" not in c], "до оренди не дійшло"


def test_unknown_pace_is_refused_before_anything(space: Path, monkeypatch,
                                                 fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    res = _go(case, dry_run=True, pace="turbo")
    assert res.verdict == "refused" and "fast або cheap" in res.why
    assert not fake_gpurunner.calls


def test_thin_path_refuses_pace_but_pins_the_machine(space: Path, monkeypatch,
                                                     fake_gpurunner) -> None:
    case, backend = _wire(space, monkeypatch)
    res = _go(case, thin=True, dry_run=True, pace="cheap")
    assert res.verdict == "refused" and "--pace" in res.why
    targets: list[str] = []
    real = backend.estimate

    def estimate(need, **kw):
        targets.append(kw.get("target", ""))
        return real(need, **kw)

    backend.estimate = estimate
    res = _go(case, thin=True, dry_run=True, machine=150661)
    assert res.verdict != "refused", res.why
    assert targets and set(targets) == {"machine:150661"}


@pytest.mark.parametrize(("params", "want"), [
    (["machine_id=150661"], 150661), (["machine_id=1", "machine_id=2"], 2),
    (["machine_id=abc"], 0), ([], 0),
])
def test_pinned_machine_reads_the_last_word(params: list[str], want: int) -> None:
    assert SUP.pinned_machine(params) == want


def test_rotate_landscape_turns_light_frames_too(space: Path, monkeypatch,
                                                 fake_gpurunner) -> None:
    """🔴 `--rotate-landscape` діяв лише при стисканні ВАЖКИХ кадрів: легкі
    альбомні кадри їхали на машину боком, і рушій читав аркуш на боці."""
    from nyshporka.cloud import frames as F

    case, _ = _wire(space, monkeypatch)
    turned: list[bool] = []
    real = F.shrink

    def spy(src, dst, **kw):
        turned.append(bool(kw.get("rotate_landscape")))
        return real(src, dst, **kw)

    monkeypatch.setattr(F, "shrink", spy)
    assert not F.check_frames(case).heavy, "кадри тесту легкі"
    got = _go(case, script="latin", dry_run=True, rotate_landscape=True)
    assert got.verdict == "dry_run", got.why
    assert turned == [True], "легкі кадри мусять пройти поворот"
    turned.clear()
    _go(case, script="latin", dry_run=True)
    assert turned == [], "без прохання легкі кадри не чіпаються"


# ── захід цілком: що отримує наглядач ────────────────────────────────────────
def test_print_go_gives_the_supervisor_the_edition_identity_and_the_old_address(
        space: Path, monkeypatch: pytest.MonkeyPatch, fake_gpurunner: Any,
        tmp_path: Path) -> None:
    """Номер, залитий колись безіменною справою, їде під іменем і ключем видання,
    кадри — з ТІЄЇ САМОЇ стиснутої копії, і наглядач дістає давнішу адресу
    архіву. Номер без давнішого заходу — під новим іменем і без адреси."""
    import os
    import time

    from test_print_cloud import _issue, _old_plan, _old_stage

    from nyshporka import print_edition as PE
    from nyshporka.core.workspace import workspace

    PE._PLAN_KEYS.clear()
    root = tmp_path / "Колективізоване село"
    i3 = _issue(root, "1936", "3 (770) 1936-01-06", 2)
    i4 = _issue(root, "1936", "4 (771) 1936-01-08", 2)
    old = time.time() - 3600         # кадри зняті давно, а не ще качаються
    for frame in [*i3.glob("*.jpg"), *i4.glob("*.jpg")]:
        os.utime(frame, (old, old))
    ws = workspace()
    _old_plan(ws, i3, "cases/3-770-1936-01-06.tar")
    stage = _old_stage(ws, i3)
    backend = Rent(space / "box", FakeSession(space / "box"))
    monkeypatch.setattr(RUN, "_backend", lambda name: backend)

    # поворот — щоб і легкі кадри стискались: так видно, КУДИ
    res = GO.go(str(root), backend="fake", script="print", vydannia="KOLSELO_PYR",
                dry_run=True, rotate_landscape=True)
    assert res.verdict == "dry_run", res.why

    call = fake_gpurunner.called("htr", "plan")[0]

    def every(flag: str) -> list[str]:
        return [call[i + 1] for i, a in enumerate(call) if a == flag]

    assert every("--name") == ["kolselo_pyr_1936-01-06_3", "kolselo_pyr_1936-01-08_4"]
    assert every("--case-key") == ["VYD/KOLSELO_PYR/1936"] * 2
    assert every("--reuse-key") == ["cases/3-770-1936-01-06.tar", ""]
    assert Path(every("--case")[0]) == stage
    assert Path(every("--case")[1]).name == "kolselo_pyr_1936-01-08_4"


# ── спосіб відчеплення ────────────────────────────────────────────────────────
#
# 🔴 14.10.2026: `cloud go` з пісочниці агента дав `detached`, а пісочниця після
# виклику вбила наглядача (setsid його від неї не рятує) — бокси горіли.


def test_detached_names_a_fragile_setsid_and_says_how_to_check(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    how = "відчеплено setsid — ⚠ НЕ переживе пісочницю агента"
    fake_gpurunner.set(estimate=ESTIMATE, state={"session": "s", "phase": "starting",
                                                  "detached_how": how})
    res = _go(case)

    assert res.verdict == "detached" and res.exit_code == 0, "вердикт і коди ті самі"
    assert "setsid" in res.why and f"nysh cloud state {res.run_id}" in res.why
    st = ST.load(res.run_id)
    assert st is not None
    assert any(i.get("kind") == "detached_how" and how in str(i.get("detail"))
               for i in st.incidents)


def test_detached_by_a_systemd_unit_is_not_alarming(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    fake_gpurunner.set(estimate=ESTIMATE, state={
        "session": "s", "phase": "starting",
        "detached_how": "user-юніт systemd gpurunner-htr-s.service"})
    res = _go(case)

    assert res.verdict == "detached"
    assert "setsid" not in res.why and "пісочниц" not in res.why


def test_an_old_supervisor_without_the_field_changes_nothing(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    res = _go(case)          # фейк без стану: `htr state` повертає 1
    assert res.verdict == "detached" and res.exit_code == 0


def test_cloud_state_shows_how_the_supervisor_was_detached(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    from typer.testing import CliRunner

    from nyshporka.cloud import cli as C

    case, _ = _wire(space, monkeypatch)
    res = _go(case)
    fake_gpurunner.set(estimate=ESTIMATE, state={
        "session": "s", "phase": "running", "why": "читає",
        "detached_how": "відчеплено setsid — ⚠ НЕ переживе пісочницю агента"})
    got = CliRunner().invoke(C.app, ["state", res.run_id])
    assert got.exit_code == 0, got.output
    assert "відчеплено setsid" in got.output


def test_seg_height_reaches_the_box(space: Path, monkeypatch, fake_gpurunner) -> None:
    """`--seg-height` у `cloud go` (відгук 18.10.2026): без нього великий почерк
    у хмарі різався на шматки по 3–5 літер, а `-p seg_height` губився."""
    case, _ = _wire(space, monkeypatch)
    _go(case, dry_run=True, seg_height=900)
    assert "seg_height=900" in _plan_of(fake_gpurunner)["params"]


def _acts_passport(case: Path) -> None:
    (case / "_source.json").write_text(json.dumps(
        {"title": "Книга реєстрації актів цивільного стану про народження",
         "fond": "R-2521", "year_from": 1940}, ensure_ascii=False), encoding="utf-8")


def test_civil_acts_get_cells_in_the_cloud_and_say_how_to_drop_them(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """Справа актів дістає клітинки без прапорця — і агент, що запускає захід,
    бачить, чому і як їх зняти (опис справи буває хибним)."""
    case, _ = _wire(space, monkeypatch)
    _acts_passport(case)
    res = _go(case, dry_run=True)
    assert "form_cells=1" in _plan_of(fake_gpurunner)["params"]
    warn = [n for n in res.notes if "автоматично" in n]
    assert warn and "--no-form-cells" in warn[0] and '"form": false' in warn[0], res.notes
    assert not any("справ черги" in n for n in res.notes), "одна справа — не мікс"


def test_no_form_cells_wins_over_the_case_description(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    _acts_passport(case)
    res = _go(case, dry_run=True, form_cells=False)
    assert not any(p.startswith("form_cells=") for p in _plan_of(fake_gpurunner)["params"])
    assert not any("автоматично" in n for n in res.notes), res.notes


def _two_cases(space: Path, monkeypatch) -> tuple[Path, Path]:
    """Акти й метрика в одній черзі (друга справа — копія першої під іншим іменем)."""
    import shutil

    akty, _ = _wire(space, monkeypatch)
    metryka = space / "metryka"
    shutil.copytree(akty, metryka)
    _acts_passport(akty)
    (metryka / "_source.json").write_text(json.dumps(
        {"title": "Метрична книга церкви", "year_from": 1864}, ensure_ascii=False),
        encoding="utf-8")
    return akty, metryka


def _case_cells(fake: Any) -> dict[str, str]:
    call = fake.called("htr", "plan")[0]
    plan = json.loads(Path(call[call.index("--out") + 1]).read_text("utf-8"))
    return {Path(c["case_dir"]).name: str((c.get("params") or {}).get("form_cells", ""))
            for c in plan["cases"]}


def test_a_mixed_queue_reads_cells_only_in_the_acts(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """Акти й метрики разом в одному заході: клітинки — лише справі актів (рішення
    справи в її `params`), і про «мішану чергу» не попереджено — її розвели."""
    akty, metryka = _two_cases(space, monkeypatch)
    res = _go([akty, metryka], dry_run=True)
    assert _case_cells(fake_gpurunner) == {"sprava": "1", "metryka": "0"}
    assert not any("усі" in n and "справ черги" in n for n in res.notes), res.notes
    # мікс видно одним рядком ще в сухому прогоні — до заливки й оренди
    assert "📋 клітинки — у 1 з 2 справ черги (sprava); решта читається без них" in res.notes


def test_an_old_supervisor_gets_one_knob_and_a_warning(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    fake_gpurunner.set(estimate=ESTIMATE, old_cells=True)
    akty, metryka = _two_cases(space, monkeypatch)
    res = _go([akty, metryka], dry_run=True)
    assert _case_cells(fake_gpurunner) == {"sprava": "", "metryka": ""}
    assert "form_cells=1" in _plan_of(fake_gpurunner)["params"]
    assert any("справ черги" in n and "пакет оренди" in n for n in res.notes), res.notes


def _vertical_of(fake) -> dict[str, str]:
    call = fake.called("htr", "plan")[-1]
    plan = json.loads(Path(call[call.index("--out") + 1]).read_text("utf-8"))
    return {Path(c["case_dir"]).name: str((c.get("params") or {}).get("vertical", ""))
            for c in plan["cases"]}


def test_vertical_goes_to_the_cases_that_ask(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    """Письмо боком — рішення справи: у мішаній черзі подвоюється час лише тих, де воно є."""
    akty, metryka = _two_cases(space, monkeypatch)
    side = json.loads((metryka / "_source.json").read_text(encoding="utf-8"))
    (metryka / "_source.json").write_text(json.dumps({**side, "vertical": True}),
                                          encoding="utf-8")
    res = _go([akty, metryka], dry_run=True)
    assert _vertical_of(fake_gpurunner) == {akty.name: "", metryka.name: "1"}
    assert any("письмо боком — у 1 з 2" in n for n in res.notes)
    _go([akty, metryka], dry_run=True, vertical=True)
    assert set(_vertical_of(fake_gpurunner).values()) == {"1"}
    _go([akty, metryka], dry_run=True, vertical=False)
    assert set(_vertical_of(fake_gpurunner).values()) == {""}


def test_an_old_supervisor_refuses_vertical_instead_of_dropping_it(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    fake_gpurunner.set(estimate=ESTIMATE, old_vertical=True)
    akty, _ = _two_cases(space, monkeypatch)
    res = _go(akty, dry_run=True, vertical=True)
    assert res.verdict == "refused" and "письма боком" in res.why
    assert _go(akty, dry_run=True).verdict != "refused"


def test_no_form_cells_turns_the_whole_queue_off(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    akty, metryka = _two_cases(space, monkeypatch)
    _go([akty, metryka], dry_run=True, form_cells=False)
    assert _case_cells(fake_gpurunner) == {"sprava": "0", "metryka": "0"}
    assert not any(p.startswith("form_cells=") for p in _plan_of(fake_gpurunner)["params"])


# ── бланк упізнано посеред заходу: стан каже, команда вмикає клітинки ────────
def _case_watch(fake: Any) -> dict[str, str]:
    call = fake.called("htr", "plan")[-1]
    plan = json.loads(Path(call[call.index("--out") + 1]).read_text("utf-8"))
    return {Path(c["case_dir"]).name: str((c.get("params") or {}).get("form_watch", ""))
            for c in plan["cases"]}


def test_only_an_undecided_case_is_watched(space: Path, monkeypatch, fake_gpurunner) -> None:
    akty, metryka = _two_cases(space, monkeypatch)
    _go([akty, metryka], dry_run=True)
    assert _case_watch(fake_gpurunner) == {"sprava": "", "metryka": ""}, \
        "акти вже з клітинками, а бланків 1864 року не було"
    (metryka / "_source.json").write_text(json.dumps(
        {"title": "Книга народжень", "year_from": 1921}, ensure_ascii=False), encoding="utf-8")
    _go([akty, metryka], dry_run=True)
    assert _case_watch(fake_gpurunner) == {"sprava": "", "metryka": "auto"}
    # вимкнути: на один захід — прапорцем, назавжди — у nyshporka.toml; лишається підказка
    _go([akty, metryka], dry_run=True, auto_cells=False)
    assert _case_watch(fake_gpurunner) == {"sprava": "", "metryka": "hint"}
    from nyshporka.core.workspace import workspace

    marker = workspace().hub_marker
    before = marker.read_text(encoding="utf-8") if marker.is_file() else ""
    marker.write_text(before + "\n[cloud]\ncells_auto = false\n", encoding="utf-8")
    _go([akty, metryka], dry_run=True)
    assert _case_watch(fake_gpurunner) == {"sprava": "", "metryka": "hint"}
    _go([akty, metryka], dry_run=True, auto_cells=True)
    assert _case_watch(fake_gpurunner)["metryka"] == "auto", "прапорець сильніший за файл"
    marker.write_text(before, encoding="utf-8")
    _go([akty, metryka], dry_run=True, form_cells=False)
    assert _case_watch(fake_gpurunner) == {"sprava": "", "metryka": ""}, "людина сказала «ні»"
    fake_gpurunner.set(estimate=ESTIMATE, old_watch=True)
    _go([akty, metryka], dry_run=True)
    assert _case_watch(fake_gpurunner) == {"sprava": "", "metryka": ""}, "старий наглядач"
    assert _said_about_cells([akty, metryka]) == ["не вміє"], "обіцяти нічого"
    fake_gpurunner.set(estimate=ESTIMATE)
    assert _said_about_cells([akty, metryka]) == ["сама"]
    assert _said_about_cells([akty, metryka], auto_cells=False) == []


def _said_about_cells(cases: list[Any], **kw: Any) -> list[str]:
    said: list[str] = []
    _go(cases, dry_run=True, on_event=lambda _k, text, **_d: said.append(str(text)), **kw)
    return ["сама" if "додасть клітинки сама" in t else "не вміє" for t in said
            if "додасть клітинки сама" in t or "не вміє додавати клітинки" in t]


def _state_text(fake: Any, run_id: str, cells: dict[str, Any], **more: Any) -> str:
    from typer.testing import CliRunner

    from nyshporka.cloud import cli as C

    fake.set(estimate=ESTIMATE, state={"session": "s", "phase": "running", "cells": {
        "can": 1, "cases": {"akty": cells}}, **more})
    return " ".join(CliRunner().invoke(C.app, ["state", run_id]).output.split())


def test_state_offers_the_command_while_the_case_is_open(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    case, _ = _wire(space, monkeypatch)
    rid = _go(case).run_id
    live = _state_text(fake_gpurunner, rid, {"hint": [7, 12], "closed": False})
    assert "7 з 12" in live and f"nysh cloud cells {rid}" in live
    late = _state_text(fake_gpurunner, rid, {"hint": [7, 12], "closed": True})
    assert "--form-cells --rerun" in late and "nysh cloud cells" not in late
    on = _state_text(fake_gpurunner, rid, {"state": "on", "read": 4, "pages": 9})
    assert "4 з 9" in on and "nysh cloud cells" not in on
    auto = _state_text(fake_gpurunner, rid,
                       {"hint": [7, 12], "state": "on", "read": 4, "pages": 9})
    assert "упізнано під час читання" in auto and "4 з 9" in auto
    part = _state_text(fake_gpurunner, rid, {"state": "partial", "read": 4, "pages": 9})
    assert "лише на 4 з 9" in part and "--rerun" in part
    over = _state_text(fake_gpurunner, rid, {"state": "on", "read": 0, "pages": 9},
                       verdict="failed")
    assert "лише на 0 з 9" in over, "захід скінчено, а клітинок немає — не «увімкнено»"


def test_cells_command_passes_the_ask_and_the_refusal(
        space: Path, monkeypatch, fake_gpurunner) -> None:
    from typer.testing import CliRunner

    from nyshporka.cloud import cli as C

    case, _ = _wire(space, monkeypatch)
    rid = _go(case).run_id
    st = ST.load(rid)
    assert st is not None
    got = CliRunner().invoke(C.app, ["cells", rid, "--case", "akty"])
    assert got.exit_code == 0 and "попросили" in got.output
    call = fake_gpurunner.called("htr", "cells")[0]
    assert call[2:] == ["--session", st.supervisor, "--case", "akty"]
    fake_gpurunner.set(estimate=ESTIMATE, cells_rc=2, cells_say="No such command 'cells'")
    got = CliRunner().invoke(C.app, ["cells", rid])
    assert got.exit_code == 2 and "nysh update" in got.output


def test_drop_frames_takes_only_our_own_copy(space: Path) -> None:
    """Стиснута копія прочитаної справи йде геть (20 ГБ за кілька днів, відгук
    18.10.2026), а чуже — тека без паспорта, шлях убік — лишається."""
    from nyshporka.cloud import frames as F
    from nyshporka.core.workspace import workspace

    root = workspace().derived / "cloud" / "frames"
    ours = root / "spr-234"
    ours.mkdir(parents=True)
    for n in ("0001", "0002"):
        (ours / f"{n}.jpg").write_bytes(b"x")
    (ours / F.CLAIM_FILE).write_text("E:/справа/spr-234", encoding="utf-8")
    stranger = root / "spr-235"
    stranger.mkdir()
    (stranger / "0001.jpg").write_bytes(b"x")

    assert F.drop_cache("spr-234") == 2
    assert not ours.exists()
    assert F.drop_cache("spr-235") == 0 and (stranger / "0001.jpg").exists()
    assert F.drop_cache("../frames") == 0 and F.drop_cache("") == 0


def test_foreign_supervisor_program_does_not_inherit_our_python_home(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 `PYTHONHOME` нашого лаунчера ламає програму наглядача з іншого середовища.

    Вона падала на `import re` («SRE module mismatch»), а відповідь читалась як
    «наглядач мовчить» — і жоден запис відчепленого заходу не закривався
    (22.10.2026). Свій інтерпретатор (`-m gpurunner`) оточення бере як є.
    """
    from nyshporka.cloud import supervised as S

    monkeypatch.setenv("PYTHONHOME", "C:/other/python")
    monkeypatch.setenv("PYTHONPATH", "C:/other/src")
    foreign = S._child_env(["C:/gpurunner/.venv/Scripts/gpurunner.exe", "htr"], {"X": "1"})
    assert "PYTHONHOME" not in foreign and "PYTHONPATH" not in foreign
    assert foreign["X"] == "1"
    own = S._child_env([sys.executable, "-m", "gpurunner"], {})
    assert own["PYTHONHOME"] == "C:/other/python"
    named = S._child_env(["C:/gpurunner.exe"], {"PYTHONPATH": "C:/mine"})
    assert named["PYTHONPATH"] == "C:/mine", "явно передане викликачем лишається"


def test_outer_owner_becomes_parent_of_the_session(monkeypatch) -> None:
    """Обхід пускає партії під своїм власником, а машина записується за сесією партії.

    10.12.2026: `gpurunner cancel` від імені обходу (`htr-iasi1868`) відмовляв, бо
    інстанс записано за `htr-film-…`. Власник ззовні лишається батьком машини."""
    from nyshporka.cloud import supervised as S

    monkeypatch.setenv("GPURUNNER_OWNER", "htr-iasi1868")
    env = S._env("htr-film-005610442-1210-0101-ab12", sys.executable)
    assert env["GPURUNNER_OWNER"] == "htr-film-005610442-1210-0101-ab12"
    assert env["GPURUNNER_PARENT_OWNER"] == "htr-iasi1868"
    monkeypatch.delenv("GPURUNNER_OWNER")
    assert "GPURUNNER_PARENT_OWNER" not in S._env("htr-x", sys.executable)
    monkeypatch.setenv("GPURUNNER_OWNER", "htr-x")           # той самий — не батько собі
    assert "GPURUNNER_PARENT_OWNER" not in S._env("htr-x", sys.executable)
