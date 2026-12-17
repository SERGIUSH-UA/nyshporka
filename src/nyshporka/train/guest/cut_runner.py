"""Кропи рядків сторінки — ТІ САМІ, що бачив рушій під час прогону.

Гість середовища рушіїв: запускається інтерпретатором `.venv` рушіїв, де є
kraken і PIL, і не імпортує пакет. Раннер прогону вантажиться за шляхом як
модуль — щоб вирізка йшла тим самим `extract_polygons` (з випрямленням
рядка), що й на інференсі. Кроп для трену, вирізаний інакше, ніж кроп на
читанні, — це модель, яку вчать на одному, а питають про інше.

Приймач — не ключ кешу, а збіг РАМОК: кеш сегментації читається без звірки
параметрів, зате кожна рамка `<стор>.lines.json` прогону мусить знайтися серед
рамок, які він дає після фільтра ширини, — поштучно й у тому самому порядку.
Не обов'язково ВСІ: рядок, який модель прочитала порожнім, раннер викидає разом
із рамкою (PP- і PARSeq-гілка), тож рамок прогону буває менше, ніж кропів
сегментації (ф.259 кадр 0237: 46 кропів, 44 рамки). Кропи пишуться лише для
рамок прогону, `line_NNN` = рядок N тексту. До 17.12.2026 звірка вимагала
рівності, і такі сторінки мовчки йшли полігоном. Не знайшлась хоч одна рамка —
гість каже про це, і пакет ріже полігоном сам.

    <python рушіїв> cut_runner.py --runner <htr/runner.py> --image <скан>
        --orient 0 --seg <stem>.o0.seg.json.gz [--seg …] --lines-json <stem>.lines.json
        --out <тека сторінки> [--lift 0.15]

`--lift` — запас угору, частка медіанної висоти рядка: той самий `_lift_lines`
раннера, що `--pp-line-lift` на читанні (межа над базовою лінією піднімається,
рамки лишаються вихідними, тож звірка рамок не змінюється).

Друкує один рядок JSON: {"ok": true, "n": 41, "source": "seg_cache", "seg": "<файл>"}
або {"ok": false, "why": "…"}.
"""
import argparse
import gzip
import importlib.util
import json
import sys
from pathlib import Path


