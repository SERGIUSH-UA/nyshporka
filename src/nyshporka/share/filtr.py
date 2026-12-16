"""Фільтр мотлоху Дзеркала: бал кожній групі вивантаженої видачі — «прізвище тут чи ні».

Модель — переранжувальник `hs-rerank-1` (ModernBERT, MIT), донавчений на історії
Супряги й Дзеркала (R3dz, 01.12.2026). Вона не шукає прізвище й не розрізняє роди: вона
відрізняє слово, що стоїть як прізвище людини, від волості, імені, формули «родилось …»
чи обривка. Заміри: на мірилі Дзеркала знімає 51 % мотлоху без жодної втрати
справжніх; на розмітці порталу AUC 0,905.

🔴 Фільтр лише впорядковує, а не вирішує. Групи не викидаються, порога в пакеті немає.
Точку «без втрат» міряли на одному прізвищі, тож на чужому прізвищі низький бал означає
«дивитись останнім», а не «не наше». Вердикт «не наш» виносить людина.

Рахує клієнт, на процесорі, без torch: ONNX через `onnxruntime` і токенізатор
`tokenizers` (extra `filtr`). Ваги (~470 МБ) — окремий пак у кеші, качається при
першому виклику. До переліку моделей читання (`packs.json`) пак навмисно не входить:
звідти рушій бере кандидатів на читання, а `nysh models get` качає все, чого бракує.

Заміри 05.12.2026: ONNX проти torch — розбіжність балу ≤ 1,5·10⁻⁵, порядок той самий
(500 вікон); токени `tokenizers` = токени `transformers` на 10 392 непорожніх вікнах;
процесор сервера — 21 мс на вікно в 2 потоки, 10 мс у 6.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nyshporka.setup.packs import Pack

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

#: Вид пака: тека `<кеш>/filtr`.
KIND = "filtr"
RELEASE = "dzerkalo-filtr-v1"
#: Як усі ваги від `weights-v4` (`LICENSE-MODELS.md`, 1.2); основа — `hindsight-ai/hs-rerank-1`, MIT.
LICENZIIA = "CC BY-NC-SA 4.0 з додатковим дозволом (LICENSE-MODELS.md); основа hs-rerank-1 — MIT"
MODEL = Pack(id="dzerkalo-filtr-r3dz-v1", kind=KIND, filename="dzerkalo_filtr_r3dz_v1.onnx",
             sha256="81e5e828d8f68b63a33082b8779747174c1ccc50b0d795659c4bbac1734ea362",
             size=456196980, release=RELEASE, label="Фільтр Дзеркала R3dz v1",
             license=LICENZIIA)
TOKENIZER = Pack(id="dzerkalo-filtr-r3dz-v1-tok", kind=KIND,
                 filename="dzerkalo_filtr_r3dz_v1_tokenizer.json",
                 sha256="42aeb54371e0049910e84e49f99111ca3beec22c8a1de9f99806fa8e4844ef42",
                 size=34363441, release=RELEASE, label="Токенізатор фільтра Дзеркала",
                 license=LICENZIIA)
PAKY = (MODEL, TOKENIZER)

#: Як у навчанні: пара (запит, вікно) обрізається до 384 токенів, пачками по 32.
MAKS_TOKENIV = 384
PACHKA = 32
#: Написань у запиті — як у навчанні (`mikro_rerank.zapyt`): перші шість.
NAPYSAN = 6
#: Потоків процесора типово: важке локально — не більше двох.
POTOKY = 2

POLE = "filtr"


def zapyt(prizvyshche: str, napysannia: Iterable[str] = ()) -> str:
    """Запит моделі. 🔴 Слово в слово як у навчанні: інший текст — інші бали."""
    forms = [f for f in napysannia if f][:NAPYSAN] or [prizvyshche]
    return (f"Запись о человеке с фамилией {prizvyshche} ({', '.join(forms)}) — фамилия стоит "
            f"как фамилия человека, а не имя, отчество, обрывок слова или название села")


def vikno(pr: dict[str, Any] | None) -> str:
    """Рядок прикладу з сусідами — так, як модель бачила його в навчанні.

    Дві форми видачі: `{line, context}` (блоки груп) і `{line, before, after}` (картки
    книг і `view=groups`, де сервер уже вирізав сусідів)."""
    if not pr:
        return ""
    line = str(pr.get("line") or "")
    kon = pr.get("context")
    if isinstance(kon, list):
        kon = [str(x) for x in kon]
        try:
            i = kon.index(line)
        except ValueError:
            i = len(kon) // 2
        return " / ".join(x for x in kon[max(0, i - 1):i + 2] if x)
    return " / ".join(x for x in (str(pr.get("before") or ""), line, str(pr.get("after") or ""))
                      if x)


def stan() -> dict[str, Any]:
    """Чи стоїть extra і чи на місці ваги — без завантаження."""
    from nyshporka.setup import packs

    out: dict[str, Any] = {"extra": True, "vahy": all(packs.verify(p) for p in PAKY),
                           "teka": str(packs.target_dir(KIND)),
                           "rozmir_mb": round(sum(p.size for p in PAKY) / 2**20)}
    try:
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
    except ImportError:
        out["extra"] = False
    return out


def zavantazhyty(on_progress: Callable[..., None] | None = None) -> list[Path]:
    """Ваги фільтра: що вже ціле — не качається; sha256 звіряє `packs.fetch`."""
    from nyshporka.setup import packs

    return [packs.fetch(p, on_progress=on_progress) for p in PAKY]


def tokenizator(tok: Any) -> Any:
    """Токенізатор з обрізанням до `MAKS_TOKENIV` і доповненням до найдовшого в пачці.

    `tokenizers` 1.0 (15.12.2026) прибрав `enable_truncation`/`enable_padding`: обрізання й
    доповнення ставляться властивостями `truncation`/`padding`, а кодує незмінний
    `CompiledTokenizer` з `compile()`. До 1.0 кодує сам `Tokenizer`. Налаштування ті самі:
    `longest_first`, обрізання й доповнення праворуч, `<pad>` з id 0."""
    if hasattr(tok, "compile"):
        from tokenizers import Padding, Truncation

        tok.truncation = Truncation(MAKS_TOKENIV, strategy="longest_first")
        tok.padding = Padding(pad_id=0, pad_token="<pad>")
        return tok.compile()
    tok.enable_truncation(max_length=MAKS_TOKENIV, strategy="longest_first")
    tok.enable_padding(pad_id=0, pad_token="<pad>")
    return tok


class Filtr:
    """Сесія моделі. Один об'єкт на файл: ваги вантажаться ~2 с."""

    def __init__(self, potoky: int = POTOKY) -> None:
        try:
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError as exc:
            from nyshporka.setup import update as U

            raise RuntimeError("фільтру потрібен extra `filtr` (onnxruntime, tokenizers). Поставити: "
                               + U.how_to_update(add=("filtr",))) from exc
        from nyshporka.setup import packs

        if not all(packs.verify(p) for p in PAKY):
            raise RuntimeError("ваг фільтра немає або вони не цілі: nysh share filtr --vahy")
        self.tok = tokenizator(Tokenizer.from_file(str(packs.path_of(TOKENIZER))))
        o = ort.SessionOptions()
        o.intra_op_num_threads = max(1, potoky)
        o.inter_op_num_threads = 1
        self.s = ort.InferenceSession(str(packs.path_of(MODEL)), o,
                                      providers=["CPUExecutionProvider"])

    def baly(self, zp: str, vikna: list[str]) -> list[float]:
        import numpy as np

        out: list[float] = []
        for i in range(0, len(vikna), PACHKA):
            enc = self.tok.encode_batch([(zp, v) for v in vikna[i:i + PACHKA]])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            got = self.s.run(["logits"], {"input_ids": ids, "attention_mask": mask})[0]
            out += [round(float(x), 4) for x in got[:, 0]]
        return out


