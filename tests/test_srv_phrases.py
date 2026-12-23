"""Фрази сервера у вікні: кожну має ловити саме її ключ `srv.*`.

Поради, зауваги перевірки канону, назви джерел і моделей сервер пише
українською — їх читають агент і термінал. Вікно упізнає їх за точним текстом
(`core/strings.js`, `srv`) і показує переклад.

🔴 Зв'язок тримається на однаковому тексті у двох місцях, і рветься тихо:
поправлене в Python слово вертає людині українську фразу посеред її мови, а
помилки немає ніде. Тому тексти тут беруться з самого коду сервера.
"""
from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from _front import FRONT_DIR, front_files

pytestmark = pytest.mark.skipif(shutil.which("node") is None,
                                reason="node немає — виконати фронт нічим")

SRC = FRONT_DIR.parents[1]
CYR = re.compile(r"[а-яіїєґ]{3,}", re.I)

#: Чим підставити змінну частину, щоб фраза стала такою, яку пише сервер.
#: Не названа тут змінна дістає `X1`.
SAMPLE = {"lat": "50.1", "lon": "30.2", "b": "до 1850", "d": "після 1860", "m": "1870",
          "cb": "між 1850 і 1860", "said": "1850, після 1860", "late": "1900",
          "early": "1910", "wed": "щонайбільше 12", "aged": "щонайменше 60",
          "lived": "щонайменше 121"}


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _texts(node: ast.AST | None, names: dict[str, list[str]]) -> list[str]:
    """Усі тексти, які може дати вираз: гілки `if` — окремо, змінні — зразком."""
    if isinstance(node, ast.Constant):
        return [node.value] if isinstance(node.value, str) else []
    if isinstance(node, ast.BinOp):
        return [a + b for a in _texts(node.left, names) for b in _texts(node.right, names)]
    if isinstance(node, ast.IfExp):
        return _texts(node.body, names) + _texts(node.orelse, names)
    if isinstance(node, ast.JoinedStr):
        out = [""]
        for part in node.values:
            out = [a + b for a in out for b in _texts(part, names)]
        return out
    if isinstance(node, ast.FormattedValue):
        if isinstance(node.value, ast.IfExp):
            return _texts(node.value, names)
        src = ast.unparse(node.value)
        for name, values in names.items():
            if src.startswith(name + "["):
                return values
        if src == "died":
            return ["помер"]
        return [SAMPLE.get(src, "7" if src.startswith("len(") else "X1")]
    return []


def _calls(tree: ast.AST, *names: str) -> list[ast.Call]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call)
            and getattr(n.func, "attr", getattr(n.func, "id", "")) in names]


def _canon() -> list[str]:
    """Речення зауваг канону, які вікно показує (довідкові `INFO` — ні)."""
    from nyshporka.canon import check

    names = {"_ROLE_UK": sorted(set(check._ROLE_UK.values())),
             "_FACT_UK": sorted(check._FACT_UK.values())}
    out = [say.format(late="до 1850", early="1860") for *_x, say in check._EVENT_ORDER]
    for call in _calls(_tree(SRC / "canon" / "check.py"), "add"):
        if call.args and ast.unparse(call.args[0]) == "'INFO'":
            continue
        for kw in call.keywords:
            if kw.arg == "say":
                out += _texts(kw.value, names)
    # «Батько помер» — «Мати померла»: рід дає інша змінна, і навхрест їх немає.
    return [s.replace("Мати помер ", "Мати померла ") for s in out
            if not re.match(r"(Чоловік|Дружина|Гіпотетич\w+ \w+) помер ", s)]


