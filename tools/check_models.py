"""Lists the OpenRouter vision models your key can actually use right now.

Free model slugs are renamed and retired without notice, so a name that worked
last month can 404 today. Run this when analysis starts failing:

    .venv\\Scripts\\python.exe tools\\check_models.py

Then pin a working one in .env:

    OPENROUTER_MODEL=<slug from the FREE list>
"""

import os
import pathlib
import sys

import requests
from dotenv import load_dotenv

# Run from tools/, so put the project root on the path before importing aniwe.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from aniwe.secrets import load_local_secrets
from aniwe.vision import VISION_MODELS

load_dotenv()
load_local_secrets()

api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
if not api_key:
    sys.exit("OPENROUTER_API_KEY is not set. Put it in .env or API/openrouter.txt.")

try:
    response = requests.get(
        "https://openrouter.ai/api/v1/models",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=20,
    )
    response.raise_for_status()
except requests.RequestException as exc:
    sys.exit(f"Could not reach OpenRouter: {exc}")

models = response.json().get("data", [])
vision = [
    m for m in models
    if "image" in (m.get("architecture") or {}).get("input_modalities", [])
]


def show_balance() -> None:
    """What is actually left on this key, in visitors rather than dollars.

    The prototype has to be demoed before anyone decides whether to fund it, so the
    useful question is not "what does this cost" but "how many people can I show
    this to before it stops working".
    """
    try:
        body = requests.get(
            "https://openrouter.ai/api/v1/credits",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=15,
        ).json().get("data", {})
        granted = float(body.get("total_credits", 0))
        used = float(body.get("total_usage", 0))
    except (requests.RequestException, ValueError, TypeError):
        print("Could not read the credit balance for this key.\n")
        return

    left = granted - used
    print(f"Credit:  ${granted:.2f} granted, ${used:.4f} used, ${left:.4f} remaining")
    if left > 0:
        # ~1.5k prompt + ~500 completion tokens per analysis; ~$0.0015 on the
        # default chain. Deliberately pessimistic so the estimate does not oversell.
        print(f"         roughly {int(left / 0.002):,} more cosplay analyses at current defaults")
    else:
        print("         no credit left — pin a free slug below, or run Ollama offline")
    print()


show_balance()


def is_free(model: dict) -> bool:
    pricing = model.get("pricing") or {}
    try:
        return float(pricing.get("prompt", 1)) == 0 and float(pricing.get("completion", 1)) == 0
    except (TypeError, ValueError):
        return False


free = sorted(m["id"] for m in vision if is_free(m))
paid = sorted(m["id"] for m in vision if not is_free(m))

print(f"{len(models)} models total, {len(vision)} accept images.\n")

print(f"FREE vision models ({len(free)}):")
for slug in free:
    print(f"  {slug}")
if not free:
    print("  (none — OpenRouter has largely retired the free vision tier)")

print(f"\nPaid vision models: {len(paid)} available.")
print("Cheapest paid vision models by prompt price:")


def prompt_price(slug: str) -> float:
    for model in vision:
        if model["id"] == slug:
            try:
                return float((model.get("pricing") or {}).get("prompt", 9e9))
            except (TypeError, ValueError):
                return 9e9
    return 9e9


for slug in sorted(paid, key=prompt_price)[:12]:
    per_million = prompt_price(slug) * 1_000_000
    print(f"  ${per_million:>7.3f} /M prompt tokens   {slug}")

live = set(free) | set(paid)
print("\nFallback chain in aniwe/vision.py:")
for slug in VISION_MODELS:
    print(f"  {'OK     ' if slug in live else 'MISSING'}  {slug}")

configured = os.getenv("OPENROUTER_MODEL", "").strip()
if configured:
    status = "OK" if configured in live else "NOT AVAILABLE — this is your 404"
    print(f"\nOPENROUTER_MODEL={configured}\n  {status}")
else:
    print("\nOPENROUTER_MODEL is unset; the fallback chain above will be used in order.")

print(
    "\nA cosplay analysis sends roughly 1.5k tokens (one resized photo + prompt) and\n"
    "returns ~500, so most models above cost well under a cent per visitor.\n"
    "To spend as little as possible while still demoing, pin the cheapest slug listed\n"
    "above in .env:  OPENROUTER_MODEL=<slug>"
)
