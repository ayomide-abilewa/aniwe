"""Local secret and settings loading, without exposing credentials in source control."""

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def load_local_secrets() -> None:
    """Populate the environment from `.env` and `API/`, without overriding a real one.

    Both halves belong together. `.env` holds the tuning the booth was set up with —
    pinned model, TTS provider, Whisper size — and `API/` holds the keys. Loading only
    the keys gets you an online booth running defaults the operator never chose, which
    is a subtler failure than an offline one and reads as "the demo just got worse".

    An already-set variable always wins, so a deliberate override on the command line
    survives, and the test suite's cleared environment stays cleared.
    """
    _load_env_file(PROJECT_ROOT / ".env")

    secret_files = {
        "OPENROUTER_API_KEY": PROJECT_ROOT / "API" / "openrouter.txt",
        "ELEVENLABS_API_KEY": PROJECT_ROOT / "API" / "elevenlab.txt",
    }
    for variable, path in secret_files.items():
        if not os.getenv(variable) and path.is_file():
            # During key rotation, keep one candidate per line. The newest key is
            # the final non-comment line; joining both creates an invalid key.
            values = [
                line.strip()
                for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.lstrip().startswith("#")
            ]
            if values:
                os.environ[variable] = values[-1]


def _load_env_file(path: Path) -> None:
    """Minimal KEY=VALUE reader.

    Deliberately not python-dotenv: this runs at import of the server, and the booth
    should not fail to start because an optional dependency is missing from whichever
    interpreter the venue laptop picked up.
    """
    if not path.is_file():
        return
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        stripped = stripped.removeprefix("export ").lstrip()
        key, separator, value = stripped.partition("=")
        if not separator:
            continue
        key = key.strip()
        value = value.strip()
        # Strip one matched pair of quotes; a value like  say="hi"  keeps its inner ones.
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and not os.getenv(key):
            os.environ[key] = value
