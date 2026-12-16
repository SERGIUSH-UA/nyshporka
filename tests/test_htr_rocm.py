"""Експериментальний ROCm: спільний API CUDA не доводить тотожність."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from nyshporka.htr import env, gpu
from nyshporka.htr import runner as R


@pytest.mark.parametrize(("req", "hip", "cuda", "works", "want"), [
    ("auto", True, True, True, "cpu"),
    ("cuda:0", True, True, True, "cpu"),
    ("rocm", True, True, True, "cuda:0"),
    ("rocm", True, True, False, "cpu"),
    ("rocm", False, True, True, "cpu"),
    ("auto", False, True, False, "cuda:0"),
    ("cpu", True, True, True, "cpu"),
])
def test_rocm_is_explicit(req, hip, cuda, works, want):
    got, _ = R.resolve_device(req, cuda_ok=cuda, mps_ok=False,
                              hip_build=hip, rocm_ok=works)
    assert got == want


def test_rocm_requires_an_executed_kernel():
    bad = SimpleNamespace(version=SimpleNamespace(hip="7.0"),
                          cuda=SimpleNamespace(is_available=lambda: True))
    assert not R.rocm_available(bad)
    assert not R.rocm_available(SimpleNamespace())


def test_rocm_cache_does_not_replace_cpu_or_cuda(monkeypatch, tmp_path):
    fake = SimpleNamespace(version=SimpleNamespace(hip="7.0"), __version__="2.14.0+rocm")
    monkeypatch.setitem(sys.modules, "torch", fake)
    amd = R.Segmenter("model", "cuda:0", cache_dir=tmp_path)
    cpu = R.Segmenter("model", "cpu", cache_dir=tmp_path)
    assert amd._full_key()["device"] == "rocm"
    assert amd._file("page", 0) != cpu._file("page", 0)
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
