"""Залізне серце з Нишпорки (`share thanks`): що їде на портал і чого клієнт не робить сам."""
from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from _share import make_run, manifest_for
from test_share_drop import _reset

from nyshporka import ops as O
from nyshporka.share import accept, bundle, journal, publish, upload
from nyshporka.sources.http import HttpError

CASE = "DAHMO/315/1/8433"
STATE = {"state": "mozhna", "text": "", "shifra": "ДАХмО 315-1-8433", "title": "Метричні книги",
         "authors": ["Автор"], "authors_unnamed": 1, "left": 10, "per_day": 10,
         "reasons": [{"code": "predok", "name": "у справі знайшлася своя людина"}]}
Calls = list[tuple[str, str, Any]]


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    from nyshporka.core import workspace as W

    monkeypatch.setattr(upload, "token", lambda: "kliuch")
    W.use(W.Workspace(root=tmp_path / "ws", name="тест", origin="test"))
    yield tmp_path / "ws"
    W.reset()


@pytest.fixture
def portal(monkeypatch: pytest.MonkeyPatch) -> Calls:
    calls: Calls = []

    def fake(method: str, url: str, *, body: Any = None, auth: str = "", **_: Any) -> dict[str, Any]:
        calls.append((method, url, body))
        return {**STATE, **({"sent": True, "state": "vzhe", "left": 9} if method == "POST" else {})}

    monkeypatch.setattr(upload, "_request", fake)
    return calls


def _take(tmp_path: Path) -> str:
    """Прийняти пакет із відбитком тексту, як його кладе `share pack`. → відбиток."""
    voices = [make_run(tmp_path / "donor", "spr-8433"),
              make_run(tmp_path / "donor", "spr-8433-diak_v4", model="diak_cyr_v4.mlmodel")]
    m = manifest_for([bundle.voice_of(d) for d in voices])
    m.decode["content_sha256"] = publish._content_of([bundle.voice_of(d) for d in voices])
    pack = tmp_path / "pack.nyshtext"
    bundle.write(pack, m, voices, frames=[{"n": 1, "name": "0001.jpg"}])
    accept.accept(str(pack))
    _reset()
    return str(m.decode["content_sha256"])


def _refuse(monkeypatch: pytest.MonkeyPatch, status: int, detail: Any) -> None:
    def fake(*_: Any, **__: Any) -> dict[str, Any]:
        cause = HttpError("x", status=status, body=json.dumps({"detail": detail}))
        text = detail["text"] if isinstance(detail, dict) else str(detail)
        raise upload.UploadError(text, status=status) from cause

    monkeypatch.setattr(upload, "_request", fake)


def test_preview_sends_nothing_and_confirm_sends_one(
        space: Path, tmp_path: Path, portal: Calls) -> None:
    sha = _take(tmp_path)
    env = O.call("share.thanks", {"case": CASE})
    assert env.ok, env
    assert env.data["sent"] is False and env.data["authors"] == ["Автор"]
    assert [m for m, _u, _b in portal] == ["GET"]
    assert journal.read(journal.THANKED) == []

    env = O.call("share.thanks", {"case": CASE, "reason": "predok", "note": " дякую ",
                                  "confirm": True})
    assert env.ok and env.data["sent"] is True
    method, url, body = portal[-1]
    assert method == "POST" and url.endswith("/hearts")
    # Відбиток прийнятого тексту: за ним портал знайде книгу й після виправлення шифри.
    assert sha and body["text_sha256"] == sha and body["shifra"] == "ДАХмО 315-1-8433"
    assert (body["reason"], body["note"]) == ("predok", "дякую")
    (row,) = journal.read(journal.THANKED)
    assert row["reason"] == "predok"
    # Слід подяки — не обмін: прийнятого від неї більше не стало.
    assert len(journal.live_imports()) == 1


def test_reason_is_required_and_never_guessed(space: Path, portal: Calls) -> None:
    assert not O.call("share.thanks", {"case": "ДАХмО 9-9-9", "confirm": True}).ok
    assert not O.call("share.thanks", {"confirm": True, "reason": "predok"}).ok
    assert portal == []


def test_case_absent_here_goes_as_written(space: Path, portal: Calls) -> None:
    """Справу могли прибрати з диска: чи її брали, знає портал, а не ця машина."""
    assert O.call("share.thanks", {"case": "ДАХмО 9-9-9", "reason": "predok", "confirm": True}).ok
    assert portal[-1][2]["shifra"] == "ДАХмО 9-9-9" and "text_sha256" not in portal[-1][2]


def test_repeat_is_not_an_error_and_leaves_no_second_trace(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(upload, "_request",
                        lambda *_a, **_k: {**STATE, "sent": False, "state": "vzhe"})
    env = O.call("share.thanks", {"case": "ДАХмО 9-9-9", "reason": "predok", "confirm": True})
    assert env.ok and "вже подякували" in str(env.as_dict())
    assert journal.read(journal.THANKED) == []


def test_portal_reason_reaches_the_person(space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _refuse(monkeypatch, 409, {"state": "svoia", "text": "Це ваша власна справа."})
    env = O.call("share.thanks", {"case": "ДАХмО 9-9-9", "reason": "predok", "confirm": True})
    assert not env.ok and env.error == "Це ваша власна справа."


def test_old_portal_and_unknown_case_differ(space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _refuse(monkeypatch, 404, "Not Found")
    assert "ще не приймає" in str(O.call("share.thanks", {"case": "ДАХмО 9-9-9"}).as_dict())
    _refuse(monkeypatch, 404, {"state": "nemaie_spravy", "text": "Справи у Супрязі немає."})
    got = str(O.call("share.thanks", {"case": "ДАХмО 9-9-9"}).as_dict())
    assert "ще не приймає" not in got and "Супрязі немає" in got


def test_cli_prints_reasons_and_result(space: Path, portal: Calls) -> None:
    from typer.testing import CliRunner

    from nyshporka.cli import app

    run = CliRunner().invoke(app, ["share", "thanks", "ДАХмО 9-9-9"])
    assert run.exit_code == 0, run.output
    assert "predok" in run.output and "ще 1 без підпису" in run.output
    assert "це лише перегляд" not in run.output, "порада агентові — не людині"
    run = CliRunner().invoke(app, ["share", "thanks", "ДАХмО 9-9-9", "--za", "predok", "--confirm"])
    assert run.exit_code == 0 and "поставлено" in run.output
    assert CliRunner().invoke(app, ["share", "thanks"]).exit_code == 0
