"""Local secret loading without exposing credentials in source control."""

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def load_local_secrets() -> None:
    secret_files = {
        "OPENROUTER_API_KEY": PROJECT_ROOT / "API" / "openrouter.txt",
        "ELEVENLABS_API_KEY": PROJECT_ROOT / "API" / "elevenlab.txt",
    }
    for variable, path in secret_files.items():
        if not os.getenv(variable) and path.is_file():
            value = path.read_text(encoding="utf-8").strip()
            if value:
                os.environ[variable] = value
