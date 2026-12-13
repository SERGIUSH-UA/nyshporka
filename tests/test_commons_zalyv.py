"""🖼 Заливка на Commons: клієнт API, назва й сторінка опису, що можна віддати, PDF, CLI.

Мережі немає: Commons підмінено `httpx.MockTransport`, який веде себе як MediaWiki API
(токени, stash частинами, publish, imageinfo). Справжня заливка публічна й назавжди — її тест
не робить ніколи.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest
from PIL import Image

from nyshporka.commons_zalyv import api as A
from nyshporka.commons_zalyv import pdf as P
from nyshporka.commons_zalyv import sprava as S
from nyshporka.commons_zalyv import tekst as T

# ── підмінений Commons ───────────────────────────────────────────────────────


def _polia(request: httpx.Request) -> dict[str, str]:
    """Поля запиту: GET — з адреси, POST — з тіла (urlencoded чи multipart)."""
    if request.method == "GET":
        return dict(request.url.params)
    body = request.content
    ctype = request.headers.get("content-type", "")
    if "multipart" in ctype:
        out = {}
        for m in re.finditer(rb'name="([^"]+)"(?:; filename="[^"]*")?\r\n(?:[^\r\n]+\r\n)*\r\n(.*?)\r\n--',
                             body, re.S):
            out[m.group(1).decode()] = m.group(2).decode("latin-1")
        return out
    return {k: v[0] for k, v in parse_qs(body.decode()).items()}


class FakeCommons:
    def __init__(self, *, warn_on_publish: dict[str, Any] | None = None,
                 poll: bool = False) -> None:
        self.warn = warn_on_publish
        self.poll = poll
        self.stash = bytearray()
        self.files: dict[str, bytes] = {}
        self.calls: list[dict[str, str]] = []
        self.login_ok = True
        self.rights = ["read", "edit", "upload", "autoconfirmed"]
        #: Ключ частин; після фонового збирання Commons видає НОВИЙ ключ зібраного файла.
        self.key = "FK-chunks"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        f = _polia(request)
        self.calls.append(f)
        assert "ignorewarnings" not in f, "ignorewarnings не шлемо ніколи"
        act = f.get("action")
        if act == "query" and f.get("meta") == "tokens":
            key = "logintoken" if f.get("type") == "login" else "csrftoken"
            return httpx.Response(200, json={"query": {"tokens": {key: "TOK+\\"}}})
        if act == "query" and f.get("meta") == "userinfo":
            return httpx.Response(200, json={"query": {"userinfo": {"rights": self.rights}}})
        if act == "login":
            if not self.login_ok:
                return httpx.Response(200, json={"login": {"result": "Failed",
                                                           "reason": "Incorrect password"}})
            return httpx.Response(200, json={"login": {"result": "Success",
                                                       "lgusername": f["lgname"].split("@")[0]}})
        if act == "query" and f.get("list") == "allimages":
            names = [n[5:] for n, b in self.files.items()
                     if hashlib.sha1(b).hexdigest() == f["aisha1"]]
            return httpx.Response(200, json={"query": {"allimages": [{"name": n} for n in names]}})
        if act == "query" and f.get("prop") == "imageinfo":
            t = f["titles"]
            if t not in self.files:
                return httpx.Response(200, json={"query": {"pages": [{"title": t, "missing": True}]}})
            return httpx.Response(200, json={"query": {"pages": [{"title": t, "imageinfo": [{
                "sha1": hashlib.sha1(self.files[t]).hexdigest(),
                "descriptionurl": "https://commons.wikimedia.org/wiki/" + t.replace(" ", "_")}]}]}})
        if act == "upload" and f.get("checkstatus"):
            assert f["filekey"] == self.key
            self.key = "FK-assembled"
            return httpx.Response(200, json={"upload": {"result": "Success", "filekey": self.key}})
        if act == "upload" and f.get("stash"):
            off = int(f["offset"])
            assert off == len(self.stash)
            self.stash += f["chunk"].encode("latin-1")
            if len(self.stash) < int(f["filesize"]):
                return httpx.Response(200, json={"upload": {"result": "Continue",
                                                            "offset": len(self.stash),
                                                            "filekey": self.key}})
            if not self.poll:
                self.key = "FK-assembled"
            return httpx.Response(200, json={"upload": {
                "result": "Poll" if self.poll else "Success", "filekey": self.key}})
        if act == "upload" and f.get("filekey"):
            assert f["token"] == "TOK+\\"
            if f["filekey"] != self.key:
                return httpx.Response(200, json={"error": {"code": "stashfilenotfound",
                                                           "info": f["filekey"]}})
            if self.warn:
                return httpx.Response(200, json={"upload": {"result": "Warning",
                                                            "warnings": self.warn}})
            self.files["File:" + f["filename"]] = bytes(self.stash)
            self.text = f["text"]
            return httpx.Response(200, json={"upload": {"result": "Success",
                                                        "filename": f["filename"]}})
        return httpx.Response(200, json={"error": {"code": "unknown", "info": str(f)}})


def _commons(fake: FakeCommons) -> A.Commons:
    return A.Commons(client=httpx.Client(transport=httpx.MockTransport(fake)),
                     sleep=lambda _s: None)


# ── API ──────────────────────────────────────────────────────────────────────


def test_zalyvka_chastynamy_i_zvirka_sha1(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(A, "CHUNK", 1000)
    fail = tmp_path / "x.pdf"
    fail.write_bytes(b"%PDF-1.7\n" + bytes(range(256)) * 10)
    fake = FakeCommons(poll=True)
    with _commons(fake) as c:
        assert c.uviity("Ivan@nyshporka", "secret") == "Ivan"
        z = c.zalyty(fail, "File:ДАЖО 178-51-549. 1847. Книга.pdf", "TEXT", "comment")
    assert z.nazva == "File:ДАЖО 178-51-549. 1847. Книга.pdf"
    assert z.sha1 == A.sha1_faila(fail) and z.nove
    assert z.url.startswith("https://commons.wikimedia.org/wiki/File:")
    chastyn = [x for x in fake.calls if x.get("stash")]
    assert len(chastyn) == 3, "2569 байтів частинами по 1000"
    assert fake.files[z.nazva] == fail.read_bytes()


def test_poperedzhennia_zupyniaie(tmp_path: Path) -> None:
    fail = tmp_path / "x.pdf"
    fail.write_bytes(b"%PDF-1.7 abc")
    fake = FakeCommons(warn_on_publish={"exists": "X.pdf"})
    with _commons(fake) as c, pytest.raises(A.Poperedzhennia, match="уже є"):
        c.uviity("Ivan@b", "p")
        c.zalyty(fail, "X.pdf", "T", "c")
    assert not fake.files


def test_vkhid_vidmova(tmp_path: Path) -> None:
    fake = FakeCommons()
    fake.login_ok = False
    with _commons(fake) as c, pytest.raises(A.ZalyvError, match="не впустив"):
        c.uviity("Ivan@b", "bad")


def test_dublikat_za_sha1(tmp_path: Path) -> None:
    fake = FakeCommons()
    fake.files["File:Old.pdf"] = b"%PDF same"
    with _commons(fake) as c:
        assert c.za_sha1(hashlib.sha1(b"%PDF same").hexdigest()) == ["File:Old.pdf"]
        assert c.fail("File:Nope.pdf") is None


# ── назва й сторінка ─────────────────────────────────────────────────────────


def test_nazva_rozbyraie_nash_chytach() -> None:
    from nyshporka.sources.commons import shifra_of_title

    a = T.arkhiv("DAZHO")
    n = T.nazva_spravy(a, "178", "51", "549", 1847, 1849, "Метричні книги: Брацлав / [копія]")
    assert n == "File:ДАЖО 178-51-549. 1847-1849. Метричні книги- Брацлав - копія.pdf"
    sh = shifra_of_title(n[5:])
    assert sh == {"archive": "DAZHO", "fond": "178", "inv": "51", "spr": "549"}


def test_nazva_v_mezhakh_240_baitiv() -> None:
    n = T.nazva_spravy(T.arkhiv("DAHMO"), "315", "1", "8559", 1861, 1861, "Довга назва " * 60)
    assert len(n[5:].encode("utf-8")) <= T.MAX_NAZVA_BAITIV and n.endswith("….pdf")


def test_storinka_opysu() -> None:
    a = T.arkhiv("DAZHO")
    t = T.storinka(a, opys_tekst="ДАЖО 178-51-549. 1847. A|B [[x]] </nowiki>", fond="R-6129",
                   opys="51", spr="549", rik_vid=1847, rik_do=1849)
    assert "{{Archive Ukraine|ДАЖО|Р-6129|51|549}}" in t
    assert "{{other date|between|1847|1849}}" in t
    assert "|author=Державний архів Житомирської області" in t
    assert "{{uk|1=<nowiki>ДАЖО 178-51-549. 1847. A|B [[x]] </nowiki>}}" in t
    assert "{{PD-Ukraine}}" in t


def test_ne_ukrainskyi_arkhiv() -> None:
    with pytest.raises(A.ZalyvError, match="лише для українських"):
        T.arkhiv("AGAD")


# ── що можна віддати ─────────────────────────────────────────────────────────

SOHODNI = datetime(2026, 12, 1, tzinfo=UTC)


def _sprava(tmp_path: Path, **pasport: Any) -> Path:
    teka = tmp_path / "dazho_178" / "spr-549"
    teka.mkdir(parents=True)
    for i, c in enumerate([(200, 50, 50), (50, 50, 200)], 1):
        Image.new("RGB", (600, 800), c).save(teka / f"IMG_{i:04d}.jpg", quality=80, dpi=(300, 300))
    side = {"shifra": "ДАЖО 178-51-549", "title": "Метрична книга", "year_from": 1847,
            "year_to": 1849, **pasport}
    (teka / "_source.json").write_text(json.dumps(side, ensure_ascii=False), encoding="utf-8")
    return teka


def test_vlasna_zyomka_ide(tmp_path: Path) -> None:
    s = S.pereviryty(_sprava(tmp_path), sohodni=SOHODNI)
    assert s.shyfra == "ДАЖО 178-51-549" and (s.rik_vid, s.rik_do) == (1847, 1849)
    assert len(s.kadry) == 2
    assert s.nazva_failu == "File:ДАЖО 178-51-549. 1847-1849. Метрична книга.pdf"


@pytest.mark.parametrize(("pasport", "prychyna"), [
    ({"dgs": "004123456"}, "онлайн-джерела"),
    ({"fetched_url": "https://archium.dahmo.gov.ua/file-viewer/1/"}, "онлайн-джерела"),
    ({"links": [{"url": "https://example.org/x", "role": "scans"}]}, "онлайн-джерела"),
    ({"commons_title": "File:X.pdf"}, "онлайн-джерела"),
    ({"rendered_from": ["x.pdf"]}, "онлайн-джерела"),
    ({"private": True}, "приватною"),
    ({"year_from": 1940, "year_to": 1952}, "молодша за 75"),
    ({"year_from": None, "year_to": None}, "роки справи невідомі"),
    ({"title": ""}, "немає назви"),
    ({"shifra": "AGAD 1-2-3"}, "українських"),
])
def test_vidmovy(tmp_path: Path, pasport: dict[str, Any], prychyna: str) -> None:
    with pytest.raises(A.ZalyvError, match=prychyna):
        S.pereviryty(_sprava(tmp_path, **pasport), sohodni=SOHODNI)


def test_mezha_75_rokiv_vkliuchno(tmp_path: Path) -> None:
    assert S.pereviryty(_sprava(tmp_path, year_from=1951, year_to=1951), sohodni=SOHODNI)


def test_zapys_u_pasport_ide_v_pul(tmp_path: Path) -> None:
    from nyshporka.share.publish import _refs_from_sidecar

    s = S.pereviryty(_sprava(tmp_path), sohodni=SOHODNI)
    url = "https://commons.wikimedia.org/wiki/File:ДАЖО_178-51-549._1847-1849._Метрична_книга.pdf"
    S.zapysaty(s, s.nazva_failu, url, user="Ivan", sha1="ab", storinok=2)
    side = json.loads(s.pasport.read_text(encoding="utf-8"))
    assert side["shifra"] == "ДАЖО 178-51-549" and side["commons_zalyto"]["khto"] == "Ivan"
    assert _refs_from_sidecar(s.teka)[0]["source"] == "commons"
    with pytest.raises(S.Vidmova, match="онлайн-джерела"):
        S.pereviryty(s.teka, sohodni=SOHODNI)


# ── PDF ──────────────────────────────────────────────────────────────────────


def test_pdf_bez_perestyskannia(tmp_path: Path) -> None:
    import pypdfium2 as pdfium

    teka = _sprava(tmp_path)
    kadry = sorted(teka.glob("*.jpg"))
    out = tmp_path / "s.pdf"
    assert P.zibraty(kadry, out) == 2
    blob = out.read_bytes()
    assert all(k.read_bytes() in blob for k in kadry), "JPEG мусить лягти в PDF байт у байт"
    d = pdfium.PdfDocument(str(out))
    try:
        assert len(d) == 2
        w, h = d[0].get_size()
        assert (round(w), round(h)) == (144, 192), "600×800 пікселів при 300 dpi"
    finally:
        d.close()


def test_pdf_lyshe_jpeg(tmp_path: Path) -> None:
    p = tmp_path / "a.png"
    Image.new("RGB", (10, 10)).save(p)
    with pytest.raises(A.ZalyvError, match="лише зйомка JPEG"):
        P.zibraty([p], tmp_path / "x.pdf")


# ── CLI ──────────────────────────────────────────────────────────────────────


def test_cli_sukhyi_i_vidmova_ahentovi(tmp_path: Path) -> None:
    """CliRunner — не термінал: без `--sukhyi` команда відмовляє ще до обліку й PDF."""
    from typer.testing import CliRunner

    from nyshporka import cli as C

    teka = _sprava(tmp_path)
    r = CliRunner().invoke(C.app, ["commons", "sprava", str(teka), "--sukhyi"])
    assert r.exit_code == 0, r.output
    assert "1847-1849. Метрична книга.pdf" in r.output
    assert "{{Archive Ukraine|ДАЖО|178|51|549}}" in r.output
    assert "нічого не залито" in r.output
    r = CliRunner().invoke(C.app, ["commons", "sprava", str(teka)])
    assert r.exit_code == 1 and "лише людина" in r.output


def test_cli_login_lyshe_v_terminali() -> None:
    from typer.testing import CliRunner

    from nyshporka import cli as C

    r = CliRunner().invoke(C.app, ["commons", "login"])
    assert r.exit_code == 1 and "лише людина" in r.output


# ── власник: скани описів ────────────────────────────────────────────────────


def _rows() -> list[dict[str, Any]]:
    return [{"peredacha": 7, "vyd": "skan", "imia": "opys.pdf", "bytes": 12,
             "sha256": hashlib.sha256(b"%PDF opys").hexdigest(),
             "sha1": hashlib.sha1(b"%PDF opys").hexdigest(),
             "meta": {"repo": "CDIAK", "fond": "39", "opys": "2", "storinok": "5"},
             "url": "https://r2.example/x"}]


def test_vlasnyk_sukhyi_prohin(monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from nyshporka.opysy import cli as OC
    from nyshporka.opysy import remote as R

    monkeypatch.setattr(R, "peredachi", lambda **_k: {"rows": _rows()})
    r = CliRunner().invoke(OC.app, ["peredachi", "zalyty"])
    assert r.exit_code == 0, r.output
    assert "File:ЦДІАК фонд 39 опис 2.pdf" in r.output
    assert "{{Archive Ukraine|ЦДІАК|39|2}}" in r.output and "нічого не залито" in r.output


def test_vlasnyk_zalyvaie_i_zapysuie_adresu(monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from nyshporka.commons_zalyv import oblik
    from nyshporka.opysy import cli as OC
    from nyshporka.opysy import remote as R

    fake = FakeCommons()
    zapysano: list[tuple[int, str]] = []
    monkeypatch.setattr(R, "peredachi", lambda **_k: {"rows": _rows()})
    monkeypatch.setattr(R, "peredachu_zavantazhyty",
                        lambda _u, kudy, _s: Path(kudy).write_bytes(b"%PDF opys") and 9)
    monkeypatch.setattr(R, "skan_na_commons",
                        lambda pid, url: zapysano.append((pid, url)) or {"text": "ok"})
    monkeypatch.setattr(oblik, "vziaty", lambda: oblik.Oblik("Owner@b", "pw"))
    spravzhnii = A.Commons
    monkeypatch.setattr(A, "Commons", lambda: spravzhnii(
        client=httpx.Client(transport=httpx.MockTransport(fake)), sleep=lambda _s: None))
    r = CliRunner().invoke(OC.app, ["peredachi", "zalyty", "--zalyty"])
    assert r.exit_code == 0, r.output
    assert fake.files["File:ЦДІАК фонд 39 опис 2.pdf"] == b"%PDF opys"
    assert zapysano == [(7, "https://commons.wikimedia.org/wiki/File:ЦДІАК_фонд_39_опис_2.pdf")]


# ── знахідки першої перевірки (01.12.2026) ───────────────────────────────────


def test_prava_svizhyi_akaunt_i_botpassword(tmp_path: Path) -> None:
    """Фільтр Commons 281 не пускає PDF без «confirmed» у правах — сказати ДО збирання PDF."""
    fake = FakeCommons()
    with _commons(fake) as c:
        c.uviity("Ivan@b", "p")
        c.perevirka_prav()
        fake.rights = ["read", "edit", "upload"]
        with pytest.raises(A.ZalyvError, match="старшим за 4 дні"):
            c.perevirka_prav()
        fake.rights = ["read", "edit", "autoconfirmed"]
        with pytest.raises(A.ZalyvError, match="Upload new files"):
            c.perevirka_prav()


def test_vidmova_filtra_zrozumila() -> None:
    def h(_r: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": {"code": "abusefilter-disallowed",
                                                   "info": "Prevent uploads of PDF files"}})

    c = A.Commons(client=httpx.Client(transport=httpx.MockTransport(h)), sleep=lambda _s: None)
    with pytest.raises(A.ZalyvError, match="молодших за 4 дні"):
        c.za_sha1("x")


def _exif_kadr(p: Path, orient: int) -> None:
    im = Image.new("RGB", (600, 800), (90, 90, 90))
    ex = im.getexif()
    ex[0x0112] = orient
    im.save(p, quality=80, dpi=(300, 300), exif=ex.tobytes())


def test_pdf_povorot_z_exif_i_bait_u_bait(tmp_path: Path) -> None:
    import pypdfium2 as pdfium

    kadry = []
    for i, o in enumerate((1, 6, 3, 8)):
        p = tmp_path / f"{i}.jpg"
        _exif_kadr(p, o)
        kadry.append(p)
    out = tmp_path / "s.pdf"
    P.zibraty(kadry, out)
    blob = out.read_bytes()
    assert all(k.read_bytes() in blob for k in kadry), "поворот — сторінкою, не перекодуванням"
    d = pdfium.PdfDocument(str(out))
    try:
        assert [d[i].get_rotation() for i in range(4)] == [0, 90, 180, 270]
    finally:
        d.close()


def test_pdf_dzerkalnyi_exif_vidmova(tmp_path: Path) -> None:
    p = tmp_path / "m.jpg"
    _exif_kadr(p, 2)
    with pytest.raises(A.ZalyvError, match="дзеркальна"):
        P.zibraty([p], tmp_path / "x.pdf")


def test_pdf_toi_samyi_naboir_toi_samyi_fail(tmp_path: Path) -> None:
    """Повтор після збою мусить упізнати вже залите за SHA-1 — PDF без випадкових дат і /ID."""
    import time

    import pypdfium2 as pdfium

    kadry = sorted(_sprava(tmp_path).glob("*.jpg"))
    # Файл більший за два вікна правки (2 × 64 КБ): дата в голові, /ID у хвості, посередині кадри.
    # На малому файлі все вміщалось в одне вікно, і вада «правимо лише хвіст» не ловилась.
    import random
    shum = tmp_path / "shum.jpg"
    Image.frombytes("RGB", (400, 400), random.Random(1).randbytes(400 * 400 * 3)).save(shum, quality=95)
    kadry.append(shum)
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    P.zibraty(kadry, a)
    time.sleep(1.1)
    P.zibraty(kadry, b)
    assert a.stat().st_size > 3 * (1 << 16)
    assert A.sha1_faila(a) == A.sha1_faila(b)
    d = pdfium.PdfDocument(str(a))
    try:
        assert len(d) == 3
    finally:
        d.close()


def test_kuplena_zyomka_formoiu_bought_case(tmp_path: Path) -> None:
    """Справжня форма прийому купленої зйомки: кадри в `pages/`, `nysh case` пише `_source.json`,
    `meta.json` — джерело рядком, бекап, відбитки кадрів. Адреси немає — справа йде."""
    teka = tmp_path / "dahmo_230" / "op3-spr-13"
    (teka / "pages").mkdir(parents=True)
    for i in range(1, 3):
        Image.new("RGB", (60, 80)).save(teka / "pages" / f"{i:05d}.jpg")
    (teka / "pages" / "_source.json").write_text(json.dumps({
        "shifra": "ДАХмО 230-3-13", "title": "Ревізька казка", "year_from": 1802,
        "year_to": 1841}, ensure_ascii=False), encoding="utf-8")
    (teka / "meta.json").write_text(json.dumps({
        "archive": "ДАХмО", "fond": "230", "inv": "3", "spr": "13",
        "source": "зйомка на замовлення (приватна)", "backup": "G:/Мій диск/backup/raw/x",
        "pages": [{"page": 1, "file": "00001.jpg", "sha256": "ab"}]}, ensure_ascii=False),
        encoding="utf-8")
    s = S.pereviryty(teka, sohodni=SOHODNI)
    assert len(s.kadry) == 2 and s.shyfra == "ДАХмО 230-3-13"
    s2 = S.pereviryty(teka / "pages", sohodni=SOHODNI)
    assert s2.pasport.name == "_source.json" and s2.kadry == s.kadry


@pytest.mark.parametrize("meta", [
    {"source": "FamilySearch", "dgs": "008123456"},                 # завантажувач FamilySearch
    {"source": "Wikimedia Commons"},                                # cases.acquire.write_meta
    {"source": "зйомка", "files": [{"file": "x.pdf",
                                    "source_url": "https://commons.wikimedia.org/wiki/File:X.pdf"}]},
    {"source": "зйомка", "nevidome_pole": {"de": "https://example.org/scan/1"}},
    {"source": "FamilySearch"},
])
def test_online_dzherelo_v_meta_json(tmp_path: Path, meta: dict[str, Any]) -> None:
    teka = _sprava(tmp_path)
    (teka / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(A.ZalyvError, match="онлайн-джерела"):
        S.pereviryty(teka, sohodni=SOHODNI)


def test_zavelyka_sprava_do_zghody(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(A, "MAX_FILE", (64 << 20) + 10)
    with pytest.raises(A.ZalyvError, match="ділити на томи"):
        S.pereviryty(_sprava(tmp_path), sohodni=SOHODNI)


def test_arkhiv_za_napysanniam() -> None:
    assert T.arkhiv("ЦДІАК").code == T.arkhiv("CDIAK").code == "CDIAK"


def test_skan_opysu_v_pasporti_ne_dzherelo_kadriv(tmp_path: Path) -> None:
    """442-300-3: замовна зйомка ЦДІАК, а `opys_scan` — посилання на скан ОПИСУ на Commons."""
    teka = _sprava(tmp_path, opys_scan="https://commons.wikimedia.org/wiki/File:ЦДІАК_фонд_442.pdf",
                   order="data/letters/x.md",
                   downloaded_via="замовлення цифрових копій у ЦДІАК")
    assert S.pereviryty(teka, sohodni=SOHODNI).kadry


def test_movnyi_shablon_za_nazvoiu() -> None:
    for nazva, kod in [("Сведения об однодворцах Ольгопольского уезда", "ru"),
                       ("Метрическая книга", "ru"), ("Ревизская сказка", "ru"),
                       ("Метрична книга", "uk"), ("Сповідні відомості", "uk"),
                       ("Метричні книги костелів Брацлавського деканату", "uk"),
                       ("Книга Брацлавського деканату", "uk"),
                       ("Księga metrykalna", "pl"), ("Liber baptisatorum", "la")]:
        assert T.mova(nazva) == kod, nazva
    a = T.arkhiv("CDIAK")
    assert "{{ru|1=<nowiki>ЦДІАК" in T.storinka(a, opys_tekst="ЦДІАК 442-300-3. Сведения",
                                                fond="442", opys="300", mova="ru")


class _ObryvPislia(FakeCommons):
    """Commons публікує файл, а відповідь на публікацію губиться в дорозі."""

    def __init__(self, *, chuzhyi: bool = False) -> None:
        super().__init__()
        self.chuzhyi = chuzhyi
        self.obryvy = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        f = _polia(request)
        publikatsiia = (f.get("action") == "upload" and f.get("filekey")
                        and not f.get("stash") and not f.get("checkstatus"))
        if publikatsiia and f["filekey"] == self.key:
            super().__call__(request)
            if self.chuzhyi:
                self.files["File:" + f["filename"]] = b"%PDF-1.7 not ours"
            self.key = "FK-spozhyto"          # тимчасовий файл спожито публікацією
            self.obryvy += 1
            raise httpx.ReadTimeout("відповідь загубилась", request=request)
        return super().__call__(request)


def test_obryv_pislia_publikatsii_ne_zbii(tmp_path: Path) -> None:
    """🔴 Повтор публікації після обриву дістає «ключ не знайдено»: файл уже
    опубліковано. Доти це звалось збоєм, і людина заливала справу вдруге."""
    fail = tmp_path / "x.pdf"
    fail.write_bytes(b"%PDF-1.7 abc")
    fake = _ObryvPislia()
    with _commons(fake) as c:
        c.uviity("Ivan@b", "p")
        z = c.zalyty(fail, "File:X.pdf", "T", "c")
    assert fake.obryvy == 1 and z.nove and z.sha1 == A.sha1_faila(fail)


def test_obryv_i_chuzhyi_fail_pid_nazvoiu_tse_zbii(tmp_path: Path) -> None:
    fail = tmp_path / "x.pdf"
    fail.write_bytes(b"%PDF-1.7 abc")
    with _commons(_ObryvPislia(chuzhyi=True)) as c, pytest.raises(A.ZalyvError):
        c.uviity("Ivan@b", "p")
        c.zalyty(fail, "File:X.pdf", "T", "c")
