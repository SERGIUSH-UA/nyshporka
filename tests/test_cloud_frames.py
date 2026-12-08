"""🎞 Кадри перед дорогою: що мусить бути спіймано ДО оренди.

Усе тут безплатне, а ловить те, що після оренди найдорожче:

* обрізаний кадр рушій не валить — він читає верхню половину аркуша, і справа
  виглядає прочитаною;
* тека, яка ще качається, дає захід, що чесно рапортує «повністю» про частину;
* стискання, обірване посеред кадру, лишає в цілі рівно той обрізаний файл,
  від якого стоїть перша перевірка, — і повторний виклик пропускає його як
  готовий.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from nyshporka.cloud import frames as F

Image = pytest.importorskip("PIL.Image")


def _jpeg(path: Path, size: tuple[int, int] = (60, 90), *, age_sec: float = 3600) -> Path:
    Image.new("RGB", size, (200, 190, 170)).save(path, "JPEG", quality=90)
    _age(path, age_sec)
    return path


def _age(path: Path, age_sec: float) -> None:
    old = time.time() - age_sec
    os.utime(path, (old, old))


# ── цілість ──────────────────────────────────────────────────────────────────
def test_a_clean_folder_passes(tmp_path: Path) -> None:
    for i in range(3):
        _jpeg(tmp_path / f"{i:04d}.jpg")
    got = F.check_frames(tmp_path)
    assert (got.n, got.bad, got.still_writing_min) == (3, [], None)


def test_a_truncated_jpeg_is_caught_by_its_tail(tmp_path: Path) -> None:
    """🔴 Головний тест: `verify()` у Pillow обрізаного JPEG НЕ ловить.

    Він читає заголовок, а обрив сидить у хвості. Саме такий кадр лишає
    завантажувач, убитий посеред запису, — правильне ім'я, правильний початок.
    """
    good = _jpeg(tmp_path / "0001.jpg", (400, 600))
    cut = tmp_path / "0002.jpg"
    data = good.read_bytes()
    cut.write_bytes(data[: len(data) // 2])
    _age(cut, 3600)

    with Image.open(cut) as im:
        im.verify()         # заголовок цілий — Pillow не заперечує

    got = F.check_frames(tmp_path)
    assert len(got.bad) == 1 and "0002.jpg" in got.bad[0]
    assert "обрізаний" in got.bad[0]


def test_a_truncated_png_is_caught_too(tmp_path: Path) -> None:
    good = tmp_path / "a.png"
    Image.new("L", (80, 80), 128).save(good, "PNG")
    cut = tmp_path / "b.png"
    cut.write_bytes(good.read_bytes()[:-20])
    for p in (good, cut):
        _age(p, 3600)
    got = F.check_frames(tmp_path)
    assert [b.split(":")[0] for b in got.bad] == ["b.png"]


def test_an_empty_file_is_named(tmp_path: Path) -> None:
    _jpeg(tmp_path / "0001.jpg")
    (tmp_path / "0002.jpg").write_bytes(b"")
    _age(tmp_path / "0002.jpg", 3600)
    got = F.check_frames(tmp_path)
    assert got.bad == ["0002.jpg: 0 байт"]


def test_a_folder_still_being_written_is_flagged(tmp_path: Path) -> None:
    """🔴 Захід на недокачаній справі читає частину й рапортує «повністю»:
    знаменник він бере з тієї самої теки."""
    _jpeg(tmp_path / "0001.jpg")
    _jpeg(tmp_path / "0002.jpg", age_sec=60)
    got = F.check_frames(tmp_path)
    assert got.bad == []
    assert got.still_writing_min == pytest.approx(1.0, abs=0.2)

    settled = F.check_frames(tmp_path, now=time.time() + 600)
    assert settled.still_writing_min is None, "за десять хвилин тека вже стоїть"


def test_a_proven_complete_folder_waits_only_the_short_gap(tmp_path: Path) -> None:
    """🔴 Завантажувач записав, скільки кадрів дало джерело, і всі вони на диску —
    п'ять хвилин чекання нічого не ловлять; лишається лише 30-секундний проміжок."""
    _jpeg(tmp_path / "0001.jpg")
    _jpeg(tmp_path / "0002.jpg", age_sec=60)
    (tmp_path / "_source.json").write_text(json.dumps({"frames": 2}), encoding="utf-8")
    got = F.check_frames(tmp_path)
    assert got.declared == 2 and got.still_writing_min is None

    _jpeg(tmp_path / "0002.jpg", age_sec=10)
    fresh = F.check_frames(tmp_path)
    assert fresh.still_writing_min is not None, "кадр 10 с тому — ще дописується"


