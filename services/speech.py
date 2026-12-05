"""
Speech-to-text and text-to-speech helpers.

STT uses faster-whisper (open source, runs locally on CPU, no API key).
TTS uses pyttsx3 (offline; Windows SAPI5, Linux espeak).

Both are optional: callers should handle the RuntimeError / None returns so the
rest of the system keeps working if the tools are not installed.
"""
import io
import logging
import os
import tempfile
from typing import Optional

logger = logging.getLogger(__name__)

_stt_model = None


def transcribe(audio_bytes: bytes) -> str:
    """Transcribe audio bytes. Raises RuntimeError if STT is unavailable."""
    global _stt_model

    if _stt_model is None:
        try:
            from faster_whisper import WhisperModel
        except Exception as e:
            raise RuntimeError(
                "Speech-to-text unavailable. Install faster-whisper. "
                f"(detail: {e})"
            )
        model_size = os.getenv("VOICE_STT_MODEL", "base")
        device = os.getenv("VOICE_DEVICE", "cpu")
        compute_type = "int8" if device == "cpu" else "float16"
        logger.info(
            "Loading whisper model '%s' on '%s' (first use).", model_size, device
        )
        _stt_model = WhisperModel(model_size, device=device, compute_type=compute_type)

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        path = f.name
    try:
        with open(path, "wb") as f:
            f.write(audio_bytes)
        segments, _info = _stt_model.transcribe(path)
        return "".join(s.text for s in segments).strip()
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def synthesize(text: str) -> Optional[bytes]:
    """Synthesize speech, returning WAV bytes or None when TTS is unavailable."""
    if not text:
        return None
    try:
        import pyttsx3
    except Exception as e:
        logger.warning("Text-to-speech unavailable (pyttsx3 not installed): %s", e)
        return None

    try:
        engine = pyttsx3.init()
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            path = f.name
        try:
            engine.save_to_file(text, path)
            engine.runAndWait()
            with open(path, "rb") as f:
                return f.read()
        finally:
            engine.stop()
            try:
                os.unlink(path)
            except OSError:
                pass
    except Exception as e:
        logger.warning("Text-to-speech failed: %s", e)
        return None
