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
from collections.abc import Callable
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
          "lived": "щонайменше 121", "min(nums)": "12", "max(nums)": "40", "years[0]": "1860", "years[1]": "1870"}


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _texts(node: ast.AST | None, names: dict[str, list[str]],
           fn: ast.AST | None = None) -> list[str]:
    """Усі тексти, які може дати вираз: гілки `if` — окремо, змінні — зразком.

    `fn` — функція, у якій стоїть вираз: уривок фрази часто складають рядком
    вище (`tail = " Перечитати…" if … else ""`), і без цього фраза, у якій він
    стоїть, випадала б із перевірки мовчки.
    """
    def again(n: ast.AST) -> list[str]:
        return _texts(n, names, fn)

    if isinstance(node, ast.Constant):
        return [node.value] if isinstance(node.value, str) else []
    if isinstance(node, ast.BinOp):
        return [a + b for a in again(node.left) or ["X1"] for b in again(node.right) or ["X1"]]
    if isinstance(node, ast.IfExp):
        return again(node.body) + again(node.orelse)
    if isinstance(node, ast.BoolOp):
        return [s for v in node.values for s in again(v)]
    if isinstance(node, ast.JoinedStr):
        out = [""]
        for part in node.values:
            out = [a + b for a in out for b in again(part)]
        return out
    if isinstance(node, ast.FormattedValue):
        if isinstance(node.value, ast.IfExp):
            return again(node.value)
        src = ast.unparse(node.value)
        for name, values in names.items():
            if src.startswith(name + "["):
                return values
        if src == "died":
            return ["помер"]
        if isinstance(node.value, (ast.Name, ast.BoolOp)) and any(own := again(node.value)):
            return own
        return [SAMPLE.get(src, "7" if src.startswith("len(") else "X1")]
    if isinstance(node, ast.Name) and fn is not None:
        got = [s for n in ast.walk(fn) if isinstance(n, (ast.Assign, ast.AugAssign))
               and any(isinstance(t, ast.Name) and t.id == node.id
                       for t in getattr(n, "targets", None) or [n.target])
               for s in _texts(n.value, names)]
        return got if any(CYR.search(s) for s in got) else []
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


def _spoken(*methods: str) -> list[tuple[ast.Call, ast.AST]]:
    """Виклики `methods` в операціях, які кличе вікно, — разом із помічниками того ж модуля."""
    front = "\n".join(p.read_text(encoding="utf-8") for p in front_files()
                      if p.parent.name != "strings")
    out: list[tuple[ast.Call, ast.AST]] = []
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
            out += [(call, funcs[name]) for call in _calls(funcs[name], *methods)]
    return out


def _suggestions() -> list[str]:
    return [s for call, _fn in _spoken("suggest") if len(call.args) > 1
            for s in _texts(call.args[1], {})]


def _warnings() -> list[str]:
    """Застереження, крім призначених лише агентові: їх вікно не показує."""
    out: list[str] = []
    for call, fn in _spoken("warn"):
        level = [*call.args[2:], *(k.value for k in call.keywords if k.arg == "level")]
        if len(call.args) > 1 and not any("agent" in ast.unparse(n).lower() for n in level):
            out += _texts(call.args[1], {}, fn)
    # «у прочитаному» стоїть в іншій фразі, ніж «у {виписаних прізвищах}»: змінна
    # одна, а гілки різні, і навхрест їх сервер не складає.
    return [s for s in out if " у у " not in s and not s.endswith(": ") and "не знайшлось виписан" not in s
            and "не знайшлось місцях" not in s and "не знайшлось учасниках" not in s]


def _refusals() -> list[str]:
    return [s for call, fn in _spoken("fail") if call.args for s in _texts(call.args[0], {}, fn)]