def _prochytaty(fayl: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    shapka: dict[str, Any] = {}
    items: list[dict[str, Any]] = []
    with fayl.open(encoding="utf-8") as f:
        for riadok in f:
            if not riadok.strip():
                continue
            it = json.loads(riadok)
            if "header" in it and not items and not shapka:
                shapka = it["header"]
                continue
            items.append(it)
    return shapka, items


def _hrupa_chy_kartka(it: dict[str, Any]) -> str:
    if isinstance(it.get("lines"), list):
        return "kartka"
    if "example" in it and "group_id" in it:
        return "hrupa"
    raise ValueError("у файлі не групи й не картки Дзеркала: вивантажте "
                     "vyklyk-rezultat --param view=groups (або view=books) --vse --do <файл>")


def rozibraty(fayl: Path, kudy: Path, *, prizvyshche: str = "",
              napysannia: Iterable[str] = (), potoky: int = POTOKY,
              filtr: Filtr | None = None) -> dict[str, Any]:
    """Бал кожній групі (рядку картки) вивантаження й файл, упорядкований за балом.

    Групи: від найвищого балу до найнижчого. Картки: рядки в картці — за балом, картки —
    за найвищим рядком. Нічого не викидається: у новому файлі стільки ж елементів."""
    shapka, items = _prochytaty(fayl)
    if not items:
        raise ValueError("у файлі немає груп")
    vydy = {_hrupa_chy_kartka(it) for it in items}
    if len(vydy) > 1:
        raise ValueError("у файлі впереміш групи й картки")
    pr = prizvyshche or str(shapka.get("surname") or "")
    if not pr:
        raise ValueError("у шапці файла немає прізвища: назвіть --prizvyshche")
    zp = zapyt(pr, list(napysannia))
    vid = vydy.pop()
    tsili: list[dict[str, Any]] = ([it for it in items] if vid == "hrupa"
                                   else [rd for it in items for rd in it["lines"]])
    vikna = [vikno(t.get("example") if vid == "hrupa" else t) for t in tsili]
    t0 = time.monotonic()
    f = filtr or Filtr(potoky)
    # Без рядка прикладу оцінювати нічого: такий елемент дістає `None` і йде в кінець
    # файла окремо від мотлоху — фільтр про нього нічого не каже.
    z_tekstom = [i for i, v in enumerate(vikna) if v]
    for t in tsili:
        t[POLE] = None
    for i, b in zip(z_tekstom, f.baly(zp, [vikna[i] for i in z_tekstom]), strict=True):
        tsili[i][POLE] = b
    sek = round(time.monotonic() - t0, 1)
    if vid == "hrupa":
        items.sort(key=_poriadok)
    else:
        for it in items:
            it["lines"].sort(key=_poriadok)
            it[POLE] = max((r[POLE] for r in it["lines"] if r[POLE] is not None), default=None)
        items.sort(key=_poriadok)
    shapka = {**shapka, POLE: {"model": MODEL.id, "zapyt": zp, "eksperymentalno": True,
                               "poriadok": "від найвищого балу: внизу — найімовірніший мотлох; "
                                           "нічого не прибрано"}}
    kudy.parent.mkdir(parents=True, exist_ok=True)
    with kudy.open("w", encoding="utf-8", newline="\n") as w:
        w.write(json.dumps({"header": shapka}, ensure_ascii=False) + "\n")
        for it in items:
            w.write(json.dumps(it, ensure_ascii=False) + "\n")
    otsineni = sorted((t for t in tsili if t[POLE] is not None), key=lambda t: -t[POLE])
    return {"fayl": str(kudy), "vyd": vid, "elementiv": len(items), "otsineno": len(otsineni),
            "porozhnikh_vikon": len(tsili) - len(otsineni), "sekund": sek, "zapyt": zp,
            "mediana": otsineni[len(otsineni) // 2][POLE] if otsineni else None,
            "naivyshchi": [_korotko(t, vid) for t in otsineni[:5]],
            "naynyzhchi": [_korotko(t, vid) for t in otsineni[::-1][:5]]}


def _poriadok(x: dict[str, Any]) -> tuple[int, float]:
    """Від найвищого балу до найнижчого; неоцінені (`None`) — після всіх."""
    b = x.get(POLE)
    return (1, 0.0) if b is None else (0, -b)


def _korotko(t: dict[str, Any], vid: str) -> dict[str, Any]:
    pr = t.get("example") if vid == "hrupa" else t
    gid = t.get("group_id") if vid == "hrupa" else (t.get("group_ids") or [None])[0]
    return {"group_id": gid, "word": t.get("word"), "bal": t[POLE],
            "line": str((pr or {}).get("line") or "")[:120]}
