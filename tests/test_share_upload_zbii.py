"""Заливання в Супрягу: повтори PUT і сигнал пулу про збій.

26.09.2026 перший внесок сторонньої людини застряг зареєстрованим без байтів:
PUT у сховище впав двічі поспіль, і пул не дізнався ні про збій, ні про
причину — байти йдуть у сховище повз нього.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from nyshporka.share import upload


@pytest.fixture(autouse=True)
def _bez_pauz(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(upload, "PUT_PAUZY", (0.0, 0.0))


def test_put_povtoriuie_obryv(monkeypatch: pytest.MonkeyPatch) -> None:
    sproby: list[int] = []

    def _put(url: str, **kw: Any) -> Any:
        sproby.append(1)
        if len(sproby) < 3:
            raise httpx.ReadError("connection reset")
        return httpx.Response(200)

    monkeypatch.setattr(upload, "_syrovyi_put", _put)
    upload._put("https://r2.example/k?X-Amz-SignedHeaders=host", b"x")
    assert len(sproby) == 3


def test_put_kazhe_prychynu_bez_posylannia(monkeypatch: pytest.MonkeyPatch) -> None:
    url = "https://r2.example/k?X-Amz-" + "Signature=SEKRET"
    sproby: list[int] = []

    def _put(u: str, **kw: Any) -> Any:
        sproby.append(1)
        raise httpx.ConnectError(f"[SSL: CERTIFICATE_VERIFY_FAILED] for {u}")

    monkeypatch.setattr(upload, "_syrovyi_put", _put)
    with pytest.raises(upload.UploadError) as ei:
        upload._put(url, b"x")
    assert "CERTIFICATE_VERIFY_FAILED" in str(ei.value), "причина мусить дійти до людини"
    assert "SEKRET" not in str(ei.value)
    assert ei.value.klas == upload.SERTYFIKAT and "антивірус" in ei.value.chomu
    assert len(sproby) == 1, "сталий збій повтор не виправить — не тримаємо людину"


@pytest.mark.parametrize("vyniatok, proksi, klas", [
    (httpx.ReadTimeout("timed out"), False, upload.TYMCHASOVYI),
    (httpx.ReadError("connection reset"), False, upload.TYMCHASOVYI),
    (httpx.ConnectError("[Errno 11001] getaddrinfo failed"), False, upload.BLOKUVANNIA),
    (httpx.ConnectError("[WinError 10061] refused"), False, upload.BLOKUVANNIA),
    (httpx.ConnectError("[WinError 10061] refused"), True, upload.PROKSI),
    (httpx.ProxyError("407 Proxy Authentication Required"), False, upload.PROKSI),
])
def test_klas_obryvu(monkeypatch: pytest.MonkeyPatch, vyniatok: Exception,
                     proksi: bool, klas: str) -> None:
    for name in ("NYSHPORKA_PROXY_URL", "HTTPS_PROXY", "https_proxy"):
        monkeypatch.delenv(name, raising=False)
    if proksi:
        monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    assert upload._klas_obryvu(vyniatok)[0] == klas


@pytest.mark.parametrize("vidmovy, sprob, pomylka", [
    (1, 2, None),                      # разовий RST — другий раз лягло
    (2, 2, upload.BLOKUVANNIA),        # повторився — це вже блокування
])
def test_put_vidkynute_zyednannia_vdruhe(monkeypatch: pytest.MonkeyPatch, vidmovy: int,
                                         sprob: int, pomylka: str | None) -> None:
    for name in ("NYSHPORKA_PROXY_URL", "HTTPS_PROXY", "https_proxy"):
        monkeypatch.delenv(name, raising=False)
    sproby: list[int] = []

    def _put(u: str, **kw: Any) -> Any:
        sproby.append(1)
        if len(sproby) <= vidmovy:
            raise httpx.ConnectError("[WinError 10061] No connection could be made")
        return httpx.Response(200)

    monkeypatch.setattr(upload, "_syrovyi_put", _put)
    if pomylka is None:
        upload._put("https://r2.example/k", b"x")
    else:
        with pytest.raises(upload.UploadError) as ei:
            upload._put("https://r2.example/k", b"x")
        assert ei.value.klas == pomylka
    assert len(sproby) == sprob


def test_put_nerozviazne_imia_bez_povtoru(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("NYSHPORKA_PROXY_URL", "HTTPS_PROXY", "https_proxy"):
        monkeypatch.delenv(name, raising=False)
    sproby: list[int] = []

    def _put(u: str, **kw: Any) -> Any:
        sproby.append(1)
        raise httpx.ConnectError("[Errno 11001] getaddrinfo failed")

    monkeypatch.setattr(upload, "_syrovyi_put", _put)
    with pytest.raises(upload.UploadError) as ei:
        upload._put("https://r2.example/k", b"x")
    assert ei.value.klas == upload.BLOKUVANNIA
    assert len(sproby) == 1, "ім'я, яке ріже фільтр, за дві секунди не знайдеться"


def test_put_403_tse_nasha_vada(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(upload, "_syrovyi_put", lambda u, **kw: httpx.Response(
        403, text="<Error><Code>AccessDenied</Code></Error>"))
    with pytest.raises(upload.UploadError) as ei:
        upload._put("https://r2.example/k", b"x")
    assert ei.value.klas == upload.VIDMOVA and "нашому боці" in ei.value.chomu


def test_put_kod_s3_i_bez_povtoru_na_4xx(monkeypatch: pytest.MonkeyPatch) -> None:
    sproby: list[int] = []

    def _put(u: str, **kw: Any) -> Any:
        sproby.append(1)
        return httpx.Response(403, text="<Error><Code>SignatureDoesNotMatch</Code></Error>")

    monkeypatch.setattr(upload, "_syrovyi_put", _put)
    with pytest.raises(upload.UploadError) as ei:
        upload._put("https://r2.example/k", b"x")
    assert "SignatureDoesNotMatch" in str(ei.value)
    assert len(sproby) == 1, "відмову підпису повтор не виправить"


def test_put_cherez_proksi_nyshporky(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def _put(u: str, **kw: Any) -> Any:
        seen.update(kw)
        return httpx.Response(200)

    monkeypatch.setattr(upload, "_syrovyi_put", _put)
    monkeypatch.setenv("NYSHPORKA_PROXY_URL", "socks5://127.0.0.1:1080")
    upload._put("https://r2.example/k", b"x")
    assert seen["proxy"] == "socks5://127.0.0.1:1080"


# ── сигнал пулу ─────────────────────────────────────────────────────────────

class _Manifest:
    def as_json(self) -> dict[str, Any]:
        return {"case": {"shifra": "ДАХО 40-141-194"}}


def _pidhotuvaty(monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
                 complete: Any = None) -> tuple[Path, list[tuple[Any, ...]]]:
    from nyshporka.share import bundle, catalog

    paket = tmp_path / "p.nyshtext"
    paket.write_bytes(b"bytes")
    monkeypatch.setattr(bundle, "read_manifest", lambda p, **_k: _Manifest())
    monkeypatch.setattr(catalog, "may_send_key", lambda home, explicit=False: True)

    def _request(method: str, url: str, **kw: Any) -> dict[str, Any]:
        if url.endswith("/contributions"):
            return {"contribution": 1337, "upload": {"text": "https://r2.example/t"}}
        if complete is not None:
            complete()
        return {"ready": True, "status": "nove"}

    monkeypatch.setattr(upload, "_request", _request)
    monkeypatch.setattr(upload, "STAN_PAUZA", 0.0)
    # 🔴 Запасний шлях теж підмінено: інакше кожен тест із відмовою 403 слав
    # справжній PUT на nyshporka.online (журнал сервера 29.09: 35 запитів
    # `…/contributions/1337/text`). За замовчуванням — «пул без запасного»;
    # тест, якому важливий успіх, підміняє його сам.
    monkeypatch.setattr(upload, "_zapasnyi_put", lambda url, blob, tok: False)
    zvity: list[tuple[Any, ...]] = []
    monkeypatch.setattr(upload, "_zvit_pro_zbii",
                        lambda home, tok, vnesok, etap, prychyna: zvity.append(
                            (vnesok, etap, prychyna)))
    return paket, zvity


def test_zbii_put_ide_v_pul(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    paket, zvity = _pidhotuvaty(monkeypatch, tmp_path)

    def _put(url: str, blob: bytes) -> None:
        raise upload.UploadError("сховище не прийняло байти після 3 спроб: ReadTimeout")

    monkeypatch.setattr(upload, "_put", _put)
    with pytest.raises(upload.UploadError):
        upload.publish(paket, base="https://nyshporka.online/v1", auth="k")
    assert zvity == [(1337, "put_text",
                      "[tymchasovyi] сховище не прийняло байти після 3 спроб: ReadTimeout")]


def test_zbii_kazhe_shcho_robyty(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Вивід команди — єдине, що точно читає будь-який агент."""
    paket, _ = _pidhotuvaty(monkeypatch, tmp_path)

    def _put(url: str, blob: bytes) -> None:
        raise upload.UploadError("сховище не прийняло байти після 3 спроб: ReadTimeout")

    monkeypatch.setattr(upload, "_put", _put)
    with pytest.raises(upload.UploadError) as ei:
        upload.publish(paket, base="https://nyshporka.online/v1", auth="k")
    assert "ReadTimeout" in str(ei.value)
    assert "Внесок 1337" in str(ei.value) and "Повторіть ту саму команду" in str(ei.value)