def _far_texts() -> list[str]:
    """Застереження, текст яких складають інші модулі, — зібрані справжніми викликами.

    🔴 `_warnings` читає лише `ops*.py`: там на місці такого тексту стоїть змінна, і
    фраза без перекладу проходила б повз перевірку мовчки.
    """
    from nyshporka import pdfcount
    from nyshporka.cases import span, take
    from nyshporka.htr import form_text
    from nyshporka.htr import run as hrun
    from nyshporka.htr.bokovi import Bokovi
    from nyshporka.search import film_rest, narrow, povnota, textops
    from nyshporka.share.align import LABEL_TEXT

    named, looks = span.in_shifra("592-25-926-929"), span.in_name("dahmo_592_25_926_929")
    assert named and looks
    part = {f"DAKHMO 315-1-{i}": {"state": "part", "got": 5, "want": 10} for i in range(8)}
    films = [{"pages": 15, "runs": [{"name": "film-1", "pages": 15}],
              "why": "несе справи області: DAKHMO 315-1-1, DAKHMO 315-1-2"},
             {"pages": 20, "runs": [{"name": "film-2", "pages": 20}, {"name": "film-3", "pages": 3}],
              "why": "плівка того самого фонду, опис невідомий"}]
    out = [f"{s.why}. Ключ справи — за першою з них, тож віддавати й читати таку теку як одну "
           f"справу не можна. {span.fix('data/raw/x')}" for s in (named, looks)]
    out += [hrun.cells_auto_warning("автоматично: акти цивільного стану (P-1-1-5)"),
            hrun.cells_hint_text("1921"), form_text.missed_message("op1-spr-5", 9, 24),
            textops.as_surname_note(["Motria", "Hapka"]),
            textops.truncation_note([("прізвище", 60, 300), ("якорі", 20, 40)], 60, 500),
            pdfcount.describe({f"data/raw/{n}/x.pdf": 10**9 for n in "abcde"}),
            take.OPYS_ASSUMED.format(opys=1, fond=315, spr=5, repo="DAKHMO"),
            povnota.note(part, "315-1"), film_rest.note(films * 4),
            Bokovi(frames=["1"], planned=True).message(),
            Bokovi(frames=["1"], runs=["a", "b"], pages_aside=4, planned=True).message()]
    out += [text for _code, text in narrow.notes(
        {"label": "1850", "cases_kept": 700, "cases_listed": 900, "one_pass": True,
         "year_unknown": 2, "year_unknown_cases": ["315-1-5", "315-1-6"],
         "no_case_kept": 3, "no_case_skipped": 4})]
    return [*out, *LABEL_TEXT.values()]


def _far_static() -> list[str]:
    """Те саме для модулів, які без справжніх даних не викликати: тексти з їхнього коду."""
    def fields(rel: str, *names: str) -> list[str]:
        out: list[str] = []
        for fn in (n for n in ast.walk(_tree(SRC / rel)) if isinstance(n, ast.FunctionDef)):
            for n in ast.walk(fn):
                pairs = [(k.arg, k.value) for k in n.keywords] if isinstance(n, ast.Call) else (
                    [(getattr(k, "value", None), v) for k, v in zip(n.keys, n.values, strict=True)]
                    if isinstance(n, ast.Dict) else [])
                if isinstance(n, ast.Assign):
                    pairs = [(ast.unparse(n.targets[0]).split(".")[-1], n.value)]
                if isinstance(n, ast.Return) and fn.name in names:
                    pairs = [("why", n.value)]
                if isinstance(n, ast.Call) and getattr(n.func, "id", "") in names:
                    pairs += [("why", a) for a in n.args[1:2]]
                out += [s for key, v in pairs if key in ("why", "note") for s in _texts(v, {}, fn)]
        return out

    out = [f"5: {s}" for path in sorted((SRC / "fonds").rglob("*.py"))
           for s in fields(path.relative_to(SRC).as_posix())]
    out += [f"кадри ті самі: {s}" for s in fields("share/align.py", "Alignment")]
    out += fields("htr/pick.py", "ScriptGuess") + fields("search/selfcheck.py")
    out += fields("share/umovy.py", "_zviryty_profil", "_de_pryiniaty")
    out += fields("share/profile.py", "license_notice", "license_refusal")
    out += fields("cases/register.py", "key_mismatch") + fields("picker/native.py")
    out += fields("htr/view.py") + fields("picker/browse.py", "_say_denied")
    return [s for s in dict.fromkeys(out) if CYR.search(s)]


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
        # Приховану мову вікно не вмикає, але словник її живий — звіряємо й його.
        front = core / "strings.js"
        front.write_text(front.read_text(encoding="utf-8").replace(
            "const DISABLED = ['ru'];", "const DISABLED = [];"), encoding="utf-8")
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


@pytest.mark.parametrize(("group", "least"), [
    (_canon, 5), (_suggestions, 5), (_labels, 5), (_scopes, 5), (_models, 5),
    (_warnings, 200), (_refusals, 90)],
    ids=["canon", "suggestions", "labels", "scopes", "models", "warnings", "refusals"])
def test_every_server_phrase_is_translated(group, least: int, tmp_path: Path) -> None:
    phrases = sorted({s for s in group() if CYR.search(s)})
    assert len(phrases) >= least, "перелік фраз сервера спорожнів — тест нічого не стереже"
    out = _srv(tmp_path, "en", phrases)
    # Коди архівів вікно всіма мовами пише однаково — «ДАХмО», «ЦДІАК».
    left = [s for s, got in zip(phrases, out, strict=True)
            if got == s and not re.fullmatch(r"ARCHIUM \(\w+\)", s)]
    assert not left, "вікно покаже українською (додати чи поправити `srv.*`):\n" + "\n".join(left)


