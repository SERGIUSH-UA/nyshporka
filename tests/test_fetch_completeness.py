"""Приймач повноти завантаження — один на термінал і чергу демона.

Аудит 29.09.2026: демон ставив DONE усьому, крім «самі збої й жодного кадру»,
тож нуль кадрів без збою чи 10 кадрів із 300 висіли в черзі завершеною
роботою, хоча `nysh get` на тому самому результаті виходив із кодом 1. А
ARCHIUM і «Бабин Яр» на неоцифровану справу повертали з `fetch` нуль кадрів
без жодної помилки — і маніфест, і завантаження мусять казати причину.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from nyshporka.core.jobs import JobBus, JobState
from nyshporka.sources.base import FetchResult, Manifest, SourceError, completeness


@pytest.mark.parametrize(("frames", "skipped", "errors", "want", "state", "ok"), [
    (300, 0, 0, 300, "complete", True),
    (100, 200, 0, 300, "complete", True),       # докачка поверх готового
    (10, 0, 290, 300, "partial", False),
    (40, 0, 0, 300, "partial", False),          # дзеркало обрізало мовчки
    (0, 0, 0, 300, "empty", False),
    (0, 0, 0, None, "empty", False),
    (7, 0, 0, None, "unknown", True),
    (300, 0, 2, 300, "complete", False),        # збої джерела теж не пускають
])
def test_the_verdict(frames: int, skipped: int, errors: int, want: int | None,
                     state: str, ok: bool) -> None:
    res = FetchResult(dest=Path("x"), frames=frames, skipped=skipped,
                      errors=["збій"] * errors)
    v = completeness(res, want)
    assert (v.state, v.ok) == (state, ok)


class _Src:
    def __init__(self, res: FetchResult) -> None:
        self.res = res

    def fetch(self, ref: str, dest: Path, *, frames: Any = None,
              on_progress: Any = None) -> FetchResult:
        return self.res


async def _acquire(tmp_path: Path, res: FetchResult, total: int | None) -> Any:
    from nyshporka.daemon import workers as W

    bus = JobBus(tmp_path / "jobs.json")
    job, _ = await bus.enqueue("acquire", title="t", cfg={})
    await W._run_acquire(bus, _Src(res), job, tmp_path, "file:1", None, total)
    return bus.get(job.id)


@pytest.mark.asyncio
@pytest.mark.parametrize(("frames", "errors", "total", "state"), [
    (10, 290, 300, JobState.ERROR),
    (0, 0, 300, JobState.ERROR),
    (0, 0, None, JobState.ERROR),
    (40, 0, 300, JobState.ERROR),
    (300, 0, 300, JobState.DONE),
    (7, 0, None, JobState.DONE),
])
async def test_the_daemon_queue_uses_the_same_verdict(tmp_path: Path, frames: int,
                                                     errors: int, total: int | None,
                                                     state: JobState) -> None:
    res = FetchResult(dest=tmp_path, frames=frames, errors=["збій"] * errors)
    job = await _acquire(tmp_path, res, total)
    assert job.state == state, (job.state, job.error)
    if state == JobState.ERROR:
        assert job.error, "причина відмови мусить дійти до людини"
    if total is None and state == JobState.DONE:
        assert "повноту" in job.result["note"]


def test_the_terminal_refuses_an_empty_download(tmp_path: Path,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from nyshporka import cli as C

    class Порожнє:
        id, label, caps = "проба", "Проба", frozenset({"manifest", "fetch"})

        def manifest(self, ref: str) -> Manifest:
            return Manifest(source=self.id, ref=ref, title="скан", frames=None)

        def fetch(self, ref, dest, *, frames=None, on_progress=None):  # type: ignore[no-untyped-def]
            return FetchResult(dest=Path(dest))

    class Реєстр:
        def get(self, sid: str) -> Порожнє:
            return Порожнє()

    monkeypatch.setattr(C, "_sources_registry", lambda: Реєстр())
    res = CliRunner().invoke(C.app, ["get", "проба", "адреса",
                                     "--out", str(tmp_path / "куди")])
    assert res.exit_code == 1, res.stdout
    assert "порожня" in res.stdout, res.stdout


# ── джерела: неоцифрована справа на завантаженні ────────────────────────────
class _Page:
    def __init__(self, text: str) -> None:
        self.text = text
        self.status_code = 200

    def raise_for_status(self) -> None:
        pass


class _One:
    def __init__(self, text: str) -> None:
        self.text = text

    def get(self, url: str) -> _Page:
        return _Page(self.text)


def test_archium_fetch_of_a_non_digitised_case_says_so(tmp_path: Path) -> None:
    from nyshporka.sources import archium as A

    absent = (Path(__file__).parent / "fixtures" / "sources"
              / "archium_viewer_absent.html").read_text(encoding="utf-8")
    src = A.ArchiumSource(fetcher=A.Fetcher(base="https://x", delay=0.0,
                                            client=_One(absent)))
    with pytest.raises(SourceError, match="200"):
        src.fetch("file:52170", tmp_path / "out")
    assert not (tmp_path / "out").exists(), "порожня тека лишилась би як «справа»"


def test_archium_fetch_of_a_range_outside_the_case_says_so(tmp_path: Path) -> None:
    from nyshporka.sources import archium as A

    viewer = (Path(__file__).parent / "fixtures" / "sources"
              / "archium_viewer.html").read_text(encoding="utf-8")
    src = A.ArchiumSource(fetcher=A.Fetcher(base="https://x", delay=0.0,
                                            client=_One(viewer)))
    with pytest.raises(SourceError, match="діапазоні"):
        src.fetch("file:5301", tmp_path / "out", frames=(9000, 9001))


def test_babynyar_fetch_of_a_non_digitised_case_says_so(tmp_path: Path) -> None:
    from nyshporka.sources.babynyar import BabynYarSource

    class _Cf:
        def get(self, url: str) -> _Page:
            return _Page("<html>порожньо</html>")

    src = BabynYarSource(client=_Cf())
    with pytest.raises(SourceError, match="НЕоцифрована"):
        src.fetch("case:26919", tmp_path / "case")
    assert not (tmp_path / "case").exists()


# ── діапазон кадрів: один розбір і знаменник, обрізаний до справи ────────────
@pytest.mark.parametrize(("spec", "want"), [
    ("", None), ("  ", None), ("12-80", (12, 80)), ("7", (7, 7)), (" 3-3 ", (3, 3)),
])
def test_parse_frames_accepts(spec: str, want: tuple[int, int] | None) -> None:
    from nyshporka.sources.base import parse_frames

    assert parse_frames(spec) == want


@pytest.mark.parametrize("spec", ["5-", "80-12", "0-4", "a-b", "-3", "1-x"])
def test_parse_frames_refuses_nonsense(spec: str) -> None:
    """«5-» мовчки ставало одним кадром, «80-12» — вироком «порожньо»."""
    from nyshporka.sources.base import parse_frames

    with pytest.raises(ValueError):
        parse_frames(spec)


@pytest.mark.parametrize(("rng", "total", "want"), [
    (None, 991, 991), (None, None, None),
    ((900, 1200), 991, 92),          # хвіст за межею справи не рахується
    ((1, 10), 991, 10), ((991, 991), 991, 1),
    ((900, 1200), None, 301),        # обсягу не знаємо — вірити діапазону
])
def test_frames_wanted_clamps_to_the_case(rng: tuple[int, int] | None,
                                          total: int | None, want: int | None) -> None:
    from nyshporka.sources.base import frames_wanted

    assert frames_wanted(rng, total) == want


def test_frames_wanted_refuses_a_range_past_the_case() -> None:
    from nyshporka.sources.base import frames_wanted

    with pytest.raises(ValueError, match="поза справою"):
        frames_wanted((1000, 1200), 991)


def _one_source(frames_total: int, got: int) -> Any:
    class Плівка:
        id, label, caps = "проба", "Проба", frozenset({"manifest", "fetch"})

        def manifest(self, ref: str) -> Manifest:
            return Manifest(source=self.id, ref=ref, title="плівка", frames=frames_total)

        def fetch(self, ref, dest, *, frames=None, on_progress=None):  # type: ignore[no-untyped-def]
            Path(dest).mkdir(parents=True, exist_ok=True)
            return FetchResult(dest=Path(dest), frames=got)

    class Реєстр:
        def get(self, sid: str) -> Плівка:
            return Плівка()

    return Реєстр()


def test_the_terminal_range_past_the_end_is_complete(tmp_path: Path,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    """`--frames 900-1200` на плівці з 991 кадру: 92 узято — це все, код 0."""
    import json

    from typer.testing import CliRunner

    from nyshporka import cli as C

    monkeypatch.setattr(C, "_sources_registry", lambda: _one_source(991, 92))
    out = tmp_path / "куди"
    res = CliRunner().invoke(C.app, ["get", "проба", "адреса", "--frames", "900-1200",
                                     "--out", str(out)])
    assert res.exit_code == 0, res.stdout
    passport = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    assert passport.get("fetch_state") == "complete", passport


@pytest.mark.parametrize("spec", ["80-12", "1000-1200"])
def test_the_terminal_refuses_an_impossible_range_before_fetching(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, spec: str) -> None:
    from typer.testing import CliRunner

    from nyshporka import cli as C

    monkeypatch.setattr(C, "_sources_registry", lambda: _one_source(991, 0))
    res = CliRunner().invoke(C.app, ["get", "проба", "адреса", "--frames", spec,
                                     "--out", str(tmp_path / "куди")])
    assert res.exit_code == 2, res.stdout
    assert not (tmp_path / "куди").exists()


@pytest.mark.asyncio
async def test_the_daemon_clamps_the_range_to_the_case(tmp_path: Path,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.daemon import workers as W

    seen: dict[str, Any] = {}

    async def _run(bus, src, job, dest, ref, frames, total):  # type: ignore[no-untyped-def]
        seen["total"] = total

    monkeypatch.setattr(W, "_run_acquire", _run)
    reg = _one_source(991, 92)
    monkeypatch.setattr("nyshporka.sources.load", lambda hub: reg)

    class _Ws:
        hub = tmp_path
        raw = tmp_path / "raw"

    bus = JobBus(tmp_path / "jobs.json")
    await W._start_acquire(bus, _Ws(), {"source": "проба", "ref": "a",  # type: ignore[arg-type]
                                        "frames": "900-1200"})
    for t in list(W._ALIVE):
        await t
    assert seen["total"] == 92
    with pytest.raises(ValueError):
        await W._start_acquire(bus, _Ws(), {"source": "проба", "ref": "b",  # type: ignore[arg-type]
                                            "frames": "5-"})


# ── кадр із кодом 200, який не є зображенням ────────────────────────────────
@pytest.mark.parametrize(("head", "bad"), [
    (b"\xff\xd8\xff\xe0\x00\x10JFIF", False),
    (b"\x89PNG\r\n\x1a\n\x00\x00", False),
    (b"II*\x00\x08\x00", False), (b"MM\x00*\x00\x00", False),
    (b"\x00\x00\x00\x0cjP  \r\n\x87\n", False), (b"\xffO\xffQ\x00", False),
    (b"RIFF\x00\x00\x00\x00WEBPVP8 ", False), (b"GIF89a\x01\x00", False),
    (b"\x00\x01\x02\x03\xfe\xfd rare binary", False),   # невідоме двійкове — не відкидати
    (b"", True),
    (b"<!DOCTYPE html><html>", True), (b"\xef\xbb\xbf  \n<html>", True),
    (b'{"error": "rate limited"}', True), (b"Access denied", True),
    ("Доступ заборонено".encode(), True),
])
def test_frame_problem(head: bytes, bad: bool) -> None:
    from nyshporka.sources.base import frame_problem

    assert bool(frame_problem(head)) is bad


def test_archium_fetch_refuses_a_page_instead_of_a_frame(tmp_path: Path) -> None:
    import httpx

    from nyshporka.sources import archium as A

    viewer = (Path(__file__).parent / "fixtures" / "sources"
              / "archium_viewer.html").read_text(encoding="utf-8")

    def handler(req: httpx.Request) -> httpx.Response:
        if "/file-viewer/" in str(req.url):
            return httpx.Response(200, text=viewer)
        return httpx.Response(200, content=b"<html>502 Bad Gateway</html>")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    src = A.ArchiumSource(fetcher=A.Fetcher(base="https://x", delay=0.0, attempts=1,
                                            client=client))
    res = src.fetch("file:5301", tmp_path / "out", frames=(1, 2))
    assert res.frames == 0 and res.causes.get("not_image", 0) >= 1, res
    assert not list((tmp_path / "out").glob("*.jpg"))
