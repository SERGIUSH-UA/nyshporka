"""🏛 USHMM: кадри плівки за маніфестом IIIF і ремонт кадру з чужим початком.

Перевіряється наш розбір і ремонт, а не сервер музею: маніфест — мінімальний
IIIF Presentation 2 тієї самої будови, що віддає collections.ushmm.org, кадри
збираються тут же з PIL. «Кадр із чужим початком» відтворює ваду, заміряну
17.12.2026: перед повним JPEG стоїть початок іншого запису того самого JPEG,
тож декодер ламається на перших рядках, а від другого SOI кадр цілий.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from typing import Any, cast

import pytest
from PIL import Image, ImageFile

from nyshporka.sources import ushmm as U
from nyshporka.sources.base import (
    CAUSE_TEXT,
    DAMAGED,
    DamagedImage,
    SourceError,
    cause_of,
)
from nyshporka.sources.http import Fetcher, HttpError
from nyshporka.sources.ushmm import UshmmSource, address_of, frame_name, repair_jpeg

ACC, NUM = "2002.40", "114358"
SVC = "https://collections.ushmm.org/assets-otmm/iiif/2"


def _jpeg(w: int = 96, h: int = 128, seed: int = 1) -> bytes:
    """Сірий JPEG із шумом: скан довший за заголовок, як у справжнього кадру."""
    import random

    rnd = random.Random(seed)
    im = Image.new("L", (w, h))
    im.putdata([rnd.randrange(256) for _ in range(w * h)])
    buf = BytesIO()
    im.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def _chimera(good: bytes) -> bytes:
    """Початок того самого JPEG, а за ним — повний кадр (вада сервера 17.12.2026)."""
    return good[: len(good) // 2] + good


def _broken(good: bytes) -> bytes:
    """Кадр, обрізаний посеред скану, без другого SOI: цілого кадру в тілі немає."""
    return good[: len(good) // 2]


def _canvas(i: int, w: int = 96, h: int = 128, svc: bool = True) -> dict[str, Any]:
    res: dict[str, Any] = {"@id": f"{SVC}/h{i}", "format": "image/jpeg"}
    if svc:
        res["service"] = {"@id": f"{SVC}/h{i}",
                          "profile": "http://iiif.io/api/image/2/level1.json"}
    return {"@id": f"{SVC}/h{i}", "label": str(i), "width": w, "height": h,
            "images": [{"resource": res}]}


def _manifest(canvases: list[dict[str, Any]]) -> dict[str, Any]:
    return {"@context": "http://iiif.io/api/presentation/2/context.json",
            "@id": f"https://collections.ushmm.org/iiif-otmm/manifest/{ACC}/{NUM}",
            "label": "Folder 1-18: Records of a Jewish Community",
            "sequences": [{"canvases": canvases}]}


class _Resp:
    def __init__(self, body: bytes) -> None:
        self.content = body
        self.text = body.decode("utf-8", "replace")


class _Http:
    """Двійник `Fetcher`: відповідь за підрядком адреси, журнал запитів."""

    def __init__(self, routes: dict[str, Any]) -> None:
        self.routes = routes
        self.gets: list[str] = []

    @contextmanager
    def client(self) -> Iterator[None]:
        yield None

    def get(self, url: str, client: Any = None, **_: Any) -> _Resp:
        self.gets.append(url)
        for key, body in self.routes.items():
            if key in url:
                if isinstance(body, BaseException):
                    raise body
                if isinstance(body, dict):
                    return _Resp(json.dumps(body).encode("utf-8"))
                return _Resp(body)
        raise AssertionError(f"неочікуваний запит: {url}")


def _src(http: _Http) -> UshmmSource:
    return UshmmSource(fetcher=cast(Fetcher, http))


# ── адреса ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("ref", [
    "2002.40/114358", "ushmm:2002.40/114358", "2002.40/114358/",
    "https://collections.ushmm.org/iiif-otmm/manifest/2002.40/114358",
])
def test_address_takes_the_manifest_number_and_its_url(ref: str) -> None:
    assert address_of(ref) == (ACC, NUM)


@pytest.mark.parametrize("ref", ["114358", "irn512000",
                                 "https://collections.ushmm.org/search/catalog/irn512000"])
def test_address_refuses_what_is_not_a_manifest(ref: str) -> None:
    with pytest.raises(SourceError, match="маніфест"):
        address_of(ref)


# ── ремонт кадру ────────────────────────────────────────────────────────────

def test_whole_frame_is_kept_as_is() -> None:
    good = _jpeg()
    assert repair_jpeg(good, want=(96, 128)) == (good, 0)


def test_frame_with_a_foreign_start_is_cut_to_the_full_frame() -> None:
    good = _jpeg()
    fixed, cut = repair_jpeg(_chimera(good), want=(96, 128))
    assert fixed == good and cut == len(good) // 2


def test_frame_without_a_whole_image_is_damaged() -> None:
    with pytest.raises(DamagedImage):
        repair_jpeg(_broken(_jpeg()), want=(96, 128))


def test_cut_frame_of_another_size_is_refused_not_taken() -> None:
    """🔴 Від чужого SOI міг би лягти чужий кадр під цим номером."""
    good, other = _jpeg(), _jpeg(64, 64, seed=7)
    with pytest.raises(DamagedImage, match="чужий кадр"):
        repair_jpeg(good[: len(good) // 2] + other, want=(96, 128))


def test_whole_frame_of_another_size_is_refused_too() -> None:
    with pytest.raises(DamagedImage, match="64×64"):
        repair_jpeg(_jpeg(64, 64, seed=7), want=(96, 128))


def test_global_truncated_flag_does_not_make_a_broken_frame_whole(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Прапорець PIL глобальний: увімкнений сусідом, він «лікував» би сірий аркуш."""
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", True)
    with pytest.raises(DamagedImage):
        repair_jpeg(_broken(_jpeg()), want=(96, 128))
    assert ImageFile.LOAD_TRUNCATED_IMAGES is True