def test_no_server_phrase_comes_out_half_translated(tmp_path: Path) -> None:
    """Уривок («у прочитаному», «цей нуль нічого не доводить») — теж слова людині.

    Фраза, у якій переклалось усе, крім уривка, виглядає перекладеною, і тест
    вище її пропускає.
    """
    phrases = sorted({s for s in _warnings() + _refusals() if CYR.search(s)})
    left = [got for got in _srv(tmp_path, "en", phrases) if CYR.search(got)]
    assert not left, "\n".join(left)


def _code_texts() -> str:
    """Усі тексти пакета одним полотном: сусідні шматки зшито, на місці змінної — «⟦⟧»."""
    out: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        for n in ast.walk(_tree(path)):
            if isinstance(n, ast.JoinedStr):
                out.append("".join(v.value if isinstance(v, ast.Constant) else "⟦⟧"
                                   for v in n.values))
            elif isinstance(n, ast.Constant) and isinstance(n.value, str):
                out.append(n.value)
    return "\n".join(s for s in out if CYR.search(s))


def test_every_translated_error_is_still_said_by_the_code(tmp_path: Path) -> None:
    """`srv.x.*` — тексти винятків. Змінений у коді текст лишив би переклад без діла мовчки."""
    (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    _srv(tmp_path, "en", [])
    (tmp_path / "x.js").write_text(
        "const uk = (await import('./core/strings/uk.js')).default;\n"
        "process.stdout.write(JSON.stringify(Object.entries(uk).filter(([k]) => "
        "k.startsWith('srv.x.'))));\n", encoding="utf-8")
    res = subprocess.run(["node", str(tmp_path / "x.js")], capture_output=True, timeout=60)
    assert res.returncode == 0, res.stderr.decode("utf-8", "replace")[:800]
    pairs = json.loads(res.stdout.decode("utf-8"))
    assert len(pairs) >= 100
    code = _code_texts()
    gone = [(key, bit) for key, text in pairs for firm in re.split(r"\{\w+\}", text)
            for bit in re.split(r"(?<=[.:;]) ", firm) if len(bit) > 9 and bit.strip().rstrip(".") not in code]
    assert not gone, "цього тексту в коді вже немає:\n" + "\n".join(map(str, gone[:20]))


def test_the_errors_people_meet_are_translated(tmp_path: Path) -> None:
    """Справжні відмови: сайт архіву, неповне завантаження, шифра, тека поза простором."""
    from nyshporka.cases import register
    from nyshporka.sources.base import FetchResult, completeness
    from nyshporka.sources.http import HttpError, RedirectLoop, explain

    url = "https://archive.example/5"
    said = [explain(HttpError(f"{url}: HTTP {c}", status=c)) for c in (403, 404, 429, 502)]
    said.append(explain(RedirectLoop(url)))
    said += [completeness(FetchResult(dest=tmp_path, frames=n), want).message(
        FetchResult(dest=tmp_path, frames=n)) for n, want in ((0, 5), (3, 5), (3, None))]
    for raw in ("", "щось не те", "ДАХмО 315-1-8Справа"):
        with pytest.raises(register.RegisterError) as exc:
            register.parse_shifra(raw)
        said.append(f"RegisterError: {exc.value}")
    said += ["w1: код 1; w2: код 3; сторінок без тексту: 5",
             "w1: код 1 — але всі сторінки мають текст"]
    out = _srv(tmp_path, "en", said)
    # Зразки шифр у поясненні лишаються кирилицею навмисно: так їх і пишуть.
    left = [b for a, b in zip(said, out, strict=True)
            if a == b or re.search(r"[а-яіїєґ]{5,}", re.sub(r"“[^”]*”|«[^»]*»", "", b))]
    assert not left, "\n".join(left)


def test_an_unknown_sentence_stays_whole(tmp_path: Path) -> None:
    """Невідоме речення лишається українським цілком.

    🪤 Короткі зразки уривків («у прогоні …», «зібрано …», «… змінено …») ловили й
    чужі речення, що так починались: виходило «in run «X1» немає тексту…».
    """
    phrases = ["у прогоні «dahmo» немає тексту жодного кадру — це прогін іншої теки?",
               "у справі ДАХмО 315-1-5 щось пішло не так, і зразка для цього немає",
               "зібрано 40 рядків (39 різних), а сервер каже 41 — знімок не записано",
               "після переносу dahmo змінено файлів: 3 (a, b, c). Відкат затре цю роботу",
               "теки справи немає на диску: у прочитаному"]
    assert _srv(tmp_path, "en", phrases) == phrases
    known = ["у прогоні dahmo_315", "у справі ДАХмО 315-1-6959", "зібрано 40",
             "каталог справ змінено 23.10 00:27", "ф. 5: зібрано 40"]
    got = _srv(tmp_path, "en", known)
    assert all(a != b for a, b in zip(known, got, strict=True)), got


@pytest.mark.parametrize("lang", ["en", "pl", "ro", "fr", "de", "it", "es", "he", "ru"])
def test_every_pattern_is_caught_by_its_own_key(lang: str, tmp_path: Path) -> None:
    """Чужий коротший шаблон міг би перехопити фразу й дати переклад не від неї.

    Кожен шаблон словника дістає прикметні мітки на місце змінних — і мусить
    вернутись перекладом того самого ключа з тими самими мітками. Уривки, яких у
    фразі може не бути, проганяються й порожніми.
    """
    _srv(tmp_path, lang, [])
    (tmp_path / "all.js").write_text(
        f"globalThis.localStorage = {{ getItem: () => '{lang}' }};\n"
        """const { srv, t, STRINGS } = await import('./core/strings.js');
const MARK = { y: '1870', y1: '1871', y2: '1872', ver: 'v7', n1: '11', n2: '12',
               when: '23.10 00:27' };
const bad = [];
for (const [key, uk] of Object.entries(STRINGS.uk)) {
  if (!key.startsWith('srv.')) continue;
  for (const empty of [false, true]) {
    const put = (name) => (name === 'nar' ? (empty ? '' : ', роль «Zq»')
      : name === 'tail' ? (empty ? '' : 'Zqtail') : MARK[name] || `Zq${name}`);
    const fill = (text, f) => text.replace(/\\{(\\w+)\\}/g, (_m, name) => f(put(name)));
    const want = fill(t(key), srv).trim();
    const got = srv(fill(uk, (x) => x)).trim();
    if (got !== want) bad.push(`${key}: ${got} ≠ ${want}`);
  }
}
process.stdout.write(JSON.stringify(bad));
""", encoding="utf-8")
    res = subprocess.run(["node", str(tmp_path / "all.js")], capture_output=True, timeout=60)
    assert res.returncode == 0, res.stderr.decode("utf-8", "replace")[:800]
    bad = json.loads(res.stdout.decode("utf-8"))
    assert not bad, "\n".join(bad[:20])


def test_parts_inside_a_phrase_are_translated_too(tmp_path: Path) -> None:
    """Роль, вік і роки — частини речення: жодна не лишається українською."""
    out = _srv(tmp_path, "en", _canon())
    left = [s for s in out if CYR.search(s)]
    assert not left, "\n".join(left[:20])


def test_a_search_with_two_filters_is_translated_whole(tmp_path: Path) -> None:
    got = _srv(tmp_path, "en", ["не знайшлось у виписаних прізвищах, роль «мати», "
                                "тип запису «шлюб»: переглянуто 5 справ"])[0]
    assert got == ("nothing found in noted surnames, role “мати”, record type “шлюб”: "
                   "cases checked — 5")


def test_a_short_pattern_does_not_swallow_a_longer_phrase(tmp_path: Path) -> None:
    """🪤 «після {y}» — рік, а не початок будь-якої поради на «після»."""
    phrases = ["після 1860", "після вичитки — чексуми книги", "Роки смерті розходяться: 1850, після 1860",
               "Писар v32", "Писар прочитав"]
    out = _srv(tmp_path, "en", phrases)
    assert out[0] == "after 1860"
    assert out[1] == phrases[1] and out[4] == phrases[4]
    assert out[2].endswith("1850, after 1860") and "death" in out[2]
    assert out[3] == "Pysar v32"


@pytest.mark.parametrize(("source", "least"), [(_far_texts, 20), (_far_static, 90)])
def test_a_warning_worded_in_another_module_is_translated_too(
        tmp_path: Path, source: Callable[[], list[str]], least: int) -> None:
    said = source()
    assert len(said) >= least, "зразків замало — код переїхав, і тест не бачить фраз"
    # «ДАЧО» і «Архів:<код>» — імена, що лишаються собою будь-якою мовою.
    left = [s for s in _srv(tmp_path, "en", said)
            if CYR.search(s.replace("ДАЧО", "").replace("Архів:<код>", ""))]
    assert not left, "\n".join(left)


def test_the_note_about_an_ambiguous_letter_is_translated(tmp_path: Path) -> None:
    """Літери й прізвище в прикладі лишаються, а речення довкола — ні."""
    from nyshporka.core.profile import prereform_hint

    got = _srv(tmp_path, "en", [f"Увага: {prereform_hint('Лисенк')[1]}."])[0]
    assert got.startswith("Note: check") and "документом" not in got
