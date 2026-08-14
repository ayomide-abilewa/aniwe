"""Walk the pre-photo conversation against a running booth.

Exercises the path the four-part change touched: the host makes small talk, the
warm-up budget runs out, and the shutter fires on an announced line rather than on a
magic phrase. Prints each turn so the wording can be read, not just asserted.

    ./.venv/Scripts/python.exe tools/walk_photo_stage.py

Needs `serve.py` running. Talks to the HTTP API only — no camera, no browser.
"""

import json
import sys
import urllib.request

BASE = "http://localhost:8000"


def post(path: str, fields: dict[str, str] | None = None) -> dict:
    body = None
    headers = {}
    if fields is not None:
        body = "&".join(f"{key}={urllib.parse.quote(value)}" for key, value in fields.items())
        body = body.encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    request = urllib.request.Request(f"{BASE}{path}", data=body or b"", headers=headers)
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.loads(response.read())


def spoken(reply: dict) -> str:
    say = reply.get("say")
    if isinstance(say, dict):
        return say.get("text") or ""
    return say or ""


def main() -> int:
    started = post("/api/start")
    session = started["session"]
    host = started["persona"]["name"]
    print(f"host      : {host}   (stage {started['stage']})")
    print(f"{host:<10}: {spoken(started)}\n")

    visitor_lines = [
        "hey, this is my first convention actually",
        "the wig took me about three weeks to get right",
        "yeah I'm really happy with how it came out",
        "okay",
    ]

    captured_on = None
    for said in visitor_lines:
        reply = post("/api/listen", {"session": session, "text": said})
        print(f"visitor   : {said}")
        print(f"  intent  : {reply.get('intent')}   capture={reply.get('capture', False)}")
        print(f"{host:<10}: {spoken(reply)}\n")
        if reply.get("capture"):
            captured_on = said
            break

    if captured_on is None:
        print("FAIL: the conversation never reached a photo.")
        return 1
    print(f"PASS: shutter announced and fired after {captured_on!r}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