def test_damaged_has_its_own_cause() -> None:
    assert cause_of(DamagedImage("x")) == DAMAGED
    assert "пошкоджений" in CAUSE_TEXT[DAMAGED]


# ── маніфест ────────────────────────────────────────────────────────────────

def test_manifest_counts_canvases_and_names_the_film() -> None:
    http = _Http({"/manifest/": _manifest([_canvas(i) for i in (1, 2, 3)])})
    man = _src(http).manifest(f"{ACC}/{NUM}")
    assert man.frames == 3 and man.source == "ushmm" and man.ref == f"{ACC}/{NUM}"
    assert man.title.startswith("Folder 1-18")
    assert str(man.meta["url"]).endswith(f"/manifest/{ACC}/{NUM}")


def test_canvas_without_an_image_service_refuses_the_whole_manifest() -> None:
    """🔴 Викинуте полотно зсунуло б номери всіх наступних кадрів."""
    http = _Http({"/manifest/": _manifest([_canvas(1), _canvas(2, svc=False), _canvas(3)])})
    with pytest.raises(SourceError, match="полотно 2"):
        _src(http).manifest(f"{ACC}/{NUM}")


def test_missing_manifest_is_a_refusal_with_its_number() -> None:
    http = _Http({"/manifest/": HttpError("HTTP 404", status=404)})
    with pytest.raises(SourceError, match=r"114358.*404"):
        _src(http).manifest(f"{ACC}/{NUM}")


