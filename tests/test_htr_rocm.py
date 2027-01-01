"""Експериментальний ROCm: спільний API CUDA не доводить тотожність."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from nyshporka.htr import env, gpu
from nyshporka.htr import runner as R


@pytest.mark.parametrize(("req", "backend", "works", "want"), [
    ("auto", "rocm", True, "cpu"),
    ("cuda:0", "rocm", True, "cpu"),
    ("rocm", "rocm", True, "cuda:0"),
    ("rocm", "rocm", False, "cpu"),
    ("rocm", "cuda", True, "cpu"),
    ("auto", "cuda", True, "cuda:0"),
    ("cpu", "rocm", True, "cpu"),
])
def test_rocm_is_explicit(req, backend, works, want):
    got, why = R.resolve_device(req, cuda_ok=works, mps_ok=False, cuda_backend=backend,
                                proven=frozenset())
    assert got == want
    if req == "rocm" and got == "cpu":
        assert "ROCm" in why


def test_auto_does_not_probe_unproven_rocm(monkeypatch):
    assert R.SEG_DEVICE_PROVEN_ON["rocm"] == ()
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv(gpu.DEVICE_ENV, raising=False)
    monkeypatch.setattr(gpu, "detect_card", lambda: None)
    monkeypatch.setattr(gpu, "_engine_report", lambda: pytest.fail("зайвий огляд"))
    assert gpu.shard_device() == ""


def test_rocm_requires_an_executed_kernel():
    bad = SimpleNamespace(version=SimpleNamespace(hip="7.0"),
                          cuda=SimpleNamespace(is_available=lambda: True))
    assert not R.rocm_available(bad)
    assert not R.rocm_available(SimpleNamespace())


@pytest.mark.parametrize(("hip", "gib", "override", "expected_mb"), [
    ("7.14", 20, None, 4096),
    ("7.14", 4, None, 2048),
    ("7.14", 20, 768, 768),
    ("7.14", 20, 1000000, 10240),
    (None, 20, None, 768),
    (None, 20, 1536, 1536),
])
def test_pp_budget_and_grouping(monkeypatch, hip, gib, override, expected_mb):
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(version=SimpleNamespace(hip=hip)))
    budget = R._pp_budget_px("cuda:0", gib * 1024, override)
    assert budget == pytest.approx(expected_mb / R.PP_MB_PER_KPX * 1000)
    # 16 рядків разом потребують за оцінкою 1760 МіБ. За 768 МіБ група розпадається.
    crops = [SimpleNamespace(width=2000, height=96, size=(2000, 96)) for _ in range(16)]
    order = list(range(16))
    groups = R._pp_groups(crops, order, 96, budget)
    assert (groups == [order]) == (expected_mb >= 1760)


def test_rocm_uses_the_same_cache_rules_as_mps(monkeypatch, tmp_path):
    fake = SimpleNamespace(version=SimpleNamespace(hip="7.0"), __version__="2.14.0+rocm")
    monkeypatch.setitem(sys.modules, "torch", fake)
    amd = R.Segmenter("model", "cuda:0", cache_dir=tmp_path)
    cpu = R.Segmenter("model", "cpu", cache_dir=tmp_path)
    assert amd._full_key() == {**cpu._full_key(), "device": "rocm"}
    assert amd._file("page", 0) == cpu._file("page", 0)
    monkeypatch.setattr(R, "_seg_to_blob", lambda seg: seg)
    monkeypatch.setattr(R, "_seg_from_blob", lambda seg: seg)
    cpu.save("page", 0, "", "cpu")
    assert cpu.load("page", 0, "") == "cpu" and amd.load("page", 0, "") is None
    amd.save("page", 0, "", "amd")
    assert amd.load("page", 0, "") == "amd" and cpu.load("page", 0, "") is None
    assert R._made_by("cuda:0")["device"] == "rocm"
    assert R.pysar_fp16_wanted("auto", "cuda:0")[0] is False
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(version=SimpleNamespace(hip=None)))
    nvidia = R.Segmenter("model", "cuda:0", cache_dir=tmp_path)
    assert "device" not in nvidia._full_key()
    assert nvidia._file("page", 0) == cpu._file("page", 0)


def test_rocm_shards_require_the_explicit_choice_and_working_hip(monkeypatch):
    monkeypatch.setenv(gpu.DEVICE_ENV, "rocm")
    monkeypatch.setattr(gpu, "detect_card", lambda: None)
    assert gpu.shard_device(SimpleNamespace(hip="7.0", cuda=True)) == "cuda"
    assert gpu.shard_device(SimpleNamespace(hip="7.0", cuda=False)) == ""
    assert gpu.shard_device(SimpleNamespace(hip="", cuda=True)) == ""


@pytest.mark.parametrize(("version", "allowed"), [("2.14.0+rocm", True), ("2.15.0", False)])
def test_auto_cache_shards_and_doctor_follow_the_same_table(monkeypatch, version, allowed):
    from nyshporka.setup import doctor

    # Лише в тесті імітуємо майбутню звірку на AMD для однієї версії.
    monkeypatch.setitem(gpu.SEG_DEVICE_PROVEN_ON, "rocm", ("2.14",))
    monkeypatch.setitem(R.SEG_DEVICE_PROVEN_ON, "rocm", ("2.14",))
    monkeypatch.setattr(R, "SEG_DEVICE_PROVEN", R.proven_devices(version))
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(version=SimpleNamespace(hip="7.0")))
    monkeypatch.setenv(gpu.DEVICE_ENV, "auto")
    monkeypatch.setattr(gpu, "detect_card", lambda: None)
    rep = env.EnvReport(ok=True, torch=version, python=Path("py"), hip="7.0", cuda=True)
    monkeypatch.setattr(doctor, "_engine_report", lambda: rep)
    monkeypatch.setattr(gpu, "_engine_report", lambda: rep)
    got, _ = R.resolve_device("auto", cuda_ok=True, mps_ok=False, cuda_backend="rocm")
    assert got == ("cuda:0" if allowed else "cpu")
    assert ("device" not in R.Segmenter("model", "cuda:0")._full_key()) == allowed
    assert gpu.shard_device() == ("cuda" if allowed else "")
    assert doctor._torch().level == ("ok" if allowed else "warn")


@pytest.mark.parametrize(("hip", "works"), [("7.0", True), ("7.0", False), (None, True)])
def test_inspect_reads_hip_with_torch_version(monkeypatch, tmp_path, hip, works):
    # Справжній процес для запиту версій, але без залежності від torch чи GPU.
    monkeypatch.chdir(tmp_path)
    (tmp_path / "torch.py").write_text(
        f"__version__ = '2.14.0'\nclass version:\n    hip = {hip!r}\n", encoding="utf-8")
    monkeypatch.setattr(env, "venv_python", lambda _: Path(sys.executable))
    run = env._probe
    monkeypatch.setattr(env, "_version_of", lambda *_: "")
    calls = []

    def probe(_py, code):
        calls.append(code)
        if code == env.CUDA_WORKS:
            return "True" if works else None
        if "get_device_capability" in code:
            return "8.6"
        if code == env.MPS_WORKS:
            return "False"
        return run(_py, code)

    monkeypatch.setattr(env, "_probe", probe)
    rep = env.inspect(tmp_path, SimpleNamespace(packages=[], vcs_packages=[]))
    assert (rep.torch, rep.hip, rep.cuda) == ("2.14.0", hip or "", works)
    assert rep.capability == ("" if hip else "8.6")
    assert len(calls) == 2 + int(not hip) + int(sys.platform == "darwin" and not works)


def test_rocm_installer_uses_explicit_index_and_checks_kernel(monkeypatch, capsys):
    monkeypatch.setattr(sys, "platform", "linux")
    answers = iter(("False", "True"))
    monkeypatch.setattr(env, "_probe", lambda *args: next(answers))
    monkeypatch.setattr(env, "_pinned_torch", lambda *args: ["torch==2.14.0", "torchvision"])
    cmds = []
    monkeypatch.setattr(env, "_run", cmds.append)
    man = SimpleNamespace(cuda_index_url=lambda tag: "https://download.pytorch.org/whl/" + tag)
    env._ensure_cuda(Path("venv"), man, force_tag="rocm7.0")
    assert cmds[0][-1].endswith("/rocm7.0")
    assert "torch==2.14.0" in cmds[0]
    assert "ROCm рахує" in capsys.readouterr().out


def test_invalid_rocm_tag_does_not_install(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(env, "_run", lambda *args: pytest.fail("invalid tag installed"))
    env._ensure_rocm(Path("python"), SimpleNamespace(), "uv", "rocm-invalid")


def _install(monkeypatch, platform: str, tag: str):
    from typer.testing import CliRunner

    from nyshporka import cli
    from nyshporka.setup import doctor

    tags: list[str] = []
    rep = SimpleNamespace(python="3.12", kraken="7.1.1", torch="2.14.0", cuda=False, capability="",
                          mps=False, problems=[], missing=[], ok=True)
    monkeypatch.setattr(cli, "_need", lambda *_a: None)
    monkeypatch.setattr(doctor, "engine_venv", lambda: Path("venv"))
    monkeypatch.setattr(env, "setup", lambda _v, **kw: tags.append(kw["force_tag"]) or rep)
    monkeypatch.setattr(cli.sys, "platform", platform)
    return CliRunner().invoke(cli.app, ["htr", "install", "--cuda", tag]), tags


@pytest.mark.parametrize("tag", ["rocm7.2", "rocm6.4.1", "cu128"])
def test_the_install_command_takes_the_tag_from_the_guide(monkeypatch, tag):
    """🪤 #102: інструкція радила `--cuda rocmX.Y`, а команда приймала лише `cuNNN`."""
    got, tags = _install(monkeypatch, "linux", tag)
    assert got.exit_code == 0, got.output
    assert tags == [tag]


@pytest.mark.parametrize(("platform", "tag"), [
    ("win32", "rocm7.2"), ("darwin", "rocm7.2"), ("linux", "rocm7"), ("linux", "rocm7.2/../x")])
def test_a_tag_that_cannot_be_installed_is_refused(monkeypatch, platform, tag):
    got, tags = _install(monkeypatch, platform, tag)
    assert got.exit_code == 2 and not tags


def test_miopen_does_not_benchmark_every_line_width():
    """Змінна мусить стояти до першого `import torch`, а явне рішення запускача — лишатись."""
    src = Path(R.__file__).read_text(encoding="utf-8")
    line = 'os.environ.setdefault("MIOPEN_FIND_MODE", "2")'
    assert src.count(line) == 1
    assert src.index(line) < src.index("\nimport numpy")
