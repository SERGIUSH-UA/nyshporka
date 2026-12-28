"""Кроки заливки на диску й звіт пачки, що спить на стелі пулу.

22.12.2026: людина віддавала сотні справ із `share push --wait`, і пачка вперлась у
денну норму. З результату було видно лише «publish», без кроку й коду, на диску —
саме подія `pack`, а дві години сну нічим не відрізнялись від зависання.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, ClassVar

import pytest

from nyshporka import ops as O
from nyshporka.share import batch as B
from nyshporka.share import catalog, kroky, upload
from nyshporka.sources.http import RETRY_AFTER_PAD_S, HttpError

HOME = "https://nyshporka.online/v1"
PIDPYS = "X-Amz-" + "Signature=SEKRET"
NORMA = {"text": "Денна норма внесків вичерпана. Спробуйте завтра або напишіть нам.",
         "exceeded": ["contributions"], "retry_after": 7440,
         "contributions": 1000, "contributions_cap": 1000,
         "bytes": 96_636_764, "bytes_cap": 21_474_836_480}


class _Manifest:
    case: ClassVar[dict[str, str]] = {"key_local": "DAZHO/1/1/5", "shifra": "ДАЖО 1-1-5"}
    shifra = "ДАЖО 1-1-5"

    def as_json(self) -> dict[str, Any]:
        return {}


@pytest.fixture
def fail_krokiv(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    f = tmp_path / "derived" / kroky.FILE
    monkeypatch.setattr(kroky, "path", lambda: f)
    return f


def _riadky(f: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def paket(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    from nyshporka.share import bundle

    p = tmp_path / "p.nyshtext"
    p.write_bytes(b"bytes")
    monkeypatch.setattr(bundle, "read_manifest", lambda _p, **_k: _Manifest())
    monkeypatch.setattr(catalog, "may_send_key", lambda home, explicit=False: True)
    monkeypatch.setattr(upload, "STAN_PAUZA", 0.0)
    monkeypatch.setattr(upload, "POVTOR_COMPLETE_PAUZA", 0.0)
    monkeypatch.setattr(upload, "_zapasnyi_put", lambda url, blob, tok: False)
    monkeypatch.setattr(upload, "_zvit_pro_zbii", lambda *a, **k: None)
    monkeypatch.setattr(upload, "_put", lambda url, blob: None)
    monkeypatch.setattr(upload, "_request", _pul_pryimaie)
    return p


def _pul_pryimaie(method: str, url: str, **kw: Any) -> dict[str, Any]:
    if "/contributions/" not in url:
        return {"contribution": 1337,
                "upload": {"text": f"https://r2.example/kliuch/text.nyshtext?{PIDPYS}"}}
    return {"ready": True, "status": "nove"}


def _norma_429(*a: Any, **k: Any) -> Any:
    """Пул, що відбиває кожен запит денною нормою, — через справжній `_request`."""
    class _F:
        def post(self, url: str, **kw: Any) -> Any:
            raise HttpError(f"{url}: HTTP 429", status=429, retry_after=7440.0,
                            body=json.dumps({"detail": NORMA}))
    return _F()


# ── кроки на диску ──────────────────────────────────────────────────────────

def test_kozhen_krok_liahaie_na_dysk(paket: Path, fail_krokiv: Path) -> None:
    upload.publish(paket, base=HOME, auth="k")
    rows = _riadky(fail_krokiv)
    assert [r["step"] for r in rows] == ["manifest", "register", "put_text", "complete"]
    assert all(r["event"] == kroky.STEP and r["ok"] is True and r["at"] for r in rows)
    reg, put, comp = rows[1:]
    assert (reg["method"], reg["url"]) == ("POST", f"{HOME}/contributions")
    assert reg["case_key"] == "DAZHO/1/1/5" and reg["file"] == "p.nyshtext"
    assert (put["method"], put["url"], put["bytes"]) == ("PUT", "https://r2.example", 5)
    assert comp["url"] == f"{HOME}/contributions/1337/complete"
    assert comp["contribution"] == 1337


def test_pidpys_i_prychyna_zaminy_na_dysk_ne_potrapliaiut(
        paket: Path, fail_krokiv: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Підписане посилання дає писати в сховище від імені внеску."""
    def _put(url: str, blob: bytes) -> None:
        raise upload.UploadError(f"сховище не прийняло байти: {url} не відповідає")

    monkeypatch.setattr(upload, "_put", _put)
    with pytest.raises(upload.UploadError) as ei:
        upload.publish(paket, base=HOME, auth="KLIUCH", replaces=5, why="таємна причина")
    raw = fail_krokiv.read_text(encoding="utf-8")
    assert "SEKRET" not in raw and "X-Amz" not in raw and "KLIUCH" not in raw
    assert "таємна" not in raw and "why=" not in raw and "%D1" not in raw
    assert "сховище не прийняло байти: https://r2.example/kliuch/text.nyshtext" in raw
    assert ei.value.krok == "put_text"
    assert not any("?" in str(r.get("url")) for r in ei.value.etapy)


