"""Regressions for scene editing and proposal model boundaries."""

from types import SimpleNamespace
from unittest.mock import Mock
from io import BytesIO

import pytest
from PIL import Image

from services import gemini_service, stt_service


def test_scene_correction_submits_current_image(monkeypatch, tmp_path):
    """A correction must edit the existing image, preserving its visual context."""
    monkeypatch.setattr(gemini_service, "IMAGE_BACKEND", "gemini")
    source = tmp_path / "current.png"
    Image.new("RGB", (1600, 800), "blue").save(source)
    client = SimpleNamespace(models=SimpleNamespace(generate_content=Mock(return_value=SimpleNamespace(
        parts=[SimpleNamespace(inline_data=SimpleNamespace(mime_type="image/png", data=b"edited-scene"))],
    ))))
    monkeypatch.setattr(gemini_service, "_get_client", lambda: client)
    memory = {
        "scene_hypothesis": {"scene_title": "海邊", "scene_description": "兩位同學在海邊"},
        "confirmed_details": ["朋友穿藍衣"],
    }
    data, info = gemini_service.generate_iterative_memory_image(
        memory, current_image_path=str(source), correction="我穿花上衣",
    )
    request = client.models.generate_content.call_args.kwargs
    parts = request["contents"][0].parts
    assert parts[0].inline_data.mime_type == "image/jpeg"
    assert Image.open(BytesIO(parts[0].inline_data.data)).size == (1536, 768)
    assert "我穿花上衣" in parts[1].text
    assert "朋友穿藍衣" in parts[1].text
    assert request["model"] == gemini_service.IMAGE_MODEL
    assert info["operation"] == "edit"
    assert data == b"edited-scene"


def test_dialogue_receives_persona_memory_and_original_photo(monkeypatch, tmp_path):
    photo = tmp_path / "selected.jpg"
    Image.new("RGB", (800, 600), "green").save(photo)
    client = SimpleNamespace(models=SimpleNamespace(generate_content=Mock(return_value=SimpleNamespace(text="想聊那一天嗎？"))))
    monkeypatch.setattr(gemini_service, "_get_client", lambda: client)
    elder = {"assistant_config": {"assistant_name": "阿翔", "relationship": "孫子", "speaking_style": "慢慢說"}}
    gemini_service.chat_with_elder(
        elder,
        [{"role": "assistant", "content": "先前的問題", "image_url": "/does-not-exist/generated-scene.png"}],
        "阿雲是我的同學",
        str(photo),
        memory_state={"facts": {"people": ["阿雲"]}, "relations": [{"relationship": "同學"}]},
    )
    request = client.models.generate_content.call_args.kwargs
    system = request["config"].system_instruction
    assert all(word in system for word in ["阿翔", "孫子", "慢慢說", "AI"])
    parts = request["contents"][0].parts
    assert parts[0].inline_data.mime_type == "image/jpeg"
    assert Image.open(BytesIO(parts[0].inline_data.data)).size == (800, 600)
    assert "阿雲" in parts[1].text and "同學" in parts[1].text
    assert request["model"] == gemini_service.MODEL


def test_missing_key_is_actionable_without_startup_failure(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    assert gemini_service.is_configured() is False
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        gemini_service._get_client()


def test_whisper_dependency_error_does_not_fall_back_to_gemini(monkeypatch):
    monkeypatch.setattr(stt_service.importlib.util, "find_spec", lambda _: None)
    monkeypatch.setattr(stt_service, "_model", None)
    with pytest.raises(RuntimeError, match="uv sync --extra speech"):
        stt_service.transcribe_audio("audio.webm")


def test_indextts_accepts_apple_mps_without_cuda(monkeypatch):
    import sys
    from services import tts_service
    torch = SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda: False),
        backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: True)),
    )
    monkeypatch.setitem(sys.modules, "torch", torch)
    assert tts_service._check_gpu() is True


