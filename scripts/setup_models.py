"""Install the separate voice/portrait runtimes on macOS, Windows or Linux."""

import argparse
import os
from pathlib import Path
import platform
import shutil
import subprocess
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
MODULES = {
    "index-tts": ("https://github.com/index-tts/index-tts.git", "d9e41aac89fd00b3d71497fddb287b7f24613712"),
    "SadTalker": ("https://github.com/OpenTalker/SadTalker.git", "cd4c0465ae0b54a6f85af57f5c65fec9fe23e7f8"),
}
WEIGHTS = {
    "checkpoints/SadTalker_V0.0.2_256.safetensors":
        "https://github.com/OpenTalker/SadTalker/releases/download/v0.0.2-rc/SadTalker_V0.0.2_256.safetensors",
    "checkpoints/mapping_00229-model.pth.tar":
        "https://github.com/OpenTalker/SadTalker/releases/download/v0.0.2-rc/mapping_00229-model.pth.tar",
    "gfpgan/weights/alignment_WFLW_4HG.pth":
        "https://github.com/xinntao/facexlib/releases/download/v0.1.0/alignment_WFLW_4HG.pth",
    "gfpgan/weights/detection_Resnet50_Final.pth":
        "https://github.com/xinntao/facexlib/releases/download/v0.1.0/detection_Resnet50_Final.pth",
}


def run(*arguments):
    subprocess.run([str(argument) for argument in arguments], cwd=ROOT, check=True)


def module_source(name):
    folder = ROOT / "external" / name
    entry = "pyproject.toml" if name == "index-tts" else "inference.py"
    if not (folder / entry).is_file():
        if (ROOT / ".git").exists():
            run("git", "submodule", "update", "--init", "--", f"external/{name}")
        else:
            url, revision = MODULES[name]
            run("git", "clone", url, folder)
            run("git", "-C", folder, "checkout", revision)
    return folder


def download(url, destination):
    if destination.is_file() and destination.stat().st_size:
        return
    print(f"Downloading {destination.name}", flush=True)
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(destination.suffix + ".part")
    try:
        with urllib.request.urlopen(url, timeout=60) as response, partial.open("wb") as file:
            shutil.copyfileobj(response, file)
        os.replace(partial, destination)
    finally:
        partial.unlink(missing_ok=True)


def install_voice():
    folder = module_source("index-tts")
    run("uv", "sync", "--project", folder, "--python", "3.10")
    python = folder / ".venv" / ("Scripts/python.exe" if platform.system() == "Windows" else "bin/python")
    # The pinned upstream project combines NumPy 2 with an OpenCV wheel built for
    # NumPy 1. Replace that wheel inside this dedicated runtime without touching
    # upstream source or lock files. Do not re-sync it before downloading weights.
    run("uv", "pip", "install", "--python", python, "--no-deps", "opencv-python==4.11.0.86")
    run("uv", "pip", "install", "--python", python, "opencc-python-reimplemented==0.1.7")
    old_disable_xet = os.environ.get("HF_HUB_DISABLE_XET")
    os.environ["HF_HUB_DISABLE_XET"] = "1"
    try:
        run(python, "-c",
            "import sys; from huggingface_hub import snapshot_download; "
            "snapshot_download('IndexTeam/IndexTTS-2', local_dir=sys.argv[1])",
            folder / "checkpoints")
        run(python, "-c",
            "import sys; from indextts.utils.model_download import ensure_models_available; "
            "ensure_models_available(sys.argv[1])",
            folder / "checkpoints")
    finally:
        if old_disable_xet is None:
            os.environ.pop("HF_HUB_DISABLE_XET", None)
        else:
            os.environ["HF_HUB_DISABLE_XET"] = old_disable_xet


def install_video(device):
    folder = module_source("SadTalker")
    is_macos = platform.system() == "Darwin"
    if is_macos:
        # Keep this compatibility patch until upstream includes the MPS changes.
        patch_file = ROOT / "scripts" / "sadtalker-mps.patch"
        reverse_check = subprocess.run(
            ["git", "apply", "--reverse", "--check", str(patch_file)],
            cwd=folder, capture_output=True, text=True,
        )
        if reverse_check.returncode != 0:
            forward_check = subprocess.run(
                ["git", "apply", "--check", str(patch_file)],
                cwd=folder, capture_output=True, text=True,
            )
            if forward_check.returncode != 0:
                raise RuntimeError(
                    "無法套用 SadTalker 的 Apple MPS 相容補丁："
                    + (forward_check.stderr or forward_check.stdout).strip()
                )
            run("git", "-C", folder, "apply", patch_file)
    env_dir = folder / (".venv-mps" if is_macos else ".venv")
    run("uv", "venv", "--python", "3.10", env_dir)
    python = env_dir / ("Scripts/python.exe" if platform.system() == "Windows" else "bin/python")
    if device == "mps" and platform.system() != "Darwin":
        raise RuntimeError("SADTALKER_DEVICE=mps 只適用於 Apple Silicon macOS。")
    torch_versions = (
        ("torch==2.8.0", "torchvision==0.23.0", "torchaudio==2.8.0")
        if is_macos else ("torch==2.0.1", "torchvision==0.15.2", "torchaudio==2.0.2")
    )
    torch_command = ["uv", "pip", "install", "--python", python, *torch_versions]
    if platform.system() != "Darwin":
        if device == "auto":
            import torch
            device = "cuda" if torch.cuda.is_available() else "cpu"
        index = "https://download.pytorch.org/whl/cu118" if device == "cuda" else "https://download.pytorch.org/whl/cpu"
        torch_command.extend(["--index-url", index])
    elif device == "cuda":
        raise RuntimeError("macOS 的 SadTalker 不支援 CUDA，請選擇 auto、mps 或 cpu。")
    run(*torch_command)
    run("uv", "pip", "install", "--python", python, "setuptools<81", "wheel", "Cython<3",
        "numpy==1.23.4", "Pillow==9.5.0")
    run("uv", "pip", "install", "--python", python, "--no-build-isolation",
        "--overrides", ROOT / "scripts" / "sadtalker-overrides.txt", "-r", folder / "requirements.txt")
    for name, url in WEIGHTS.items():
        download(url, folder / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--voice", action="store_true")
    parser.add_argument("--video", action="store_true")
    parser.add_argument("--video-device", choices=("auto", "cpu", "cuda", "mps"), default="auto")
    args = parser.parse_args()
    if not (args.voice or args.video):
        parser.error("請指定 --voice 或 --video")
    if not shutil.which("ffmpeg"):
        parser.error("請先安裝 FFmpeg 並加入 PATH")
    if args.voice or args.video:
        install_voice()
    if args.video:
        install_video(args.video_device)
    print("模型安裝流程完成。請用已取得同意的聲音與肖像，實測音色和嘴型同步。")


if __name__ == "__main__":
    main()
