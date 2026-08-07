"""Run the vision pipeline on a test image to diagnose character recognition.

Usage:
    python tools/test_image.py "test images/your-photo.jpg"
"""

import pathlib
import sys

from dotenv import load_dotenv

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from aniwe import session, vision
from aniwe.secrets import load_local_secrets

load_dotenv()
load_local_secrets()

if len(sys.argv) < 2:
    print("Usage: python tools/test_image.py <image-path>")
    print("\nImages in test folder:")
    for p in sorted(pathlib.Path("test images").iterdir()):
        print(f"  {p}")
    sys.exit(1)

image_path = pathlib.Path(sys.argv[1])
if not image_path.exists():
    sys.exit(f"Not found: {image_path}")

# Draw a session so we get a real persona/mood/quirk
cast = session.new_session()
print(f"Host: {cast.label}")
print(f"Mood: {cast.mood}")
print(f"Quirk: {cast.quirk}\n")

image_bytes = image_path.read_bytes()
mime_type = "image/jpeg" if image_path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"

print(f"Analyzing {image_path.name}...\n")

try:
    result = vision.analyze_cosplay(
        image_bytes,
        mime_type,
        "Please rate my cosplay.",
        cast.persona,
        cast.mood,
        cast.quirk,
    )

    print("=" * 70)
    print("RESULT")
    print("=" * 70)
    print(f"Character: {result['character_guess']}")
    print(f"Reason: {result['reason']}")
    print("\nRatings:")
    for cat, score in result['ratings'].items():
        reason = result['rating_reasons'][cat]
        print(f"  {cat:20s} {score:2d}/10  — {reason}")

    from aniwe.lines import overall_score
    total = overall_score(result['ratings'])
    print(f"\nOverall: {total}/100")

    print(f"\nCompliment: {result['compliment']}")
    print(f"Suggestion: {result['suggestion']}")
    print(f"Question: {result['follow_up_question']}")
    print(f"\nSpoken: {result['spoken_response']}")

    print(f"\n--- Backend: {result['_backend']} / {result['_model']}")
    print(f"--- Latency: {result['_latency_seconds']}s")

    if result['_repaired']:
        print(f"--- REPAIRED: {', '.join(result['_repaired'])}")

except Exception as exc:
    print(f"FAILED: {exc}")
    import traceback
    traceback.print_exc()