def test_a_declared_count_not_reached_keeps_the_long_wait(tmp_path: Path) -> None:
    """Обіцяно більше, ніж лежить, — тека недокачана, повні п'ять хвилин."""
    _jpeg(tmp_path / "0001.jpg")
    _jpeg(tmp_path / "0002.jpg", age_sec=60)
    (tmp_path / "_source.json").write_text(json.dumps({"frames": 240}), encoding="utf-8")
    got = F.check_frames(tmp_path)
    assert got.declared == 240
    assert got.still_writing_min == pytest.approx(1.0, abs=0.2)


def test_the_loader_sidecar_is_optional_but_believed(tmp_path: Path) -> None:
    """Сайдкар знає розмір кожного кадру: розбіжність — перезаписаний кадр,
    відсутній на диску — неповна тека. Без сайдкара перевірки просто немає."""
    a = _jpeg(tmp_path / "0001.jpg")
    assert F.check_frames(tmp_path).bad == []

    (tmp_path / F.FS_SIDECAR).write_text(json.dumps({
        "1": {"file": "0001.jpg", "size": a.stat().st_size + 7},
        "2": {"file": "0002.jpg", "size": 100}}), encoding="utf-8")
    bad = F.check_frames(tmp_path).bad
    assert any("0002.jpg" in b and "на диску немає" in b for b in bad)
    assert any("0001.jpg" in b and "перезаписаний" in b for b in bad)


# ── стискання ────────────────────────────────────────────────────────────────
def test_shrink_makes_grey_jpegs_of_working_height(tmp_path: Path) -> None:
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    _jpeg(src / "0001.jpg", (300, 500))
    Image.new("RGB", (200, 320), (10, 20, 30)).save(src / "0002.png", "PNG")

    got = F.shrink(src, dst, target_h=100)
    assert (got.total, got.done, got.skipped) == (2, 2, 0)
    assert sorted(p.name for p in dst.iterdir() if p.name not in (F.CLAIM_FILE, F.FINGERPRINT_FILE)) ==         ["0001.jpg", "0002.jpg"]
    with Image.open(dst / "0001.jpg") as im:
        assert im.height == 100 and im.mode == "L"
    assert not list(src.glob("*.part")) and (src / "0002.png").exists(), \
        "оригінали не чіпаються"


def test_shrink_is_idempotent(tmp_path: Path) -> None:
    """Перерване стискання доганяється повторним викликом, готове не чіпається."""
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    for i in range(3):
        _jpeg(src / f"{i:04d}.jpg", (120, 200))
    F.shrink(src, dst, target_h=100)
    stamps = {p.name: p.stat().st_mtime_ns for p in dst.iterdir()
              if p.name not in (F.CLAIM_FILE, F.FINGERPRINT_FILE)}

    (dst / "0001.jpg").unlink()             # ніби обірвало посередині
    again = F.shrink(src, dst, target_h=100)
    assert (again.done, again.skipped) == (1, 2)
    after = {p.name: p.stat().st_mtime_ns for p in dst.iterdir()
             if p.name not in (F.CLAIM_FILE, F.FINGERPRINT_FILE)}
    assert after["0000.jpg"] == stamps["0000.jpg"], "готовий кадр не переписано"
    assert not list(dst.glob("*.part")), "тимчасових файлів не лишається"


def test_shrink_refuses_two_frames_that_would_become_one(tmp_path: Path) -> None:
    """🔴 Усе стає `<ім'я>.jpg`: `0001.png` і `0001.jpg` злились би в один кадр,
    і захід прочитав би на сторінку менше без жодної помилки."""
    src = tmp_path / "src"
    src.mkdir()
    _jpeg(src / "0001.jpg")
    Image.new("L", (60, 90), 128).save(src / "0001.png", "PNG")
    with pytest.raises(F.FramesError, match="одним іменем"):
        F.shrink(src, tmp_path / "dst")


