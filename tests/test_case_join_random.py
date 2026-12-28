"""`cases join` під випадковими послідовностями дій: читання, прибирання, правки, повтори.

Окремі сценарії склейки ловлять ті вади, про які вже хтось подумав. Тут — правила, які мусять
триматись завжди, хоч би в якому порядку людина читала, збирала й прибирала:

1. у прогоні справи — один читач, і кожна сторінка стоїть на своєму кадрі;
2. збирання не переписує сторінок, які вже лежать у прогоні справи;
3. відмова нічого не пише на диск;
4. жодна порада з відмови не веде до втрати тексту, і за нею можна дійти до кінця;
5. сторінок у прогоні справи не більше, ніж кадрів, у якому б порядку частини не назвали;
6. кожен прогін плівки або зведено, або названо серед незведених — мовчки не лишається жоден.
"""
from __future__ import annotations

import json
import os
import random
import re
import shutil
from pathlib import Path
from typing import Any

import pytest
from test_case_join import DEST, SHIFRA, _r2_film, space  # noqa: F401

from nyshporka.cases import join as J

SEEDS = range(int(os.environ.get("NYSH_JOIN_SEED0", "0")),
              int(os.environ.get("NYSH_JOIN_SEED0", "0")) + int(os.environ.get("NYSH_JOIN_SEEDS", "5")))
FILMS = ("007800124", "007800789", "007800900")
MODELS = ("pysar_cyr_v31.pt", "pysar_cyr_v33.pt", "diak_cyr_v10.mlmodel",
          "diak_cyr_v16.safetensors", "skryba_f792_v6.mlmodel", "skryba_pp_v5.safetensors")


def _reader(model: str) -> str:
    """Читач за іменем моделі — навмисно не кодом склейки."""
    if not model:
        return "?"
    last = model.split("+")
    tag = "+" + last.pop() if last[-1] in ("cells", "vert") else ""
    return last[-1].split("_")[0] + tag


