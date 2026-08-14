"""Start the booth.

    python serve.py                 # http://127.0.0.1:8000
    python serve.py --host 0.0.0.0  # reachable from a phone on the same wifi

Camera and microphone need a secure context. `localhost` counts as one, so the
laptop running the booth is fine as-is; another device on the LAN is not, and will
silently refuse to hand over the mic. For a tablet at the stand, put it behind a
TLS terminator (or use `--ssl-certfile`/`--ssl-keyfile` via uvicorn directly).
"""

import argparse
import sys

from aniwe.server import run


def _widen_console() -> None:
    """Stop a stray non-ASCII character from taking the whole booth down.

    A Windows console still defaults to cp1252, and `print` raises rather than
    degrades when it meets something outside it. Persona names, Pidgin dialogue and
    uvicorn's own output all pass through here, so the failure would land at the
    venue rather than in a test.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(encoding="utf-8", errors="replace")


def main() -> None:
    parser = argparse.ArgumentParser(description="Aniwe photo booth")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    _widen_console()
    where = "localhost" if args.host in ("127.0.0.1", "localhost") else args.host
    print(f"\n  Aniwe booth  ->  http://{where}:{args.port}\n  Ctrl-C to stop.\n")
    run(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
