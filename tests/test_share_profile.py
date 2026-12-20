"""Профіль Супряги й перелік неподіленого.

Два рішення, які легко зламати мовчки: типовий режим згоди й те, що
рахується неподіленим.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from nyshporka.share import journal
from nyshporka.share import profile as P
from nyshporka.share import suggest as S


@pytest.fixture
def space(tmp_path: Path) -> Any:
    """Свій простір на тест — профіль і журнал живуть саме в ньому."""
    from nyshporka.core import workspace as W

    W.use(W.Workspace(root=tmp_path, name="тест", origin="test"))
    yield tmp_path
    W.reset()


def test_typovo_ne_dilytysia(space: Path) -> None:
    """🔴 Типово — НЕ ділитись автоматично.

    Серед аудиторії є люди, які платили за зйомку, і автоматична роздача
    відштовхнула б їх назавжди. Режим `zavzhdy` вмикає людина сама.
    """
    got = P.load()
    assert got.consent == P.PYTATY
    assert not got.auto
    assert got.shares, "«питати» — це все-таки згода вести перелік"


def test_licenziia_novykh_vneskiv_odna(space: Path) -> None:
    """Ліцензія нових внесків одна — CC BY-NC-SA 4.0 (рішення власника 20.12.2026).

    Іншої не назвати ні в профілі, ні прапорцем; профіль, де людина колись назвала
    іншу, переходить сам, і про це кажемо один раз. Колишня типова CC0 без позначки
    вибору перейшла ще в 0.37.0 — про неї не кажемо.
    """
    from nyshporka import ops as O

    assert P.load().license == P.DEFAULT_LICENSE == "CC-BY-NC-SA-4.0"
    assert P.pack_defaults()["license"] == "CC-BY-NC-SA-4.0"
    P.config_path().parent.mkdir(parents=True, exist_ok=True)
    P.config_path().write_text("handle: x\nlicense: CC0-1.0\nconsent: pytaty\n", encoding="utf-8")
    assert P.load().license == "CC-BY-NC-SA-4.0", "CC0 зі старого профілю — не вибір"
    assert P.license_notice() == "", "про невибрану CC0 не кажемо"
    assert "CC-BY-NC-SA-4.0" in P.config_path().read_text(encoding="utf-8"), "профіль переписано"

    vidmova = O.call("share.setup", {"license": "CC0-1.0"})
    assert not vidmova.ok and "CC-BY-NC-SA-4.0" in str(vidmova.error)
    assert O.call("share.setup", {"license": "CC-BY-NC-SA-4.0", "handle": "y"}).ok
    assert P.load().license == "CC-BY-NC-SA-4.0" and P.load().handle == "y"

    # Людина колись назвала CC BY сама: профіль переходить, рядок про це — один раз.
    P.config_path().write_text(
        "handle: x\nlicense: CC-BY-4.0\nlicense_chosen: true\nconsent: pytaty\n", encoding="utf-8")
    assert P.pack_defaults()["license"] == "CC-BY-NC-SA-4.0"
    rjadok = P.license_notice()
    assert "CC-BY-4.0" in rjadok and "CC-BY-NC-SA-4.0" in rjadok
    assert P.license_notice() == "", "удруге не кажемо"
    assert P.load().handle == "x", "решта профілю ціла"

    assert P.license_refusal("") == "" and P.license_refusal("CC-BY-NC-SA-4.0") == ""
    assert "CC0-1.0" in P.license_refusal("CC0-1.0")
    # Прапорець з іншою ліцензією відмовляє до пакування, а не від сервера після нього.
    pak = O.call("share.pack", {"case": "DAHMO/1/1/1", "license": "CC0-1.0"})
    assert not pak.ok and "CC-BY-NC-SA-4.0" in str(pak.error)


def test_profil_perezhyvaie_zapys(space: Path) -> None:
    prof = P.load()
    prof.handle = "sergiush"
    prof.contact = "nyshporka.online"
    prof.consent = P.ZAVZHDY
    P.save(prof)

    znovu = P.load()
    assert znovu.handle == "sergiush"
    assert znovu.consent == P.ZAVZHDY
    assert znovu.auto


def test_nevidomi_polia_ne_hubliatsia(space: Path) -> None:
    """Поле з майбутньої версії переживає запис старою.

    Інакше людина, яка ставить свіжий клієнт на інший компʼютер і повертає
    простір назад, тихо втрачає налаштування.
    """
    path = P.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # ⚠️ Значення в лапках: `@` на початку скаляра — зарезервований символ
    # YAML, і без лапок це не «поле з майбутнього», а битий файл. Саме так
    # його й записав би `yaml.safe_dump`.
    path.write_text('handle: hto\ntelegram: "@nova_fitcha"\n', encoding="utf-8")

    prof = P.load()
    assert prof.extra["telegram"] == "@nova_fitcha"
    P.save(prof)
    assert "telegram" in path.read_text(encoding="utf-8")


def test_bytyi_profil_ne_valyt(space: Path) -> None:
    """Конфіг, у який людина, може, й не заглядала, не спиняє прогін."""
    path = P.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("це не ямл: [[[", encoding="utf-8")
    assert P.load().consent == P.PYTATY


def test_nevidomyi_rezhym_zvodytsia_do_typovoho(space: Path) -> None:
    path = P.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("consent: vidraz_use\n", encoding="utf-8")
    assert P.load().consent == P.PYTATY


def test_defaulty_pakuvannia_z_profiliu(space: Path) -> None:
    """Значення пакування — з профілю; ліцензія одна, хоч би що стояло у файлі."""
    prof = P.load()
    prof.handle = "hto"
    prof.license = "CC-BY-4.0"
    P.save(prof)

    got = P.pack_defaults()
    assert got["publisher"] == "hto"
    assert got["license"] == "CC-BY-NC-SA-4.0"


def test_nepodileni_ne_berut_chuzhe(space: Path, monkeypatch: Any) -> None:
    """🔴 Чужий прогін перепаковувати не можна.

    Людина віддала його один раз, і другий раз за неї ніхто не вирішує.
    """
    rows = [
        {"case_key": "DAHMO/315/1", "shifra": "ДАХмО 315-1-1", "pages_done": 3,
         "shared": "", "updated": "2026-09-20", "frames": 3, "model": "m", "title": ""},
        {"case_key": "DAHMO/315/2", "shifra": "ДАХмО 315-1-2", "pages_done": 3,
         "shared": "hto-s", "updated": "2026-09-20", "frames": 3, "model": "m",
         "title": ""},
        {"case_key": "", "shifra": "", "pages_done": 5, "shared": "",
         "updated": "2026-09-20", "frames": 5, "model": "m", "title": ""},
        {"case_key": "DAHMO/315/4", "shifra": "ДАХмО 315-1-4", "pages_done": 0,
         "shared": "", "updated": "2026-09-20", "frames": 3, "model": "m", "title": ""},
    ]
    monkeypatch.setattr("nyshporka.htr_store.list_cases", lambda: rows)

    got = S.nepodileni()
    assert [r["case_key"] for r in got] == ["DAHMO/315/1"], (
        "чуже, безключове й порожнє не пропонуються"
    )


def test_vidmova_zapamiatovuietsia_poshtuchno(space: Path, monkeypatch: Any) -> None:
    """🔴 Сказав «цю не віддам» — більше про неї не питають ніколи.

    Без цього перелік щотижня показував би те саме, і людина перестала б
    його читати — тобто механізм зламався б тихо, лишаючись справним.
    """
    rows = [
        {"case_key": "DAHMO/315/1", "shifra": "ДАХмО 315-1-1", "pages_done": 3,
         "shared": "", "updated": "2026-09-20", "frames": 3, "model": "m", "title": ""},
        {"case_key": "DAHMO/315/2", "shifra": "ДАХмО 315-1-2", "pages_done": 3,
         "shared": "", "updated": "2026-09-19", "frames": 3, "model": "m", "title": ""},
    ]
    monkeypatch.setattr("nyshporka.htr_store.list_cases", lambda: rows)
    assert len(S.nepodileni()) == 2

    S.vidmovyty("DAHMO/315/2", "ДАХмО 315-1-2", "платив за зйомку")
    left = S.nepodileni()
    assert [r["case_key"] for r in left] == ["DAHMO/315/1"]

    # Причина лишається в журналі — через півроку має бути видно, чому.
    podii = journal.read(S.DECLINED)
    assert podii and podii[0]["why"] == "платив за зйомку"


def test_spakovane_znykaie_z_pereliku(space: Path, monkeypatch: Any) -> None:
    rows = [{"case_key": "DAHMO/315/1", "shifra": "ДАХмО 315-1-1", "pages_done": 3,
             "shared": "", "updated": "2026-09-20", "frames": 3, "model": "m",
             "title": ""}]
    monkeypatch.setattr("nyshporka.htr_store.list_cases", lambda: rows)
    assert len(S.nepodileni()) == 1

    journal.record(journal.PACKED, shifra="ДАХмО 315-1-1", case_key="DAHMO/315/1",
                   pages=3)
    assert S.nepodileni() == []


def test_perelik_z_pamiati_poky_dani_ti_sami(space: Path, monkeypatch: Any) -> None:
    """Перелік рахується раз, поки ні дані, ні журнал не змінились (3–8 с на «Віддати»)."""
    rows = [{"case_key": "DAHMO/315/1", "shifra": "ДАХмО 315-1-1", "pages_done": 3,
             "shared": "", "updated": "2026-09-20", "frames": 3, "model": "m",
             "title": ""}]
    monkeypatch.setattr("nyshporka.htr_store.list_cases", lambda: rows)
    monkeypatch.setattr(S, "_MEMO", None)
    calls = {"n": 0}
    real = S._nepodileni_now

    def counted() -> list[dict[str, Any]]:
        calls["n"] += 1
        return real()

    monkeypatch.setattr(S, "_nepodileni_now", counted)
    assert len(S.nepodileni()) == 1 and len(S.nepodileni()) == 1
    assert calls["n"] == 1, "той самий перелік порахувано вдруге"
    journal.record(journal.PACKED, shifra="ДАХмО 315-1-1", case_key="DAHMO/315/1", pages=3)
    assert S.nepodileni() == [] and calls["n"] == 2, "зміна журналу не скинула пам'ять"


def test_nahaduvannia_movchyt_bez_pidstavy(space: Path, monkeypatch: Any) -> None:
    """Порожній перелік — порожній рядок. І жодної мережі."""
    monkeypatch.setattr("nyshporka.htr_store.list_cases", lambda: [])
    assert S.nudge() == ""


def test_nahaduvannia_movchyt_u_rezhymi_nikoly(space: Path, monkeypatch: Any) -> None:
    """Хто сказав «ніколи», того не чіпають узагалі."""
    rows = [{"case_key": "DAHMO/315/1", "shifra": "ДАХмО 315-1-1", "pages_done": 3,
             "shared": "", "updated": "2026-09-20", "frames": 3, "model": "m",
             "title": ""}]
    monkeypatch.setattr("nyshporka.htr_store.list_cases", lambda: rows)

    prof = P.load()
    prof.consent = P.NIKOLY
    P.save(prof)
    assert S.nudge() == ""


def test_nahaduvannia_ne_povtoriuietsia_shchodnia(space: Path, monkeypatch: Any) -> None:
    """Рядок, який зʼявляється щодня, перестають читати."""
    rows = [{"case_key": f"DAHMO/315/{i}", "shifra": f"ДАХмО 315-1-{i}",
             "pages_done": 3, "shared": "", "updated": "2026-09-20", "frames": 3,
             "model": "m", "title": ""} for i in range(1, 4)]
    monkeypatch.setattr("nyshporka.htr_store.list_cases", lambda: rows)

    pershyi = S.nudge()
    assert "3 прочитаних" in pershyi
    assert S.nudge() == "", "другого разу поспіль не нагадуємо"


def test_bahato_nepodilenoho_nahaduie_ranishe(space: Path, monkeypatch: Any) -> None:
    """Хто читає щодня, не мусить чекати тижня."""
    rows = [{"case_key": f"DAHMO/315/{i}", "shifra": f"ДАХмО 315-1-{i}",
             "pages_done": 3, "shared": "", "updated": "2026-09-20", "frames": 3,
             "model": "m", "title": ""} for i in range(1, 15)]
    monkeypatch.setattr("nyshporka.htr_store.list_cases", lambda: rows)

    assert S.nudge()
    assert S.nudge(), "понад поріг нагадуємо, не чекаючи строку"


def test_perelik_ne_khodyt_u_merezhu(space: Path, monkeypatch: Any) -> None:
    """🔴 PRIVACY обіцяє, що фонової активності в мережі немає.

    Перелік рахується з журналу й прогонів; у пул іде лише те, що людина
    покликала сама.

    🔴 Глушиться ТРАНСПОРТ, а не конкретний клас. Заборона на `Fetcher`
    ловила б рівно той шлях, який уже є, і мовчала б про прямий `httpx`,
    `urllib` чи сирий сокет. А прямий `httpx` тут не гіпотеза: профіль має
    `lookup`, тобто клієнт у пул ходить, і перша ж спроба «а може, це вже
    хтось виклав» усередині переліку пройшла б повз вужчий запобіжник —
    обіцянка зламалась би тихо.
    """
    import socket

    import httpx

    def _zaboronene(*_: Any, **__: Any) -> None:
        raise AssertionError("перелік неподіленого не сміє ходити в мережу")

    monkeypatch.setattr(httpx.Client, "send", _zaboronene)
    monkeypatch.setattr(httpx.AsyncClient, "send", _zaboronene)
    monkeypatch.setattr(socket.socket, "connect", _zaboronene)

    # Заборона мусить довести, що вона жива. Без цієї перевірки тест
    # лишався б зеленим і тоді, коли підміна промахнулась повз справжній
    # шлях, — тобто доводив би рівно нічого.
    with pytest.raises(AssertionError):
        httpx.Client().send(httpx.Request("GET", "https://nyshporka.online/"))
    with pytest.raises(AssertionError):
        socket.socket().connect(("127.0.0.1", 9))

    monkeypatch.setattr("nyshporka.htr_store.list_cases", lambda: [])
    S.nepodileni()
    S.nudge()
    S.vidmovyty("DAHMO/315/1", "ДАХмО 315-1-1", "перевірка")
    S.viddani()
    S.vidmovleni()


def test_zhurnal_lyshaie_slid_prydatnyi_dlia_ochey(space: Path) -> None:
    """Подія відмови читається людиною, а не лише кодом."""
    S.vidmovyty("DAHMO/315/9", "ДАХмО 315-1-9", "приватна зйомка")
    row = journal.read(S.DECLINED)[0]
    assert json.dumps(row, ensure_ascii=False)
    assert row["shifra"] == "ДАХмО 315-1-9"
    assert row["event"] == S.DECLINED


# ── зріз пулу: «віддано» — те, що в пулі, а не те, що спаковано ──────────────

def _ryadok(key: str, shifra: str, pages: int = 3, frames: int = 3,
            name: str = "") -> dict[str, Any]:
    return {"case_key": key, "shifra": shifra, "pages_done": pages, "shared": "",
            "updated": "2026-09-20", "frames": frames, "model": "m", "title": "",
            "name": name or key.replace("/", "-")}


def test_zriz_pulu_vyrishuie_viddane(space: Path, monkeypatch: Any) -> None:
    """🔴 Спаковане ≠ віддане: зі зрізом пулу перелік вірить пулу, не журналу."""
    rows = [_ryadok("DAHMO/315/1", "ДАХмО 315-1-1"),
            _ryadok("DAHMO/315/2", "ДАХмО 315-1-2"),
            _ryadok("DAHMO/315/3", "ДАХмО 315-1-3"),
            _ryadok("DAHMO/315/4", "ДАХмО 315-1-4", pages=1, frames=10),
            _ryadok("DAHMO/315/5", "ДАХмО 315-1-5", frames=0)]
    monkeypatch.setattr("nyshporka.htr_store.list_cases", lambda: rows)
    journal.record(journal.PACKED, shifra="ДАХмО 315-1-1", case_key="DAHMO/315/1")
    stany = {"DAHMO/315/2": "text+geom", "DAHMO/315/3": "text"}
    monkeypatch.setattr("nyshporka.share.pool.meta", lambda: {"taken_at": "x"})
    monkeypatch.setattr(S, "_u_puli", lambda key: stany.get(key, "none"))
    monkeypatch.setattr(S, "_ye_ramky", lambda name: True)

    got = {r["case_key"]: r["status"] for r in S.nepodileni()}

    assert got == {"DAHMO/315/1": S.GOTOVA, "DAHMO/315/3": S.BEZ_RAMOK,
                   "DAHMO/315/4": S.NEPOVNA, "DAHMO/315/5": S.BEZ_KADRIV}


def test_viddane_pid_shyfroiu_paketa_ne_proponuietsia(space: Path, monkeypatch: Any) -> None:
    """🔴 Справа лягла в пул під шифрою маніфесту, а не під локальним ключем.

    `KOSTEL/685/855` віддано як «ДАХмО 685-2-855», `DAVO/172/4/112` — як
    «ДАВіО Д-172-4-112» (фонд з префіксом, якого бібліотека не знає). За
    самим ключем пул їх не бачив, і 80 своїх внесків стояли «невіддані»
    (24.11.2026). Шифра журналу пакувань — другий шлях до тієї самої книги.
    """
    rows = [_ryadok("KOSTEL/685/855", "костел 685-2-855"),
            _ryadok("DAVO/172/4/112", "ДАВіО ф.Д-172 оп.4 спр.112"),
            _ryadok("DAHMO/315/7", "ДАХмО 315-1-7")]
    monkeypatch.setattr("nyshporka.htr_store.list_cases", lambda: rows)
    journal.record(journal.PACKED, shifra="ДАХмО 685-2-855", case_key="KOSTEL/685/855")
    journal.record(journal.PUBLISHED, shifra="ДАВіО Д-172-4-112", case_key="DAVO/172/4/112")
    journal.record(journal.PACKED, shifra="ДАХмО 315-1-7", case_key="DAHMO/315/7")
    monkeypatch.setattr("nyshporka.share.pool.meta", lambda: {"taken_at": "x"})
    monkeypatch.setattr(S, "_u_puli", lambda key: "none")
    monkeypatch.setattr(S, "_kliuchi_shifry", lambda sh: {
        "ДАХмО 685-2-855": ["DAHMO/685/2/855"],
        "ДАВіО Д-172-4-112": ["DAVO/172/4/112", "DAVO/Д-172/4/112"],
    }.get(sh, ["DAHMO/315/1/7"]))
    u_puli = {"DAHMO/685/2/855": "text+geom", "DAVO/Д-172/4/112": "text+geom"}
    monkeypatch.setattr("nyshporka.share.pool.known", lambda q: u_puli.get(q, "none"))

    got = [r["case_key"] for r in S.nepodileni()]

    assert got == ["DAHMO/315/7"], "віддане під шифрою пакета пропонувалось знову"


def test_bez_ramok_na_dysku_ne_pytaie(space: Path, monkeypatch: Any) -> None:
    """Текст у пулі, а рамок на диску немає — довозити нічого."""
    monkeypatch.setattr("nyshporka.htr_store.list_cases",
                        lambda: [_ryadok("DAHMO/315/3", "ДАХмО 315-1-3")])
    monkeypatch.setattr("nyshporka.share.pool.meta", lambda: {"taken_at": "x"})
    monkeypatch.setattr(S, "_u_puli", lambda key: "text")
    monkeypatch.setattr(S, "_ye_ramky", lambda name: False)
    assert S.nepodileni() == []


def test_synonimy_arkhivu(monkeypatch: Any) -> None:
    """Пул пише Вінницький архів `DAVIO`, простір може лишатись на `DAVO`."""
    from types import SimpleNamespace

    repos = {"DAVIO": SimpleNamespace(same_as="DAVO"), "DAVO": SimpleNamespace(same_as=""),
             "DAHMO": SimpleNamespace(same_as="")}
    monkeypatch.setattr("nyshporka.archives.active",
                        lambda: SimpleNamespace(repositories=repos))
    assert S._synonimy("DAVO") == ["DAVO", "DAVIO"]
    assert S._synonimy("DAVIO") == ["DAVIO", "DAVO"]
    assert S._synonimy("DAHMO") == ["DAHMO"]


def test_storinky_spravy_z_naipovnishoho_holosu(space: Path, monkeypatch: Any) -> None:
    """Дяк прочитав 10 аркушів, Писар — усі 89: справа готова, а не «неповна»."""
    rows = [_ryadok("DAHMO/230-1/230", "ДАХмО 230-1-230", pages=10, frames=89,
                    name="230-1-230-diak_v4"),
            _ryadok("DAHMO/230-1/230", "ДАХмО 230-1-230", pages=89, frames=89,
                    name="230-1-230")]
    monkeypatch.setattr("nyshporka.htr_store.list_cases", lambda: rows)
    got = S.nepodileni()
    assert [(r["pages"], r["status"]) for r in got] == [(89, S.GOTOVA)]


def test_ready_zvuzhuie_i_perelik_i_pidsumok(space: Path, monkeypatch: Any) -> None:
    """🔴 `ready` звужує ВСЮ відповідь, а не лише чергу пакування.

    Інакше `rows`, `count` і `summary` описують інший набір, ніж просили, і
    агент, що читає JSON, бере «без кадрів» за готову (звіт користувача
    29.09.2026: `count=11`, з них один «без кадрів»).
    """
    from nyshporka import ops as O

    rows = [{"case_key": "DAHMO/315/1", "shifra": "ДАХмО 315-1-1", "pages": 3,
             "frames": 3, "model": "m", "title": "", "status": S.GOTOVA},
            {"case_key": "DAHMO/315/2", "shifra": "ДАХмО 315-1-2", "pages": 2,
             "frames": 0, "model": "m", "title": "", "status": S.BEZ_KADRIV}]
    monkeypatch.setattr(S, "nepodileni", lambda: rows)

    d = O.call("share.suggest", {"ready": True}).data
    assert [r["case_key"] for r in d["rows"]] == ["DAHMO/315/1"]
    assert d["count"] == 1
    assert d["summary"].get(S.BEZ_KADRIV, 0) == 0
    assert d["total"] == 2, "скільки неподіленого загалом — теж видно"

    d = O.call("share.suggest", {}).data
    assert d["count"] == 2


def test_chuzha_knyha_v_puli_vydna(space: Path, monkeypatch: Any) -> None:
    """🔴 Книга, яку в пул уже віддав хтось інший, не виглядає відсутньою.

    `pool` лишається відповіддю на «чи віддавати своє» (`none`), але поруч
    видно, що пул справу має: скільки внесків, сторінок і від кого. Інакше
    той, хто вирішує «читати чи ні», бачить «у пулі немає» там, де там уже
    26 сторінок з рамками (звіт користувача 29.09.2026, ДАХмО 315-1-159).
    """
    from nyshporka.share.pool import PoolCell

    monkeypatch.setattr("nyshporka.htr_store.list_cases",
                        lambda: [_ryadok("DAHMO/315/1", "ДАХмО 315-1-1"),
                                 _ryadok("DAHMO/315/2", "ДАХмО 315-1-2")])
    monkeypatch.setattr("nyshporka.share.pool.meta", lambda: {"taken_at": "x"})
    monkeypatch.setattr(S, "_u_puli", lambda key: "none")
    chuzha = PoolCell(n=1, pages=26, geom=True, publishers=("інший",), mine=False)
    monkeypatch.setattr(S, "_komirka", lambda key: chuzha if key == "DAHMO/315/1" else None)

    got = {r["case_key"]: r for r in S.nepodileni()}

    r = got["DAHMO/315/1"]
    assert r["pool"] == "none", "для «віддавати своє» відповідь та сама"
    assert (r["pool_n"], r["pool_pages"], r["pool_mine"]) == (1, 26, False)
    assert r["pool_publishers"] == ["інший"]
    r = got["DAHMO/315/2"]
    assert (r["pool_n"], r["pool_pages"], r["pool_mine"]) == (0, 0, None)


def test_perelik_bere_te_same_chyslo_shcho_pakuvannia(space: Path, monkeypatch: Any) -> None:
    """🔴 Справа з числом кадрів у картці — не «без кадрів».

    Перелік дивився лише в бібліотеку, а пакування — у п'ять джерел: справа,
    яка пакувалась, стояла тут «без кадрів» і в чергу готових не потрапляла.
    """
    from nyshporka.share import card as K

    rows = [_ryadok("DAHMO/315/5", "ДАХмО 315-1-5", pages=10, frames=0),
            _ryadok("DAHMO/315/6", "ДАХмО 315-1-6", pages=10, frames=0),
            _ryadok("DAHMO/315/7", "ДАХмО 315-1-7", pages=10, frames=0)]
    monkeypatch.setattr("nyshporka.htr_store.list_cases", lambda: rows)
    K.set_fields("DAHMO/315/5", K.normalize(frames=10))
    K.set_fields("DAHMO/315/6", K.normalize(frames_unknown="скани знищено"))

    got = {r["case_key"]: r for r in S.nepodileni()}

    assert (got["DAHMO/315/5"]["frames"], got["DAHMO/315/5"]["status"]) == (10, S.GOTOVA)
    assert got["DAHMO/315/6"]["status"] == S.BEZ_KADRIV
    assert got["DAHMO/315/6"]["frames_unknown"] == "скани знищено"
    assert (got["DAHMO/315/7"]["status"], got["DAHMO/315/7"]["frames_unknown"]) == (
        S.BEZ_KADRIV, "")


def test_perelik_bez_dii_ne_byie_pulsu() -> None:
    """Відкриття «Віддати» не оголошує дані зміненими — інакше саме скидало б свій кеш."""
    from nyshporka.core.ops import _only_shows
    from nyshporka.ops_share import ShareSuggestArgs

    assert _only_shows(ShareSuggestArgs())
    assert not _only_shows(ShareSuggestArgs(take="ДАХмО 315-1-1"))
    assert not _only_shows(ShareSuggestArgs(all=True))
    assert not _only_shows(ShareSuggestArgs(skip="ДАХмО 315-1-1"))


def test_perelik_bez_ochikuvannia_viddaie_mynulyi_i_rakhuie_u_foni(space: Path, monkeypatch: Any) -> None:
    """Дані змінились — минулий перелік одразу (`stale`), свіжий рахується у фоні."""
    import time as _t

    monkeypatch.setattr(S, "_MEMO", None)
    key = {"now": ("ws", 1)}
    monkeypatch.setattr(S, "_memo_key", lambda: key["now"])
    made = {"n": 0}

    def fresh() -> list[dict[str, Any]]:
        made["n"] += 1
        return [{"n": made["n"]}]

    monkeypatch.setattr(S, "_nepodileni_now", fresh)
    rows, stale = S.nepodileni_fast()          # пам'яті немає — рахуємо як завжди
    assert rows == [{"n": 1}] and stale is False
    rows, stale = S.nepodileni_fast()          # ключ той самий — з пам'яті
    assert rows == [{"n": 1}] and stale is False and made["n"] == 1
    key["now"] = ("ws", 2)
    rows, stale = S.nepodileni_fast()          # ключ змінився — минулий одразу
    assert rows == [{"n": 1}] and stale is True
    for _ in range(100):                       # фон дорахував
        if made["n"] == 2 and not S._REFRESH.locked():
            break
        _t.sleep(0.02)
    rows, stale = S.nepodileni_fast()
    assert rows == [{"n": 2}] and stale is False


def test_shvydkyi_perelik_lyshe_na_prokhannia(space: Path, monkeypatch: Any) -> None:
    """Агент (без `fast`) завжди отримує свіжий перелік; консоль просить `fast`."""
    from nyshporka import ops_share as O

    calls: list[str] = []
    monkeypatch.setattr(S, "nepodileni", lambda: calls.append("fresh") or [])
    monkeypatch.setattr(S, "nepodileni_fast", lambda: (calls.append("fast") or [], True))
    env = O.share_suggest(O.ShareSuggestArgs())
    assert calls == ["fresh"] and env.data["refreshing"] is False
    env = O.share_suggest(O.ShareSuggestArgs(fast=True))
    assert calls == ["fresh", "fast"] and env.data["refreshing"] is True


def test_fonovyi_pererakhunok_u_ramtsi_chytannia(space: Path, monkeypatch: Any) -> None:
    """Потік не успадковує рамки запиту — відкриває свою (без неї 5–8 с)."""
    import time as _t

    from nyshporka.core import scope

    seen: list[bool] = []
    monkeypatch.setattr(S, "nepodileni", lambda: seen.append(scope._SCOPE.get() is not None) or [])
    S._refresh_later()
    for _ in range(100):
        if seen and not S._REFRESH.locked():
            break
        _t.sleep(0.02)
    assert seen == [True]
