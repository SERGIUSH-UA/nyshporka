"""Черга тестів на машині — `mistsia.py`."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import mistsia
import pytest

SPRAVZHNIA_TEKA = mistsia._teka


@pytest.fixture(autouse=True)
def _svoia_teka(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Справжні місця тримає прогін, у якому йде цей тест."""
    monkeypatch.setattr(mistsia, "_teka", lambda: tmp_path / "mistsia")
    monkeypatch.setattr(mistsia, "_mistsia", [])
    monkeypatch.setattr(mistsia, "CHEKATY_S", 0)
    monkeypatch.delenv("CI", raising=False)


def _cfg(*args: str, teka: Path = Path(), n: object = "auto", **opts: object) -> SimpleNamespace:
    option = {"collectonly": False, "help": False, "version": False, "usepdb": False,
              "reliz": False, "numprocesses": n, **opts}
    return SimpleNamespace(args=list(args), option=SimpleNamespace(**option),
                           invocation_params=SimpleNamespace(dir=teka), rootpath=teka,
                           getini=lambda _: ".pytest_cache")


def test_mistsia_diliatsia_i_vertaiutsia() -> None:
    persha = mistsia.zainiaty(6)
    druha = mistsia.zainiaty(4)
    assert (len(persha), len(druha)) == (6, 2), "вільно два — іде на двох, а не чекає"
    with pytest.raises(pytest.UsageError, match="місця не звільнились"):
        mistsia.zainiaty(1)
    persha.pop().close()
    with pytest.raises(pytest.UsageError):
        mistsia.zainiaty(6, shchonaimenshe=3)
    ostannie = mistsia.zainiaty(1)
    assert len(ostannie) == 1, "пак, якому забракло, свого місця не притримав"
    for f in (*persha, *druha, *ostannie):
        f.close()


def test_holyi_pytest_vidmovliaie_a_na_ci_ni(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _cfg("tests")
    with pytest.raises(pytest.UsageError, match="--reliz"):
        mistsia.pytest_cmdline_main(cfg)  # type: ignore[arg-type]
    monkeypatch.setenv("CI", "true")
    mistsia.pytest_cmdline_main(cfg)  # type: ignore[arg-type]
    assert cfg.option.numprocesses == "auto", "на CI число воркерів рахує сам xdist"


@pytest.mark.parametrize(("faily", "testiv", "ochikuiemo"), [
    (1, 500, 0),   # один файл — у цьому ж процесі
    (3, 10, 0),    # тридцять тестів другого інтерпретатора не окупають
    (3, 100, 3),   # не більше, ніж файлів
    (9, 100, 4),
])
def test_skilky_protsesiv(tmp_path: Path, faily: int, testiv: int, ochikuiemo: int) -> None:
    imena = [f"test_{i}.py" for i in range(faily)]
    for imia in imena:
        (tmp_path / imia).write_text("def test_a(): ...\n" * testiv, encoding="utf-8")
    cfg = _cfg(*imena, teka=tmp_path)
    mistsia.pytest_cmdline_main(cfg)  # type: ignore[arg-type]
    mistsia.zvilnyty()
    assert cfg.option.numprocesses == ochikuiemo


def test_lf_ne_pak_lyshe_koly_ye_shcho_povtoriuvaty(tmp_path: Path) -> None:
    """`config.cache` ще не існує, коли вирішується черга: `--lf` брався за повний пак."""
    cfg = _cfg("tests", teka=tmp_path, lf=True)
    assert mistsia.povnyi(cfg), "падінь не записано — pytest пожене все"  # type: ignore[arg-type]
    kesh = tmp_path / ".pytest_cache/v/cache/lastfailed"
    kesh.parent.mkdir(parents=True)
    kesh.write_text(json.dumps({"test_a.py::test_x": True}), encoding="utf-8")
    assert mistsia.povnyi(cfg), "файла з падінням уже немає"  # type: ignore[arg-type]
    (tmp_path / "test_a.py").touch()
    assert not mistsia.povnyi(cfg)  # type: ignore[arg-type]


def test_povnyi_pak_bere_shist() -> None:
    cfg = _cfg("tests", reliz=True)
    mistsia.pytest_cmdline_main(cfg)  # type: ignore[arg-type]
    mistsia.zvilnyty()
    assert cfg.option.numprocesses == 6


def test_mistsia_odni_na_mashynu() -> None:
    """Сусідні проєкти займають ті самі файли: розійдуться — черги не буде, і мовчки."""
    assert mistsia.MISTS == 8
    assert SPRAVZHNIA_TEKA().parts[-2:] == (".cache", "pytest-mistsia")