def test_vidmova_429_na_reiestratsii(paket: Path, fail_krokiv: Path,
                                     monkeypatch: pytest.MonkeyPatch) -> None:
    """Те, про що питала людина: який саме запит повертає 429 і на скільки."""
    monkeypatch.undo()
    monkeypatch.setattr(kroky, "path", lambda: fail_krokiv)
    from nyshporka.share import bundle

    monkeypatch.setattr(bundle, "read_manifest", lambda _p, **_k: _Manifest())
    monkeypatch.setattr(catalog, "may_send_key", lambda home, explicit=False: True)
    monkeypatch.setattr(catalog, "_fetcher", _norma_429)
    with pytest.raises(upload.UploadError) as ei:
        upload.publish(paket, base=HOME, auth="k")
    row = _riadky(fail_krokiv)[-1]
    assert (row["step"], row["ok"], row["status"], row["retry_after"]) == (
        "register", False, 429, 7440)
    assert row["error"].startswith("HTTP 429: Денна норма внесків вичерпана")
    assert ei.value.krok == "register"
    assert ei.value.norma["contributions_cap"] == 1000
    assert ei.value.norma["exceeded"] == ["contributions"]


def test_pislia_perezapusku_portalu_vydno_chym_skinchylos(
        paket: Path, fail_krokiv: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Без окремого рядка прийнята справа лишалась би з «complete — відмова 502»."""
    def _request(method: str, url: str, **kw: Any) -> dict[str, Any]:
        if url.endswith("/complete"):
            raise upload.UploadError("HTTP 502", status=502)
        return _pul_pryimaie(method, url)

    monkeypatch.setattr(upload, "_request", _request)
    monkeypatch.setattr(upload, "_stan_vnesku", lambda home, tok, v: {"ready": True})
    got = upload.publish(paket, base=HOME, auth="k")
    assert got["after_restart"] is True
    complete, znovu = _riadky(fail_krokiv)[-2:]
    assert (complete["step"], complete["ok"], complete["status"]) == ("complete", False, 502)
    assert (znovu["step"], znovu["ok"], znovu["result"]) == ("complete_again", True, "accepted")


def test_zlamanyi_zapys_ne_chipaie_zalyvky(paket: Path, tmp_path: Path,
                                           monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Слід не має права коштувати байтів: диск повний, тека зайнята — заливка йде."""
    zaviada = tmp_path / "ne-teka"
    zaviada.write_text("файл на місці теки", encoding="utf-8")
    monkeypatch.setattr(kroky, "path", lambda: zaviada / kroky.FILE)
    assert upload.publish(paket, base=HOME, auth="k")["ready"] is True


def test_fail_krokiv_maie_mezhu(fail_krokiv: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kroky, "MAX_BYTES", 400)
    for i in range(30):
        kroky.record(kroky.STEP, step="register", n=i)
    staryi = fail_krokiv.with_name(kroky.FILE_OLD)
    assert fail_krokiv.stat().st_size < 600 and staryi.stat().st_size < 600
    # Найсвіжіше — у поточному файлі, і жоден рядок не розрізано навпіл.
    assert _riadky(fail_krokiv)[-1]["n"] == 29
    assert _riadky(staryi)[-1]["n"] == _riadky(fail_krokiv)[0]["n"] - 1


def test_kroky_z_kilkokh_potokiv_ne_hubliatsia(fail_krokiv: Path) -> None:
    def _pyshy(k: int) -> None:
        for i in range(15):
            kroky.record(kroky.STEP, step="register", who=k, n=i)

    potoky = [threading.Thread(target=_pyshy, args=(k,)) for k in range(6)]
    for t in potoky:
        t.start()
    for t in potoky:
        t.join()
    assert len(_riadky(fail_krokiv)) == 90


@pytest.mark.parametrize("url, lyshe_host, chekaiemo", [
    (f"https://b.r2.example/a/b?{PIDPYS}", True, "https://b.r2.example"),
    ("https://nyshporka.online/v1/contributions?why=x", False,
     "https://nyshporka.online/v1/contributions"),
    ("https://imia:parol@localhost:8080/v1", False, "https://localhost:8080/v1"),
    ("", False, ""), ("не адреса", False, ""), ("http://[zlamana", False, ""),
])
def test_adresa_bez_zaivoho(url: str, lyshe_host: bool, chekaiemo: str) -> None:
    assert kroky.adresa(url, lyshe_host=lyshe_host) == chekaiemo


# ── пачка: крок у рядку, стеля числами ──────────────────────────────────────

class _Pul:
    """Підставна заливка: `mezha` справ проходить, далі — 429 з денною нормою."""

    def __init__(self, mezha: int | None = None) -> None:
        self.mezha = mezha
        self.lezhyt: list[str] = []
        self.pohani: set[str] = set()

    def __call__(self, path: Any, **kw: Any) -> dict[str, Any]:
        name = Path(path).name
        if name in self.pohani:
            raise upload.UploadError("HTTP 400: ворота не пропустили", status=400)
        if self.mezha is not None and len(self.lezhyt) >= self.mezha:
            exc = upload.UploadError("HTTP 429: Денна норма внесків вичерпана.\nпул просить",
                                     status=429, retry_after=7440)
            exc.krok = "register"
            exc.norma = {k: NORMA[k] for k in catalog.NORMA_POLIA}
            raise exc
        self.lezhyt.append(name)
        return {"outcome": upload.VIDDANO, "contribution": len(self.lezhyt), "etapy": []}


@pytest.fixture
def pul(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fail_krokiv: Path) -> _Pul:
    from nyshporka.share import journal
    from nyshporka.share import publish as PUB

    p = _Pul()
    monkeypatch.setattr(PUB, "pack", lambda scope, dest=None, **kw: {
        "path": f"/outbox/{scope.replace('/', '_')}.nyshtext",
        "manifest": {"case": {"shifra": f"ШИФРА {scope}"}},
        "gates": {"passed": True, "warnings": [], "refusals": []}, "opys_check": []})
    monkeypatch.setattr(upload, "publish", p)
    monkeypatch.setattr(upload, "token", lambda: "t0k")
    monkeypatch.setattr(journal, "journal_path", lambda: tmp_path / "journal.jsonl")
    monkeypatch.setattr(B, "CHEKATY", (0,))
    return p


def _spravy(n: int) -> list[dict[str, Any]]:
    return [{"case": f"A/1/{i}"} for i in range(1, n + 1)]


def test_riadok_nazyvaie_krok_i_steliu(pul: _Pul, fail_krokiv: Path) -> None:
    pul.mezha = 1
    env = O.call("share.push", {"cases": ["A/1/1", "A/1/2", "A/1/3"], "jobs": 1})
    d = env.data
    row = d["rows"][1]
    assert (row["stage"], row["step"], row["status"]) == (B.PUBLISH, "register", 429)
    assert "step" not in d["rows"][0], "у відданої справи відмови немає"
    assert d["rate_limited"]["norma"]["contributions"] == 1000
    assert d["steps_log"] == str(fail_krokiv)
    assert B.riadok(row, 2, 3).startswith("✗ 2/3 ШИФРА A/1/2 · заливка, реєстрація: HTTP 429")
    stelia = next(w.text for w in env.warnings if w.code == "rate_limited")
    assert "(1000 із 1000 справ за 24 год)" in stelia


def test_norma_kazhe_lyshe_pro_vycherpane() -> None:
    assert B.norma_slovamy(NORMA) == " (1000 із 1000 справ за 24 год)"
    assert B.norma_slovamy({**NORMA, "exceeded": ["bytes"], "bytes": 21_474_836_480}) == (
        " (20.0 із 20.0 ГБ за 24 год)")
    # Старий пул чисел не дає, і вигадувати їх нема з чого.
    assert B.norma_slovamy(None) == B.norma_slovamy({}) == ""
    assert B.norma_slovamy({"exceeded": ["subscriptions"]}) == ""


# ── `--wait`: звіт, поки пачка спить ────────────────────────────────────────

def test_pachka_shcho_spyt_kazhe_do_kotroi_i_skilky_lyshylos(
        pul: _Pul, fail_krokiv: Path) -> None:
    """🔴 Дві години тиші не відрізнити від зависання."""
    pul.mezha = 2
    pul.pohani = {"A_1_1.nyshtext"}
    skazano: list[str] = []
    pauzy: list[float] = []

    def _son(sec: float) -> None:
        pauzy.append(sec)
        pul.mezha = None

    got = B.viddaty_dochekuiuchys(_spravy(7), jobs=1, sleep=_son, say=skazano.append)
    assert sum(pauzy) == got["waited_sec"] == 7440 + RETRY_AFTER_PAD_S
    assert max(pauzy) == B.PULS_WAIT_S

    lich = "віддано 2 · не віддано 1 · лишилось 4 із 7"
    khid = [x for x in skazano if x[0] in "⏸⏳▶"]
    assert khid[0] == ("⏸ HTTP 429: Денна норма внесків вичерпана. "
                       "(1000 із 1000 справ за 24 год)")
    assert khid[1].startswith("⏸ чекаю до ") and khid[1].endswith(f"(124 хв) · {lich}")
    nahaduvannia = [x for x in khid if x[0] == "⏳"]
    assert len(nahaduvannia) == len(pauzy) - 1
    assert "ще 114 хв" in nahaduvannia[0] and "ще 4 хв" in nahaduvannia[-1]
    assert all(x.endswith(lich) for x in nahaduvannia)
    assert khid[-1] == f"▶ продовжую · {lich}"
    assert got["summary"]["viddano"] == 6 and got["failed"] == ["A/1/1"]


def test_son_vydno_na_dysku_bez_riadkiv_khodu(pul: _Pul, fail_krokiv: Path) -> None:
    """Під `--json` чи з відкинутим stderr стан пачки видно у файлі кроків."""
    pul.mezha = 1
    zasnula: list[dict[str, Any]] = []

    def _son(sec: float) -> None:
        zasnula.append(_riadky(fail_krokiv)[-1])     # рядок є вже ПІД ЧАС сну
        pul.mezha = None

    B.viddaty_dochekuiuchys(_spravy(3), jobs=1, sleep=_son)
    w = zasnula[0]
    assert w["event"] == kroky.WAIT and w["pid"] == os.getpid()
    assert (w["given"], w["failed"], w["left"], w["total"]) == (1, 0, 2, 3)
    dali = time.mktime(time.strptime(w["until"][:19], "%Y-%m-%dT%H:%M:%S")) - time.time()
    assert 7440 - 30 < dali <= 7440 + RETRY_AFTER_PAD_S + 1
    assert _riadky(fail_krokiv)[-1]["event"] == kroky.RESUME


def test_lichylnyk_skhodytsia_za_kilka_zakhodiv(pul: _Pul, fail_krokiv: Path) -> None:
    """Лічильник — за всю пачку, а не за останній захід, і завжди дає `total`."""
    pul.mezha = 2

    def _son(sec: float) -> None:
        pul.mezha = len(pul.lezhyt) + 2 if len(pul.lezhyt) < 6 else None

    got = B.viddaty_dochekuiuchys(_spravy(7), jobs=1, sleep=_son)
    zasynala = [r for r in _riadky(fail_krokiv) if r["event"] == kroky.WAIT]
    assert [r["given"] for r in zasynala] == [2, 4, 6]
    for r in zasynala:
        assert r["given"] + r["already"] + r["failed"] + r["left"] == r["total"] == 7
    assert got["summary"]["viddano"] == 7


def test_zakrytyi_vyvid_ne_obryvaie_pachky(pul: _Pul, fail_krokiv: Path) -> None:
    """🔴 Агент пішов, його пайп закрито — нічна пачка мусить доспати й віддати решту."""
    pul.mezha = 1

    def _son(sec: float) -> None:
        pul.mezha = None

    def _say(text: str) -> None:
        if text[0] in "⏳✓":
            raise OSError(22, "Invalid argument")

    got = B.viddaty_dochekuiuchys(_spravy(4), jobs=1, sleep=_son, say=_say)
    assert got["summary"]["viddano"] == 4 and not got["not_started"]


def test_lichylnyk_iz_dozalytoiu_heometriieiu() -> None:
    """Довезена геометрія — віддане, хоч би як пул назвав сам текст."""
    rows = [{"ok": True, "outcome": upload.VZHE_Ye, "geometry_attached": True},
            {"ok": True, "outcome": upload.VIDDANO, "geometry_attached": True},
            {"ok": True, "outcome": upload.VZHE_Ye},
            {"ok": False, "stage": B.PACK},
            {"ok": False, "stage": B.PUBLISH, "rate_limited": True}]
    assert B.lichylnyk(rows, 9) == {"given": 2, "already": 1, "failed": 1, "left": 5, "total": 9}


def test_zupynka_posered_snu(pul: _Pul, fail_krokiv: Path) -> None:
    """«Зупинити» чує й пачка, що спить: доти вона доспала б до доби."""
    from nyshporka.core import progress

    pul.mezha = 1
    stop = threading.Event()
    pauzy: list[float] = []

    def _son(sec: float) -> None:
        pauzy.append(sec)
        stop.set()

    with progress.stop_scope(stop):
        got = B.viddaty_dochekuiuchys(_spravy(3), jobs=1, sleep=_son)
    assert len(pauzy) == 1
    assert got["stopped"] is True and got["not_started"] == ["A/1/3"]
    assert len(pul.lezhyt) == 1


def test_hodyna_z_datoiu_koly_ne_sohodni() -> None:
    zaraz = time.time()
    assert len(B._o_kotrii(zaraz)) == len("06:46")
    zavtra = B._o_kotrii(zaraz + 86_400)
    assert zavtra.startswith(time.strftime("%d.%m ", time.localtime(zaraz + 86_400)))


def test_mashyna_shcho_zasynala_ne_dosypaie_zaive(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ноутбук проспав дві години разом із пачкою: пул уже вільний, чекати нема чого."""
    hodynnyk = [1_000_000.0]
    monkeypatch.setattr(B.time, "time", lambda: hodynnyk[0])
    pauzy: list[float] = []

    def _son(sec: float) -> None:
        pauzy.append(sec)
        hodynnyk[0] += sec + 7200

    spano, spyneno = B._spaty(7455.0, lambda s: None, _son)
    assert (len(pauzy), spyneno) == (1, False) and spano == B.PULS_WAIT_S


def test_sprava_segmentamy_na_steli_tezh_chekaie(
        pul: _Pul, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Сегмент не віддавав `retry_after`, і `--wait` зупиняв пачку замість чекати."""
    from nyshporka.share import publish as PUB

    teka = tmp_path / "A_1_9~segments"
    teka.mkdir()
    for n in ("A~x-1.nyshtext", "A~x-2.nyshtext"):
        (teka / n).write_bytes(b"x")
    monkeypatch.setattr(PUB, "pack", lambda scope, dest=None, **kw: {
        "dir": str(teka), "manifest": {"case": {"shifra": "ШИФРА"}},
        "gates": {"passed": True, "warnings": [], "refusals": []}, "opys_check": []})
    pul.mezha = 1

    def _son(sec: float) -> None:
        pul.mezha = None

    got = B.viddaty_dochekuiuchys(_spravy(1), jobs=1, sleep=_son)
    assert got["waited_sec"] == 7440 + RETRY_AFTER_PAD_S
    assert got["rows"][0]["ok"] and not got["failed"]


@pytest.mark.parametrize("obryviv", [1, 3])
def test_obryv_do_ziednannia_zavershuie_shche_raz(
        paket: Path, fail_krokiv: Path, monkeypatch: pytest.MonkeyPatch, obryviv: int) -> None:
    """З'єднання не встановилось — пул запиту не бачив, тож чекати на його відповідь нема чого."""
    import httpx

    from nyshporka.sources.http import HttpError

    raziv: list[str] = []

    def _request(method: str, url: str, **kw: Any) -> dict[str, Any]:
        if url.endswith("/complete"):
            raziv.append(url)
            if len(raziv) <= obryviv:
                obryv = HttpError("ConnectError після 1 спроб")
                obryv.__cause__ = httpx.ConnectError("[SSL: UNEXPECTED_EOF_WHILE_READING]")
                raise upload.UploadError("HTTP") from obryv
        return _pul_pryimaie(method, url)

    monkeypatch.setattr(upload, "_request", _request)
    monkeypatch.setattr(upload, "_stan_vnesku",
                        lambda home, tok, v: {"ready": False, "status": "zaiavleno"})
    monkeypatch.setattr(upload, "POVTOR_COMPLETE_PAUZA", 0.0)
    got = upload.publish(paket, base=HOME, auth="k")
    assert len(raziv) == obryviv + 1 and got["after_restart"] is True


@pytest.mark.parametrize(("vyniatok", "diishlo"), [("ConnectError", False), ("ConnectTimeout", False),
                                                  ("ReadTimeout", True), ("RemoteProtocolError", True)])
def test_prychyna_obryvu_vydna_kriz_merezhevyi_shar(
        monkeypatch: pytest.MonkeyPatch, vyniatok: str, diishlo: bool) -> None:
    """Обрив після надсилання — інша справа: пул міг пакет і прийняти, повторювати сліпо не можна."""
    import httpx

    from nyshporka.sources import http as H

    def handler(request: httpx.Request) -> httpx.Response:
        raise getattr(httpx, vyniatok)("обрив")

    f = H.Fetcher(attempts=1)
    monkeypatch.setattr(f, "client", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(H.HttpError) as ei:
        f.post("https://pul.example/x", json_body={})
    assert upload._ne_diishlo(ei.value) is not diishlo
