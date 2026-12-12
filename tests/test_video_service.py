"""Portable portrait dispatch. Neural model calls are replaced for these regressions."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image
from services import video_service


def test_cpu_portrait_dispatch_and_webp_normalization(monkeypatch, tmp_path):
    monkeypatch.setattr(video_service, "_HAS_GPU", False)
    monkeypatch.setattr(video_service, "GENERATED_DIR", str(tmp_path / "generated"))
    monkeypatch.setattr(video_service, "get_status", lambda: {
        "available": True, "python": "model-python", "device": "cpu",
    })
    audio, avatar = tmp_path / "reply.wav", tmp_path / "portrait.webp"
    audio.write_bytes(b"voice")
    Image.new("RGB", (20, 20), "blue").save(avatar)
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        assert "--cpu" in cmd
        source = Path(cmd[cmd.index("--source_image") + 1])
        assert source.suffix == ".png"
        with Image.open(source) as image:
            assert image.mode == "RGB"
        output = Path(cmd[cmd.index("--result_dir") + 1])
        output.mkdir()
        (output / "result.mp4").write_bytes(b"generated MP4")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(video_service.subprocess, "run", run)
    url = video_service.generate_video(str(audio), avatar_image_path=str(avatar), use_persistent=False)
    assert url.startswith("/uploads/generated/")
    assert (tmp_path / "generated" / Path(url).name).read_bytes() == b"generated MP4"
    assert len(calls) == 1
    assert list((tmp_path / "generated").glob("portrait_*")) == []


def test_missing_portrait_runtime_is_reported_without_launch(monkeypatch, tmp_path):
    monkeypatch.setattr(video_service, "SADTALKER_DIR", str(tmp_path))
    probe = Mock()
    monkeypatch.setattr(video_service, "_python_has_sadtalker_deps", probe)
    status = video_service.get_status()
    assert status["available"] is False
    assert "尚未安裝" in status["reason"]
    probe.assert_not_called()


def test_sadtalker_cold_dependency_probe_has_time_to_import(monkeypatch, tmp_path):
    probe = Mock(return_value=SimpleNamespace(
        returncode=0, stdout='{"cuda": false}', stderr="",
    ))
    monkeypatch.setattr(video_service.subprocess, "run", probe)
    assert video_service._python_has_sadtalker_deps(str(tmp_path / "model-python")) == (True, "", False)
    assert probe.call_args.kwargs["timeout"] == 120


def test_dedicated_windows_runtime_is_selected_before_ambient_conda(monkeypatch, tmp_path):
    model = tmp_path / "SadTalker"
    python = model / ".venv" / "Scripts" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"python")
    monkeypatch.setattr(video_service.platform, "system", lambda: "Windows")
    monkeypatch.setattr(video_service, "SADTALKER_DIR", str(model))
    monkeypatch.delenv("SADTALKER_PYTHON", raising=False)
    monkeypatch.delenv("SADTALKER_CONDA_ENV", raising=False)
    monkeypatch.setenv("CONDA_PREFIX", str(tmp_path / "unrelated-main-environment"))
    assert video_service._find_python() == str(python)


def test_video_uses_the_selected_runtime_cuda_capability(monkeypatch, tmp_path):
    required = [
        "inference.py", "checkpoints/SadTalker_V0.0.2_256.safetensors",
        "checkpoints/mapping_00229-model.pth.tar",
        "gfpgan/weights/alignment_WFLW_4HG.pth", "gfpgan/weights/detection_Resnet50_Final.pth",
    ]
    for name in required:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"model")
    monkeypatch.setattr(video_service, "SADTALKER_DIR", str(tmp_path))
    monkeypatch.setattr(video_service, "_HAS_GPU", True)
    monkeypatch.setattr(video_service, "_find_python", lambda: "cpu-model-python")
    monkeypatch.setattr(video_service.shutil, "which", lambda name: "/bin/ffmpeg")
    monkeypatch.setattr(video_service, "_python_has_sadtalker_deps", lambda python: (True, "", False))
    monkeypatch.setenv("SADTALKER_DEVICE", "auto")
    assert video_service.get_status()["device"] == "cpu"
    monkeypatch.setenv("SADTALKER_DEVICE", "cuda")
    assert video_service.get_status()["available"] is False