def test_tts_readiness_requires_all_auxiliary_model_weights(monkeypatch, tmp_path):
    from services import tts_service

    checkpoint = tmp_path / "checkpoints"
    (checkpoint / "qwen0.6bemo4-merge").mkdir(parents=True)
    required = [checkpoint / name for name in ("config.yaml", "gpt.pth", "s2mel.pth")]
    for path in required:
        path.write_bytes(b"model")
    python = tmp_path / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"python")
    aux = [
        checkpoint / "hf_cache" / "w2v-bert-2.0" / "config.json",
        checkpoint / "hf_cache" / "w2v-bert-2.0" / "model.safetensors",
        checkpoint / "hf_cache" / "semantic_codec_model.safetensors",
        checkpoint / "hf_cache" / "campplus_cn_common.bin",
        checkpoint / "hf_cache" / "bigvgan" / "config.json",
        checkpoint / "hf_cache" / "bigvgan" / "bigvgan_generator.pt",
    ]
    for path in aux[:-1]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"model")

    monkeypatch.setattr(tts_service, "_INDEX_TTS_PYTHON", str(python))
    monkeypatch.setattr(tts_service, "INDEX_TTS_DIR", str(tmp_path))
    monkeypatch.setattr(tts_service, "_CHECKPOINT_DIR", str(checkpoint))
    monkeypatch.setattr(tts_service, "_REQUIRED_PATHS", [str(path) for path in required] + [
        str(checkpoint / "qwen0.6bemo4-merge")
    ])
    monkeypatch.setattr(tts_service, "_REQUIRED_AUX_PATHS", [str(path) for path in aux])

    ready, reason = tts_service._check_tts_runtime_ready()
    assert ready is False
    assert "bigvgan_generator.pt" in reason

    aux[-1].parent.mkdir(parents=True, exist_ok=True)
    aux[-1].write_bytes(b"model")
    assert tts_service._check_tts_runtime_ready() == (True, "")


def test_tts_device_status_uses_index_tts_runtime_not_host_torch(monkeypatch):
    from services import tts_service

    monkeypatch.setattr(tts_service, "_check_tts_runtime_ready", lambda: (True, ""))
    monkeypatch.setattr(tts_service, "_index_tts_runtime_capabilities", lambda _: (
        True, {"cuda": False, "mps": False}, "",
    ))
    monkeypatch.setattr(tts_service.shutil, "which", lambda _: "/usr/bin/ffmpeg")
    monkeypatch.setenv("TTS_DEVICE", "auto")
    assert tts_service.get_status() == {"available": True, "device": "cpu", "reason": ""}

    monkeypatch.setenv("TTS_DEVICE", "mps")
    status = tts_service.get_status()
    assert status["available"] is False
    assert status["device"] == "mps"
    assert "無法使用 MPS" in status["reason"]


def test_indextts_cpu_path_does_not_require_cuda_or_kernel_compiler(monkeypatch, tmp_path):
    from services import tts_service
    from pathlib import Path
    monkeypatch.setattr(tts_service, "_HAS_GPU", False)
    monkeypatch.setattr(tts_service, "GENERATED_DIR", str(tmp_path))
    monkeypatch.setattr(tts_service, "get_status", lambda: {"available": True, "device": "cpu"})
    ninja = Mock(side_effect=AssertionError("CPU must not need a CUDA kernel compiler"))
    monkeypatch.setattr(tts_service, "_ensure_ninja_ready", ninja)
    sample = tmp_path / "sample.wav"
    sample.write_bytes(b"sample")

    def run(cmd, **kwargs):
        assert kwargs["encoding"] == "utf-8"
        assert kwargs["env"]["PYTHONIOENCODING"] == "utf-8"
        Path(cmd[cmd.index("--output") + 1]).write_bytes(b"reply audio")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(tts_service.subprocess, "run", run)
    url = tts_service.generate_voice("您好", speaker_sample_path=str(sample), use_persistent=False)
    assert url.startswith("/uploads/generated/")
    ninja.assert_not_called()
