"""Speech-to-text with faster-whisper.

Runs on the laptop, so voice input survives the venue wifi dying. faster-whisper
decodes through its own bundled PyAV, so there's no system ffmpeg to install.

Tuned for CPU only (T14s Gen 1, no CUDA): base + int8 gets a short booth
utterance done in about 1-3s. `small` roughly doubles that, which is a long time
to stand there in silence with a queue behind you.
"""

import io
import os
import threading

# Loading a model takes a few seconds, so hold exactly one.
_model = None
_model_lock = threading.Lock()

# This is context, not a transcript to copy. It keeps the small English model inside
# the vocabulary visitors actually use instead of inventing foreign-looking syllables
# when it hears Nigerian Pidgin or a short answer in a noisy room.
_CONTEXT = (
    "A Nigerian anime cosplay booth conversation in English and Nigerian Pidgin. "
    "Common replies include: yes, no, you got it right, that is right, the hair, "
    "the wig, the costume, the makeup, the pose, omo, abeg, wetin, wey, sheybi, "
    "wahala, chai, naija, cosplay, anime, sugoi, yabai, nani, daijoubu, kawaii."
)


def model_size() -> str:
    """base is right for a CPU-only laptop. Use small if you have cores spare."""
    return os.getenv("WHISPER_MODEL", "base")


def load_model():
    global _model
    with _model_lock:
        if _model is None:
            from faster_whisper import WhisperModel

            # int8 keeps CPU inference quick and the footprint small. Streamlit is
            # in this same process, on a machine with 8GB total.
            kwargs = {
                "device": os.getenv("WHISPER_DEVICE", "cpu"),
                "compute_type": os.getenv("WHISPER_COMPUTE", "int8"),
            }
            threads = os.getenv("WHISPER_THREADS", "").strip()
            if threads.isdigit():
                kwargs["cpu_threads"] = int(threads)
            _model = WhisperModel(model_size(), **kwargs)
        return _model


def is_available() -> bool:
    try:
        import faster_whisper  # noqa: F401

        return True
    except ImportError:
        return False


def transcribe(audio_bytes: bytes) -> str:
    """Transcribe a recording. Empty string when nothing intelligible came through."""
    if not audio_bytes:
        return ""
    model = load_model()
    segments, _info = model.transcribe(
        io.BytesIO(audio_bytes),
        language=os.getenv("WHISPER_LANGUAGE", "en"),
        beam_size=5,  # short replies need enough search to avoid random syllables
        initial_prompt=_CONTEXT,
        condition_on_previous_text=False,
        temperature=0.0,
        vad_filter=True,
        # A convention crowd contains short cheers, bumps, and music peaks. Require a
        # real speech-shaped region before Whisper decodes it, while keeping enough
        # trailing silence for Nigerian conversational pacing.
        vad_parameters={
            "threshold": 0.60,
            "min_speech_duration_ms": 300,
            "min_silence_duration_ms": 500,
            # Preserve word onsets/ends around the browser's already-trimmed clip.
            "speech_pad_ms": 350,
        },
        hotwords=(
            "omo abeg wetin wey sheybi wahala chai naija cosplay anime "
            "hair wig costume outfit prop accessories makeup colour styling pose "
            "sugoi yabai nani daijoubu kawaii ikuzo"
        ),
    )
    return " ".join(segment.text.strip() for segment in segments).strip()
