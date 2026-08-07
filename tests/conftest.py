"""Shared fixtures.

Two hard rules for this suite, both because of where it runs — a T14s Gen 1 with
8GB, no CUDA, and often no wifi:

1. No network, no model downloads, no camera. Every test here is pure logic.
2. Nothing touches the real .aniwe_state.json. A test run must not reshuffle the
   anti-repeat rotation that the booth is relying on.
"""

import pytest

from aniwe import session

# Anything that changes behaviour if it happens to be set in the developer's shell
# or leaked in from .env. Cleared for every test so results don't depend on the
# machine the suite runs on.
_ENV_KEYS = (
    "ANIWE_FORCE_PERSONA",
    "OPENROUTER_MODEL",
    "OPENROUTER_API_KEY",
    "OLLAMA_MODEL",
    "ELEVENLABS_MODEL",
    "ELEVENLABS_VOICE_ID",
    "ELEVENLABS_API_KEY",
    "TTS_PROVIDER",
    "WHISPER_MODEL",
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    # Per-persona voice overrides are dynamic (ANIWE_VOICE_KAEDE, ...), so clear by prefix.
    import os

    for key in [k for k in os.environ if k.startswith("ANIWE_VOICE_")]:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    """Redirect the anti-repeat state file into a temp dir for every test."""
    monkeypatch.setattr(session, "STATE_PATH", tmp_path / "aniwe_state.json")
    return tmp_path / "aniwe_state.json"
