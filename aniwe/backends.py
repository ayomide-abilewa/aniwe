"""Picks between cloud and local, and remembers when the cloud is down.

Convention wifi fails in bursts. Probing OpenRouter before every call adds latency
to every turn; never probing means every visitor after the drop eats a full
timeout. So: try the cloud, and once it fails, stop trying for a bit.
"""

import os
import time

import requests

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/")

# After a cloud failure, skip the cloud entirely for this long.
_COOLDOWN_SECONDS = 60.0
# How long local-backend probes stay cached.
_PROBE_TTL_SECONDS = 60.0

_cloud_down_until: float = 0.0
_ollama_state: tuple[float, bool] = (0.0, False)


def note_cloud_failure() -> None:
    """Call after a cloud request fails so the next visitor isn't made to wait."""
    global _cloud_down_until
    _cloud_down_until = time.monotonic() + _COOLDOWN_SECONDS


def note_cloud_success() -> None:
    global _cloud_down_until
    _cloud_down_until = 0.0


def cloud_configured() -> bool:
    return bool(os.getenv("OPENROUTER_API_KEY", "").strip())


def cloud_available() -> bool:
    return cloud_configured() and time.monotonic() >= _cloud_down_until


def ollama_available() -> bool:
    """True if a local Ollama server answers. Cached, since this runs on the UI path."""
    global _ollama_state
    checked_at, result = _ollama_state
    now = time.monotonic()
    if now - checked_at < _PROBE_TTL_SECONDS and checked_at:
        return result
    try:
        response = requests.get(f"{OLLAMA_HOST}/api/tags", timeout=1.5)
        result = response.status_code == 200
    except requests.RequestException:
        result = False
    _ollama_state = (now, result)
    return result


def vision_backend() -> str:
    """Returns 'openrouter' or 'ollama'. Raises if neither is usable."""
    if cloud_available():
        return "openrouter"
    if ollama_available():
        return "ollama"
    if cloud_configured():
        # Cloud is in cooldown with no local fallback. Let it try anyway rather
        # than refuse to serve the person standing at the booth.
        return "openrouter"
    raise RuntimeError(
        "No vision backend available. Set OPENROUTER_API_KEY, or run Ollama locally "
        f"at {OLLAMA_HOST} with a vision model pulled."
    )


def cloud_timeout() -> int:
    """Wait less on the cloud when there's a local fallback standing by."""
    return 20 if ollama_available() else 75


def status_line() -> str:
    """Backend state for the sidebar."""
    if cloud_available():
        return "Online — OpenRouter"
    if ollama_available():
        return "Offline mode — local Ollama"
    return "Cloud unreachable, no local fallback"
