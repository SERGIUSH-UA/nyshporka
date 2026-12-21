"""Умови Супряги перед віддачею (`share/umovy.py`, від 0.62.0).

Сервер бере новий внесок лише з власною відповіддю людини або, від акаунта без
пошти, під вільною ліцензією. Програма питає це до пакування, просить сервер
надіслати лист з особистим посиланням і ніколи не приймає умов за людину.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from nyshporka import ops as O
from nyshporka.share import batch as B
from nyshporka.share import journal
from nyshporka.share import profile as P
from nyshporka.share import publish as PUB
from nyshporka.share import umovy as UM
from nyshporka.share import upload as U

URL = "https://nyshporka.online/supriaha/umovy"


class Server:
    """Підставний пул: що відповідає про умови і що в нього питали."""

    def __init__(self) -> None:
        self.stan: dict[str, Any] = {}
        self.lyst = "nadislano"
        self.prosyly_lyst = 0
        self.packed: list[dict[str, Any]] = []
        self.sent: list[str] = []

    def umovy(self, *, base: str = "") -> dict[str, Any]:
        return dict(self.stan)

    def umovy_lyst(self, *, base: str = "") -> dict[str, Any]:
        self.prosyly_lyst += 1
        return {**self.stan, "lyst": self.lyst}

    def pack(self, scope: str, dest: Any = None, **kw: Any) -> dict[str, Any]:
        self.packed.append({"case": scope, **kw})
        return {"path": f"/outbox/{scope.replace('/', '_')}.nyshtext",
                "manifest": {"case": {"shifra": f"ШИФРА {scope}"}},
                "gates": {"passed": True, "warnings": [], "refusals": []},
                "opys_check": []}

    def publish(self, path: Path, **kw: Any) -> dict[str, Any]:
        self.sent.append(str(path))
        return {"outcome": U.VIDDANO, "contribution": 100 + len(self.sent),
                "etapy": [{"etap": "complete", "sec": 2.0}]}


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    from nyshporka.core import workspace as W

    W.use(W.Workspace(root=tmp_path, name="тест", origin="test"))
    s = Server()
    monkeypatch.setattr(U, "umovy", s.umovy)
    monkeypatch.setattr(U, "umovy_lyst", s.umovy_lyst)
    monkeypatch.setattr(PUB, "pack", s.pack)
    monkeypatch.setattr(U, "publish", s.publish)
    monkeypatch.setattr(U, "token", lambda: "t0k")
    monkeypatch.setattr(journal, "journal_path", lambda: tmp_path / "journal.jsonl")
    monkeypatch.setattr(B, "CHEKATY", (0, 0))
    yield s
    W.reset()


def _z_poshtoiu(**dodatok: Any) -> dict[str, Any]:
    return {"versiia": "supriaha-1", "potribne_vlasne": False, "vlasna": True,
            "anonim": False, "litsenziia": "CC-BY-NC-SA-4.0", "url": URL, **dodatok}


def test_bez_vlasnoi_vidpovidi_nichoho_ne_pakuie(server: Server) -> None:
    """Власної відповіді немає: програма просить лист, нічого не пакує й не заливає, і каже
    агентові, що умов за людину він не приймає."""
    server.stan = _z_poshtoiu(potribne_vlasne=True, vlasna=False)
    env = O.call("share.push", {"jobs": 1, "cases": ["A/1/1", "A/1/2"]})
    assert not env.ok
    assert server.prosyly_lyst == 1 and server.packed == [] and server.sent == []
    tekst = str(env.error)
    assert "щойно надіслано лист" in tekst and URL in tekst
    assert "умов за людину не приймай" in tekst and "Нічого не спаковано" in tekst
    assert env.data["refusal"] == "terms_not_accepted" and env.data["umovy"]["lyst"] == "nadislano"

    # Лист уже йшов протягом доби — кажемо саме це, другого не обіцяємо.
    server.lyst = "nedavno"
    assert "протягом останньої доби" in str(O.call("share.push", {"cases": ["A/1/1"]}).error)
    # Людина відповіла «Не погоджуюсь» — без «відкрийте лист».
    server.lyst = "vidmova"
    tekst = str(O.call("share.push", {"cases": ["A/1/1"]}).error)
    assert "відповіли «Не погоджуюсь»" in tekst and "надіслано лист" not in tekst

    # Заливка готового пакета — та сама відмова до реєстрації.
    pak = O.call("share.publish", {"path": "/outbox/A_1_1.nyshtext"})
    assert not pak.ok and "власної відповіді" in str(pak.error) and server.sent == []


def test_z_vlasnoiu_vidpovidiu_viddaie(server: Server) -> None:
    server.stan = _z_poshtoiu()
    env = O.call("share.push", {"jobs": 1, "cases": ["A/1/1"]})
    assert env.ok, env.error
    assert server.prosyly_lyst == 0 and len(server.sent) == 1
    assert server.packed[0]["license_text"] == "CC-BY-NC-SA-4.0"
    assert not [w for w in env.warnings if w.code == "license_account"]


def test_proba_nichoho_ne_pytaie(server: Server) -> None:
    """`--dry-run` — проба без запису й заливки: умови тут ні до чого."""
    server.stan = _z_poshtoiu(potribne_vlasne=True, vlasna=False)
    env = O.call("share.push", {"jobs": 1, "cases": ["A/1/1"], "dry_run": True})
    assert env.ok, env.error
    assert server.prosyly_lyst == 0


def test_anonimnyi_akaunt_pakuie_pid_cc0(server: Server) -> None:
    """Акаунт без пошти: ліцензію називає сервер, профіль іде за ним, пакет — під CC0-1.0.
    Пошту підтверджено — профіль вертається на CC BY-NC-SA."""
    server.stan = {"versiia": "supriaha-1", "potribne_vlasne": False, "vlasna": False,
                   "anonim": True, "litsenziia": "CC0-1.0", "url": URL}
    env = O.call("share.push", {"jobs": 1, "cases": ["A/1/1"]})
    assert env.ok, env.error
    assert server.packed[0]["license_text"] == "CC0-1.0"
    (rjadok,) = [w.text for w in env.warnings if w.code == "license_account"]
    assert "CC0-1.0" in rjadok and "підтвердьте пошту" in rjadok
    assert P.load().anonymous and P.load().license == "CC0-1.0"
    assert P.license_refusal("CC0-1.0") == "" and "CC0-1.0" in P.license_refusal("CC-BY-NC-SA-4.0")
    assert P.license_notice() == "", "перехід на ліцензію акаунта — не «профіль переведено»"

    # Удруге про це не кажемо.
    druhyi = O.call("share.push", {"jobs": 1, "cases": ["A/1/2"]})
    assert not [w for w in druhyi.warnings if w.code == "license_account"]

    server.stan = _z_poshtoiu()
    tretii = O.call("share.push", {"jobs": 1, "cases": ["A/1/3"]})
    assert server.packed[-1]["license_text"] == "CC-BY-NC-SA-4.0"
    assert [w for w in tretii.warnings if w.code == "license_account"]
    assert not P.load().anonymous and P.load().license == "CC-BY-NC-SA-4.0"


def test_paket_anonima_pid_nevilnoiu_litsenziieiu_ne_zalyvaietsia(
        server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    """Шлях `share pack` → `share publish`: пакування сервер не питає, тож перший пакет
    акаунта без пошти виходить під CC BY-NC-SA. Заливка каже це до байтів і називає, що
    зробити; перепакований під CC0-1.0 пакет іде."""
    from types import SimpleNamespace

    from nyshporka.share import bundle

    nazvana = {"text": "CC-BY-NC-SA-4.0"}
    monkeypatch.setattr(bundle, "read_manifest", lambda p: SimpleNamespace(license=nazvana))
    server.stan = {"versiia": "supriaha-1", "potribne_vlasne": False, "vlasna": False,
                   "anonim": True, "litsenziia": "CC0-1.0", "url": URL}
    env = O.call("share.publish", {"path": "/outbox/A_1_1.nyshtext"})
    assert not env.ok and server.sent == []
    tekst = str(env.error)
    assert "CC-BY-NC-SA-4.0" in tekst and "CC0-1.0" in tekst and "спакуйте справу знову" in tekst
    assert env.data["refusal"] == "anonymous_needs_free_license"
    # Про перехід профілю сказано й тут, а не лише в `push`.
    assert [w for w in env.warnings if w.code == "license_account"]

    nazvana["text"] = P.pack_defaults()["license"]
    assert nazvana["text"] == "CC0-1.0"
    druhyi = O.call("share.publish", {"path": "/outbox/A_1_1.nyshtext"})
    assert druhyi.ok, druhyi.error
    assert len(server.sent) == 1

    # Акаунт із поштою: ліцензію пакета клієнт не судить — це справа сервера.
    server.stan = _z_poshtoiu()
    nazvana["text"] = "CC0-1.0"
    assert O.call("share.publish", {"path": "/outbox/A_1_2.nyshtext"}).ok


def test_zaborona_merezhi_ne_pytaie_pul(monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 У тестах і на закритих машинах запит про умови не йде: він несе справжній ключ, а
    другий ще й просить сервер надіслати людині лист."""
    def _ne_smiie(*a: Any, **kw: Any) -> dict[str, Any]:
        raise AssertionError("запит до пулу при забороненій мережі")

    monkeypatch.setattr(U, "token", lambda: "t0k")
    monkeypatch.setattr(U, "_request", _ne_smiie)
    with pytest.raises(U.UploadError, match="NYSHPORKA_NO_NETWORK"):
        U.umovy()
    with pytest.raises(U.UploadError, match="NYSHPORKA_NO_NETWORK"):
        U.umovy_lyst()
    assert UM.pered_viddacheiu() == UM.Stan()