def test_shrink_refuses_a_target_that_holds_another_case(tmp_path: Path) -> None:
    """Тека з таким іменем могла лишитись від іншої справи — чужого не зносимо."""
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    _jpeg(src / "0001.jpg")
    _jpeg(dst / "9999.jpg")
    with pytest.raises(F.FramesError, match="іншої теки"):
        F.shrink(src, dst)


def test_landscape_frames_are_counted_and_never_rotated_silently(tmp_path: Path) -> None:
    """🔴 Кадр на боці й кадр-розворот виглядають однаково — ширина більша за
    висоту, — а лікуються протилежно. Тому без прапорця не крутиться нічого,
    а число таких кадрів повертається: вибір не мовчазний у жодному напрямку."""
    src = tmp_path / "src"
    src.mkdir()
    _jpeg(src / "0001.jpg", (300, 200))
    _jpeg(src / "0002.jpg", (200, 300))

    plain = F.shrink(src, tmp_path / "plain", target_h=100)
    assert (plain.landscape, plain.rotated) == (1, 0)
    with Image.open(tmp_path / "plain" / "0001.jpg") as im:
        assert im.width > im.height, "без прапорця кадр лишився як був"

    turned = F.shrink(src, tmp_path / "turned", target_h=100, rotate_landscape=True)
    assert turned.rotated == 1
    with Image.open(tmp_path / "turned" / "0001.jpg") as im:
        assert im.height > im.width


def test_the_shrunk_copy_keeps_the_name_of_the_case(tmp_path: Path, monkeypatch) -> None:
    """🔴 Ім'я теки = ім'я справи: з нього беруться ім'я прогону й тека виходу."""
    from nyshporka.core import workspace as W

    monkeypatch.setattr(W, "_override",
                        W.Workspace(root=tmp_path, name="тест", origin="test"))
    assert F.shrink_dir_for(tmp_path / "raw" / "sprava-7").name == "sprava-7"
    assert F.shrink_dir_for(tmp_path / "raw" / "sprava-7" / "pages").name == "sprava-7"


# ── щільність ────────────────────────────────────────────────────────────────
def test_density_is_unknown_until_there_is_enough_to_measure(tmp_path: Path) -> None:
    """Медіана з трьох аркушів описує три аркуші, а не книгу: доти — `None`."""
    assert F.lines_per_page(tmp_path / "нема") is None
    for i in range(F.DENSITY_MIN_PAGES - 1):
        (tmp_path / f"{i:04d}.txt").write_text("рядок\n" * 40, encoding="utf-8")
    assert F.lines_per_page(tmp_path) is None
    (tmp_path / "9999.txt").write_text("рядок\n\n" * 40, encoding="utf-8")
    assert F.lines_per_page(tmp_path) == 40.0


# ── важкі, але вже робочої висоти ────────────────────────────────────────────
def test_heavy_frames_of_working_height_are_not_shrunk_again(
        tmp_path: Path, monkeypatch) -> None:
    """🔴 Медіана понад поріг ще не означає, що стискання щось дасть: тека, яку
    завантажувач сам звів до робочої висоти, перекодовувалась у копію того
    самого обсягу (29.09.2026 — 6.4 ГБ «×1 за обсягом» на майже повному диску).
    Стискати треба лише тоді, коли є кадр, вищий за робочу висоту."""
    monkeypatch.setattr(F, "SHRINK_MEDIAN_MB", -1.0)
    monkeypatch.setattr(F, "FIT_HEIGHT", 90)
    for i in range(3):
        _jpeg(tmp_path / f"{i:04d}.jpg", (120, 90))
    rep = F.check_frames(tmp_path)
    assert rep.over_height == 0
    assert not rep.heavy, "усі кадри вже робочої висоти — копія нічого не дасть"

    _jpeg(tmp_path / "0003.jpg", (60, 91))
    rep = F.check_frames(tmp_path)
    assert rep.over_height == 1
    assert rep.heavy, "є вищий кадр — стискати"