def test_stalyi_zbii_ne_radyt_povtoriuvaty(monkeypatch: pytest.MonkeyPatch,
                                           tmp_path: Path) -> None:
    """Повтор на сталому збої веде по колу: кожна спроба — сигнал, результату нуль."""
    paket, zvity = _pidhotuvaty(monkeypatch, tmp_path)

    def _put(url: str, blob: bytes) -> None:
        raise upload.UploadError("сховище не прийняло байти: ConnectError: getaddrinfo",
                                 klas=upload.BLOKUVANNIA, chomu="адреса сховища недосяжна")

    monkeypatch.setattr(upload, "_put", _put)
    with pytest.raises(upload.UploadError) as ei:
        upload.publish(paket, base="https://nyshporka.online/v1", auth="k")
    tekst = str(ei.value)
    assert "Повторіть ту саму команду" not in tekst
    assert "цього не виправить: адреса сховища недосяжна" in tekst
    assert upload.ISSUES in tekst and ei.value.klas == upload.BLOKUVANNIA
    assert zvity[0][2].startswith("[blokuvannia]"), "клас мусить дійти до розробника"


@pytest.mark.parametrize("klas, dali", [
    (upload.TYMCHASOVYI, ["share.publish"]),
    (upload.BLOKUVANNIA, []),
])
def test_dali_pislia_zboiu(monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
                           klas: str, dali: list[str]) -> None:
    """🔴 Після збою — не «перевірити, що пакет знайшовся»: пакета немає."""
    from nyshporka import ops as O

    paket, _ = _pidhotuvaty(monkeypatch, tmp_path)

    def _put(url: str, blob: bytes) -> None:
        raise upload.UploadError("збій", klas=klas, chomu="причина")

    monkeypatch.setattr(upload, "_put", _put)
    monkeypatch.setenv(upload.ENV_NAME, "k")
    env = O.call("share.publish", {"path": str(paket),
                                   "base": "https://nyshporka.online/v1"})
    assert not env.ok
    assert [n.op for n in env.next] == dali


