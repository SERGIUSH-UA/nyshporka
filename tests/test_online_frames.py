"""🌐 Кроп і перегляд із онлайн-оригіналу (Commons, Archium), коли ні скану, ні PDF немає.

Відгук №32 (30.11.2026): людина прибрала локальні PDF, бо ті самі файли лежать на
Commons, і гортач на цих справах осліп. Тепер третій шлях — онлайн-оригінал, з тим
самим доказом відповідності, що й для PDF у теці справи.
"""
from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from nyshporka.htr import online as ON
from nyshporka.sources.commons import BASE, CommonsSource
from nyshporka.sources.http import Fetcher

THUMB = ("https://upload.wikimedia.org/wikipedia/commons/thumb/d/d7/{n}/"
         "page1-1920px-{n}.jpg")


def _seen() -> Any:
    """Кадр, який бачив рушій: 1400×1000, чорна смуга в рамці рядка."""
    from PIL import Image

    im = Image.new("RGB", (1400, 1000), "white")
    im.paste((10, 10, 10), (200, 100, 600, 300))
    return im


def _jpeg(im: Any, width: int) -> bytes:
    from PIL import Image

    im = im.resize((width, round(im.height * width / im.width)), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _space(root: Path, monkeypatch: pytest.MonkeyPatch, *, page: str = "0002.jpg",
           side: dict[str, Any] | None = None, shared: dict[str, Any] | None = None,
           frames_total: int = 2, orient: int = 0) -> str:
    """Прогін без кадрів і без PDF; паспорт теки справи — `side`."""
    from nyshporka import htr_store as S
    from nyshporka.core import workspace as W
    from nyshporka.htr import view as V
    from nyshporka.search import store as ST

    (root / "nyshporka.toml").write_text("[workspace]\nschema = 1\n", encoding="utf-8")
    W.reset()
    W.use(W.Workspace(root=root, name="тест", origin="test"))
    case = root / "data" / "raw" / "справа"
    case.mkdir(parents=True)
    if side is not None:
        (case / "_source.json").write_text(json.dumps(side, ensure_ascii=False), encoding="utf-8")
    run = root / "reports" / "htr" / "onrun"
    run.mkdir(parents=True)
    stem = Path(page).stem
    (run / f"{stem}.txt").write_text("смуга\n", encoding="utf-8")
    (run / f"{stem}.lines.json").write_text(json.dumps(
        {"size": [1400, 1000], "boxes": [[200, 100, 600, 300]]}), encoding="utf-8")
    meta: dict[str, Any] = {"model": "pysar_cyr_v17.pt", "script": "cyrillic",
                            "frames_total": frames_total,
                            "pages": {page: {"lines": 1, "orient": orient}}}
    if side is not None:
        meta["case_dir"] = str(case)
    if shared is not None:
        meta["shared"] = shared
    (run / "_htr_meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")

    monkeypatch.setattr(S, "case_base", lambda: root)
    monkeypatch.setattr(S, "htr_root", lambda: root / "reports" / "htr")
    monkeypatch.setattr(S, "_case_roots", lambda: [root / "data" / "raw"])
    monkeypatch.setattr(ON, "_cache_root", lambda: root / "cache")
    S._CACHE.clear()
    S._RUNS_CACHE = None
    V._RENDER_CACHE.clear()
    ON._INFO.clear()
    ON._DOWN.clear()
    list(ST.ensure_all(["onrun"]))
    return "onrun"


def _commons(monkeypatch: pytest.MonkeyPatch, pages: dict[str, int], *,
             image: Any = None) -> list[str]:
    """Підробний Commons: `pages` — назва файла → сторінок. Повертає журнал адрес."""
    seen: list[str] = []
    img = _jpeg(image if image is not None else _seen(), 1920)

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        seen.append(url)
        if req.url.path == "/w/api.php":
            title = req.url.params["titles"].removeprefix("File:")
            ii = {"pagecount": pages[title], "sha1": "ab" * 20,
                  "thumburl": THUMB.format(n=title) + "?utm_source=x"}
            return httpx.Response(200, content=json.dumps(
                {"query": {"pages": [{"imageinfo": [ii]}]}}).encode())
        return httpx.Response(200, content=img)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    src = CommonsSource(fetcher=Fetcher(base=BASE, client=client, delay=0.0))
    monkeypatch.setattr(ON, "_commons_source", lambda: src)
    return seen


def _dark(path: str | Path) -> float:
    from PIL import Image, ImageStat

    with Image.open(path) as im:
        return float(ImageStat.Stat(im.convert("L")).mean[0])


@pytest.fixture
def ws_reset():
    from nyshporka.core import workspace as W

    yield
    W.reset()


@pytest.mark.parametrize("orient", [0, 90])
def test_crop_takes_the_page_from_commons(tmp_path: Path, monkeypatch, ws_reset,
                                          orient: int) -> None:
    """Сторінка PDF лежить неповернутою; рушій бачив її повернутою на `orient`."""
    from PIL import Image

    from nyshporka.search import textops as T

    run = _space(tmp_path, monkeypatch, side={"commons_title": "Справа.pdf"}, orient=orient)
    page = _seen() if orient == 0 else _seen().transpose(Image.Transpose.ROTATE_270)
    seen = _commons(monkeypatch, {"Справа.pdf": 2}, image=page)
    got = T.crop(run, "2", 1, with_next=False, pad=0, out=tmp_path / "c.png")
    assert not got.get("error"), got
    assert got["frame_source"] == "online:commons"
    assert "File:Справа.pdf · с.2" in got["frame"]
    assert "page=2" in got["scan_link"]["url"]
    assert any("/page2-" in u for u in seen), seen
    assert _dark(tmp_path / "c.png") < 60, "у кропі не смуга"


def test_commons_pagecount_must_equal_the_case(tmp_path: Path, monkeypatch, ws_reset) -> None:
    from nyshporka.search import textops as T

    run = _space(tmp_path, monkeypatch, side={"commons_title": "Справа.pdf"})
    seen = _commons(monkeypatch, {"Справа.pdf": 3})
    got = T.crop(run, "2", 1, out=tmp_path / "c.png")
    assert "сторінок у файлі Commons 3, а кадрів у справі 2" in got["error"], got
    assert not any("/thumb/" in u for u in seen), "сторінку качали без доказу"


def test_two_commons_files_are_laid_in_disk_order(tmp_path: Path, monkeypatch, ws_reset) -> None:
    from nyshporka.search import textops as T

    run = _space(tmp_path, monkeypatch, side={"commons_title": "Б том 2.pdf; А том 1.pdf"})
    seen = _commons(monkeypatch, {"А том 1.pdf": 1, "Б том 2.pdf": 1})
    got = T.crop(run, "2", 1, out=tmp_path / "c.png")
    assert not got.get("error"), got
    assert "File:Б том 2.pdf · с.1" in got["frame"]
    assert any("/page1-1920px-Б том 2.pdf" in httpx.URL(u).path for u in seen
               if "/thumb/" in u), seen


def test_one_file_spelled_twice_is_counted_once(tmp_path: Path, monkeypatch, ws_reset) -> None:
    """Паспорт несе назву й адресу файла: «_» і пробіл — той самий файл Commons
    (ЦДІАК 127-1014-73: сторінок рахувалось 476 замість 238)."""
    from nyshporka.search import textops as T

    run = _space(tmp_path, monkeypatch, side={
        "commons_title": "Справа том.pdf",
        "fetched_from": "commons", "fetched_ref": "file:Справа_том.pdf"})
    seen = _commons(monkeypatch, {"Справа том.pdf": 2, "Справа_том.pdf": 2})
    got = T.crop(run, "2", 1, out=tmp_path / "c.png")
    assert not got.get("error"), got
    assert sum("/w/api.php" in u for u in seen) == 1, seen


def test_wrong_proportions_are_refused(tmp_path: Path, monkeypatch, ws_reset) -> None:
    from PIL import Image

    from nyshporka.search import textops as T

    run = _space(tmp_path, monkeypatch, side={"commons_title": "Справа.pdf"})
    _commons(monkeypatch, {"Справа.pdf": 2}, image=Image.new("RGB", (1000, 1000), "white"))
    got = T.crop(run, "2", 1, out=tmp_path / "c.png")
    assert "пропорції" in got["error"], got


def test_second_crop_comes_from_the_cache(tmp_path: Path, monkeypatch, ws_reset) -> None:
    from nyshporka.search import textops as T

    run = _space(tmp_path, monkeypatch, side={"commons_title": "Справа.pdf"})
    seen = _commons(monkeypatch, {"Справа.pdf": 2})
    assert not T.crop(run, "2", 1, out=tmp_path / "a.png").get("error")
    ON._INFO.clear()                    # нова сесія: пам'ять порожня, диск — ні
    before = len(seen)
    assert not T.crop(run, "2", 1, out=tmp_path / "b.png").get("error")
    assert len(seen) == before, seen[before:]


def test_switch_off_means_no_network(tmp_path: Path, monkeypatch, ws_reset) -> None:
    from nyshporka.search import textops as T

    run = _space(tmp_path, monkeypatch, side={"commons_title": "Справа.pdf"})
    seen = _commons(monkeypatch, {"Справа.pdf": 2})
    monkeypatch.setenv(ON.ENV_SWITCH, "off")
    got = T.crop(run, "2", 1, out=tmp_path / "c.png")
    assert "вимкнено" in got["error"] and not seen


def test_training_cuts_never_go_online(tmp_path: Path, monkeypatch, ws_reset) -> None:
    """Нарізка навчальних пар (`engine_frame` без `online`) мережею не ходить."""
    from nyshporka.search import textops as T

    run = _space(tmp_path, monkeypatch, side={"commons_title": "Справа.pdf"})
    seen = _commons(monkeypatch, {"Справа.pdf": 2})
    with pytest.raises(T.FrameError):
        T.engine_frame(run, "0002.jpg")
    assert not seen


def _archium(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Підробна мережа Archium: сайт — справжній з реєстру, відповіді — наші."""
    from nyshporka.sources.archium import ArchiumSource

    seen: list[str] = []
    img = _jpeg(_seen(), 1400)

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(str(req.url))
        return httpx.Response(200, content=img)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(ON, "_archium_source", lambda code, site: ArchiumSource(
        site=site, repo=code, fetcher=Fetcher(base=site.url, client=client, delay=0.0)))
    return seen


def test_archium_frame_by_its_id(tmp_path: Path, monkeypatch, ws_reset) -> None:
    from nyshporka.search import textops as T

    run = _space(tmp_path, monkeypatch, page="0002_f351120.jpg",
                 side={"fetched_from": "archium", "fetched_ref": "file:77", "viewer_id": "77",
                       "viewer_url": "https://archium.dahmo.gov.ua/file-viewer/77/"})
    seen = _archium(monkeypatch)
    got = T.crop(run, "0002_f351120.jpg", 1, with_next=False, pad=0, out=tmp_path / "c.png")
    assert not got.get("error"), got
    assert got["frame_source"] == "online:archium"
    assert seen == ["https://archium.dahmo.gov.ua/static/files/351/351120.jpg"]
    assert _dark(tmp_path / "c.png") < 60


def test_archium_site_from_the_source_id_without_url(tmp_path: Path, monkeypatch,
                                                     ws_reset) -> None:
    """Паспорт `nysh get` ЦДІАК без `viewer_url`: сайт — за id джерела з реєстру."""
    from nyshporka.search import textops as T

    run = _space(tmp_path, monkeypatch, page="0002_f351120.jpg",
                 side={"fetched_from": "archium-cdiak", "fetched_ref": "file:77"})
    seen = _archium(monkeypatch)
    got = T.crop(run, "0002_f351120.jpg", 1, out=tmp_path / "c.png")
    assert not got.get("error"), got
    assert seen == ["https://archium.cdiak.archives.gov.ua/static/files/351/351120.jpg"]


def test_foreign_host_from_a_pool_card_is_never_asked(tmp_path: Path, monkeypatch,
                                                      ws_reset) -> None:
    """🔴 Посилання з чужого пакета не водить клієнт на невідомий хост."""
    from nyshporka.search import textops as T

    run = _space(tmp_path, monkeypatch, page="0002_f351120.jpg", shared={
        "refs": [{"source": "archium-zlyi", "ref": "file:1",
                  "url": "http://192.168.0.1/file-viewer/1/"}]})
    seen = _archium(monkeypatch)
    got = T.crop(run, "0002_f351120.jpg", 1, out=tmp_path / "c.png")
    assert "не серед відомих" in got["error"], got
    assert not seen


def test_archium_frame_marked_upside_down_is_turned(tmp_path: Path, monkeypatch,
                                                    ws_reset) -> None:
    """Кадр із міткою EXIF «догори ногами» рушій бачив повернутим — і кроп теж."""
    from PIL import Image

    from nyshporka.search import textops as T
    from nyshporka.sources.archium import ArchiumSource

    run = _space(tmp_path, monkeypatch, page="0002_f351120.jpg",
                 side={"fetched_from": "archium", "fetched_ref": "file:77"})
    buf = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 3
    _seen().transpose(Image.Transpose.ROTATE_180).save(buf, format="JPEG", exif=exif)
    client = httpx.Client(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, content=buf.getvalue())))
    monkeypatch.setattr(ON, "_archium_source", lambda code, site: ArchiumSource(
        site=site, repo=code, fetcher=Fetcher(base=site.url, client=client, delay=0.0)))
    got = T.crop(run, "0002_f351120.jpg", 1, with_next=False, pad=0, out=tmp_path / "c.png")
    assert not got.get("error"), got
    assert _dark(tmp_path / "c.png") < 60, "кроп із протилежного кута аркуша"


def test_dead_network_is_asked_once_per_sheet(tmp_path: Path, monkeypatch, ws_reset) -> None:
    """🔴 Мережа лежить: кроп — відмова словами, а наступна картка не чекає спроб наново."""
    from nyshporka.search import textops as T

    run = _space(tmp_path, monkeypatch, side={"commons_title": "Справа.pdf"})
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(str(req.url))
        raise httpx.ConnectError("мережі немає", request=req)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    src = CommonsSource(fetcher=Fetcher(base=BASE, client=client, delay=0.0, attempts=1))
    monkeypatch.setattr(ON, "_commons_source", lambda: src)
    first = T.crop(run, "2", 1, out=tmp_path / "a.png")
    assert "Commons" in first["error"], first
    asked = len(calls)
    assert asked >= 1
    second = T.crop(run, "2", 1, out=tmp_path / "b.png")
    assert "щойно не відповів" in second["error"], second
    assert len(calls) == asked, "друга картка знову пішла в мертву мережу"


def test_archium_name_without_id_is_refused(tmp_path: Path, monkeypatch, ws_reset) -> None:
    from nyshporka.search import textops as T

    run = _space(tmp_path, monkeypatch,
                 side={"fetched_from": "archium", "fetched_ref": "file:77"})
    seen = _archium(monkeypatch)
    got = T.crop(run, "2", 1, out=tmp_path / "c.png")
    assert "немає id кадру" in got["error"], got
    assert not seen


def test_pool_case_uses_the_card_refs(tmp_path: Path, monkeypatch, ws_reset) -> None:
    """Справа з Супряги текстом: теки справи тут немає, посилання — у картці."""
    from nyshporka.search import textops as T

    run = _space(tmp_path, monkeypatch, shared={
        "refs": [{"source": "commons", "ref": "file:Справа.pdf"}]})
    _commons(monkeypatch, {"Справа.pdf": 2})
    got = T.crop(run, "2", 1, out=tmp_path / "c.png")
    assert got.get("frame_source") == "online:commons", got


def test_familysearch_is_named_not_fetched(tmp_path: Path, monkeypatch, ws_reset) -> None:
    from nyshporka.search import textops as T

    run = _space(tmp_path, monkeypatch, shared={
        "refs": [{"source": "fs", "ref": "dgs:004123456"}], "page_film": {"0002": 517}})
    got = T.crop(run, "2", 1, out=tmp_path / "c.png")
    assert "imageGroupNumbers=004123456" in got["error"], got
    assert "кадр 517 плівки" in got["error"]


def test_no_reference_says_so(tmp_path: Path, monkeypatch, ws_reset) -> None:
    from nyshporka.search import textops as T

    run = _space(tmp_path, monkeypatch, side={"title": "без посилань"})
    got = T.crop(run, "2", 1, out=tmp_path / "c.png")
    assert "немає посилання на онлайн-оригінал" in got["error"], got


def test_page_view_names_the_online_source(tmp_path: Path, monkeypatch, ws_reset) -> None:
    from nyshporka.htr import view as V

    run = _space(tmp_path, monkeypatch, side={"commons_title": "Справа.pdf"})
    _commons(monkeypatch, {"Справа.pdf": 2})
    shot = V.shot(run, "0002.jpg", line=0, pad=0, annotate=False)
    assert "онлайн-оригіналу: Commons: File:Справа.pdf · с.2" in shot.note
    from PIL import Image, ImageStat

    with Image.open(io.BytesIO(shot.png)) as im:
        assert ImageStat.Stat(im.convert("L")).mean[0] < 60, "рамку не перераховано"


def test_sheet_card_gets_the_source_link(tmp_path: Path, monkeypatch, ws_reset) -> None:
    """Гортач: кроп із мережі позначено, а в картці — посилання на сторінку в джерелі."""
    from nyshporka.search import textops as T

    run = _space(tmp_path, monkeypatch, side={"commons_title": "Справа.pdf"})
    _commons(monkeypatch, {"Справа.pdf": 2})
    monkeypatch.chdir(tmp_path)
    online: set[str] = set()
    card: dict[str, Any] = {"scan_link": None}
    assert T._crop_b64(run, "2", 1, online=online, card=card)
    assert online == {run}
    assert card["scan_link"]["source"] == "commons" and "page=2" in card["scan_link"]["url"]


def test_thumb_width_only_from_the_standard_row() -> None:
    info = {"thumb": THUMB.format(n="X.pdf")}
    assert "/page7-1280px-" in CommonsSource.page_thumb_url(info, 6, 1280)
    with pytest.raises(ValueError):
        CommonsSource.page_thumb_url(info, 0, 2560)
