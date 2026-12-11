"""Deferred local Whisper speech recognition, with CPU support."""

import importlib.util
import os
from threading import Lock

_model = None
_model_lock = Lock()


def get_status() -> dict:
    installed = importlib.util.find_spec("faster_whisper") is not None
    return {
        "available": installed,
        "reason": "" if installed else "尚未安裝 Whisper，請執行 uv sync --extra speech。",
        "model": os.environ.get("WHISPER_MODEL", "small"),
        "device": os.environ.get("WHISPER_DEVICE", "cpu"),
    }


def _get_model():
    global _model
    status = get_status()
    if not status["available"]:
        raise RuntimeError(status["reason"])
    with _model_lock:
        if _model is None:
            from faster_whisper import WhisperModel
            _model = WhisperModel(
                status["model"],
                device=status["device"],
                compute_type=os.environ.get("WHISPER_COMPUTE_TYPE", "int8"),
                download_root=os.environ.get("WHISPER_DOWNLOAD_ROOT") or None,
            )
    return _model


def transcribe_audio(audio_path: str) -> str:
    model = _get_model()
    # Keep inference serialized with the lazily loaded shared model.
    with _model_lock:
        segments, _ = model.transcribe(
            audio_path,
            language="zh",
            initial_prompt="請使用繁體中文逐字轉錄。",
            vad_filter=True,
        )
        text = "".join(segment.text for segment in segments).strip()
    if not text:
        raise ValueError("沒有辨識到語音，請靠近麥克風再試一次。")
    return text