class _Svit:
    def __init__(self, root: Path, seed: int) -> None:
        self.rnd, self.root, self.nonce = random.Random(seed), root, 0
        self.htr, self.out = root / "reports" / "htr", root / "vyneseno"
        self.films = {d: _r2_film(root, d, 5, shifra=f"ЦДІАК 127-1012-{600 + i}", run=f"film-{d}")
                      for i, d in enumerate(FILMS[:self.rnd.choice((2, 2, 3))])}
        for r in list(self.htr.iterdir()):
            shutil.rmtree(r)
        # Перша плівка — одним шматком або двома: між ними міг бути кадр чужої справи.
        spans = [(d, "0001.jpg", "0004.jpg") for d in self.films]
        spans[:1] = self.rnd.choice(([(FILMS[0], "0003.jpg", "0005.jpg")],
                                     [(FILMS[0], "0001.jpg", "0002.jpg"),
                                      (FILMS[0], "0004.jpg", "0005.jpg")]))
        self.pieces = [J.Piece(self.films[d], a, b) for d, a, b in spans]
        for d in self.films:
            self.read(d, "", self.model(), geom=self.rnd.random() < 0.8)
            if self.rnd.random() < 0.7:
                self.read_side(d)
        self.fresh()

    def model(self) -> str:
        return "" if self.rnd.random() < 0.1 else self.rnd.choice(MODELS)

    def fresh(self) -> None:
        from nyshporka.cases import db
        from nyshporka.cases import owners as OW

        OW.forget()
        db.rebuild(rescan=True)

    def read(self, film: str, suf: str, model: str, *, geom: bool = True,
             name: str = "") -> None:
        run = self.htr / (name or f"film-{film}{suf}")
        if run.exists():
            shutil.rmtree(run)
        run.mkdir(parents=True)
        self.nonce += 1
        names = [f"{i:04d}.jpg" for i in range(1, 6)]
        for x in names:
            (run / f"{Path(x).stem}.txt").write_text(json.dumps(
                {"reader": _reader(model), "film": film, "frame": x, "n": self.nonce}),
                encoding="utf-8")
            if geom:
                (run / f"{Path(x).stem}.lines.json").write_text("{}", encoding="utf-8")
        (run / "_htr_meta.json").write_text(json.dumps({
            "case_dir": str(self.films[film]), "case_key": "", "frames_total": 5, "model": model,
            "done": True if geom else 5, "failed": [], "pages": {x: {"lines": 1} for x in names}}),
            encoding="utf-8")

    def read_side(self, film: str) -> None:
        base = self.meta(f"film-{film}").get("model") or "pysar_cyr_v31.pt"
        suf, model, geom = self.rnd.choice((
            ("-diak_v10", base + "+diak_v10", False), ("-diak_v16", base + "+diak_v16", False),
            ("-pysar_v33", "pysar_cyr_v33.pt", True), ("-cells", base + "+cells", True),
            ("-nevidomo", "", False)))
        self.read(film, suf, model, geom=geom)

    def meta(self, run: str) -> dict[str, Any]:
        f = self.htr / run / "_htr_meta.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}

    def film_runs(self) -> list[str]:
        return sorted(r.name for r in self.htr.iterdir() if not r.name.startswith(DEST.name))

    def snap(self, *dirs: Path) -> dict[str, bytes]:
        return {f.relative_to(self.root).as_posix(): f.read_bytes()
                for d in dirs if d.is_dir() for f in d.rglob("*") if f.is_file()}

    def texts(self) -> set[bytes]:
        return {v for k, v in self.snap(self.htr, self.out).items() if k.endswith(".txt")}

    def join(self) -> str:
        """Зібрати справу й перевірити правила 1–3. Повертає текст відмови або порожньо."""
        dest = self.root / DEST
        was, made = self.snap(self.htr, dest), self.snap(*self.htr.glob(DEST.name + "*"))
        try:
            got = J.join(dest, self.pieces, shifra=SHIFRA)
        except J.JoinError as exc:
            assert self.snap(self.htr, dest) == was, f"відмова щось записала: {exc}"
            return str(exc)
        now = self.snap(self.htr)
        assert all(now[k] == v for k, v in made.items() if k.endswith(".txt")), "текст переписано"
        order = {Path(r["dst"]).stem: Path(r["src"]) for r in
                 json.loads((dest / J.JOURNAL).read_text(encoding="utf-8"))["order"]}
        used = {j["run"] for run in got["runs"].values() for j in self.meta(run)["join_from"]}
        ours = {p.src.name[5:] for p in self.pieces}
        lost = {r for r in self.film_runs() if any(d in r for d in ours)} - used - set(got["voices_skipped"])
        assert not lost, f"прогони не зведено й не названо: {lost}"
        for run in got["runs"].values():
            assert {f.stem for f in (self.htr / run).glob("*.txt")} <= set(order), run
            its = _reader(self.meta(run)["model"])
            for f in (self.htr / run).glob("*.txt"):
                t, src = json.loads(f.read_text(encoding="utf-8")), order[f.stem]
                assert (t["film"], t["frame"]) == (src.parent.name[5:], src.name), (run, f.name, t)
                assert "?" in (its, t["reader"]) or t["reader"] == its, (run, f.name, its, t)
        self.fresh()
        return ""

    def legacy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Склейка, як її робили до 0.67.0: голоси — за іменем, моделі джерел не записано."""
        old = J._pair_voices
        with monkeypatch.context() as m:
            m.setattr(J, "_family_of", lambda model: "?")
            m.setattr(J, "_pair_voices", lambda parts, *a, **k: old(parts))
            try:
                J.join(self.root / DEST, self.pieces, shifra=SHIFRA)
            except J.JoinError:
                return
        for d in self.htr.glob(DEST.name + "*"):
            m2 = self.meta(d.name)
            for j in m2.get("join_from") or []:
                j.pop("model", None)
            (d / "_htr_meta.json").write_text(json.dumps(m2), encoding="utf-8")
        self.fresh()

    def undo(self) -> list[str]:
        was = self.texts()
        kept = J.undo(self.root / DEST, rebuild=False)["kept"]
        assert was <= self.texts(), "зняття склейки стерло текст, якого більше ніде немає"
        self.fresh()
        return kept

    def follow(self, why: str) -> None:
        """Робити, що каже відмова, доки радить дію. Правило 4."""
        for _ in range(8):
            if "--undo" in why:
                assert not [k for k in self.undo() if k.startswith("прогін")], why
            elif m := re.search(r"Винесіть теку (.+?) з reports/htr", why):
                self.out.mkdir(exist_ok=True)
                shutil.move(m.group(1), self.out / f"{Path(m.group(1)).name}-{len(list(self.out.iterdir()))}")
                self.fresh()
            elif "Дочитайте" in why:
                for d in self.films:
                    self.read(d, "", "", name=f"dochytano-{d}")
                    self.read(d, "", "pysar_cyr_v34.pt", name=f"dochytano-{d}")
                self.fresh()
            else:
                assert "лишається як є" in why or "Спершу виправте" in why, why
                return
            if not (why := self.join()):
                return
        raise AssertionError(f"порада ходить колом: {why}")

    def step(self, monkeypatch: pytest.MonkeyPatch) -> None:
        film, dest = self.rnd.choice(list(self.films)), self.root / DEST
        what = self.rnd.choice(("join", "join", "legacy", "drop", "reread", "side", "edit", "undo",
                                "new", "follow", "follow", "order"))
        if what == "join":
            if not self.join():
                assert not self.join(), "повтор щойно зібраного — не відмова"
        elif what == "legacy":
            if not (dest / J.JOURNAL).is_file() and not list(self.htr.glob(DEST.name + "*")):
                self.legacy(monkeypatch)
        elif what == "drop" and (runs := self.film_runs()):
            shutil.rmtree(self.htr / self.rnd.choice(runs))
        elif what == "reread":
            self.read(film, "", self.model())
        elif what == "side":
            self.read_side(film)
        elif what == "new":
            self.read(film, "", self.model(), name=f"novyi-{self.nonce}-{film}")
        elif what == "edit" and (pages := sorted(self.htr.glob(f"{DEST.name}*/*.txt"))):
            f = self.rnd.choice(pages)
            f.write_text(json.dumps({**json.loads(f.read_text(encoding="utf-8")), "pravka": True}),
                         encoding="utf-8")
        elif what == "undo" and (dest / J.JOURNAL).is_file():
            self.undo()
        elif what == "order":
            # Кадри справи прибрали руками, а частини назвали в іншому порядку.
            (dest / "_r2_frames.json").unlink(missing_ok=True)
            was, built = self.pieces, (dest / J.JOURNAL).is_file()
            self.pieces = was[1:] + was[:1]
            why = self.join()
            assert why or not built, "справу зібрано вдруге в іншому порядку"
            if built or why:
                self.pieces = was
        elif what == "follow" and (why := self.join()):
            self.follow(why)
        self.fresh()


@pytest.mark.parametrize("seed", SEEDS)
def test_bud_yakyi_poriadok_dii(space: Path, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
                                seed: int) -> None:
    svit = _Svit(space, seed)
    for _ in range(9):
        svit.step(monkeypatch)
