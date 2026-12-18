"""🧮 План хмарного заходу: числа, на яких стоїть рішення «везти чи не везти».

Три речі, кожна з яких ламається без помилки — і саме тому перевіряються тут:

* **машина бреше про залізо.** `nproc` показує ядра хоста, а не нашу частку, і
  план, побудований на них, дає вчетверо більше процесів, ніж машина тягне;
* **пам'ять карт складають.** Наївне «сума × запас ÷ на шард» щедріше за
  чесне рівно на один процес — а зайвий процес не сповільнює прогін, а завалює;
* **час передачі мовчить.** Дев'ятнадцять годин заливки виглядають так само,
  як п'ять хвилин, доки їх не назвати числом до старту.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from nyshporka.cloud import probe as P
from nyshporka.cloud import sizing as S


# ── проба заліза ─────────────────────────────────────────────────────────────
def test_host_cores_are_not_our_cores() -> None:
    """🔴 Головне про пробу: правду каже cgroup, а не `nproc`.

    Замір, який це купив: контейнер із 48 проданими ядрами показував 192, а
    `free -g` — 251 ГБ при 62.9. Довіра до заявленого числа тут дає не
    повільний прогін, а завалений.
    """
    got = P.parse([
        "nproc=192", "nproc_all=192",
        "cgroup_v2=4800000 100000",          # 48 ядер
        "mem_total_kb=263000000",            # 251 ГБ на хості
        "cgroup_mem=67553994752",            # 62.9 ГБ наші
        "gpu=24576,24000", "disk_free_gb=120.5", "python=Python 3.12.3",
    ])
    assert got.cores == 48.0, "ядра беруться з квоти, а не з `nproc`"
    assert got.cores_seen == 192.0, "видиме число теж лишається — для пояснення"
    assert got.cpu_lied is True
    assert got.ram_gb == pytest.approx(62.9, abs=0.1)


def test_cgroup_v1_quota_is_read_too() -> None:
    """Старше ядро тримає квоту в інших файлах — але бреше так само."""
    got = P.parse(["nproc=64", "cfs_quota=800000", "cfs_period=100000"])
    assert got.cores == 8.0


def test_no_quota_means_believe_what_we_see() -> None:
    """Без квоти видиме число і є правда — вигадувати обмеження не можна."""
    got = P.parse(["nproc=8", "cgroup_v2=max 100000"])
    assert got.cores == 8.0
    assert got.cpu_lied is False


def test_free_vram_is_taken_per_card_not_summed() -> None:
    """🔴 Карти рахуються поодинці, і береться вільна пам'ять, не паспортна.

    Поруч може рахувати чужа задача, і тоді «24 ГБ» до нас не стосуються.
    """
    got = P.parse(["nproc=32", "gpu=24576,24000", "gpu=24576,8000"])
    assert got.gpus == 2
    assert got.vram_gb_min == pytest.approx(7.81, abs=0.01), "мінімум по картах"
    assert got.has_gpu is True


def test_a_machine_without_a_card_is_not_a_failure() -> None:
    """Читання без карти йде — просто повільніше. Це не привід відмовляти."""
    got = P.parse(["nproc=16", "mem_total_kb=33000000"])
    assert got.has_gpu is False
    assert got.cores == 16.0


def test_macos_probe_parses_cores_and_ram_without_cgroup_or_gpu() -> None:
    """На macOS немає cgroup і nvidia-smi, але ядра й RAM дають робочий план."""
    got = P.parse([
        "nproc=12", "nproc_all=12",
        "mem_total_kb=100663296",
        "disk_free_gb=250.0",
        "python=Python 3.12.16",
        "uname=Darwin 24.1.0",
    ])
    assert got.cores == 12.0
    assert got.ram_gb == pytest.approx(96.0, abs=0.1)
    assert got.has_gpu is False
    plan = S.plan_sizing(cores=got.cores, vram_gb_min=got.vram_gb_min, gpus=got.gpus)
    assert plan.shards > 0


# Проба йде на машину заходу (Linux чи macOS). На Windows `sh` з Git Bash не
# бачить заглушок у PATH, складеному через `:`, і бере справжній `nproc`.
@pytest.mark.skipif(sys.platform == "win32", reason="POSIX-оболонка з PATH через «:»")
def test_probe_script_falls_back_to_sysctl_when_nproc_missing(tmp_path: Path) -> None:
    """Коли `nproc` відсутній (macOS), проба бере ядра через `sysctl -n hw.ncpu`."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    nproc_stub = fake_bin / "nproc"
    nproc_stub.write_text("#!/bin/sh\nexit 127\n", encoding="utf-8")
    nproc_stub.chmod(0o755)
    sysctl_stub = fake_bin / "sysctl"
    sysctl_stub.write_text(
        "#!/bin/sh\n"
        'case "$2" in\n'
        "  hw.ncpu) echo 12 ;;\n"
        "  hw.memsize) echo 103079215104 ;;\n"
        "  *) exit 1 ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    sysctl_stub.chmod(0o755)

    env = dict(os.environ, PATH=f"{fake_bin}:{os.environ.get('PATH', '')}")
    res = subprocess.run(
        ["sh", "-c", P._SCRIPT],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    got = P.parse(res.stdout.splitlines())
    assert got.cores == 12.0
    assert got.ram_gb > 0


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS-only host probe")
def test_probe_script_runs_on_macos() -> None:
    """Жива проба на macOS без заглушок не падає в `SizingError`."""
    res = subprocess.run(
        ["sh", "-c", P._SCRIPT],
        capture_output=True,
        text=True,
        check=True,
    )
    got = P.parse(res.stdout.splitlines())
    assert got.cores > 0
    assert got.ram_gb > 0
    assert got.disk_free_gb > 0
    assert got.uname.startswith("Darwin")


# ── розбиття ─────────────────────────────────────────────────────────────────
def test_shard_capacity_is_counted_per_card() -> None:
    """🔴 Дві карти по 8 ГБ дають 4 процеси, а не 5.

    Наївне `int(сума × 0.9 / на_шард)` дає на один шард більше, ніж улізе. Зайвий
    процес не сповільнює прогін — сторінки падають на браку пам'яті, процес
    виходить із нульовим кодом, і підсумок мовчить.
    """
    got = S.plan_sizing(cores=64, vram_gb_min=8, gpus=2)
    assert got.shards == 4
    assert got.shards_per_gpu == 2
    assert "пам'ять карти" in got.capped_by


def test_cores_can_be_the_binding_limit() -> None:
    """Шість ядер — це три процеси, скільки б пам'яті не було на карті."""
    got = S.plan_sizing(cores=6, vram_gb_min=48, gpus=1)
    assert got.shards == 3
    assert got.capped_by == "ядра"


def test_explicit_shards_are_honoured_but_capped() -> None:
    """🔴 Людина може попросити менше — і не може попросити більше, ніж влізе.

    Щільність книги вона знає краще за нас (розворот на дві сторінки бере
    вдвічі більше пам'яті, і жодна проба цього не бачить). Але дозволити
    поставити більше фізичного — це поміняти повільний прогін на завалений.
    """
    fewer = S.plan_sizing(cores=64, vram_gb_min=24, gpus=1, shards=2)
    assert fewer.shards == 2, "менше — можна"

    more = S.plan_sizing(cores=64, vram_gb_min=8, gpus=1, shards=99)
    assert more.shards == 2, "більше за фізичне — ні"
    assert "просили 99" in more.capped_by


def test_shards_are_capped_by_how_much_work_there_is() -> None:
    """🔴 Розбиття, яке не окупається обсягом, — не повільніше, а дорожче.

    Кожен процес платить холодний старт: ваги в пам'ять карти, прогрів. На
    справі з дванадцяти кадрів вісім процесів дістануть по півтори сторінки, і
    весь захід складатиметься з самих накладних.
    """
    tiny = S.plan_sizing(cores=32, vram_gb_min=24, gpus=1, pages=12)
    assert tiny.shards == 1
    assert tiny.capped_by == "обсяг справи"

    # 🔴 Перевіряємо НАМІР, а не число: скільки саме шардів вийде, залежить від
    # `gb_per_shard`, і закріплювати тут похідне число означає ламати тест
    # щоразу, коли цей поріг уточнюють заміром.
    big = S.plan_sizing(cores=32, vram_gb_min=24, gpus=1, pages=5000)
    assert big.shards > 1, "на великій справі обсяг уже не обмежує"
    assert big.capped_by != "обсяг справи"


def test_speed_names_what_is_pressing() -> None:
    """«Чому так повільно» мусить мати відповідь у самому плані."""
    by_cores = S.plan_sizing(cores=4, vram_gb_min=48, gpus=1)
    assert by_cores.limited_by == "ядра"

    by_shards = S.plan_sizing(cores=256, vram_gb_min=8, gpus=1)
    assert by_shards.limited_by == "шарди"


def test_cold_start_is_always_paid() -> None:
    """🔴 Саме накладні роблять невигідним хмарний прогін маленької справи.

    Вісім хвилин підготовки не залежать від обсягу — і на тридцяти кадрах вони
    і є весь захід.
    """
    sizing = S.plan_sizing(cores=32, vram_gb_min=24, gpus=1)
    small = S.predict_hours(30, sizing)
    assert small > 0.13, "накладні не зникають на дрібній справі"
    assert S.predict_hours(30, sizing, warm=True) < small


def test_cost_is_none_when_the_machine_is_ours() -> None:
    """Своя машина не коштує погодинно — і вигадувати ціну не можна."""
    sizing = S.plan_sizing(cores=8, vram_gb_min=8, gpus=1)
    assert S.predict_cost(100, sizing, None) is None
    assert S.predict_cost(100, sizing, 0.25) is not None


def test_a_machine_without_measured_cores_is_refused() -> None:
    """Нуль ядер — не «повільно», а «плану немає з чого будувати»."""
    with pytest.raises(S.SizingError):
        S.plan_sizing(cores=0, vram_gb_min=24, gpus=1)


# ── канал передачі ───────────────────────────────────────────────────────────
def test_slow_channel_is_reported_with_a_number() -> None:
    """🔴 Порада без числа — смак; із числом — рішення.

    «Візьміть сховище» нічого не важить, доки поруч не стоїть «інакше заливка
    триватиме дев'ять годин».
    """
    from nyshporka.cloud.transfer import Speed, pick_channel

    slow = Speed(mb_per_sec=0.45, how="замір")
    channel, why = pick_channel(nbytes=31 * 10 ** 9, storage=None, sftp=slow)
    assert channel == "sftp"
    assert "год" in why and "⚠" in why


def test_small_case_over_sftp_needs_no_warning() -> None:
    """Дрібна справа їде напряму без жодних порад — інакше вони знеціняться."""
    from nyshporka.cloud.transfer import Speed, pick_channel

    _, why = pick_channel(nbytes=200 * 10 ** 6, storage=None,
                          sftp=Speed(mb_per_sec=5.0, how="замір"))
    assert "⚠" not in why


def test_bulk_without_storage_is_warned_even_unmeasured() -> None:
    """🔴 Промовчати про 31 ГБ не можна навіть тоді, коли швидкість не міряли.

    Вигадати число теж не можна — канал у кожного свій. Тому попередження є, а
    числа швидкості в ньому немає: обсяг названо, замір обіцяно на старті.
    """
    from nyshporka.cloud.transfer import pick_channel

    _, why = pick_channel(nbytes=31 * 10 ** 9, storage=None, sftp=None)
    assert "⚠" in why and "31 ГБ" in why
    assert "hosts storage" in why, "мусить вести на швидкий шлях"

    _, quiet = pick_channel(nbytes=30 * 10 ** 6, storage=None, sftp=None)
    assert "⚠" not in quiet, "на дрібній справі попередження знецінилось би"


def test_presigned_name_drops_the_query() -> None:
    """🔴 Підпис у посиланні не має ставати частиною імені файла.

    Інакше на машині з'являється `case.tar?…`, і розпакування падає з помилкою
    запису — діагнозом, який веде розслідування зовсім не туди.
    """
    from nyshporka.cloud.transfer import name_from_url

    got = name_from_url("https://s3.example/bucket/nysh/run/case.tar"
                        "?X-Amz-Algorithm=AWS4&X-Amz-Expires=3600")
    assert got == "case.tar"


# ── план цілком ──────────────────────────────────────────────────────────────
@pytest.fixture
def space(tmp_path: Path, monkeypatch):
    from nyshporka.core import workspace as W
    from nyshporka.setup import packs

    (tmp_path / "data" / "spotter" / "models").mkdir(parents=True)
    monkeypatch.setattr(W, "_override",
                        W.Workspace(root=tmp_path, name="тест", origin="test"))
    monkeypatch.setattr(packs, "target_dir", lambda kind: tmp_path / "_cache")
    return tmp_path


def test_plan_refuses_a_folder_with_frames_in_subfolders(space: Path,
                                                         monkeypatch) -> None:
    """🔴 Тека з підтеками читається як порожня — і мовчки.

    Раннер не рекурсивний, тож справа, розкладена по підтеках, дала б нуль
    сторінок без жодної помилки. Ціна помилки на чужій машині вища за локальну:
    туди вже поїхали гігабайти.
    """
    from nyshporka.cloud import plan as PL

    case = space / "case"
    (case / "part1").mkdir(parents=True)
    (case / "part1" / "0001.jpg").write_bytes(b"\0")
    with pytest.raises(PL.PlanError, match="підтек"):
        PL.build(case)


def _wire_case(space: Path, monkeypatch, name: str = "case") -> Path:
    """Тека з кадрами, вагами напоготові й без шифри."""
    from nyshporka.htr import run as R

    case = space / name
    case.mkdir()
    for i in range(3):
        (case / f"{i:04d}.jpg").write_bytes(b"\0" * 100)
    monkeypatch.setattr(R, "pick_model",
                        lambda script, second_voice=True: (space / "m.pt", None))
    monkeypatch.setattr(R, "case_key_for", lambda d: ("", ""))
    return case


def test_plan_says_when_the_case_key_is_missing(space: Path, monkeypatch) -> None:
    """🔴 Прогін без шифри лягає «нічиїм»: текст є, а до якої справи — невідомо."""
    from nyshporka.cloud import plan as PL

    case = _wire_case(space, monkeypatch)
    got = PL.build(case, script="cyrillic")
    assert got.frames == 3
    assert any("нічиїм" in w for w in got.warnings)


def test_plan_refuses_when_the_script_is_unknown(space: Path, monkeypatch) -> None:
    """🔴 «Не знаю, яке письмо» — відмова, а не мовчазна кирилиця.

    Невідповідність рушія письму не дає збою: текст виходить, впевненість не
    падає, і виглядає це як погані скани. Локально ціна помилки — ніч прогону;
    у хмарі до неї додається заливка гігабайтів і час чужої машини.
    """
    from nyshporka.cloud import plan as PL

    case = _wire_case(space, monkeypatch, name="spr-90")
    with pytest.raises(PL.PlanError, match="не визначається"):
        PL.build(case)


def test_a_guessed_script_is_said_out_loud(space: Path, monkeypatch) -> None:
    """Здогад лишається здогадом — і про це мусить бути сказано в плані."""
    from nyshporka.cloud import plan as PL

    case = _wire_case(space, monkeypatch, name="kostel_1820")
    got = PL.build(case)
    assert got.script == "latin"
    assert any("вгадано" in w for w in got.warnings)


# ── гроші в плані ────────────────────────────────────────────────────────────
def test_ceilings_travel_into_the_need_untouched(space: Path, monkeypatch) -> None:
    """🔴 Гроші й строк — те, чим людина обмежила захід, а не побажання: план їх
    лише несе. Загубити стелю на шляху до бекенда означає орендувати без неї."""
    from nyshporka.cloud import plan as PL
    from nyshporka.cloud.base import Box

    case = _wire_case(space, monkeypatch)
    got = PL.build(case, script="cyrillic", budget_usd=1.5, max_hours=6,
                   max_price_usd_h=0.25)
    need = got.need
    assert (need.budget_usd, need.max_hours, need.max_price_usd_h) == (1.5, 6, 0.25)
    assert need.pages == 3 and need.lines_per_page is None

    # Уточнення залізом не має права загубити стелі: саме тут перелік полів,
    # складений руками, губив би кожне нове.
    refined = PL.with_box(got, Box(id="x", backend="ssh", cores=8, vram_gb=8))
    assert refined.need.budget_usd == 1.5 and refined.need.max_hours == 6
    assert PL.with_channel(refined, storage=None, speed=None).need.max_price_usd_h == 0.25


def test_no_ceiling_means_none_not_zero(space: Path, monkeypatch) -> None:
    from nyshporka.cloud import plan as PL

    need = PL.build(_wire_case(space, monkeypatch), script="cyrillic").need
    assert (need.budget_usd, need.max_hours, need.max_price_usd_h) == (None, None, None)


@pytest.mark.parametrize("kw", [{"budget_usd": 0}, {"max_hours": -1},
                                {"max_price_usd_h": 0.0}])
def test_a_zero_ceiling_is_refused_not_read_as_no_ceiling(space: Path, monkeypatch,
                                                          kw: dict) -> None:
    """🔴 Стеля, яку мовчки прочитали як відсутню, — це захід без обмеження
    витрат там, де людина щойно спробувала його обмежити."""
    from nyshporka.cloud import plan as PL

    with pytest.raises(PL.PlanError, match="додатним"):
        PL.build(_wire_case(space, monkeypatch), script="cyrillic", **kw)


def test_prefer_cores_is_the_ceiling_of_use_not_a_demand() -> None:
    """Понад це число ядра оплачуються й простоюють: процесів не буває більше,
    ніж окупає обсяг справи."""
    assert S.useful_cores(0) == 0
    assert S.useful_cores(40) == 10          # 5 процесів × 2 ядра
    assert S.useful_cores(100_000) == S.DEFAULT_PROFILE.max_shards * 2


def test_only_what_is_left_goes_to_the_market(space: Path, monkeypatch) -> None:
    """Кошторис на всю справу там, де лишилась третина, завищив би вилку й
    даремно вимагав би дозволу людини."""
    from nyshporka.cloud import plan as PL

    case = _wire_case(space, monkeypatch)
    assert PL.build(case, script="cyrillic", pages_left=1).need.pages == 1
    assert PL.build(case, script="cyrillic", pages_left=0).need.pages == 1
    assert PL.build(case, script="cyrillic", lines_per_page=164.0).need.lines_per_page == 164.0


# ── шифра, якої ще немає ─────────────────────────────────────────────────────
def test_material_without_a_shifra_is_scolded(tmp_path: Path) -> None:
    """Тека без опису — це справді «прогін ляже нічиїм», і про це кажуть."""
    from nyshporka.cloud.plan import _unidentified

    assert _unidentified(tmp_path) == ""


def test_a_shifra_that_is_not_established_yet_is_a_decision_not_a_lapse(
        tmp_path: Path) -> None:
    """🔴 «Шифри немає» і «шифру ще не встановлено» — різні стани.

    Другий заявлений у паспорті теки: матеріал знайдено за селом у дзеркалі
    плівок, номер плівки відомий, фонд і опис — ще ні. Докоряти тут означає
    вимагати вигадати шифру, тобто внести в облік неправду — рівно те, чого
    заявлений стан і має уникнути.
    """
    import json

    from nyshporka.cloud.plan import _unidentified

    (tmp_path / "_source.json").write_text(
        json.dumps({"unidentified": True, "film": "007548742"}),
        encoding="utf-8")
    why = _unidentified(tmp_path)
    assert "ще не встановлено" in why and "007548742" in why


def test_a_rented_machine_is_asked_for_room_for_the_engine() -> None:
    """🔴 Перша справжня оренда просила в ринку 5 ГБ — запас, мірений на своїй
    машині, де середовище рушіїв уже стоїть. Бокс дали на 8 ГБ, і `kraken` не
    поставився: нуль сторінок за оплачений підйом (19.09.2026)."""
    import dataclasses

    from nyshporka.cloud import plan as PL

    base = PL.CloudPlan(run_id="r", case_dir=Path("c"), out_dir=Path("o"), model=Path("m.pt"),
                        script="cyrillic", frames=3, bytes_in=6 * 1024 ** 2, backend="ssh")
    own = base.need.disk_gb
    rented = dataclasses.replace(base, fresh_machine=True).need.disk_gb
    assert own == PL.DISK_HEADROOM_GB
    assert rented == own + PL.ENGINE_ENV_GB


# ── перечитування іншою моделлю ──────────────────────────────────────────────
def _named_model(space: Path, monkeypatch, name: str, script: str = "latin") -> Path:
    """Ваги, які резолвер упізнає за іменем."""
    from nyshporka.htr import run as R

    weights = space / name
    weights.write_bytes(b"\0")
    monkeypatch.setattr(R, "resolve_model", lambda spec: (weights, script))
    return weights


def test_an_explicit_model_reads_into_its_own_folder(space: Path, monkeypatch) -> None:
    """🔴 Перечитування мусить мати СВОЮ теку.

    У теці першого прогону вже лежать тексти, і забір їх не перезаписує — а
    раннер блокує лише зміну РУШІЯ, тож Скриба поверх Писаря (обидва PARSeq)
    пройшла б із попередженням і затерла результат, за який уже заплачено.
    Тег ставить саме складач плану: поставлений вище по шляху, він обходився б.
    """
    from nyshporka.cloud import plan as PL

    case = _wire_case(space, monkeypatch)
    _named_model(space, monkeypatch, "skryba_f792_v6.mlmodel")

    plain = PL.build(case, script="cyrillic")
    reread = PL.build(case, script="cyrillic", model="skryba_f792_v6.mlmodel")

    assert reread.out_dir.name == f"{case.name}-skryba_v6"
    assert reread.out_dir != plain.out_dir
    assert reread.run_id != plain.run_id, (
        "той самий run_id означав би спільні чекпоінти: платимо за одну "
        "модель, дістаємо тексти іншої")
    assert reread.base_out == plain.out_dir, (
        "звіряти геометрію кешу й шукати привезений кеш треба в теці ПЕРШОГО "
        "прогону, а не свого")
    assert reread.script == "latin", "письмо бере модель, а не здогад із теки"
    assert reread.voice is None, "перечитування одноголосе: ансамбль лише в PARSeq"


def test_naming_the_production_model_is_an_ordinary_run(space: Path, monkeypatch) -> None:
    """💰 `--model` із бойовими вагами — не перечитування.

    Без цієї гілки команда завела б теку `-pysar_v17` поруч зі справжньою й
    прочитала б справу вдруге тією самою моделлю, тобто заплатила б за копію.
    """
    from nyshporka.cloud import plan as PL

    case = _wire_case(space, monkeypatch)
    # резолвер віддає РІВНО ті ваги, що й `pick_model`
    _named_model(space, monkeypatch, "m.pt", script="cyrillic")
    (space / "m.pt").write_bytes(b"\0")

    got = PL.build(case, script="cyrillic", model="m.pt")
    assert got.out_dir.name == case.name and got.base_out is None


def _over_a_reading(space: Path, monkeypatch, first_model: str) -> Path:
    """Справа, головну теку якої вже прочитала `first_model`; ваги — справжні імена."""
    import json

    from nyshporka.core.workspace import workspace
    from nyshporka.htr import run as R

    case = _wire_case(space, monkeypatch, name="op6-spr-79")
    weights = {"latin": space / "skryba_pp_v3.safetensors",
               "cyrillic": space / "pysar_cyr_v19.pt"}
    for w in weights.values():
        w.write_bytes(b"\0")
    monkeypatch.setattr(R, "pick_model",
                        lambda script, second_voice=True: (weights[script], None))
    main = workspace().htr_reports / "op6-spr-79"
    main.mkdir(parents=True)
    (main / "_htr_meta.json").write_text(json.dumps({"model": first_model}), encoding="utf-8")
    return case


@pytest.mark.parametrize("model", ["skryba_pp_v3.safetensors", "latin", ""])
def test_the_production_latin_does_not_overwrite_a_cyrillic_folder(
        space: Path, monkeypatch, model: str) -> None:
    """🔴 05.10.2026: `--model skryba_pp_v3.safetensors --script latin` — бойова
    латинка, отже «звичайний прогін», — ліг у `op6-spr-79` поверх Писаря, і
    раннер відклав кириличний текст у `_prev_`, де той випав із реєстру."""
    from nyshporka.cloud import plan as PL
    from nyshporka.htr import run as R

    case = _over_a_reading(space, monkeypatch, "pysar_cyr_v19.pt")
    if model.endswith(".safetensors"):
        monkeypatch.setattr(R, "resolve_model",
                            lambda spec: (space / "skryba_pp_v3.safetensors", "latin"))
    got = PL.build(case, script="latin", model=model)
    assert got.out_dir.name == "op6-spr-79-skryba_pp_v3"
    assert got.base_out is not None and got.base_out.name == "op6-spr-79", \
        "засів сегментації — з теки першого читання"
    assert any("іншого письма" in w for w in got.warnings)


def test_the_same_script_still_rereads_in_place(space: Path, monkeypatch) -> None:
    """Нова бойова версія того самого письма — перечитування в ту саму теку."""
    from nyshporka.cloud import plan as PL

    case = _over_a_reading(space, monkeypatch, "pysar_cyr_v17.pt")
    got = PL.build(case, script="cyrillic")
    assert got.out_dir.name == "op6-spr-79" and got.base_out is None


def test_model_and_with_together_are_refused(space: Path, monkeypatch) -> None:
    """Додатковий голос читає ті самі рядки основної моделі, а `--model` міняє
    саму основну. Разом це означало б неясно що — відмовляємо до оренди."""
    from nyshporka.cloud import plan as PL

    case = _wire_case(space, monkeypatch)
    _named_model(space, monkeypatch, "skryba_f792_v6.mlmodel")
    with pytest.raises(PL.PlanError, match="разом вони не йдуть"):
        PL.build(case, script="cyrillic", model="skryba_f792_v6.mlmodel",
                 also=["latin"])


def test_regent_with_latin_goes_as_one_queue(space: Path, monkeypatch) -> None:
    """11.11.2026: Регент і Скриба PPv4 — одна база PP-OCRv6, тож `--model
    regent_v4.safetensors --with latin` — один захід, а не дві черги з двома
    заливками кадрів і двома сегментаціями."""
    from nyshporka.cloud import plan as PL
    from nyshporka.htr import run as R

    case = _wire_case(space, monkeypatch)
    regent = _named_model(space, monkeypatch, "regent_v4.safetensors", "cyrillic")
    skryba = space / "skryba_pp_v4.safetensors"
    skryba.write_bytes(b"\0")
    real_pick = R.pick_model

    def pick(script, second_voice=True):
        return (skryba, None) if script == "latin" else real_pick(script, second_voice=second_voice)

    monkeypatch.setattr(R, "pick_model", pick)
    got = PL.build(case, script="cyrillic", model="regent_v4.safetensors",
                   also=["latin"])
    assert got.model == regent
    assert [p.name for p in got.extra_voices] == ["skryba_pp_v4.safetensors"]
    assert got.out_dir.name.endswith("-regent_v4")


def test_an_unknown_model_is_refused_before_anything_moves(space: Path,
                                                           monkeypatch) -> None:
    from nyshporka.cloud import plan as PL
    from nyshporka.htr import run as R

    case = _wire_case(space, monkeypatch)

    def nope(spec: str):
        raise R.ReadError(f"модель «{spec}» не знайдена")

    monkeypatch.setattr(R, "resolve_model", nope)
    with pytest.raises(PL.PlanError, match="не знайдена"):
        PL.build(case, script="cyrillic", model="вигадана.pt")


def _specialist_case(space: Path, monkeypatch, *, read_by: str = "") -> Path:
    """Справа ф.224: бойова пара Писар v19 + Літописець, латинка — Скриба PPv3,
    спеціаліст `pysar_x18_v1.pt`; `read_by` — модель, що вже читала головну теку."""
    import json

    from nyshporka.core.workspace import workspace
    from nyshporka.htr import run as R

    case = _wire_case(space, monkeypatch, name="op1-spr-80")
    w = {n: space / n for n in ("pysar_cyr_v19.pt", "diak_cyr_v6.safetensors",
                                "skryba_pp_v3.safetensors", "pysar_x18_v1.pt")}
    for p in w.values():
        p.write_bytes(b"\0")
    pairs = {"cyrillic": (w["pysar_cyr_v19.pt"], w["diak_cyr_v6.safetensors"]),
             "latin": (w["skryba_pp_v3.safetensors"], None)}
    monkeypatch.setattr(R, "pick_model", lambda script, second_voice=True: pairs[script])
    monkeypatch.setattr(R, "resolve_model", lambda spec: (w["pysar_x18_v1.pt"], "cyrillic"))
    if read_by:
        main = workspace().htr_reports / "op1-spr-80"
        main.mkdir(parents=True)
        (main / "_htr_meta.json").write_text(json.dumps({"model": read_by}), encoding="utf-8")
    return case


def test_a_specialist_keeps_both_voices(space: Path, monkeypatch) -> None:
    """🔴 09.10.2026, рішення дослідника: спеціаліст під ф.224 («Писар XVIII») читає
    ТРЬОМА моделями — він основний голос, Літописець і Скриба лишаються. Доти
    будь-яка названа модель скидала голоси, а `--with` разом із `--model` відмовляв."""
    from nyshporka.cloud import plan as PL

    case = _specialist_case(space, monkeypatch)
    got = PL.build(case, script="cyrillic", model="pysar_x18_v1.pt", also=["latin"])
    assert got.model.name == "pysar_x18_v1.pt"
    assert got.voice is not None and got.voice.name == "diak_cyr_v6.safetensors"
    assert [p.name for p in got.extra_voices] == ["skryba_pp_v3.safetensors"]
    assert got.out_dir.name == "op1-spr-80", "нечитана справа — головна тека"
    assert got.base_out is None


def test_a_specialist_over_a_reading_goes_beside_it(space: Path, monkeypatch) -> None:
    """Справу вже прочитав бойовий v19: спеціаліст лягає поруч, а не відсуває
    читання v19 у `_prev_` (звідти воно випало б із реєстру й стору)."""
    from nyshporka.cloud import plan as PL

    case = _specialist_case(space, monkeypatch, read_by="pysar_cyr_v19.pt")
    got = PL.build(case, script="cyrillic", model="pysar_x18_v1.pt", also=["latin"])
    assert got.out_dir.name == "op1-spr-80-pysar_x18_v1"
    assert got.base_out is not None and got.base_out.name == "op1-spr-80", \
        "засів сегментації — з теки першого читання"
    assert got.voice is not None and [p.name for p in got.extra_voices] == ["skryba_pp_v3.safetensors"]
    assert any("спеціаліст" in w for w in got.warnings)


# ── безшифрова тека: наглядач кладе результат у slug-теку ────────────────────
def _keyless_case(space: Path, monkeypatch, first_model: str) -> tuple[Path, Path]:
    """Тека з пробілами в імені; у slug-теці (куди кладе наглядач) уже лежить читання."""
    import json

    from nyshporka.core.workspace import workspace
    from nyshporka.htr import run as R

    case = _wire_case(space, monkeypatch, name="1850 UMZ Braclaw 685-3-121")
    weights = {"latin": space / "skryba_pp_v3.safetensors",
               "cyrillic": space / "pysar_cyr_v21.pt"}
    for w in weights.values():
        w.write_bytes(b"\0")
    monkeypatch.setattr(R, "pick_model",
                        lambda script, second_voice=True: (weights[script], None))
    landing = workspace().htr_reports / "1850-UMZ-Braclaw-685-3-121"
    landing.mkdir(parents=True)
    (landing / "_htr_meta.json").write_text(json.dumps({"model": first_model}),
                                            encoding="utf-8")
    return case, landing


def test_keyless_folder_does_not_overwrite_a_foreign_reading(space: Path,
                                                             monkeypatch) -> None:
    """🔴 14.10.2026: `--not-a-case` тека `1850 UMZ Braclaw 685-3-121`. Перевірка
    «у головній теці чуже письмо» дивилась у теку з пробілами, якої на диску немає,
    а наглядач клав кирилицю в slug-теку поверх латинського читання Скриби."""
    from nyshporka.cloud import plan as PL

    case, landing = _keyless_case(space, monkeypatch, "skryba_pp_v3.safetensors")
    got = PL.build(case, script="cyrillic", out_name=case.name)
    assert got.out_dir.name == "1850-UMZ-Braclaw-685-3-121-v21"
    assert got.base_out == landing
    assert any("іншого письма" in w and landing.name in w for w in got.warnings)


def test_keyless_folder_same_script_stays_in_main(space: Path, monkeypatch) -> None:
    from nyshporka.cloud import plan as PL

    case, _ = _keyless_case(space, monkeypatch, "pysar_cyr_v19.pt")
    got = PL.build(case, script="cyrillic", out_name=case.name)
    assert got.out_dir.name == "1850-UMZ-Braclaw-685-3-121" and got.base_out is None
    assert not any("іншого письма" in w for w in got.warnings)


def test_landing_name_mirrors_the_supervisor_slug() -> None:
    from nyshporka.htr.runname import landing_name

    assert landing_name("1850 UMZ Braclaw 685-3-121") == "1850-UMZ-Braclaw-685-3-121"
    assert landing_name("op31-spr-7") == "op31-spr-7"
    assert landing_name("Справа 7") == "Sprava-7"


@pytest.mark.parametrize("first_model,sibling", [("skryba_pp_v3.safetensors", True),
                                                 ("pysar_cyr_v19.pt", False)])
def test_keyless_folder_gets_the_previous_run_as_a_segmentation_seed(
        space: Path, monkeypatch, first_model: str, sibling: bool) -> None:
    """🔴 14.10.2026: 41 тека `--not-a-case` з готовим прогоном Скриби пішли на
    машину без засіву, бо план шукав попередній прогін у теці з пробілами.
    `cloud.go` засіває з `plan.base_out or plan.out_dir` — ця тека й має вказувати
    на справжній прогін, чи то сестринський випадок, чи догін у головну."""
    import gzip
    import json

    from PIL import Image

    from nyshporka.cloud import plan as PL
    from nyshporka.htr import seg as SEG

    case, landing = _keyless_case(space, monkeypatch, first_model)
    frames = sorted(case.glob("*.jpg"))
    for f in frames:
        Image.new("L", (10, 8)).save(f, "JPEG")
    cache = landing / "data" / "derived" / "htr_seg" / "case"
    cache.mkdir(parents=True)
    key = {**SEG.EXPECTED_KEY, "kraken": SEG.EXPECTED_LINEAGE[0]}
    for f in frames:
        with gzip.open(cache / f"{f.stem}.seg.json.gz", "wt", encoding="utf-8") as fh:
            json.dump({"key": key}, fh)
        (landing / f"{f.stem}.lines.json").write_text(json.dumps({"size": [10, 8]}),
                                                      encoding="utf-8")
    got = PL.build(case, script="cyrillic", out_name=case.name)
    assert (got.base_out is not None) == sibling
    found = SEG.inspect(case, SEG.frames_of(case), base_out=got.base_out or got.out_dir)
    assert found.usable and found.covered == 3, found.why


# ── кадри вже в бакеті (маніфест замість кадрів) ────────────────────────────
def _remote_case(space: Path, monkeypatch, n: int = 4) -> Path:
    """Тека справи без кадрів, лише з маніфестом `REMOTE_FRAMES`."""
    import json

    from nyshporka.cloud.verify import REMOTE_FRAMES

    case = _wire_case(space, monkeypatch, name="spr-remote")
    for f in case.glob("*.jpg"):
        f.unlink()
    frames = [{"name": f"{i:04d}.jpg", "size": 900_000, "w": 2300, "h": 3100} for i in range(1, n + 1)]
    (case / REMOTE_FRAMES).write_text(json.dumps(
        {"frames": frames, "parts": [{"key": "cases/spr-remote.tar",
                                      "frames": [f["name"] for f in frames]}]}), encoding="utf-8")
    return case


def test_plan_takes_frames_in_the_bucket_from_the_manifest(space: Path, monkeypatch) -> None:
    from nyshporka.cloud import plan as PL
    from nyshporka.cloud.verify import remote_frames

    case = _remote_case(space, monkeypatch)
    assert len(remote_frames(case)) == 4
    got = PL.build(case, script="cyrillic")
    assert (got.frames, got.bytes_in) == (4, 3_600_000)


def test_local_frames_win_over_the_manifest(space: Path, monkeypatch) -> None:
    from nyshporka.cloud.verify import remote_frames

    case = _remote_case(space, monkeypatch)
    (case / "0001.jpg").write_bytes(b"\0" * 10)
    assert remote_frames(case) == []


def test_library_counts_frames_of_a_case_whose_frames_are_in_the_bucket(space: Path,
                                                                        monkeypatch) -> None:
    from nyshporka.cases import collect

    case = _remote_case(space, monkeypatch, n=7)
    monkeypatch.setattr(collect, "case_base", lambda: space)
    assert collect._count_frames_exact(case.name) == (7, True)