def _load_runner(path):
    spec = importlib.util.spec_from_file_location("nysh_htr_runner", str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["nysh_htr_runner"] = mod
    spec.loader.exec_module(mod)
    return mod


def _box_eq(x, y):
    if x is None or y is None:
        return x is y
    return [int(v) for v in x[:4]] == [int(v) for v in y[:4]]


def _match_boxes(have, want):
    """Індекси `have`, що по порядку дають `want`, або None.

    `have` — рамки кропів сегментації, `want` — рамки прогону: ті самі мінус рядки,
    прочитані порожніми (раннер викидає їх разом із рамкою). Рамки рядків сторінки
    різні, тож жадібний прохід однозначний.
    """
    if not want or len(want) > len(have):
        return None
    out, j = [], 0
    for i, x in enumerate(have):
        if j < len(want) and _box_eq(x, want[j]):
            out.append(i)
            j += 1
    return out if j == len(want) else None


def _run_narrow_widen(lines_json):
    """`narrow_widen` з мети прогону, якому належить геометрія; немає мети чи поля — 0."""
    meta = lines_json.parent / "_htr_meta.json"
    try:
        return float(json.loads(meta.read_text(encoding="utf-8")).get("narrow_widen") or 0.0)
    except (OSError, ValueError, AttributeError):
        return 0.0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runner", required=True, type=Path)
    ap.add_argument("--image", required=True, type=Path)
    ap.add_argument("--orient", type=int, default=0)
    ap.add_argument("--seg", action="append", default=[], type=Path,
                    help="кандидати кешу сегментації, у порядку спроб")
    ap.add_argument("--lines-json", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--enhanced", default="",
                    help="режим посилення, з яким прогін сегментував цю сторінку")
    ap.add_argument("--lift", type=float, default=0.0,
                    help="запас угору, частка висоти рядка (як --pp-line-lift читання)")
    args = ap.parse_args(argv)

    from PIL import Image

    R = _load_runner(args.runner)
    # 🔢 Правило вузьких рядків — те, з яким читався САМ прогін (мета поруч із геометрією):
    # старий прогін без поля читався без нього, і з дефолтом раннера кропи й рамки
    # розійшлися б із прочитаним.
    if hasattr(R, "NARROW_WIDEN"):
        R.NARROW_WIDEN[0] = _run_narrow_widen(args.lines_json)
    # 🗜 Геометрія буває стиснутою (`.lines.json.gz`, з 0.40.0) — за суфіксом.
    raw = args.lines_json.read_bytes()
    if args.lines_json.name.endswith(".gz"):
        raw = gzip.decompress(raw)
    want = json.loads(raw.decode("utf-8"))
    want_boxes = want.get("boxes") or []
    if not want_boxes:
        print(json.dumps({"ok": False, "why": "у .lines.json немає рамок"}))
        return 2

    with Image.open(args.image) as raw:
        im = raw.convert("RGB")
    im = R.rotated(im, args.orient)
    size = [im.width, im.height]
    if want.get("size") and [int(v) for v in want["size"]] != size:
        print(json.dumps({"ok": False,
                          "why": f"розмір зображення {size} не збігається з "
                                 f"розміром у прогоні {want['size']}"}))
        return 2

    tried = []
    for f in args.seg:
        if not f.is_file():
            continue
        try:
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                blob = json.load(fh)
            seg = R._seg_from_blob(blob["seg"])
        except Exception as exc:  # noqa: BLE001 — кандидат, не вирок
            tried.append(f"{f.name}: {type(exc).__name__}")
            continue
        key = blob.get("key") or {}
        cached_enh = str(key.get("enhanced") or "")
        # Кеш зберігає СИРУ сегментацію; рамки прогону — після постобробки.
        # Тому пробуємо і сиру, і зшиту (злиття розсічених baseline з дефолтами).
        variants = [("сира", seg)]
        if hasattr(R, "merge_split_lines"):
            try:
                merged, _n = R.merge_split_lines(seg)
                variants.append(("зшита", merged))
            except Exception:  # noqa: BLE001 — злиття не обов'язкове
                pass
        for label, cand in variants:
            crops = R._line_crops(im, cand, args.lift) if args.lift > 0 else R._line_crops(im, cand)
            boxes = list(getattr(R._line_crops, "boxes", []) or [])
            idx = _match_boxes(boxes, want_boxes)
            if idx is not None:
                args.out.mkdir(parents=True, exist_ok=True)
                for n, i in enumerate(idx):
                    crops[i].save(args.out / f"line_{n:03d}.png")
                print(json.dumps({"ok": True, "n": len(idx), "source": "seg_cache",
                                  "seg": str(f), "variant": label, "size": size,
                                  "lift": args.lift, "dropped_empty": len(boxes) - len(idx)},
                                 ensure_ascii=False))
                return 0
            tried.append(f"{f.name} ({label}): рамок {len(boxes)} проти "
                         f"{len(want_boxes)} у прогоні, або не ті")
        if args.enhanced and args.enhanced != cached_enh:
            tried.append(f"{f.name}: прогін сегментував цю сторінку з посиленням "
                         f"«{args.enhanced}», а кеш зберіг сегментацію без нього")
        elif cached_enh and not args.enhanced:
            tried.append(f"{f.name}: кеш від сегментації з посиленням «{cached_enh}», "
                         f"прогін ішов без нього")
        else:
            tried.append(f"{f.name}: кеш спільний на справу і, схоже, перезаписаний "
                         f"пізнішим прогоном з іншими параметрами")

    print(json.dumps({"ok": False, "why": "жоден кеш сегментації не дав тих самих "
                                          "рамок: " + ("; ".join(tried) or "кешу немає")},
                     ensure_ascii=False))
    return 3


if __name__ == "__main__":
    sys.exit(main())