def test_khid_zalyvky(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    paket, _ = _pidhotuvaty(monkeypatch, tmp_path)
    monkeypatch.setattr(upload, "_put", lambda url, blob: None)
    khid: list[str] = []
    upload.publish(paket, base="https://nyshporka.online/v1", auth="k", say=khid.append)
    assert khid[0].startswith("заливаю текст:") and "МБ" in khid[0]
    assert khid[1].startswith("✓ текст за")
    assert khid[-2] == "пул перевіряє пакет…"
    assert khid[-1].startswith("етапи: читання пакета")


def test_puls_poky_zalyvaie(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Довгий PUT не мовчить: агент бачить, що процес живий."""
    import time

    paket, _ = _pidhotuvaty(monkeypatch, tmp_path)
    monkeypatch.setattr(upload, "PULS_S", 0.02)
    monkeypatch.setattr(upload, "_put", lambda url, blob: time.sleep(0.2))
    khid: list[str] = []
    upload.publish(paket, base="https://nyshporka.online/v1", auth="k", say=khid.append)
    assert any(r.startswith("…ще заливаю текст") for r in khid)


def test_khid_u_stderr_json_chystyi(monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
                                    capsys: pytest.CaptureFixture[str]) -> None:
    from nyshporka.ops_share import SharePublishArgs, share_publish

    paket, _ = _pidhotuvaty(monkeypatch, tmp_path)
    monkeypatch.setattr(upload, "_put", lambda url, blob: None)
    monkeypatch.setenv(upload.ENV_NAME, "k")
    env = share_publish(SharePublishArgs(path=str(paket), base="https://nyshporka.online/v1"))
    assert env.ok
    got = capsys.readouterr()
    assert "заливаю текст" in got.err
    assert got.out == "", "stdout належить JSON-конверту"


def test_vidmova_pulu_ne_dubliuietsia(monkeypatch: pytest.MonkeyPatch,
                                      tmp_path: Path) -> None:
    """Ворота відмовили на `complete` — пул це вже знає, звіт зайвий."""
    def _vorota() -> None:
        raise upload.UploadError("ворота не пустили пакет", status=400)

    paket, zvity = _pidhotuvaty(monkeypatch, tmp_path, complete=_vorota)
    monkeypatch.setattr(upload, "_put", lambda url, blob: None)
    with pytest.raises(upload.UploadError) as ei:
        upload.publish(paket, base="https://nyshporka.online/v1", auth="k")
    assert zvity == []
    assert "Повторіть" not in str(ei.value), "відмову воріт повтор не виправить"


def test_ctrl_c_tezh_ide_v_pul(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    paket, zvity = _pidhotuvaty(monkeypatch, tmp_path)

    def _put(url: str, blob: bytes) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(upload, "_put", _put)
    with pytest.raises(KeyboardInterrupt):
        upload.publish(paket, base="https://nyshporka.online/v1", auth="k")
    assert zvity and zvity[0][1] == "put_text"


def test_zvit_sam_ne_padaie(monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.share import catalog

    def _fetcher(*a: Any, **k: Any) -> Any:
        raise catalog.PoolError("мережі немає")

    monkeypatch.setattr(catalog, "_fetcher", _fetcher)
    upload._zvit_pro_zbii("https://nyshporka.online/v1", "k", 1, "put_text", "x")


# ── share.pull і запит ключа ────────────────────────────────────────────────

@pytest.mark.parametrize("znaideno, dali", [(0, []), (1, ["share.import"])])
def test_pull_radyt_pryiniaty_lyshe_znaidene(monkeypatch: pytest.MonkeyPatch,
                                             znaideno: int, dali: list[str]) -> None:
    """🔴 Під нулем знахідок «прийняти знайдений пакет» посилає по неіснуюче."""
    from nyshporka import ops as O
    from nyshporka.share import catalog as C

    rows = [C.Row(shifra="ДАХО 40-141-194", url="https://x/t", sha256="a" * 64)][:znaideno]
    monkeypatch.setattr(C, "search", lambda *a, **k: (rows, len(rows), 1334))
    env = O.call("share.pull", {"query": "Салтів"})
    assert env.ok
    assert [n.op for n in env.next] == dali


class _Potik:
    def __init__(self, tty: bool) -> None:
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty


@pytest.mark.parametrize("stdin_tty, stdout_tty, pytaie", [
    (True, False, False),    # Windows: NUL на вході видає себе за термінал
    (False, True, False),
    (True, True, True),
])
def test_kliuch_pytaie_lyshe_v_terminali(monkeypatch: pytest.MonkeyPatch, stdin_tty: bool,
                                         stdout_tty: bool, pytaie: bool) -> None:
    import sys

    import typer

    from nyshporka.share import cli as SC

    pytano: list[str] = []
    monkeypatch.setattr(upload, "token", lambda: "")
    monkeypatch.setattr(sys, "stdin", _Potik(stdin_tty))
    monkeypatch.setattr(sys, "stdout", _Potik(stdout_tty))
    monkeypatch.setattr(typer, "confirm", lambda *a, **k: pytano.append("так") or False)
    SC._kliuch_abo_vkhid(as_json=False)
    assert bool(pytano) is pytaie


def test_kliuch_bez_vidpovidi_ne_obryvaie(monkeypatch: pytest.MonkeyPatch) -> None:
    """Кінець вводу на запитанні — не «Aborted.», а далі до зрозумілої відмови."""
    import sys

    import click
    import typer

    from nyshporka.share import cli as SC

    def _abort(*a: Any, **k: Any) -> bool:
        raise click.exceptions.Abort()

    monkeypatch.setattr(upload, "token", lambda: "")
    monkeypatch.setattr(sys, "stdin", _Potik(True))
    monkeypatch.setattr(sys, "stdout", _Potik(True))
    monkeypatch.setattr(typer, "confirm", _abort)
    monkeypatch.setattr(SC.console, "print", lambda *a, **k: None)
    SC._kliuch_abo_vkhid(as_json=False)


# ── 403: діагностика й запасний шлях через сервер ───────────────────────────

def test_kod_s3_z_poiasnenniam() -> None:
    resp = httpx.Response(403, text=(
        "<Error><Code>SignatureDoesNotMatch</Code><Message>The request signature "
        "we calculated does not match</Message></Error>"))
    assert upload._kod_s3(resp) == (
        " (SignatureDoesNotMatch: The request signature we calculated does not match)")


def _vidmova_403(url: str, blob: bytes) -> None:
    raise upload.UploadError("сховище не прийняло байти: HTTP 403 (AccessDenied: Access Denied)",
                             klas=upload.VIDMOVA, chomu="сховище відхилило заливку")


def test_403_ide_cherez_server(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    paket, zvity = _pidhotuvaty(monkeypatch, tmp_path)
    monkeypatch.setattr(upload, "_put", _vidmova_403)
    cherez: list[str] = []
    monkeypatch.setattr(upload, "_zapasnyi_put",
                        lambda url, blob, tok: cherez.append(url) or True)
    khid: list[str] = []
    got = upload.publish(paket, base="https://nyshporka.online/v1", auth="k", say=khid.append)
    assert got["via_server"] is True
    assert cherez == ["https://nyshporka.online/v1/contributions/1337/text"]
    assert any("через сервер" in r for r in khid)
    assert zvity and "AccessDenied" in zvity[0][2], "код 403 мусить дійти до розробника"


def test_staryi_pul_bez_zapasnoho(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    paket, _ = _pidhotuvaty(monkeypatch, tmp_path)
    monkeypatch.setattr(upload, "_put", _vidmova_403)
    monkeypatch.setattr(upload, "_zapasnyi_put", lambda url, blob, tok: False)
    with pytest.raises(upload.UploadError) as ei:
        upload.publish(paket, base="https://nyshporka.online/v1", auth="k")
    assert "AccessDenied" in str(ei.value) and "цього не виправить" in str(ei.value)


def test_tymchasovyi_bez_zapasnoho(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    paket, _ = _pidhotuvaty(monkeypatch, tmp_path)

    def _obryv(url: str, blob: bytes) -> None:
        raise upload.UploadError("обрив", klas=upload.TYMCHASOVYI)

    cherez: list[str] = []
    monkeypatch.setattr(upload, "_put", _obryv)
    monkeypatch.setattr(upload, "_zapasnyi_put",
                        lambda url, blob, tok: cherez.append(url) or True)
    with pytest.raises(upload.UploadError):
        upload.publish(paket, base="https://nyshporka.online/v1", auth="k")
    assert cherez == [], "обрив лікує повтор, а не сервер"


@pytest.mark.parametrize("status, vyhid", [(200, True), (404, False), (405, False)])
def test_zapasnyi_put_kody(monkeypatch: pytest.MonkeyPatch, status: int, vyhid: bool) -> None:
    seen: dict[str, Any] = {}

    def _put(url: str, **kw: Any) -> Any:
        seen.update(kw.get("headers") or {})
        return httpx.Response(status, json={})

    monkeypatch.setattr(upload, "_syrovyi_put", _put)
    assert upload._zapasnyi_put("https://p/v1/contributions/1/text", b"x", "k") is vyhid
    assert seen["Authorization"] == "Bearer k"


def test_merezhevyi_oserror_ne_fail_paketa(monkeypatch: pytest.MonkeyPatch,
                                           tmp_path: Path) -> None:
    """🔴 Мережевий OSError — не «не прочитався файл пакета».

    27.09.2026 три такі звіти прийшли на заливки, що за 15 хвилин пройшли з
    тих самих файлів: обробник ловив будь-який OSError блоку заливки.
    """
    paket, zvity = _pidhotuvaty(monkeypatch, tmp_path)

    def _put(url: str, blob: bytes) -> None:
        raise ConnectionResetError(10054, "з'єднання розірвано")

    monkeypatch.setattr(upload, "_put", _put)
    with pytest.raises(upload.UploadError) as ei:
        upload.publish(paket, base="https://nyshporka.online/v1", auth="k")
    [(_, etap, prychyna)] = zvity
    assert etap == "put_text"
    assert "файл пакета" not in prychyna
    assert prychyna.startswith("[tymchasovyi] збій ОС чи мережі: ConnectionResetError")
    assert "Повторіть ту саму команду" in str(ei.value)


def test_failovyi_oserror_kazhe_pro_paket(monkeypatch: pytest.MonkeyPatch,
                                          tmp_path: Path) -> None:
    paket, zvity = _pidhotuvaty(monkeypatch, tmp_path)

    def _put(url: str, blob: bytes) -> None:
        # Файл зайнятий антивірусом: помилка ОС із ім'ям файлу.
        raise PermissionError(13, "Permission denied", str(paket))

    monkeypatch.setattr(upload, "_put", _put)
    with pytest.raises(upload.UploadError):
        upload.publish(paket, base="https://nyshporka.online/v1", auth="k")
    [(_, _, prychyna)] = zvity
    assert prychyna.startswith("не прочитався файл пакета: PermissionError errno=13")
    assert str(tmp_path) not in prychyna, "шлях з іменем користувача пішов у звіт"


def test_zlamanyi_vyvid_khodu_ne_obryvaie_zalyvku(monkeypatch: pytest.MonkeyPatch,
                                                   tmp_path: Path) -> None:
    """28.09.2026: вивід `publish` ішов у закритий пайп, перший рядок ходу дав
    `OSError [Errno 22]`, і три внески ДАОО 37-2 лягли в пул без тексту."""
    paket, zvity = _pidhotuvaty(monkeypatch, tmp_path)
    polozheno: list[bytes] = []
    monkeypatch.setattr(upload, "_put", lambda url, blob: polozheno.append(blob))

    def _say(tekst: str) -> None:
        raise OSError(22, "Invalid argument")

    got = upload.publish(paket, base="https://nyshporka.online/v1", auth="k", say=_say)
    assert polozheno == [b"bytes"], "байти мусять доїхати, хоч вивід і зламаний"
    assert got.get("ready") is True
    assert zvity == [], "збою заливки не було — і звіту про нього теж"


# ── хронометраж і стеля ─────────────────────────────────────────────────────

def test_etapy_zaliyvky_zamiriani(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """🔴 «Повільно» мусить мати адресу: кожен етап — секунди й байти.

    Звіт користувача 29.09.2026: 176 с між справами проти 3,5 с раніше, і з
    журналу не видно, чи то реєстрація, байти чи перевірка пулом.
    """
    paket, _ = _pidhotuvaty(monkeypatch, tmp_path)
    monkeypatch.setattr(upload, "_put", lambda url, blob: None)

    got = upload.publish(paket, base="https://nyshporka.online/v1", auth="k")

    etapy = {r["etap"]: r for r in got["etapy"]}
    assert list(etapy) == ["manifest", "register", "put_text", "complete"]
    assert etapy["put_text"]["bytes"] == len(b"bytes")
    assert all(isinstance(r["sec"], float) for r in got["etapy"])


def test_etapy_ye_i_u_vidmovi(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    paket, _ = _pidhotuvaty(monkeypatch, tmp_path)

    def _put(url: str, blob: bytes) -> None:
        raise upload.UploadError("сховище не прийняло байти: ReadTimeout")

    monkeypatch.setattr(upload, "_put", _put)
    with pytest.raises(upload.UploadError) as ei:
        upload.publish(paket, base="https://nyshporka.online/v1", auth="k")
    assert [(r["etap"], r.get("failed", False)) for r in ei.value.etapy] == [
        ("manifest", False), ("register", False), ("put_text", True)]


def test_stelia_pulu_kazhe_koly_povtoryty(monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 429 — не відмова воріт: пул каже, КОЛИ пробувати, і це мусить дійти до людини."""
    from nyshporka.share import catalog
    from nyshporka.sources.http import HttpError

    class _F:
        def post(self, url: str, json_body: Any) -> Any:
            raise HttpError(f"{url}: HTTP 429", status=429,
                            body='{"detail": "стеля заливок"}', retry_after=900.0)

    monkeypatch.setattr(catalog, "_fetcher", lambda url, auth="", accept_json=True: _F())
    with pytest.raises(upload.UploadError) as ei:
        upload._request("POST", "https://nyshporka.online/v1/contributions", auth="k")
    assert ei.value.status == 429 and ei.value.retry_after == 900.0
    assert "15 хв" in str(ei.value) and "повторіть після" in str(ei.value)


def test_retry_after_chyslo_i_data() -> None:
    import time
    from email.utils import formatdate

    from nyshporka.sources.http import retry_after_of

    class _R:
        def __init__(self, v: str) -> None:
            self.headers = {"Retry-After": v}

    assert retry_after_of(_R("900")) == 900.0
    za_hvylynu = retry_after_of(_R(formatdate(time.time() + 60, usegmt=True)))
    assert za_hvylynu is not None and 50 < za_hvylynu <= 61
    assert retry_after_of(_R("колись")) is None
    assert retry_after_of(_R("")) is None


# ── обрив на complete: спершу спитати пул ─────────────────────────────────────

def _obryv() -> None:
    raise upload.UploadError("ReadTimeout")


def test_obryv_complete_a_vnesok_pryiniato(monkeypatch: pytest.MonkeyPatch,
                                           tmp_path: Path) -> None:
    """🔴 Відповідь загубилась ПІСЛЯ прийняття — це успіх, а не збій.

    Доти клієнт слав пулу звіт «заливання впало» й радив повторити — про
    внесок, який уже лежав у каталозі.
    """
    paket, zvity = _pidhotuvaty(monkeypatch, tmp_path, complete=_obryv)
    monkeypatch.setattr(upload, "_put", lambda url, blob: None)
    pytaly: list[Any] = []

    def _stan(home: str, tok: str, vnesok: Any) -> dict[str, Any]:
        pytaly.append(vnesok)
        return {"contribution": vnesok, "ready": True, "status": "nove"}

    monkeypatch.setattr(upload, "_stan_vnesku", _stan)
    got = upload.publish(paket, base="https://nyshporka.online/v1", auth="k")

    assert pytaly == [1337]
    assert zvity == []
    assert got["outcome"] == upload.VIDDANO and got["confirmed_by_state"] is True
    assert "upload" not in got


@pytest.mark.parametrize("stan", [None, {"ready": False, "status": "nove"}])
def test_obryv_complete_bez_pidtverdzhennia(monkeypatch: pytest.MonkeyPatch,
                                            tmp_path: Path, stan: Any) -> None:
    """Пул не відповів або внесок не прийнято — звіт і «повторіть», як раніше."""
    paket, zvity = _pidhotuvaty(monkeypatch, tmp_path, complete=_obryv)
    monkeypatch.setattr(upload, "_put", lambda url, blob: None)
    monkeypatch.setattr(upload, "_stan_vnesku", lambda home, tok, vnesok: stan)

    with pytest.raises(upload.UploadError) as ei:
        upload.publish(paket, base="https://nyshporka.online/v1", auth="k")

    assert zvity and zvity[0][1] == "complete"
    assert "Повторіть" in str(ei.value)


def test_stan_dochikuietsia_kilka_zvirok(monkeypatch: pytest.MonkeyPatch,
                                         tmp_path: Path) -> None:
    """🔴 Перша звірка «не прийнято» — ще не збій: пул міг дорахувати за секунди.

    23.10.2026 внесок 11435 пул прийняв через 4.6 с після єдиної звірки, і
    людині пішов хибний збій із звітом розробникові.
    """
    paket, zvity = _pidhotuvaty(monkeypatch, tmp_path, complete=_obryv)
    monkeypatch.setattr(upload, "_put", lambda url, blob: None)
    vidpovidi = iter([{"ready": False, "status": "nove"}, None,
                      {"ready": True, "status": "nove"}])
    pytaly: list[Any] = []

    def _stan(home: str, tok: str, vnesok: Any) -> Any:
        pytaly.append(vnesok)
        return next(vidpovidi)

    monkeypatch.setattr(upload, "_stan_vnesku", _stan)
    got = upload.publish(paket, base="https://nyshporka.online/v1", auth="k")

    assert pytaly == [1337, 1337, 1337] and zvity == []
    assert got["confirmed_by_state"] is True


@pytest.mark.parametrize("status", [409, 429])
def test_konflikt_complete_a_vnesok_pryiniato(monkeypatch: pytest.MonkeyPatch,
                                              tmp_path: Path, status: int) -> None:
    """🔴 409/429 на `complete` при живому паралельному запиті — це прийняття.

    23.10.2026 внесок 11437 відповів 409 «у сховищі немає обʼєкта text»:
    повтор клієнта застав чужий підпис, що вже переклав текст. Внесок лежав
    у каталозі.
    """
    def _konflikt() -> None:
        raise upload.UploadError(f"HTTP {status}", status=status)

    paket, zvity = _pidhotuvaty(monkeypatch, tmp_path, complete=_konflikt)
    monkeypatch.setattr(upload, "_put", lambda url, blob: None)
    monkeypatch.setattr(upload, "_stan_vnesku",
                        lambda home, tok, vnesok: {"ready": True, "status": "nove"})
    got = upload.publish(paket, base="https://nyshporka.online/v1", auth="k")
    assert got["confirmed_by_state"] is True and zvity == []


def test_konflikt_complete_bez_pryiniattia_lyshaietsia_vidmovoiu(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """409, а внесок справді не прийнято — та сама відмова, без звіту про обрив."""
    def _konflikt() -> None:
        raise upload.UploadError("HTTP 409: немає тексту", status=409)

    paket, zvity = _pidhotuvaty(monkeypatch, tmp_path, complete=_konflikt)
    monkeypatch.setattr(upload, "_put", lambda url, blob: None)
    monkeypatch.setattr(upload, "STAN_SPROB", 2)
    monkeypatch.setattr(upload, "_stan_vnesku",
                        lambda home, tok, vnesok: {"ready": False, "status": "nove"})
    with pytest.raises(upload.UploadError) as ei:
        upload.publish(paket, base="https://nyshporka.online/v1", auth="k")
    assert ei.value.status == 409 and zvity == []


def test_complete_odna_sproba_z_dovhym_strokom(monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 `complete` не повторюється клієнтом сліпо і чекає довше за пул."""
    from nyshporka.share import catalog

    vzialy: dict[str, Any] = {}

    class _F:
        def post(self, url: str, json_body: Any) -> Any:
            class _R:
                text = '{"ready": true}'
            return _R()

    def _fetcher(url: str, **kw: Any) -> _F:
        vzialy.update(kw)
        return _F()

    monkeypatch.setattr(catalog, "_fetcher", _fetcher)
    assert upload._complete("https://nyshporka.online/v1", 7, "k") == {"ready": True}
    assert vzialy["attempts"] == 1 and vzialy["timeout"] >= 120


def test_stan_ne_pytaietsia_pry_zboi_put(monkeypatch: pytest.MonkeyPatch,
                                         tmp_path: Path) -> None:
    """Звірка стану — лише про `complete`: байти не доїхали, тож питати нічого."""
    paket, zvity = _pidhotuvaty(monkeypatch, tmp_path)

    def _put(url: str, blob: bytes) -> None:
        raise upload.UploadError("ReadTimeout", klas=upload.TYMCHASOVYI)

    monkeypatch.setattr(upload, "_put", _put)
    pytaly: list[Any] = []
    monkeypatch.setattr(upload, "_stan_vnesku",
                        lambda home, tok, vnesok: pytaly.append(vnesok))
    with pytest.raises(upload.UploadError):
        upload.publish(paket, base="https://nyshporka.online/v1", auth="k")

    assert pytaly == [] and zvity


# ── пересуд і машинна частина відмови ─────────────────────────────────────────

def test_vidkhylenyi_starymy_vorotamy_peresudzhuietsia(monkeypatch: pytest.MonkeyPatch,
                                                       tmp_path: Path) -> None:
    """🔴 Пул просить пересуд — клієнт кличе `complete`, а не каже «відхилено».

    Три справи ДАЖО, відхилені 27.09.2026 через ваду воріт, не проходили й
    після її виправлення: дубль не видає посилань, а вердикт ніхто не переглядав.
    """
    from nyshporka.share import bundle, catalog

    paket = tmp_path / "p.nyshtext"
    paket.write_bytes(b"bytes")
    monkeypatch.setattr(bundle, "read_manifest", lambda p, **_k: _Manifest())
    monkeypatch.setattr(catalog, "may_send_key", lambda home, explicit=False: True)
    klyky: list[str] = []

    def _request(method: str, url: str, **kw: Any) -> dict[str, Any]:
        klyky.append(url.rsplit("/v1", 1)[1])
        if url.endswith("/contributions"):
            return {"duplicate": True, "contribution": 77, "ready": False,
                    "status": "vidkhyleno", "mine": True, "rejudge": True}
        return {"ready": True, "status": "nove", "contribution": 77}

    monkeypatch.setattr(upload, "_request", _request)
    got = upload.publish(paket, base="https://nyshporka.online/v1", auth="k")

    assert klyky == ["/contributions", "/contributions/77/complete"]
    assert got["outcome"] == upload.VIDDANO and got["rejudged"] is True


def test_vidkhylenyi_tymy_samymy_vorotamy_ne_peresudzhuietsia(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from nyshporka.share import bundle, catalog

    paket = tmp_path / "p.nyshtext"
    paket.write_bytes(b"bytes")
    monkeypatch.setattr(bundle, "read_manifest", lambda p, **_k: _Manifest())
    monkeypatch.setattr(catalog, "may_send_key", lambda home, explicit=False: True)
    klyky: list[str] = []

    def _request(method: str, url: str, **kw: Any) -> dict[str, Any]:
        klyky.append(url)
        return {"duplicate": True, "contribution": 77, "ready": False,
                "status": "vidkhyleno", "mine": True}

    monkeypatch.setattr(upload, "_request", _request)
    got = upload.publish(paket, base="https://nyshporka.online/v1", auth="k")

    assert len(klyky) == 1
    assert got["outcome"] == upload.VIDKHYLENO


def test_vidmova_vorit_nese_kod_pravyla(monkeypatch: pytest.MonkeyPatch) -> None:
    """Котре правило й про яке поле — полями помилки, а не лише текстом."""
    import json

    from nyshporka.share import catalog
    from nyshporka.sources.http import HttpError

    tilo = json.dumps({"detail": {
        "text": "Ворота не пустили пакет.", "refusals": ["це уривок"], "policy": "1.1",
        "details": [{"rule": "partial_unexplained", "field": "extra.partial",
                     "text": "це уривок"}]}})

    class _F:
        def post(self, url: str, json_body: Any) -> Any:
            raise HttpError(f"{url}: HTTP 400", status=400, body=tilo)

    monkeypatch.setattr(catalog, "_fetcher", lambda url, auth="", accept_json=True: _F())
    with pytest.raises(upload.UploadError) as ei:
        upload._request("POST", "https://nyshporka.online/v1/contributions/7/complete",
                        auth="k")

    assert ei.value.details == [{"rule": "partial_unexplained",
                                 "field": "extra.partial", "text": "це уривок"}]
    assert ei.value.policy == "1.1"
    assert "✗ це уривок" in str(ei.value)


def test_vidmova_staroho_pulu_bez_kodiv(monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.share import catalog
    from nyshporka.sources.http import HttpError

    class _F:
        def post(self, url: str, json_body: Any) -> Any:
            raise HttpError(f"{url}: HTTP 400", status=400,
                            body='{"detail": {"text": "ні", "refusals": ["a"]}}')

    monkeypatch.setattr(catalog, "_fetcher", lambda url, auth="", accept_json=True: _F())
    with pytest.raises(upload.UploadError) as ei:
        upload._request("POST", "https://nyshporka.online/v1/contributions", auth="k")

    assert ei.value.details == [] and ei.value.policy == ""


def _complete_po_cherzi(*vidpovidi: Any) -> tuple[Any, list[int]]:
    """`complete`, що відповідає по черзі: виняток — кидає, решта — успіх."""
    cherha = list(vidpovidi)
    lich: list[int] = []

    def _complete() -> None:
        lich.append(1)
        v = cherha.pop(0) if cherha else None
        if isinstance(v, Exception):
            raise v

    return _complete, lich


@pytest.fixture
def _restart_bez_pauz(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(upload, "POVTOR_COMPLETE_PAUZA", 0.0)
    monkeypatch.setattr(upload, "POVTOR_429_MAKS", 0.0)
    monkeypatch.setattr("time.sleep", lambda s: None)


@pytest.mark.usefixtures("_restart_bez_pauz")
def test_restart_portalu_complete_povtoriuietsia(monkeypatch: pytest.MonkeyPatch,
                                                 tmp_path: Path) -> None:
    """🔴 502 під деплоєм порталу — не збій заливки: дочекатись і завершити ще раз.

    02.11.2026 внесок 20072 завис під рестартом: клієнт робив одну спробу, а
    05.11.2026 деплой доводилось втискати в паузи між порціями заливки.
    """
    complete, lich = _complete_po_cherzi(upload.UploadError("HTTP 502", status=502))
    paket, zvity = _pidhotuvaty(monkeypatch, tmp_path, complete=complete)
    monkeypatch.setattr(upload, "_put", lambda url, blob: None)
    stany = iter([None, {"ready": False, "status": "nove"}])
    monkeypatch.setattr(upload, "_stan_vnesku", lambda home, tok, vnesok: next(stany))

    got = upload.publish(paket, base="https://nyshporka.online/v1", auth="k")

    assert len(lich) == 2, "портал піднявся, внесок не прийнято — complete ще раз"
    assert got["outcome"] == upload.VIDDANO and got["after_restart"] is True
    assert zvity == []


@pytest.mark.usefixtures("_restart_bez_pauz")
def test_restart_pryiniatyi_vnesok_ne_zavershuietsia_vdruhe(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    complete, lich = _complete_po_cherzi(upload.UploadError("HTTP 503", status=503))
    paket, zvity = _pidhotuvaty(monkeypatch, tmp_path, complete=complete)
    monkeypatch.setattr(upload, "_put", lambda url, blob: None)
    monkeypatch.setattr(upload, "_stan_vnesku",
                        lambda home, tok, vnesok: {"ready": True, "status": "nove"})

    got = upload.publish(paket, base="https://nyshporka.online/v1", auth="k")

    assert len(lich) == 1 and got["after_restart"] is True and zvity == []


@pytest.mark.usefixtures("_restart_bez_pauz")
def test_restart_429_perechikuie_paralelnyi_complete(monkeypatch: pytest.MonkeyPatch,
                                                     tmp_path: Path) -> None:
    """Пул пускає один complete на 30 с — 429 з Retry-After чекаємо, а не здаємось."""
    complete, lich = _complete_po_cherzi(
        upload.UploadError("HTTP 502", status=502),
        upload.UploadError("HTTP 429", status=429, retry_after=20.0))
    paket, zvity = _pidhotuvaty(monkeypatch, tmp_path, complete=complete)
    monkeypatch.setattr(upload, "_put", lambda url, blob: None)
    monkeypatch.setattr(upload, "_stan_vnesku",
                        lambda home, tok, vnesok: {"ready": False, "status": "nove"})

    got = upload.publish(paket, base="https://nyshporka.online/v1", auth="k")

    assert len(lich) == 3 and got["after_restart"] is True and zvity == []


@pytest.mark.usefixtures("_restart_bez_pauz")
def test_restart_vidmova_vorit_lyshaietsia_vidmovoiu(monkeypatch: pytest.MonkeyPatch,
                                                     tmp_path: Path) -> None:
    complete, lich = _complete_po_cherzi(
        upload.UploadError("HTTP 502", status=502),
        upload.UploadError("HTTP 400: ворота не пустили", status=400))
    paket, _ = _pidhotuvaty(monkeypatch, tmp_path, complete=complete)
    monkeypatch.setattr(upload, "_put", lambda url, blob: None)
    monkeypatch.setattr(upload, "_stan_vnesku",
                        lambda home, tok, vnesok: {"ready": False, "status": "nove"})

    with pytest.raises(upload.UploadError) as ei:
        upload.publish(paket, base="https://nyshporka.online/v1", auth="k")

    assert ei.value.status == 400 and "ворота" in str(ei.value)
    assert "Повторіть" not in str(ei.value) and len(lich) == 2


@pytest.mark.usefixtures("_restart_bez_pauz")
def test_obryv_bez_restartu_complete_ne_povtoriuie(monkeypatch: pytest.MonkeyPatch,
                                                   tmp_path: Path) -> None:
    """Тайм-аут — пул міг ще перевіряти пакет: лише звірка стану, без другого complete."""
    complete, lich = _complete_po_cherzi(upload.UploadError("ReadTimeout"))
    paket, _ = _pidhotuvaty(monkeypatch, tmp_path, complete=complete)
    monkeypatch.setattr(upload, "_put", lambda url, blob: None)
    monkeypatch.setattr(upload, "STAN_SPROB", 2)
    monkeypatch.setattr(upload, "_stan_vnesku",
                        lambda home, tok, vnesok: {"ready": False, "status": "nove"})

    with pytest.raises(upload.UploadError):
        upload.publish(paket, base="https://nyshporka.online/v1", auth="k")
    assert len(lich) == 1