# ── формат, якого машина не бере ─────────────────────────────────────────────
def test_tiff_is_named_and_converted_before_the_road(tmp_path: Path) -> None:
    """🔴 TIFF локальне читання розуміє, а хмарний захід пакує лише JPEG і PNG.

    Такий кадр мовчки випав би зі знаменника — половина справи виглядала б
    прочитаною повністю. Тому він і названий у звірці, і переведений у JPEG
    разом зі стисканням, хоч би яка була медіана розміру.
    """
    case = tmp_path / "sprava"
    case.mkdir()
    Image.new("L", (40, 60), 200).save(case / "0001.jpg", "JPEG")
    Image.new("L", (40, 60), 200).save(case / "0002.tif", "TIFF")

    rep = F.check_frames(case)
    assert rep.alien == ["0002.tif"], "кадр чужого формату мусить бути названий"
    assert rep.heavy, "дрібний TIFF однаково треба перевести, а не везти як є"

    out = F.shrink(case, tmp_path / "ready", target_h=50)
    assert out.done == 2
    assert sorted(p.name for p in (tmp_path / "ready").iterdir()
                  if p.name not in (F.CLAIM_FILE, F.FINGERPRINT_FILE)) == ["0001.jpg", "0002.jpg"], \
        "на машину їде лише те, що вона читає"


def test_shrunk_copy_knows_whose_it_is(tmp_path: Path) -> None:
    """🔴 Імена тек справ збігаються постійно (`pages`, `spr-1`), а імена кадрів
    у них однакові. Стискання пропускає готове — тож друга справа мовчки
    дістала б кадри ПЕРШОЇ й поїхала читати чужу книгу під своєю шифрою."""
    first, second = tmp_path / "a" / "pages", tmp_path / "b" / "pages"
    for case in (first, second):
        case.mkdir(parents=True)
        Image.new("L", (40, 60), 200).save(case / "0001.jpg", "JPEG")
    dst = tmp_path / "shrunk"

    F.shrink(first, dst, target_h=50)
    with pytest.raises(F.FramesError, match="ІНШОЇ теки"):
        F.shrink(second, dst, target_h=50)

    # Своя ж копія доганяється повторним викликом, як і доти.
    again = F.shrink(first, dst, target_h=50)
    assert again.skipped == 1


# ── паралельне стискання ─────────────────────────────────────────────────────
def test_parallel_shrink_gives_byte_identical_output(tmp_path: Path) -> None:
    """💰 На партії стискання перестає бути дрібницею: шість тисяч кадрів
    одним потоком — це година перед стартом заходу (замір 21.09.2026: 104
    кадр/хв одним потоком проти 484 на восьми).

    🔴 Прискорення нічого не варте, якщо міняє вихід: на машину поїхали б інші
    кадри, ніж ті, що ми перевірили. Тому приймач — побайтова рівність.
    """
    import hashlib

    src = tmp_path / "src"
    src.mkdir()
    for i in range(12):
        Image.new("RGB", (900, 1400), (190 + i, 180, 170)).save(
            src / f"{i:04d}.jpg", "JPEG", quality=92)

    one = F.shrink(src, tmp_path / "one", jobs=1)
    many = F.shrink(src, tmp_path / "many", jobs=4)
    assert (one.done, many.done) == (12, 12)

    def sums(d: Path) -> dict[str, str]:
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(d.iterdir())}

    assert sums(tmp_path / "one") == sums(tmp_path / "many")


def test_a_broken_frame_still_fails_the_whole_batch_in_parallel(tmp_path: Path) -> None:
    """🔴 Приймач — число кадрів у ЦІЛІ, і паралельність його не послаблює:
    неповна копія на машині читається як повна справа."""
    src = tmp_path / "src"
    src.mkdir()
    for i in range(6):
        _jpeg(src / f"{i:04d}.jpg", (600, 900))
    (src / "0003.jpg").write_bytes(b"\xff\xd8\xff" + b"0" * 50)   # битий

    with pytest.raises(F.FramesError, match="кадрів із"):
        F.shrink(src, tmp_path / "dst", jobs=4)


