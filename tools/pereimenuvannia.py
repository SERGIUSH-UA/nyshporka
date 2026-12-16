"""Зібрати `src/nyshporka/karta/pereimenuvannia.tsv` — перейменування поселень за актами.

Тексти актів — з Вікіджерел (uk.wikisource.org): укази Президії Верховної Ради
УРСР, набрані зі сканів «Відомостей Верховної Ради УРСР». Вікіджерела тут носій;
у рядок набору йде сам акт: дата, де надруковано, адреса й версія сторінки.

Прив'язка до сучасного поселення — паком `places` каталогу (сучасна назва,
область, райони), правилом `karta.pereimenuvannia.pryviazaty`. Другі назви
Вікіданих у прив'язці участі не беруть.

Постанови Верховної Ради України 2015–2024 років — з офіційного сайту
zakon.rada.gov.ua (сторінка для друку); їхні номери — `POSTANOVY`. Другі назви
з каталогу ЦДІАК — із паку `geog`.

Запуск (мережа й паки):
    python tools/pereimenuvannia.py --places <places-wikidata-….sqlite> \
        [--geog <geog-cdiak.sqlite>] [--kesh <тека>]

Тека кешу тримає забрані сторінки, щоб повторний розбір не ходив у мережу.
Сервер відповідає 429 на часті запити — між сторінками пауза.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from nyshporka.geog.gazetteer import norm_name
from nyshporka.karta import pereimenuvannia as P

API = "https://uk.wikisource.org/w/api.php"
#: Якими словами шукати сторінки актів. Повнотекстовий пошук бачить і текст,
#: підставлений зі сторінок скану.
ZAPYTY = ('"іменувати село"', '"перейменувати село"', '"іменувати хутір"',
          "intitle:перейменування", "intitle:найменувань")
PAUZA = 2.5
#: Постанови про перейменування: номер у базі Ради (`-19` — VIII скликання, `-20` — IX).
#: Декомунізація 2015–2018, Софіївка 2021, дерусифікація 2024. Окремих постанов
#: 1986–2014 років тут немає — їх бракує в наборі.
POSTANOVY = ("825-19", "984-19", "1037-19", "1351-19", "1352-19", "1353-19", "1374-19",
             "1375-19", "1377-19", "1465-19", "1467-19", "1468-19", "1800-20", "3984-20")
BRAUZER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131 Safari/537.36"


def postanova(nomer: str, kesh: Path | None) -> str:
    """Текст постанови зі сторінки для друку. Сайт Ради відмовляє клієнтам без
    браузерного підпису, тож підпис звичайний."""
    f = kesh / f"rada-{nomer}.html" if kesh else None
    if f and f.is_file():
        return P.chystyi_tekst_rady(f.read_text(encoding="utf-8", errors="replace"))
    zapyt = urllib.request.Request(f"https://zakon.rada.gov.ua/laws/show/{nomer}/print",
                                   headers={"User-Agent": BRAUZER})
    with urllib.request.urlopen(zapyt, timeout=40) as r:
        syre = r.read().decode("utf-8", errors="replace")
    if f:
        f.write_text(syre, encoding="utf-8")
    time.sleep(PAUZA)
    return P.chystyi_tekst_rady(syre)


def druhi_nazvy(pak: Path) -> list[dict[str, str]]:
    con = sqlite3.connect(pak)
    con.row_factory = sqlite3.Row
    out: list[dict[str, str]] = []
    try:
        for r in con.execute("SELECT card, village_uk, uezd_gub, modern_place FROM places"):
            p = P.druha_nazva_cdiak(r["village_uk"] or "", r["modern_place"] or "")
            if p:
                out.append({**p, "data": "", "url": "", "revid": str(r["card"] or ""),
                            "drukovano": (r["uezd_gub"] or "").strip(),
                            "akt": "ЦДІАК України, зведений каталог метричних книг: "
                                   f"«{(r['village_uk'] or '').strip()}»"})
    finally:
        con.close()
    return out


def _api(**p: Any) -> dict[str, Any]:
    p["format"] = "json"
    zapyt = urllib.request.Request(API + "?" + urllib.parse.urlencode(p),
                                   headers={"User-Agent": "nyshporka-tools/1.0"})
    pomylka: Exception | None = None
    for sproba in range(5):
        try:
            with urllib.request.urlopen(zapyt, timeout=40) as r:
                return dict(json.load(r))
        except Exception as e:
            pomylka = e
            time.sleep(PAUZA * (sproba + 2))
    raise RuntimeError(f"Вікіджерела не відповіли: {pomylka}")


def tytuly() -> list[str]:
    out: dict[str, None] = {}
    for q in ZAPYTY:
        zsuv = 0
        while True:
            d = _api(action="query", list="search", srsearch=q, srlimit=500,
                     sroffset=zsuv, srnamespace=0)
            for x in d["query"]["search"]:
                out[x["title"]] = None
            if "continue" not in d:
                break
            zsuv = d["continue"]["sroffset"]
            time.sleep(PAUZA)
    return sorted(out)


def storinka(tytul: str, kesh: Path | None) -> dict[str, Any]:
    f = kesh / (hashlib.sha256(tytul.encode()).hexdigest()[:16] + ".json") if kesh else None
    if f and f.is_file():
        return dict(json.loads(f.read_text(encoding="utf-8")))
    d = _api(action="parse", page=tytul, prop="text|wikitext|revid")["parse"]
    s = {"title": tytul, "html": d["text"]["*"], "wt": d["wikitext"]["*"],
         "revid": str(d.get("revid") or "")}
    if f:
        f.write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")
    time.sleep(PAUZA)
    return s


def _shapka(wt: str, pole: str) -> str:
    m = re.search(rf"\|\s*{pole}\s*=\s*([^\n]*)", wt)
    return re.sub(r"\s+", " ", (m.group(1) if m else "").replace("\xa0", " ")).strip()


def _data(tytul: str) -> str:
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", tytul)
    return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}" if m else ""


def poselennia(pak: Path) -> dict[str, list[dict[str, Any]]]:
    con = sqlite3.connect(pak)
    con.row_factory = sqlite3.Row
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    try:
        for r in con.execute("SELECT qid, name_uk, admin, top FROM modern WHERE country='UA'"):
            out[norm_name(r["name_uk"])].append(dict(r))
    finally:
        con.close()
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--places", type=Path, required=True, help="пак поселень (sqlite)")
    ap.add_argument("--geog", type=Path, help="пак газетира ЦДІАК (sqlite) — другі назви")
    ap.add_argument("--kesh", type=Path, help="тека для забраних сторінок")
    ap.add_argument("--out", type=Path, default=P.NABIR)
    a = ap.parse_args()
    if a.kesh:
        a.kesh.mkdir(parents=True, exist_ok=True)
    sela = poselennia(a.places)
    riadky: list[dict[str, str]] = []
    prychyny: Counter[str] = Counter()
    aktiv = 0
    for tytul in tytuly():
        s = storinka(tytul, a.kesh)
        pary = P.rozibraty(P.chystyi_tekst(s["html"]), tytul)
        if not pary:
            continue
        aktiv += 1
        spilne = {"data": _data(tytul), "akt": _shapka(s["wt"], "назва_альт") or tytul,
                  "drukovano": _shapka(s["wt"], "примітки"),
                  # Адреса з номером версії коротка й веде рівно на той текст, який розібрано.
                  "url": f"https://uk.wikisource.org/w/index.php?oldid={s['revid']}",
                  "revid": s["revid"]}
        for p in pary:
            qid, chomu = P.pryviazaty(p, sela)
            prychyny[chomu] += 1
            riadky.append({**p, **spilne, "qid": qid})
    for nomer in POSTANOVY:
        tekst = postanova(nomer, a.kesh)
        shapka = P.shapka_postanovy(tekst)
        pary = P.rozibraty_postanovu(tekst)
        if not shapka or not pary:
            print(f"⚠ постанова {nomer}: не розібрано", file=sys.stderr)
            continue
        aktiv += 1
        spilne = {"data": shapka["data"], "akt": shapka["akt"], "drukovano": shapka["drukovano"],
                  "url": f"https://zakon.rada.gov.ua/laws/show/{nomer}", "revid": ""}
        for p in pary:
            qid, chomu = P.pryviazaty(p, sela)
            prychyny[chomu] += 1
            riadky.append({**p, **spilne, "qid": qid})
    for p in druhi_nazvy(a.geog) if a.geog else []:
        qid, chomu = P.pryviazaty(p, sela)
        prychyny["друга назва: " + chomu] += 1
        riadky.append({**p, "qid": qid})
    print(f"ланцюжків добудовано: {P.dobuduvaty_lantsiuzhky(riadky)}")
    riadky.sort(key=lambda r: (r["data"], r["oblast"], r["raion"], r["stara"], r["nova"]))
    with a.out.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=P.POLIA, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(riadky)
    print(f"актів {aktiv} · рядків {len(riadky)} · із поселенням "
          f"{sum(1 for r in riadky if r['qid'])} → {a.out}")
    for chomu, n in prychyny.most_common():
        print(f"  {n:5d}  {chomu}")


if __name__ == "__main__":
    main()
