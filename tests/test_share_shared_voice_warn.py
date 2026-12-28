"""Попередження в `share pack`, коли `shared` відкидає другий голос справи."""
from __future__ import annotations

from nyshporka.share import publish as P


def test_shared_voice_dropped_warns_when_single_voice() -> None:
    decode = {"voices": [{"run": "op4-spr-42", "model": "diak_v16"}]}
    skipped = [
        {
            "run": "op4-spr-42-daso_007816937.s.x-007816937-00001-00893",
            "why": "чужий прийнятий прогін — його віддає автор, не ви",
        }
    ]
    msg = P._shared_voice_dropped(decode, skipped)
    assert "op4-spr-42-daso_007816937.s.x-007816937-00001-00893" in msg
    assert "shared" in msg


def test_shared_voice_dropped_silent_when_two_voices() -> None:
    decode = {
        "voices": [
            {"run": "op4-spr-42", "model": "pysar_cyr_v31.pt"},
            {"run": "op4-spr-42-diak_v16", "model": "diak_v16"},
        ]
    }
    skipped = [
        {
            "run": "op4-spr-42-old.s.x-007816937-00001-00893",
            "why": "чужий прийнятий прогін — його віддає автор, не ви",
        }
    ]
    assert P._shared_voice_dropped(decode, skipped) == ""
