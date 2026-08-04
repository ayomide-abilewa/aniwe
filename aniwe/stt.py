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
        beam_size=1,  # greedy, much faster, fine for one-liners
        vad_filter=True,  # trims the silence around a push-to-talk take
    )
    return " ".join(segment.text.strip() for segment in segments).strip()
