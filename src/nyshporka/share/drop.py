"""↩ Зняти прийняте з Супряги: прогони пакета, їхній текст у сторі, сліди в обліку.

Відгук порталу №41 (05.12.2026): відкотити `share pull --take` / `share import`
не було чим. Людина переносила теки з `reports/htr` руками, робила `text index`
і `cases build`, а справа однаково лишалась у Бібліотеці «з пулу»: та бере
справи з подій `import` журналу, і жодна з них не зникала.

🔴 Знімається ЛИШЕ чуже: прогін, чия мета має позначку `shared` (її ставить
прийом). Власне прочитання людини цією командою не прибирається ніколи — навіть
коли воно лежить у тій самій справі.

🔴 Пакет-доказ у `data/share/inbox` типово лишається: на нього можуть
спиратись цитати канону. Прибрати і його — окремим `--drop-inbox`.
"""
from __future__ import annotations

import contextlib
import shutil
from pathlib import Path
from typing import Any


class DropError(RuntimeError):
    """Зняти нема чого або область не розпізнано."""


def plan(target: str) -> dict[str, Any]:
    """Що зняла б `share drop` для справи, шифри чи прогону — нічого не чіпаючи.

    Прогін означає всю його справу: пакет пулу несе всі голоси справи разом.
    """
    from nyshporka import htr_store as S
    from nyshporka.cloud.verify import read_meta
    from nyshporka.share import journal
    from nyshporka.share.accept import _is_shared

    target = (target or "").strip()
    if not target:
        raise DropError("назвіть справу, шифру або прогін")
    try:
        sc = S.runs_for_scope(target)
    except ValueError as exc:
        raise DropError(str(exc)) from exc
    if sc["kind"] == "all":
        raise DropError("назвіть справу, шифру або прогін — усе прийняте разом не знімається")
    if sc["kind"] == "run" and sc.get("key"):
        sc = S.runs_for_scope(str(sc["key"]))
    root = S.htr_root()
    theirs: list[str] = []
    own: list[str] = []
    for r in sc["rows"]:
        name = str(r["name"])
        d = root / name
        if not d.is_dir():
            continue
        (theirs if _is_shared(d) else own).append(name)
    keys = sorted({str(k) for k in (sc.get("key"), *(sc.get("keys") or [])) if k})
    names = set(theirs)
    imports = [r for r in journal.live_imports()
               if names & set(r.get("runs") or [])
               or (r.get("case_key") and str(r.get("case_key")) in keys)]
    if not theirs and not imports:
        # Зведений зі склейки — своя робота, хоч частини й узято із Супряги.
        if made := next((n for n in own if read_meta(root / n).get("shared")), ""):
            raise DropError(f"прогін «{made}» зведено з частин, узятих із Супряги: спершу зніміть "
                            f"склейку — nysh cases join <тека справи> --undo, тоді приберіть "
                            f"прийняте з теки кожної плівки")
        raise DropError(f"у «{target}» прийнятого з Супряги немає"
                        + (f" (власних прогонів {len(own)} — їх ця команда не чіпає)"
                           if own else ""))
    inbox = journal.inbox().resolve()
    proofs = sorted({str(r["path"]) for r in imports if r.get("path")
                     and _under(Path(str(r["path"])), inbox)})
    return {"target": target, "scope": sc["kind"], "keys": keys,
            "runs": sorted(theirs), "own_kept": sorted(own),
            "imports": [{"shifra": r.get("shifra"), "case_key": r.get("case_key"),
                         "publisher": r.get("publisher"), "at": r.get("at"),
                         "runs": r.get("runs")} for r in imports],
            "inbox": proofs}


def _under(p: Path, root: Path) -> bool:
    try:
        return p.resolve().is_relative_to(root)
    except OSError:
        return False


def execute(pl: dict[str, Any], *, drop_inbox: bool = False) -> dict[str, Any]:
    """Зняти те, що назвав `plan`. → що зроблено."""
    from nyshporka import htr_store as S
    from nyshporka.core.workspace import workspace
    from nyshporka.search import decode as D
    from nyshporka.search import store as ST
    from nyshporka.share import journal
    from nyshporka.share.accept import _is_shared

    root = S.htr_root()
    runs = [r for r in pl["runs"] if (root / r).is_dir() and _is_shared(root / r)]
    out: dict[str, Any] = {"runs": runs, "store": 0, "decode_index": 0, "binds": [],
                           "inbox": [], "notes": []}
    if ST.exists() and runs:
        conn = ST.connect(migrate=True)
        try:
            ST._begin_write(conn, wait=ST.INDEX_WAIT_SEC)
            for run in runs:
                for (run_id,) in conn.execute("select id from runs where run=?",
                                              (run,)).fetchall():
                    ST._delete_run(conn, int(run_id))
                    out["store"] += 1
            conn.commit()
        finally:
            conn.close()
    out["decode_index"] = ST._drop_decode_indexes(set(runs), D.index_dir())
    crops = workspace().derived / "crops"
    for run in runs:
        with contextlib.suppress(OSError):
            shutil.rmtree(crops / run)
    out["binds"] = _drop_binds(runs)
    for run in runs:
        shutil.rmtree(root / run)
    if drop_inbox:
        for p in pl.get("inbox") or []:
            with contextlib.suppress(OSError):
                Path(p).unlink()
                out["inbox"].append(p)
    for key in pl.get("keys") or [""]:
        journal.record(journal.DROPPED, case_key=key,
                       shifra=next((str(i.get("shifra") or "") for i in pl["imports"]
                                    if i.get("case_key") == key), ""),
                       runs=runs, inbox_dropped=bool(drop_inbox))
    S._RUNS_CACHE = None
    S._CACHE.clear()
    out["library"] = _rebuild_library(pl.get("keys") or [], out)
    return out


def _drop_binds(runs: list[str]) -> list[str]:
    """Ручні прив'язки `overrides.json` знятих прогонів — геть. → прибрані імена."""
    from nyshporka.cases import resolve as R
    from nyshporka.utils.atomic import write_json

    data = dict(R.load_overrides())
    binds = dict(data.get("runs") or {})
    gone = [r for r in runs if r in binds]
    if not gone:
        return []
    for r in gone:
        binds.pop(r, None)
    data["runs"] = binds
    write_json(R.overrides_path(), data, indent=1)
    R.load_overrides.cache_clear()
    R._run_overrides.cache_clear()
    return gone


def _rebuild_library(keys: list[str], out: dict[str, Any]) -> bool:
    """Справа, яку Бібліотека знала, — перезібрати, щоб запис «з пулу» зник."""
    try:
        from nyshporka.library import build_library, load_library, write_library

        have = {c.get("key") for c in load_library() if isinstance(c, dict)}
        if not set(keys) & have:
            return False
        write_library(build_library())
        return True
    except Exception as exc:
        out["notes"].append(f"Бібліотеку не перезібрано ({type(exc).__name__}: {exc}) — "
                            f"«Оновити» на екрані Бібліотеки")
        return False