def test_default_jobs_leaves_the_machine_alive(monkeypatch) -> None:
    """Стискання йде, поки людина працює: усіх ядер не забираємо."""
    monkeypatch.setattr(F.os, "cpu_count", lambda: 16)
    assert F.default_jobs() == 8
    monkeypatch.setattr(F.os, "cpu_count", lambda: 4)
    assert F.default_jobs() == 2
    monkeypatch.setattr(F.os, "cpu_count", lambda: 1)
    assert F.default_jobs() == 1


# ── підпис кешу: шлях не весь підпис ─────────────────────────────────────────
def _book(d: Path, n: int, *, w: int = 120) -> Path:
    """Книга з n кадрів; розмір кадру залежить від `w`, тож «іншу книгу» видно."""
    d.mkdir(parents=True, exist_ok=True)
    for i in range(1, n + 1):
        Image.effect_noise((w, 200), 60 + i).convert("L").save(d / f"{i:04d}.jpg", "JPEG")
    return d


def _names(d: Path) -> list[str]:
    return sorted(p.name for p in d.glob("*.jpg"))


def test_replaced_content_under_same_path_invalidates_cache(tmp_path: Path) -> None:
    """🔴 Інцидент 14.10.2026: 302 кадри старої книги, під тим самим шляхом —
    624 нової. Старі кадри не мусять їхати на машину."""
    src, dst = tmp_path / "op31-spr-5", tmp_path / "cache"
    _book(src, 2)
    F.shrink(src, dst, target_h=100)
    old = (dst / "0001.jpg").read_bytes()

    for p in src.glob("*.jpg"):
        p.unlink()
    _book(src, 4, w=150)                              # інша книга, той самий шлях
    said: list[str] = []
    got = F.shrink(src, dst, target_h=100, on_line=said.append)

    assert (got.total, got.done, got.skipped) == (4, 4, 0), "жодного старого кадру"
    assert _names(dst) == ["0001.jpg", "0002.jpg", "0003.jpg", "0004.jpg"]
    assert (dst / "0001.jpg").read_bytes() != old
    assert any("недійсний" in s for s in said)


def test_same_count_but_different_sizes_is_still_a_different_book(tmp_path: Path) -> None:
    src, dst = tmp_path / "src", tmp_path / "cache"
    _book(src, 2)
    F.shrink(src, dst, target_h=100)
    for p in src.glob("*.jpg"):
        p.unlink()
    _book(src, 2, w=170)
    assert F.shrink(src, dst, target_h=100).skipped == 0


def test_unchanged_folder_keeps_using_the_cache(tmp_path: Path) -> None:
    src, dst = tmp_path / "src", tmp_path / "cache"
    _book(src, 3)
    F.shrink(src, dst, target_h=100)
    stamps = {p.name: p.stat().st_mtime_ns for p in dst.glob("*.jpg")}
    again = F.shrink(src, dst, target_h=100)
    assert (again.done, again.skipped) == (0, 3)
    assert {p.name: p.stat().st_mtime_ns for p in dst.glob("*.jpg")} == stamps
    # перенесення оригіналу копією (інші mtime) кеш не вбиває
    for p in src.glob("*.jpg"):
        os.utime(p, (1_000_000_000, 1_000_000_000))
    assert F.shrink(src, dst, target_h=100).skipped == 3


def test_legacy_cache_with_path_only_and_same_count_works_as_before(tmp_path: Path) -> None:
    src, dst = tmp_path / "src", tmp_path / "cache"
    _book(src, 3)
    F.shrink(src, dst, target_h=100)
    (dst / F.FINGERPRINT_FILE).unlink()               # кеш старого зразка
    again = F.shrink(src, dst, target_h=100)
    assert (again.done, again.skipped) == (0, 3)
    assert (dst / F.FINGERPRINT_FILE).exists(), "відбиток дописано"
    assert (dst / F.CLAIM_FILE).read_text(encoding="utf-8").strip() == str(src.resolve())


def test_legacy_cache_with_other_frame_count_is_invalid(tmp_path: Path) -> None:
    src, dst = tmp_path / "src", tmp_path / "cache"
    _book(src, 2)
    F.shrink(src, dst, target_h=100)
    (dst / F.FINGERPRINT_FILE).unlink()
    for p in src.glob("*.jpg"):
        p.unlink()
    _book(src, 5, w=150)
    got = F.shrink(src, dst, target_h=100)
    assert (got.done, got.skipped) == (5, 0)