def test_offline_is_a_refusal_not_an_empty_film(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NYSHPORKA_NO_NETWORK", "1")
    with pytest.raises(SourceError, match="мережу вимкнено"):
        UshmmSource().manifest(f"{ACC}/{NUM}")


# ── завантаження ────────────────────────────────────────────────────────────

def _film(good: bytes) -> dict[str, Any]:
    return {"/manifest/": _manifest([_canvas(i) for i in (1, 2, 3)]),
            "/h1/full/full/0/default.jpg": good,
            "/h2/full/full/0/default.jpg": _chimera(good),
            "/h3/full/full/0/default.jpg": _broken(good)}


def test_fetch_repairs_what_it_can_and_never_writes_a_broken_frame(tmp_path: Path) -> None:
    good = _jpeg()
    res = _src(_Http(_film(good))).fetch(f"{ACC}/{NUM}", tmp_path)

    assert (res.frames, res.skipped) == (2, 0)
    assert (tmp_path / frame_name(NUM, 1)).read_bytes() == good
    assert (tmp_path / frame_name(NUM, 2)).read_bytes() == good
    # 🔴 Битий кадр під справжнім іменем ніколи б не перекачався: «вже є»
    # читає лише початок файла, а заголовок битого JPEG бездоганний.
    assert not (tmp_path / frame_name(NUM, 3)).exists()
    assert res.causes == {DAMAGED: 1} and res.errors[0].startswith("кадр 3:")
    assert any("чужим початком" in n and "2" in n for n in res.notes)

    meta = json.loads((tmp_path / "meta.json").read_text(encoding="utf-8"))["ushmm"]
    assert meta["repaired_prefix"] == {NUM: [2]}
    assert meta["damaged_last_pass"] == {NUM: [3]}
    assert meta["manifests"] == [f"https://collections.ushmm.org/iiif-otmm/manifest/{ACC}/{NUM}"]


def test_full_size_is_asked_never_a_reduced_render(tmp_path: Path) -> None:
    """Зменшений рендер кадру з чужим початком сервер віддає сірим аркушем."""
    http = _Http(_film(_jpeg()))
    _src(http).fetch(f"{ACC}/{NUM}", tmp_path)
    frames = [u for u in http.gets if "/manifest/" not in u]
    assert frames and all(u.endswith("/full/full/0/default.jpg") for u in frames)


def test_second_pass_takes_only_the_missing_and_keeps_what_was_cut(tmp_path: Path) -> None:
    good = _jpeg()
    _src(_Http(_film(good))).fetch(f"{ACC}/{NUM}", tmp_path)

    healed = _film(good)
    healed["/h3/full/full/0/default.jpg"] = good       # сервер полагодили
    http = _Http(healed)
    res = _src(http).fetch(f"{ACC}/{NUM}", tmp_path)

    assert (res.frames, res.skipped, res.errors) == (1, 2, [])
    assert [u for u in http.gets if "/manifest/" not in u] == [
        f"{SVC}/h3/full/full/0/default.jpg"]
    meta = json.loads((tmp_path / "meta.json").read_text(encoding="utf-8"))["ushmm"]
    assert meta["repaired_prefix"] == {NUM: [2]}, "перелік першого проходу загубився"
    assert meta["damaged_last_pass"] == {}


def test_frames_range_takes_only_those_canvases(tmp_path: Path) -> None:
    http = _Http(_film(_jpeg()))
    res = _src(http).fetch(f"{ACC}/{NUM}", tmp_path, frames=(2, 2))
    assert res.frames == 1 and [p.name for p in tmp_path.glob("*.jpg")] == [
        frame_name(NUM, 2)]


def test_host_failures_stop_the_pass_damaged_frames_do_not(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(U, "MISS_MAX", 2)
    good = _jpeg()
    routes: dict[str, Any] = {"/manifest/": _manifest([_canvas(i) for i in range(1, 6)])}
    for i in (1, 2, 3):
        routes[f"/h{i}/full/"] = _broken(good)               # вада файла — не стоп
    routes["/h4/full/"] = HttpError("HTTP 503", status=503)
    routes["/h5/full/"] = HttpError("HTTP 503", status=503)
    res = _src(_Http(routes)).fetch(f"{ACC}/{NUM}", tmp_path)
    assert res.causes[DAMAGED] == 3
    assert any("поспіль" in n for n in res.notes)


def test_source_is_registered_and_cannot_search() -> None:
    from nyshporka.sources.registry import _builtin

    src = next(s for s in _builtin(None) if s.id == "ushmm")
    assert src.caps == frozenset({"manifest", "fetch"})
