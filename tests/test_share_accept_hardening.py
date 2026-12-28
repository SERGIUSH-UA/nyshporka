"""Приймання чужого пакета як даних від незнайомця: межі, які не обходяться.

Кожен тест тут — вада, знайдена рев'ю перед запуском Супряги (24.09.2026) і
відтворена на справжньому коді. Пакет збирається руками, а не пакувальником:
приймач мусить стояти й тоді, коли пакет зібрав не наш інструмент.
"""
from __future__ import annotations

import io
import json
import tarfile
from pathlib import Path
from typing import Any

import pytest
from _share import make_run, manifest_for

from nyshporka.share import accept, align, bundle, journal


@pytest.fixture
def space(tmp_path: Path) -> Any:
    from nyshporka.core import workspace as W

    W.use(W.Workspace(root=tmp_path / "ws", name="тест", origin="test"))
    yield tmp_path / "ws"
    W.reset()


def _htr(space: Path) -> Path:
    d = space / "reports" / "htr"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _add(tar: tarfile.TarFile, name: str, blob: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(blob)
    tar.addfile(info, io.BytesIO(blob))


def _hash(texts: dict[str, bytes]) -> str:
    """Хеш змісту голосу — своїм кодом, а не функцією пакета: тест мусить
    лишатись робочим і проти старого коду (перевірка мутацією)."""
    import hashlib

    h = hashlib.sha256()
    for name in sorted(texts):
        h.update(name.encode("utf-8") + bytes([0]) + texts[name] + bytes([0]))
    return h.hexdigest()


def _texts(pages: int = 3) -> dict[str, bytes]:
    return {f"{i:04d}.txt": f"рядок перший сторінки {i}\nВишневецкій Григорій\n".encode()
            for i in range(1, pages + 1)}


def handmade(dest: Path, *, run: str = "spr-8433", pages: int = 3,
             claim_pages: int | None = None, extra_members: dict[str, bytes] | None = None,
             meta: dict[str, Any] | None = None, manifest: dict[str, Any] | None = None,
             voice_hash: str | None = None) -> Path:
    """Пакет, зібраний руками — так, як його міг би зібрати чужий інструмент."""
    texts = _texts(pages)
    voice = {"run": run, "engine": "parseq", "model": "pysar_cyr_v17.pt",
             "script": "cyrillic", "pages": pages, "lines": pages * 2,
             "chars": pages * 40,
             "content_sha256": voice_hash if voice_hash is not None
             else _hash(texts)}
    m = manifest_for([], pages=claim_pages or pages, frames=pages)
    m.decode["voices"] = [voice]
    m.refs = [{"source": "commons", "ref": "file:Test.djvu"}]
    raw = m.as_json()
    if manifest:
        raw.update(manifest)
    with tarfile.open(dest, "w:gz") as tar:
        _add(tar, bundle.MANIFEST_NAME, json.dumps(raw, ensure_ascii=False).encode())
        for name, blob in texts.items():
            _add(tar, f"runs/{run}/{name}", blob)
        _add(tar, f"runs/{run}/{bundle.META_NAME}",
             json.dumps(meta or {"model": "pysar_cyr_v17.pt", "engine": "parseq"},
                        ensure_ascii=False).encode())
        for name, blob in (extra_members or {}).items():
            _add(tar, name, blob)
    return dest


# ── B1: позначки — лише на прийняте ──────────────────────────────────────────

def test_pryiniattia_ne_chipaie_susidnikh_vlasnykh_prohoniv(space: Path, tmp_path: Path) -> None:
    """🔴 Власний `spr-8433-diak_v4` не дістає чужої шифри й позначки «чуже»."""
    own = make_run(_htr(space), "spr-8433-diak_v4", model="diak_cyr_v4.mlmodel",
                   case_key="MY/KEY")
    bulo = (own / bundle.META_NAME).read_text(encoding="utf-8")

    accept.accept(str(handmade(tmp_path / "p.nyshtext")))

    assert (own / bundle.META_NAME).read_text(encoding="utf-8") == bulo


def test_korotke_imia_ne_zakhoplyuie_inshi_spravy(space: Path, tmp_path: Path) -> None:
    root = _htr(space)
    others = [make_run(root, "010241-01-00886"), make_run(root, "010241-01-00912-diak_v4")]
    before = [(d / bundle.META_NAME).read_text(encoding="utf-8") for d in others]

    accept.accept(str(handmade(tmp_path / "p.nyshtext", run="010241")))

    assert [(d / bundle.META_NAME).read_text(encoding="utf-8") for d in others] == before


# ── B2: зіткнення імен ──────────────────────────────────────────────────────

def test_vlasnyi_prohin_bez_rehistru_ne_perezapysuietsia(space: Path, tmp_path: Path) -> None:
    own = make_run(_htr(space), "SPR-1")
    (own / "0001.txt").write_text("СВОЄ", encoding="utf-8")
    pack = handmade(tmp_path / "p.nyshtext", run="spr-1")

    for force in (False, True):
        with pytest.raises(accept.AcceptError, match="ВАШІ"):
            accept.accept(str(pack), force=force)
    assert (own / "0001.txt").read_text(encoding="utf-8") == "СВОЄ"


def test_kintseva_krapka_v_imeni_vidmova_do_zapysu(space: Path, tmp_path: Path) -> None:
    own = make_run(_htr(space), "spr3")
    (own / "0001.txt").write_text("СВОЄ", encoding="utf-8")
    pack = handmade(tmp_path / "p.nyshtext", run="spr-x",
                    extra_members={"runs/spr3./0001.txt": b"CHUZHE"})
    with pytest.raises(accept.AcceptError, match="не можна розкласти"):
        accept.accept(str(pack), force=True)
    assert (own / "0001.txt").read_text(encoding="utf-8") == "СВОЄ"


def test_force_zaminiuie_ranishe_pryiniatyi_i_prybyraie_staryi(space: Path,
                                                                tmp_path: Path) -> None:
    accept.accept(str(handmade(tmp_path / "a.nyshtext", pages=5)))
    run = _htr(space) / "spr-8433"
    assert len(list(run.glob("*.txt"))) == 5

    with pytest.raises(accept.AcceptError, match="--force"):
        accept.accept(str(handmade(tmp_path / "b.nyshtext", pages=3)))
    accept.accept(str(handmade(tmp_path / "b.nyshtext", pages=3)), force=True)
    assert len(list(run.glob("*.txt"))) == 3, "сторінки старого пакета лишились"


# ── B3: ворота міряють вміст ────────────────────────────────────────────────

def test_zaiava_bez_vmistu_ne_prokhodyt(space: Path, tmp_path: Path) -> None:
    """🔴 Один аркуш, заявлений як три тисячі, — хибний нуль оптом."""
    pack = handmade(tmp_path / "p.nyshtext", pages=1, claim_pages=3000,
                    manifest={"frames": {"total": 3000}})
    seen = accept.look(str(pack))
    assert not seen.verdict.passed
    assert any("3000" in r for r in seen.verdict.refusals)


def test_khesh_holosu_ne_toi(space: Path, tmp_path: Path) -> None:
    pack = handmade(tmp_path / "p.nyshtext", voice_hash="0" * 64)
    seen = accept.look(str(pack))
    assert any("хеш змісту" in r for r in seen.verdict.refusals)


# ── B4: білий список і чистка мети на прийманні ────────────────────────────

def test_zaivi_fajly_i_hlybyna_vidmova(space: Path, tmp_path: Path) -> None:
    pack = handmade(tmp_path / "p.nyshtext", extra_members={
        "evil.bat": b"echo", "runs/spr-8433/a/b/deep.txt": b"x"})
    with pytest.raises(accept.AcceptError, match="не можна розкласти"):
        accept.accept(str(pack))
    assert not (_htr(space) / "spr-8433").exists()


def test_heometriia_v_tekstovomu_paketi_ne_liahaie(space: Path, tmp_path: Path) -> None:
    pack = handmade(tmp_path / "p.nyshtext",
                    extra_members={"runs/spr-8433/0001.lines.json": b"{}"})
    accept.accept(str(pack))
    assert not list((_htr(space) / "spr-8433").glob("*.lines.json"))


def test_chuzha_meta_chystytsia(space: Path, tmp_path: Path) -> None:
    pack = handmade(tmp_path / "p.nyshtext", meta={
        "model": "pysar_cyr_v17.pt", "case_dir": "//attacker/share/x",
        "logs": "C:" + "/Users/victim", "control_why": "нотатка", "rss_mb": 5})
    accept.accept(str(pack))
    meta = json.loads((_htr(space) / "spr-8433" / bundle.META_NAME)
                      .read_text(encoding="utf-8"))
    assert "attacker" not in json.dumps(meta)
    assert "logs" not in meta and "control_why" not in meta
    assert meta["shared"]["bundle"] == "p.nyshtext"


def test_bez_mety_prohin_usie_odno_chuzhyi(space: Path, tmp_path: Path) -> None:
    """Пакет без `_htr_meta.json`: позначка «чуже» заводиться з маніфесту."""
    pack = tmp_path / "p.nyshtext"
    handmade(pack)
    with tarfile.open(pack) as src:
        members = [(m, src.extractfile(m).read()) for m in src.getmembers()  # type: ignore[union-attr]
                   if not m.name.endswith(bundle.META_NAME)]
    with tarfile.open(pack, "w:gz") as tar:
        for m, blob in members:
            _add(tar, m.name, blob)
    accept.accept(str(pack))
    meta = json.loads((_htr(space) / "spr-8433" / bundle.META_NAME)
                      .read_text(encoding="utf-8"))
    assert meta["shared"] and meta["model"] == "pysar_cyr_v17.pt"


# ── B5: exact не з одного хеша ──────────────────────────────────────────────

def test_odyn_spilnyi_khesh_ne_exact(tmp_path: Path) -> None:
    case = tmp_path / "case"
    case.mkdir()
    for i in range(10):
        (case / f"{i:04d}.jpg").write_bytes(b"x" * (i + 1))
    ours = align.frames_of(case, hash_frames=True)
    theirs = [{"n": i, "name": f"x{i}.jpg", "sha256": f"{i:064x}"} for i in range(500)]
    theirs[0]["sha256"] = ours[0]["sha256"]
    got = align.grade(theirs, case, hash_frames=True)
    assert got.label != align.EXACT and not got.can_crop


def test_vidbytok_z_odnym_slotom_ne_exact(tmp_path: Path) -> None:
    from PIL import Image

    from nyshporka.share import fingerprint as FP

    case = tmp_path / "case"
    case.mkdir()
    for i in range(10):
        Image.new("L", (40, 60), color=20 * i).save(case / f"{i:04d}.png")
    mine = FP.fingerprint(case)
    one = {**mine, "slots": [mine["slots"][2]]}
    got = align.grade([], case, their_fp=one)
    assert got.label != align.EXACT


# ── B6: геометрія лише до свого тексту ──────────────────────────────────────

def test_heometriia_ne_liahaie_u_vlasnyi_prohin(space: Path, tmp_path: Path) -> None:
    own = make_run(_htr(space), "mine-run")
    geom = tmp_path / "g.geom.nyshtext"
    m = manifest_for([])
    with tarfile.open(geom, "w:gz") as tar:
        _add(tar, bundle.MANIFEST_NAME, json.dumps(m.as_json()).encode())
        _add(tar, "runs/mine-run/0001.lines.json", b"{}")
    with pytest.raises(accept.AcceptError, match="власний"):
        accept.accept_geometry(str(geom), force=True)
    assert not list(own.glob("*.lines.json"))


# ── B7, B8, B10: вади пакета — названа відмова, нічого на диску ─────────────

@pytest.mark.parametrize("name", ["runs/spr-8433/0002?.txt", "runs/spr-8433/CON.txt",
                                  "runs/spr-8433/a<b.txt"])
def test_nedopustymi_imena_vidmova_do_zapysu(space: Path, tmp_path: Path, name: str) -> None:
    pack = handmade(tmp_path / "p.nyshtext", extra_members={name: b"x"})
    with pytest.raises(accept.AcceptError, match="не можна розкласти"):
        accept.accept(str(pack))
    assert not (_htr(space) / "spr-8433").exists(), "половина пакета лягла на диск"
    assert not journal.read()


@pytest.mark.parametrize("patch", [
    {"decode": {"pages": "abc"}}, {"decode": {"pages": [1]}},
    {"decode": {"lines": 1e400}}, {"schema": [1]},
    {"frames": {"total": "abc"}},
    {"frames": {"total": 3, "fingerprint": {"version": 1, "frames": 3, "slots": ["x"]}}},
    {"frames": {"total": 3, "fingerprint": {"version": 1, "frames": 3,
                                            "slots": [{"phash": 5}]}}},
])
def test_kryvyi_manifest_nazvana_prychyna(space: Path, tmp_path: Path,
                                          patch: dict[str, Any]) -> None:
    pack = handmade(tmp_path / "p.nyshtext", manifest=patch)
    try:
        seen = accept.look(str(pack))
    except accept.AcceptError:
        return
    assert isinstance(seen.verdict.passed, bool)


@pytest.mark.parametrize("blob", [b"not a gzip at all", b"\x1f\x8b\x08\x00trunc"])
def test_ne_paket_nazvana_prychyna(space: Path, tmp_path: Path, blob: bytes) -> None:
    p = tmp_path / "p.nyshtext"
    p.write_bytes(blob)
    with pytest.raises(accept.AcceptError, match="не прочитати пакет"):
        accept.look(str(p))


def test_frames_ne_v_utf8(space: Path, tmp_path: Path) -> None:
    pack = handmade(tmp_path / "p.nyshtext",
                    extra_members={bundle.FRAMES_NAME: b"\xff\xfe\x00"})
    with pytest.raises(accept.AcceptError, match="UTF-8"):
        accept.look(str(pack))


def test_steli_rozmiru(space: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bundle, "MAX_MEMBER_BYTES", 100)
    pack = handmade(tmp_path / "p.nyshtext",
                    extra_members={"runs/spr-8433/0009.txt": b"x" * 1000})
    with pytest.raises(accept.AcceptError, match="стелю"):
        accept.accept(str(pack))


# ── B9: доказ не перезаписується чужим пакетом ──────────────────────────────

def test_dokaz_z_tym_samym_imenem_ne_zatyraiet(space: Path, tmp_path: Path) -> None:
    (tmp_path / "d1").mkdir()
    (tmp_path / "d2").mkdir()
    a = handmade(tmp_path / "d1" / "text.nyshtext", run="r-a")
    b = handmade(tmp_path / "d2" / "text.nyshtext", run="r-b", pages=2)
    pa = Path(accept.accept(str(a))["proof"])
    pb = Path(accept.accept(str(b))["proof"])
    assert pa != pb
    assert bundle.sha256_of(pa) == bundle.sha256_of(a)
    assert bundle.sha256_of(pb) == bundle.sha256_of(b)


# ── B11: завантаження звіряється з каталогом ────────────────────────────────

def test_zavantazhene_ne_zbihaietsia_z_katalohom(space: Path, tmp_path: Path,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    import nyshporka.sources.http as H

    real = handmade(tmp_path / "p.nyshtext")

    def _download(self: Any, url: str, dest: Path, **_: Any) -> int:
        dest.write_bytes(real.read_bytes())
        return dest.stat().st_size

    monkeypatch.delenv(H.ENV_OFFLINE, raising=False)
    monkeypatch.setattr(H.Fetcher, "download", _download)
    with pytest.raises(accept.AcceptError, match="не збігається з каталогом"):
        accept.fetch("https://x.example/b/1/text.nyshtext", tmp_path / "in",
                     sha256="0" * 64)
    got = accept.fetch("https://x.example/b/1/text.nyshtext", tmp_path / "in",
                       sha256=bundle.sha256_of(real))
    assert got.is_file()


@pytest.mark.parametrize(("url", "kliuch", "yde"), [
    ("https://api.nyshporka.online/v1/d/b/dahmo/315-1-8433/1/text.nyshtext", "tok", True),
    # Без ключа — анонімно, як і досі: пул віддає пакет і так.
    ("https://api.nyshporka.online/v1/d/b/dahmo/315-1-8433/1/text.nyshtext", "", False),
    # Старий рядок каталогу — прямо на байтове сховище. З 20.11.2026 клієнт іде
    # з такою адресою на видачу `/v1/d/` (`adresa_vydachi`), тож ключ їде туди, а
    # не на `cdn.`: інакше людина з ключем потрапляла б у норму аноніма.
    ("https://cdn.nyshporka.online/b/dahmo/315-1-8433/1/text.nyshtext", "tok", True),
    # Чужий сервер з тим самим шляхом — теж ні.
    ("https://x.example/v1/d/b/dahmo/315-1-8433/1/text.nyshtext", "tok", False),
])
def test_kliuch_lyshe_na_vydachu_pulu(url: str, kliuch: str, yde: bool, tmp_path: Path,
                                      monkeypatch: pytest.MonkeyPatch) -> None:
    """Завантаження з ключем пул записує на особу; ключ — лише на `/v1/d/` пулу."""
    import nyshporka.share.upload as U
    import nyshporka.sources.http as H

    real = handmade(tmp_path / "p.nyshtext")
    bachyv: list[dict[str, str]] = []

    def _download(self: Any, url: str, dest: Path, **_: Any) -> int:
        bachyv.append(dict(self._headers))
        dest.write_bytes(real.read_bytes())
        return dest.stat().st_size

    monkeypatch.delenv(H.ENV_OFFLINE, raising=False)
    monkeypatch.setattr(H.Fetcher, "download", _download)
    monkeypatch.setattr(U, "token", lambda: kliuch)
    accept.fetch(url, tmp_path / "in")
    assert (bachyv[0].get("Authorization") == "Bearer tok") is yde


@pytest.mark.parametrize("slots", [["x"], [{"phash": 5, "at": 0.5}], [{"phash": "ab"}],
                                   [{"at": [1], "phash": "ab"}], "ne-spysok"])
def test_kryvyi_vidbytok_ne_valyt_zvirku(slots: Any) -> None:
    """Чужий відбиток звіряється, лише коли на диску є кадри, — тож і вада
    в ньому спливала лише там, у людини, а не на пакуванні."""
    from nyshporka.share import fingerprint as FP

    mine = {"version": 1, "frames": 3,
            "slots": [{"at": 0.5, "n": 2, "phash": "0" * 36, "sha256": "a"}]}
    zbihlos, zvireno = FP.compare(mine, {"version": 1, "frames": 3, "slots": slots})
    assert zbihlos == zvireno == 0


# ── B12: ворота не тримають у пам'яті більше, ніж стеля тексту ──────────────
# Аудит 29.09.2026: tar.gz із нулів на ~4 МБ (64 файли по 64 МБ) проходив усі
# старі стелі, а ворота тримали його текст двічі — байтами й рядками.

def test_tekst_ponad_stelu_pamiati_vidmova(space: Path, tmp_path: Path,
                                           monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bundle, "MAX_TEXT_BYTES", 4096)
    zeros = {f"runs/spr-8433/{i:04d}.txt": bytes(3000) for i in range(10, 14)}
    pack = handmade(tmp_path / "p.nyshtext", extra_members=zeros)
    with pytest.raises(accept.AcceptError, match="тримають у пам'яті"):
        accept.look(str(pack))
    with pytest.raises(bundle.BundleError):
        bundle.read_texts(pack, bundle.inventory(pack))


def test_stelia_tekstu_ne_chipaie_zvychainyi_paket(space: Path, tmp_path: Path,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    pack = handmade(tmp_path / "p.nyshtext", pages=3)
    texts = _texts(3)
    monkeypatch.setattr(bundle, "MAX_TEXT_BYTES", sum(len(b) for b in texts.values()))
    got = bundle.read_texts(pack, bundle.inventory(pack))
    assert got == {"spr-8433": texts}


def test_teksty_chytaiutsia_odnym_prokhodom_u_poriadku_arkhivu(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Перемежані голоси: стрибок назад у gzip — розпакування з початку."""
    pack = tmp_path / "p.nyshtext"
    with tarfile.open(pack, "w:gz") as tar:
        _add(tar, bundle.MANIFEST_NAME, b"{}")
        for i in range(1, 4):
            for run in ("a", "b"):
                _add(tar, f"runs/{run}/{i:04d}.txt", f"{run}{i}".encode())
    inv = bundle.inventory(pack)
    offsets: list[int] = []
    real = tarfile.TarFile.extractfile

    def spy(self: tarfile.TarFile, member: Any) -> Any:
        offsets.append(member.offset)
        return real(self, member)

    monkeypatch.setattr(tarfile.TarFile, "extractfile", spy)
    got = bundle.read_texts(pack, inv)
    assert offsets == sorted(offsets) and len(offsets) == 6
    assert got["b"]["0002.txt"] == b"b2" and got["a"]["0003.txt"] == b"a3"


def test_tally_z_linyvoho_perehliadu(tmp_path: Path) -> None:
    raw = {"r": {"0001.txt": "a\nб\n".encode(), "0002.txt": b"  \n"}}
    assert bundle.tally(bundle.decoded(raw), {"r": "m"}) == {
        "pages": 2, "lines": 2, "chars": 2, "text_lines": 2, "text_chars": 2, "blank_pages": 1}


# ── B13: обрив приймання не лишає чужого тексту без позначки ────────────────
# Аудит 29.09.2026: `_clear_run` → `extract` → `_stamp_run` просто в теці
# прогону; обрив між кроками лишав текст без `shared`, і він читався як свій.

def _obryv(*_: Any, **__: Any) -> None:
    raise KeyboardInterrupt("обрив посеред приймання")


def _leftovers(root: Path) -> list[str]:
    return [p.name for p in root.iterdir() if p.name.startswith(".")]


def test_obryv_novoho_pryimannia_nichoho_ne_lyshaie(space: Path, tmp_path: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(accept, "_stamp_run", _obryv)
    with pytest.raises(KeyboardInterrupt):
        accept.accept(str(handmade(tmp_path / "p.nyshtext")))
    root = _htr(space)
    assert not (root / "spr-8433").exists(), "текст без позначки «чуже» ліг на місце"
    assert not _leftovers(root)


def test_obryv_zaminy_lyshaie_staryi_i_force_pratsiuie(space: Path, tmp_path: Path,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    accept.accept(str(handmade(tmp_path / "a.nyshtext", pages=5)))
    run = _htr(space) / "spr-8433"
    b = handmade(tmp_path / "b.nyshtext", pages=3)

    with monkeypatch.context() as mp:
        mp.setattr(accept, "_stamp_run", _obryv)
        with pytest.raises(KeyboardInterrupt):
            accept.accept(str(b), force=True)
    meta = json.loads((run / bundle.META_NAME).read_text(encoding="utf-8"))
    assert meta["shared"]["bundle"] == "a.nyshtext"
    assert len(list(run.glob("*.txt"))) == 5
    assert not _leftovers(_htr(space))

    # Повтор після обриву — чужий прогін лишився чужим, а не «вашим».
    accept.accept(str(b), force=True)
    assert len(list(run.glob("*.txt"))) == 3


def test_zbii_perejmenuvannia_povertaie_staryi(space: Path, tmp_path: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    accept.accept(str(handmade(tmp_path / "a.nyshtext", pages=5)))
    root = _htr(space)
    real = accept.os.rename

    def rename(src: Any, dest: Any) -> None:
        if Path(dest) == root / "spr-8433" and Path(src).parent.name != ".old":
            raise OSError("диск відпав")
        real(src, dest)

    monkeypatch.setattr(accept.os, "rename", rename)
    with pytest.raises(OSError, match="диск відпав"):
        accept.accept(str(handmade(tmp_path / "b.nyshtext", pages=3)), force=True)
    meta = json.loads((root / "spr-8433" / bundle.META_NAME).read_text(encoding="utf-8"))
    assert meta["shared"]["bundle"] == "a.nyshtext"
    assert len(list((root / "spr-8433").glob("*.txt"))) == 5
    assert not _leftovers(root)


def test_zamina_zberihaie_ne_paketne(space: Path, tmp_path: Path) -> None:
    """Заміна міняє текст, мету й геометрію; решта в теці лишається."""
    accept.accept(str(handmade(tmp_path / "a.nyshtext", pages=5)))
    run = _htr(space) / "spr-8433"
    (run / "notatky.md").write_text("моє", encoding="utf-8")
    (run / "0001.lines.json").write_text("{}", encoding="utf-8")
    accept.accept(str(handmade(tmp_path / "b.nyshtext", pages=3)), force=True)
    assert (run / "notatky.md").read_text(encoding="utf-8") == "моє"
    assert not (run / "0001.lines.json").exists()
    assert len(list(run.glob("*.txt"))) == 3
    assert not _leftovers(_htr(space))


# ── аудит 29.09.2026: коротке ім'я 8.3 відкриває чужу теку ─────────────────

def test_korotke_imia_83_ne_perezapysuie_vlasnyi_prohin(
        space: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 `DAHMO_~1` на NTFS із короткими іменами відкриває `DAHMO_1789_…`.

    Рядком ці імена різні, тож звірка з `iterdir()` зіткнення не бачила, і
    чужий пакет ліг би поверх власного прочитання. Короткі імена на дисках
    тестів зазвичай вимкнені, тож поведінку файлової системи відтворює
    підміна `exists`/`samefile` рівно для цієї пари шляхів.
    """
    root = _htr(space)
    own = make_run(root, "DAHMO_1789_long_name")
    alias = root / "DAHMO_~1"
    real_exists, real_same = Path.exists, Path.samefile

    def exists(self: Path, *a: Any, **kw: Any) -> bool:
        return True if self == alias else real_exists(self, *a, **kw)

    def samefile(self: Path, other: Any) -> bool:
        if self == alias:
            return Path(other) == own
        return real_same(self, other)

    monkeypatch.setattr(Path, "exists", exists)
    monkeypatch.setattr(Path, "samefile", samefile)
    mine, theirs = accept._clashes(root, ["DAHMO_~1"])
    assert mine == ["DAHMO_1789_long_name"] and theirs == []


def test_imia_formy_83_vidmova_do_zapysu(space: Path, tmp_path: Path) -> None:
    """Прогін із назвою форми `~1` не розкладається взагалі — ще до диска."""
    root = _htr(space)
    own = make_run(root, "DAHMO_1789_long_name")
    bulo = (own / bundle.META_NAME).read_text(encoding="utf-8")
    with pytest.raises(accept.AcceptError, match="не можна розкласти"):
        accept.accept(str(handmade(tmp_path / "p.nyshtext", run="DAHMO_~1")),
                      force=True)
    assert (own / bundle.META_NAME).read_text(encoding="utf-8") == bulo
    assert not journal.read()


# ── аудит 29.09.2026: завантаження не лягає в сховище доказів ──────────────

def _serve(monkeypatch: pytest.MonkeyPatch, by_url: dict[str, Path]) -> list[str]:
    """Двійник мережі: адреса → локальний файл пакета."""
    import nyshporka.sources.http as H

    asked: list[str] = []

    def _download(self: Any, url: str, dest: Path, **_: Any) -> int:
        asked.append(url)
        dest.write_bytes(by_url[url].read_bytes())
        return dest.stat().st_size

    monkeypatch.delenv(H.ENV_OFFLINE, raising=False)
    monkeypatch.setattr(H.Fetcher, "download", _download)
    return asked


def _inbox_files() -> list[Path]:
    box = journal.inbox()
    return sorted(box.iterdir()) if box.is_dir() else []


def test_inspect_adresy_ne_lyshaie_nichoho_v_dokazakh(
        space: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Подивитись ≠ прийняти: ні відхилений, ні пропущений пакет не
    лягає в inbox, і робоча тека після огляду порожня."""
    from nyshporka.ops_share import ShareLookArgs, share_inspect

    good = handmade(tmp_path / "g.nyshtext")
    bad = handmade(tmp_path / "b.nyshtext", claim_pages=99)
    _serve(monkeypatch, {"https://pool.example/b/dahmo/1/1/7/text.nyshtext": good,
                         "https://pool.example/b/dahmo/1/1/8/text.nyshtext": bad})
    for url in ("https://pool.example/b/dahmo/1/1/7/text.nyshtext",
                "https://pool.example/b/dahmo/1/1/8/text.nyshtext"):
        env = share_inspect(ShareLookArgs(src=url))
        assert env.ok, env
        assert env.data["path"] == url
    assert _inbox_files() == []
    left = accept.staging()
    assert not left.exists() or not any(left.rglob("*.nyshtext"))


def test_vidkhylenyi_vorotamy_ne_liahaie_v_dokazy(
        space: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bad = handmade(tmp_path / "b.nyshtext", claim_pages=99)
    url = "https://pool.example/b/dahmo/1/1/8/text.nyshtext"
    _serve(monkeypatch, {url: bad})
    with pytest.raises(accept.AcceptError, match="ворота"):
        accept.accept(url)
    assert _inbox_files() == []


def test_insha_adresa_z_tymy_samymy_lankamy_ne_zatyraie_dokaz(
        space: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Дві адреси з однаковими останніми ланками дають одне ім'я файлу.

    Доти друге завантаження лягало в inbox прямим `replace` і підміняло
    байти першого доказу, на який уже посилався журнал.
    """
    a = handmade(tmp_path / "a.nyshtext", run="r-a")
    b = handmade(tmp_path / "b.nyshtext", run="r-b", pages=2)
    ua = "https://one.example/x/b/dahmo/1/1/7/text.nyshtext"
    ub = "https://two.example/y/b/dahmo/1/1/7/text.nyshtext"
    _serve(monkeypatch, {ua: a, ub: b})
    pa = Path(accept.accept(ua)["proof"])
    pb = Path(accept.accept(ub)["proof"])
    assert pa != pb
    assert bundle.sha256_of(pa) == bundle.sha256_of(a)
    assert bundle.sha256_of(pb) == bundle.sha256_of(b)
    rows = journal.read(journal.IMPORTED)
    for row in rows:
        assert bundle.sha256_of(Path(row["path"])) == row["sha256"]


# ── відгук №26 (24.11.2026): ім'я тримає ІНША справа ───────────────────────

def test_imia_inshoi_spravy_paket_liahaie_poruch(space: Path, tmp_path: Path) -> None:
    """🔴 Голе `spr-8433` іншої справи не блокує прийом і не перезаписується."""
    root = _htr(space)
    own = make_run(root, "spr-8433", case_key="DATO/318/1/8433")
    (own / "0001.txt").write_text("СВОЄ", encoding="utf-8")

    got = accept.accept(str(handmade(tmp_path / "p.nyshtext")))

    assert got["runs"] == ["dahmo-spr-8433"]
    assert got["runs_renamed"] == {"spr-8433": "dahmo-spr-8433"}
    assert got["runs_busy"] == {"spr-8433": "DATO/318/1/8433"}
    assert (own / "0001.txt").read_text(encoding="utf-8") == "СВОЄ"
    meta = json.loads((root / "dahmo-spr-8433" / bundle.META_NAME).read_text(encoding="utf-8"))
    assert meta["shared"]["pool_run"] == "spr-8433"
    assert not _leftovers(root)


def test_povtornyi_pryiom_znakhodyt_svoiu_perejmenovanu_teku(space: Path,
                                                             tmp_path: Path) -> None:
    """Той самий пакет удруге — у ту саму теку (`--force`), а не в третю."""
    root = _htr(space)
    make_run(root, "spr-8433", case_key="DATO/318/1/8433")
    accept.accept(str(handmade(tmp_path / "a.nyshtext", pages=5)))

    with pytest.raises(accept.AcceptError, match="--force"):
        accept.accept(str(handmade(tmp_path / "b.nyshtext", pages=3)))
    got = accept.accept(str(handmade(tmp_path / "b.nyshtext", pages=3)), force=True)

    assert got["runs"] == ["dahmo-spr-8433"]
    assert len(list((root / "dahmo-spr-8433").glob("*.txt"))) == 3
    assert not (root / "dahmo-315-spr-8433").exists()


def test_i_prefiks_zainiatyi_inshoiu_spravoiu_bere_fond(space: Path, tmp_path: Path) -> None:
    root = _htr(space)
    make_run(root, "spr-8433", case_key="DATO/318/1/8433")
    make_run(root, "dahmo-spr-8433", case_key="DAHMO/17/1/8433")

    got = accept.accept(str(handmade(tmp_path / "p.nyshtext")))

    assert got["runs"] == ["dahmo-315-spr-8433"]


def test_ta_sama_sprava_bez_kliucha_po_staromu(space: Path, tmp_path: Path) -> None:
    """Без ключа в меті справу не розрізнити — діє стара відмова «ВАШІ»."""
    root = _htr(space)
    own = make_run(root, "spr-8433", case_key="")
    with pytest.raises(accept.AcceptError, match="ВАШІ"):
        accept.accept(str(handmade(tmp_path / "p.nyshtext")))
    assert sorted(p.name for p in root.iterdir() if not p.name.startswith(".")) == [own.name]


@pytest.mark.parametrize("have", ["DAHMO/315/_/8433", "ДАХмО 315-1-8433", "DAHMO/315/8433"])
def test_ta_sama_sprava_inshym_zapysom_kliucha_lyshaie_vidmovu(
        space: Path, tmp_path: Path, have: str) -> None:
    """Невідомий опис, шифра замість ключа чи ключ до 0.22 — та сама справа:
    вдруге під новим іменем вона не лягає, діє стара відмова «ВАШІ»."""
    root = _htr(space)
    make_run(root, "spr-8433", case_key=have)
    with pytest.raises(accept.AcceptError, match="ВАШІ"):
        accept.accept(str(handmade(tmp_path / "p.nyshtext")))
    assert not (root / "dahmo-spr-8433").exists()


# ── обірване завантаження не лишає `.part` в одноразовій теці ───────────────

def test_obirvane_zavantazhennia_ne_lyshaie_smittia(tmp_path: Path,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Прибирався `.dl`, якого на обриві ще не було; `.dl.part` до 2 ГБ
    лишався в `derived/share-incoming` назавжди, а тека — нова щоразу."""
    import nyshporka.sources.http as H

    def _download(self: Any, url: str, dest: Path, **kw: Any) -> int:
        assert kw.get("keep_partial") is False, "дочитувати з одноразової теки нікому"
        dest.with_name(dest.name + ".part").write_bytes(b"x" * 1000)
        raise H.HttpError(f"{url}: ReadError після 3 спроб", status=None)

    monkeypatch.delenv(H.ENV_OFFLINE, raising=False)
    monkeypatch.setattr(H.Fetcher, "download", _download)
    teka = tmp_path / "in" / "123-456"
    with pytest.raises(accept.AcceptError):
        accept.fetch("https://x.example/b/1/text.nyshtext", teka)
    assert not teka.exists(), list(teka.iterdir()) if teka.exists() else None


def test_download_bez_dochytuvannia_prybyraie_part_i_ne_obitsiaie(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    import nyshporka.sources.http as H

    class _Cut(httpx.SyncByteStream):
        def __iter__(self):  # type: ignore[no-untyped-def]
            yield b"a" * 100
            raise httpx.ReadError("обрив")

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"Content-Length": "1000"}, stream=_Cut())

    monkeypatch.setattr(H.time, "sleep", lambda s: None)
    f = H.Fetcher(delay=0.0, attempts=2,
                  client=httpx.Client(transport=httpx.MockTransport(handler)))
    dest = tmp_path / "p.nyshtext"
    with pytest.raises(H.HttpError) as ei:
        f.download("https://x.example/p", dest, keep_partial=False)
    assert "дочитає" not in str(ei.value)
    assert not dest.with_name(dest.name + ".part").exists()

    with pytest.raises(H.HttpError) as ei:
        f.download("https://x.example/p", dest)          # типово — лишає й обіцяє
    assert "дочитає" in str(ei.value)
    assert dest.with_name(dest.name + ".part").exists()