def _suggestions() -> list[str]:
    """Поради операцій, які кличе вікно, — разом із помічниками того ж модуля."""
    front = "\n".join(p.read_text(encoding="utf-8") for p in front_files()
                      if p.parent.name != "strings")
    out: list[str] = []
    for tree in map(_tree, sorted(SRC.rglob("ops*.py"))):
        funcs = {n.name: n for n in ast.walk(tree)
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        todo = []
        for fn in funcs.values():
            for deco in fn.decorator_list:
                if (isinstance(deco, ast.Call) and getattr(deco.func, "id", "") == "op"
                        and re.search(rf"['\"`]{re.escape(ast.literal_eval(deco.args[0]))}['\"`]",
                                      front)):
                    todo.append(fn.name)
        seen: set[str] = set()
        while todo:
            name = todo.pop()
            if name in seen or name not in funcs:
                continue
            seen.add(name)
            todo += [n.id for n in ast.walk(funcs[name]) if isinstance(n, ast.Name)]
            for call in _calls(funcs[name], "suggest"):
                if len(call.args) > 1:
                    out += _texts(call.args[1], {})
    return out


def _labels() -> list[str]:
    """Назви джерел, збирачів і зразків відмінювання — усе, що стоїть у `label`."""
    from nyshporka.core.morph import PARADIGMS

    out = [p.label for p in PARADIGMS.values()]
    for folder in ("sources", "fonds/collect"):
        for path in sorted((SRC / folder).glob("*.py")):
            for cls in (n for n in ast.walk(_tree(path)) if isinstance(n, ast.ClassDef)):
                out += [n.value.value for n in cls.body if isinstance(n, ast.Assign)
                        and ast.unparse(n.targets[0]) == "label"
                        and isinstance(n.value, ast.Constant)]
    return out


def _scopes() -> list[str]:
    """Що саме охоплює джерело — рядок поруч із назвою на екрані «Каталоги»."""
    from nyshporka.catalog.store import installed
    from nyshporka.sources import sitecases, sks

    out = [p.note for p in installed(sks.DOMAIN) if p.note]
    label = next(n for n in ast.walk(_tree(Path(sitecases.__file__)))
                 if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "self.label")
    out += _texts(label.value, {})
    for path in sorted((SRC / "sources").glob("*.py")):
        for d in (n for n in ast.walk(_tree(path)) if isinstance(n, ast.Dict)):
            for key, value in zip(d.keys, d.values, strict=True):
                if isinstance(key, ast.Constant) and key.value == "scope":
                    out += _texts(value, {})
    return [s for s in out if s != "X1"]


def _models() -> list[str]:
    packs = json.loads((SRC / "setup" / "data" / "packs.json").read_text(encoding="utf-8"))
    return [part for p in packs["packs"] if p.get("kind") == "model"
            for part in p["label"].split(" — ")]


def _srv(tmp_path: Path, lang: str, phrases: list[str]) -> list[str]:
    """Те саме `srv`, що у вікні, виконане в node мовою `lang`."""
    core = tmp_path / "core"
    if not core.exists():
        (core / "strings").mkdir(parents=True)
        (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")
        for src in [FRONT_DIR / "core" / "strings.js",
                    *(FRONT_DIR / "core" / "strings").glob("*.js")]:
            twin = core / src.relative_to(FRONT_DIR / "core")
            twin.write_bytes(src.read_bytes())
    (tmp_path / "in.json").write_text(json.dumps(phrases), encoding="utf-8")
    (tmp_path / "run.js").write_text(
        "import { readFileSync } from 'node:fs';\n"
        f"globalThis.localStorage = {{ getItem: () => '{lang}' }};\n"
        "const { srv, LANG } = await import('./core/strings.js');\n"
        "const all = JSON.parse(readFileSync(new URL('./in.json', import.meta.url), 'utf8'));\n"
        "process.stdout.write(JSON.stringify({ LANG, out: all.map(srv) }));\n", encoding="utf-8")
    res = subprocess.run(["node", str(tmp_path / "run.js")], capture_output=True, timeout=60)
    assert res.returncode == 0, res.stderr.decode("utf-8", "replace")[:800]
    got = json.loads(res.stdout.decode("utf-8"))
    assert got["LANG"] == lang
    return got["out"]


@pytest.mark.parametrize("group", [_canon, _suggestions, _labels, _scopes, _models],
                         ids=["canon", "suggestions", "labels", "scopes", "models"])
def test_every_server_phrase_is_translated(group, tmp_path: Path) -> None:
    phrases = sorted({s for s in group() if CYR.search(s)})
    assert len(phrases) >= 5, "перелік фраз сервера спорожнів — тест нічого не стереже"
    out = _srv(tmp_path, "en", phrases)
    # Коди архівів вікно всіма мовами пише однаково — «ДАХмО», «ЦДІАК».
    left = [s for s, got in zip(phrases, out, strict=True)
            if got == s and not re.fullmatch(r"ARCHIUM \(\w+\)", s)]
    assert not left, "вікно покаже українською (додати чи поправити `srv.*`):\n" + "\n".join(left)


def test_empty_screens_speak_the_language_of_the_window(tmp_path: Path) -> None:
    """Перший день: читати, гортати й зводити ще нема чого — і це каже сервер."""
    codes = {"nothing_read_yet", "no_library_yet", "no_registry_yet"}
    phrases = [t for p in sorted(SRC.rglob("ops*.py")) for call in _calls(_tree(p), "warn")
               if len(call.args) > 1 and isinstance(call.args[0], ast.Constant)
               and call.args[0].value in codes for t in _texts(call.args[1], {})]
    phrases += [t for call in _calls(_tree(SRC / "core" / "vcs.py"), "VcsError")
                for t in _texts(call.args[0], {}) if "history setup" in t]
    phrases = sorted(set(phrases))
    assert len(phrases) >= 4
    left = [s for s in _srv(tmp_path, "en", phrases) if CYR.search(s)]
    assert not left, "\n".join(left)


def test_parts_inside_a_phrase_are_translated_too(tmp_path: Path) -> None:
    """Роль, вік і роки — частини речення: жодна не лишається українською."""
    out = _srv(tmp_path, "en", _canon())
    left = [s for s in out if CYR.search(s)]
    assert not left, "\n".join(left[:20])


def test_a_short_pattern_does_not_swallow_a_longer_phrase(tmp_path: Path) -> None:
    """🪤 «після {y}» — рік, а не початок будь-якої поради на «після»."""
    phrases = ["після 1860", "після вичитки — чексуми книги", "Роки смерті розходяться: 1850, після 1860",
               "Писар v32", "Писар прочитав"]
    out = _srv(tmp_path, "en", phrases)
    assert out[0] == "after 1860"
    assert out[1] == phrases[1] and out[4] == phrases[4]
    assert out[2].endswith("1850, after 1860") and "death" in out[2]
    assert out[3] == "Pysar v32"