def test_staryi_server_i_bez_zviazku_ne_vyrishuiut(server: Server,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """Сервер, що третього ступеня не знає, і зв'язок, якого немає, нічого не міняють: віддача
    йде, як досі, а суддею лишається сервер."""
    server.stan = {"versiia": "supriaha-1", "potribno": True, "pryiniato": None, "url": URL}
    assert UM.pered_viddacheiu().mozhna
    assert not P.load().anonymous
    env = O.call("share.push", {"jobs": 1, "cases": ["A/1/1"]})
    assert env.ok and server.packed[0]["license_text"] == "CC-BY-NC-SA-4.0"

    # Правило на сервері вимкнено (ліцензія порожня): профіль анонімного акаунта не чіпаємо
    # й про «підтверджену пошту» не кажемо.
    prof = P.load()
    prof.anonymous = True
    P.save(prof)
    server.stan = {"versiia": "supriaha-1", "potribne_vlasne": False, "anonim": True,
                   "litsenziia": "", "url": URL}
    stan = UM.pered_viddacheiu()
    assert stan.mozhna and stan.zmina == "" and P.load().anonymous

    def _nema(**kw: Any) -> dict[str, Any]:
        raise U.UploadError("немає зв'язку")

    monkeypatch.setattr(U, "umovy", _nema)
    assert UM.pered_viddacheiu() == UM.Stan()