# ── кадри догори ногами (мітка EXIF Orientation = 3) ─────────────────────────
def _upside_jpeg(path: Path, size: tuple[int, int] = (60, 90), *, exif: int = 3) -> Path:
    """Кадр, де темна третина лежить ВГОРІ пікселів; мітка каже «поверни на 180°»."""
    from PIL import ImageDraw

    im = Image.new("RGB", size, "white")
    ImageDraw.Draw(im).rectangle([0, 0, size[0], size[1] // 3], fill="black")
    tags = Image.Exif()
    tags[0x0112] = exif
    im.save(path, "JPEG", quality=95, exif=tags)
    _age(path, 3600)
    return path


def _dark_at_bottom(path: Path) -> bool:
    with Image.open(path) as im:
        g = im.convert("L")
        top, bottom = g.getpixel((g.width // 2, 2)), g.getpixel((g.width // 2, g.height - 3))
    return bottom < 80 < top


def test_upside_down_frames_are_named_and_want_a_copy_even_when_light(tmp_path: Path) -> None:
    _jpeg(tmp_path / "0001.jpg")
    _upside_jpeg(tmp_path / "0002.jpg")
    rep = F.check_frames(tmp_path)
    assert rep.upside_down == ["0002.jpg"] and rep.bad == []
    assert rep.heavy, "легка справа з кадром догори ногами мусить їхати копією"
    assert rep.as_dict()["upside_down_count"] == 1
    plain = tmp_path / "plain"
    plain.mkdir()
    _jpeg(plain / "0001.jpg")
    assert F.check_frames(plain).upside_down == [] and not F.check_frames(plain).heavy


def test_shrink_turns_upside_down_frames_by_their_exif(tmp_path: Path) -> None:
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    _upside_jpeg(src / "0001.jpg")
    _jpeg(src / "0002.jpg")
    got = F.shrink(src, dst, target_h=60)
    assert got.flipped == 1 and got.done == 2
    assert _dark_at_bottom(dst / "0001.jpg"), "темна третина мала опинитись унизу"
    fp = json.loads((dst / F.FINGERPRINT_FILE).read_text(encoding="utf-8"))
    assert fp.get("upright") == F.UPRIGHT_MARK


def test_a_cache_shrunk_without_the_turn_is_rebuilt(tmp_path: Path) -> None:
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    _upside_jpeg(src / "0001.jpg")
    F.shrink(src, dst, target_h=60)
    # кеш, складений до виправлення: ті самі імена й відбиток, пікселі неповернуті
    with Image.open(src / "0001.jpg") as raw:
        raw.convert("L").save(dst / "0001.jpg", "JPEG")
    fp = json.loads((dst / F.FINGERPRINT_FILE).read_text(encoding="utf-8"))
    fp.pop("upright")
    (dst / F.FINGERPRINT_FILE).write_text(json.dumps(fp), encoding="utf-8")
    lines: list[str] = []
    again = F.shrink(src, dst, target_h=60, on_line=lines.append)
    assert (again.done, again.skipped, again.flipped) == (1, 0, 1)
    assert _dark_at_bottom(dst / "0001.jpg")
    assert any("неповернутими" in s for s in lines), lines
    # повторний виклик кеш уже приймає
    assert F.shrink(src, dst, target_h=60).skipped == 1


# ── кадри на боці (мітка EXIF Orientation = 5–8) ─────────────────────────────
# ДАВіО ф.480, 08.12.2026: рушій без `--orient-check` читає кадр як лежить, і
# кадр із міткою 6/8 давав ПОРОЖНЮ сторінку — 5 346 із 32 066 сторінок.
def _corner(path: Path) -> tuple[int, int]:
    """Де темний квадрат-маркер: (0|1 по ширині, 0|1 по висоті)."""
    with Image.open(path) as im:
        g = im.convert("L")
        w, h = g.size
        pts = {(x, y): g.getpixel((2 + x * (w - 5), 2 + y * (h - 5))) for x in (0, 1) for y in (0, 1)}
    dark = [k for k, v in pts.items() if v < 80]
    assert len(dark) == 1, pts
    return dark[0]


def _marked(path: Path, tag: int) -> Path:
    """Книжковий аркуш із маркером угорі ліворуч, знятий так, що переглядач за
    міткою `tag` показує його рівно: пікселі — аркуш, повернутий назад."""
    from PIL import ImageDraw

    from nyshporka.utils.exif import turn_by_tag

    page = Image.new("RGB", (60, 90), "white")
    ImageDraw.Draw(page).rectangle([0, 0, 14, 14], fill="black")
    inverse = {3: 3, 6: 8, 8: 6}[tag]        # пікселі = аркуш, повернутий навпаки
    raw = turn_by_tag(page, inverse)
    tags = Image.Exif()
    tags[0x0112] = tag
    raw.save(path, "JPEG", quality=95, exif=tags)
    _age(path, 3600)
    return path


@pytest.mark.parametrize("tag", [6, 8])
def test_sideways_frames_are_named_and_want_a_copy_even_when_light(tmp_path: Path, tag: int) -> None:
    _jpeg(tmp_path / "0001.jpg")
    _marked(tmp_path / "0002.jpg", tag)
    rep = F.check_frames(tmp_path)
    assert rep.sideways == ["0002.jpg"] and rep.upside_down == [] and rep.bad == []
    assert rep.heavy, "легка справа з кадром на боці мусить їхати копією"
    assert rep.as_dict()["sideways_count"] == 1


@pytest.mark.parametrize("tag", [3, 6, 8])
def test_shrink_turns_tagged_frames_upright(tmp_path: Path, tag: int) -> None:
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    _marked(src / "0001.jpg", tag)
    _jpeg(src / "0002.jpg")
    got = F.shrink(src, dst, target_h=90)
    assert (got.flipped, got.turned) == ((1, 0) if tag == 3 else (0, 1))
    assert got.landscape == 0, "кадр на боці за міткою — не ландшафт"
    with Image.open(dst / "0001.jpg") as out:
        assert out.height > out.width
        assert int(out.getexif().get(0x0112, 1) or 1) == 1, "копія без мітки"
    assert _corner(dst / "0001.jpg") == (0, 0), "маркер мав бути вгорі ліворуч"
    fp = json.loads((dst / F.FINGERPRINT_FILE).read_text(encoding="utf-8"))
    assert fp.get("upright") == F.UPRIGHT_MARK


def test_rotate_landscape_does_not_turn_a_sideways_tagged_frame_twice(tmp_path: Path) -> None:
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    _marked(src / "0001.jpg", 8)
    got = F.shrink(src, dst, target_h=90, rotate_landscape=True)
    assert (got.turned, got.rotated) == (1, 0)
    assert _corner(dst / "0001.jpg") == (0, 0)


def test_a_cache_turned_only_upside_down_is_rebuilt_for_sideways(tmp_path: Path) -> None:
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    _marked(src / "0001.jpg", 6)
    F.shrink(src, dst, target_h=90)
    # кеш до 08.12.2026: позначка 1 («лише догори ногами»), кадр на боці сирий
    with Image.open(src / "0001.jpg") as raw:
        raw.convert("L").save(dst / "0001.jpg", "JPEG")
    fp = json.loads((dst / F.FINGERPRINT_FILE).read_text(encoding="utf-8"))
    fp["upright"] = F.UPRIGHT_MARK_FLIP_ONLY
    (dst / F.FINGERPRINT_FILE).write_text(json.dumps(fp), encoding="utf-8")
    again = F.shrink(src, dst, target_h=90)
    assert (again.done, again.turned) == (1, 1)
    assert _corner(dst / "0001.jpg") == (0, 0)


def test_an_upside_down_only_cache_from_before_is_still_accepted(tmp_path: Path) -> None:
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    _marked(src / "0001.jpg", 3)
    F.shrink(src, dst, target_h=90)
    fp = json.loads((dst / F.FINGERPRINT_FILE).read_text(encoding="utf-8"))
    fp["upright"] = F.UPRIGHT_MARK_FLIP_ONLY
    (dst / F.FINGERPRINT_FILE).write_text(json.dumps(fp), encoding="utf-8")
    assert F.shrink(src, dst, target_h=90).skipped == 1
