import subprocess
import os
import sys
import platform
import uuid
import glob
import shutil
import json
import time
import urllib.request
import urllib.error
import tempfile
from functools import lru_cache
from PIL import Image, ImageOps

SADTALKER_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "external", "SadTalker")
UPLOAD_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads")
GENERATED_DIR = os.path.join(UPLOAD_DIR, "generated")
SADTALKER_BATCH_SIZE = os.environ.get("SADTALKER_BATCH_SIZE", "2")
SADTALKER_SERVER_PORT = int(os.environ.get("SADTALKER_SERVER_PORT", "8899"))
SADTALKER_SERVER_SCRIPT = os.path.join(os.path.dirname(__file__), "sadtalker_server.py")
_SADTALKER_SERVER_PROCESS: subprocess.Popen | None = None


def _resolve_batch_size(batch_size: int | None) -> str:
    if batch_size is None:
        return SADTALKER_BATCH_SIZE
    try:
        parsed = int(batch_size)
        if parsed <= 0:
            return SADTALKER_BATCH_SIZE
        return str(parsed)
    except (TypeError, ValueError):
        return SADTALKER_BATCH_SIZE


def _to_bool(value, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "on"}:
        return True
    if text in {"0", "false", "no", "n", "off"}:
        return False
    return default


def _use_persistent_mode(use_persistent: bool | None) -> bool:
    default_mode = _to_bool(os.environ.get("SADTALKER_PERSISTENT", "0"), False)
    return _to_bool(use_persistent, default_mode)


def _sadtalker_server_url(path: str) -> str:
    return f"http://127.0.0.1:{SADTALKER_SERVER_PORT}{path}"


def _is_sadtalker_server_healthy(timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(_sadtalker_server_url("/health"), timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _ensure_sadtalker_server(python_path: str, env: dict) -> tuple[bool, str]:
    global _SADTALKER_SERVER_PROCESS

    if _is_sadtalker_server_healthy():
        return True, ""

    if _SADTALKER_SERVER_PROCESS is not None and _SADTALKER_SERVER_PROCESS.poll() is None:
        try:
            _SADTALKER_SERVER_PROCESS.terminate()
        except Exception:
            pass

    cmd = [
        python_path,
        SADTALKER_SERVER_SCRIPT,
        "--serve",
        "--host",
        "127.0.0.1",
        "--port",
        str(SADTALKER_SERVER_PORT),
    ]
    _SADTALKER_SERVER_PROCESS = subprocess.Popen(
        cmd,
        cwd=os.path.dirname(os.path.dirname(__file__)),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )

    deadline = time.time() + 180
    while time.time() < deadline:
        if _is_sadtalker_server_healthy():
            return True, ""
        if _SADTALKER_SERVER_PROCESS.poll() is not None:
            return False, f"SadTalker server exited early with code {_SADTALKER_SERVER_PROCESS.returncode}"
        time.sleep(0.5)

    return False, "SadTalker server health check timeout"


def _generate_via_sadtalker_server(
    audio_path: str,
    source_image: str,
    output_path: str,
    batch_size: int,
    timeout_sec: int = 900,
) -> tuple[bool, str]:
    payload = {
        "driven_audio": audio_path,
        "source_image": source_image,
        "output_path": output_path,
        "batch_size": batch_size,
        "still": True,
        "preprocess": "crop",
    }
    req = urllib.request.Request(
        _sadtalker_server_url("/generate"),
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            if body.get("ok") and os.path.exists(output_path):
                return True, ""
            return False, body.get("error", "unknown_error")
    except urllib.error.HTTPError as e:
        return False, f"http_error: {e.code}"
    except Exception as e:
        return False, str(e)


def _check_gpu() -> bool:
    """檢查 CUDA 或 Apple MPS GPU 是否可用。"""
    try:
        import torch
        return torch.cuda.is_available() or torch.backends.mps.is_available()
    except ImportError:
        return False


_HAS_GPU = _check_gpu()
_SYSTEM = platform.system()

print(f"[Video Service] 實際裝置與模型狀態由 SadTalker 專用環境檢查（系統：{_SYSTEM}）。")


def _find_python() -> str:
    if os.getenv("SADTALKER_PYTHON"):
        return os.environ["SADTALKER_PYTHON"]
    named_env = os.getenv("SADTALKER_CONDA_ENV")
    if named_env:
        for prefix in ("~/.conda/envs", "/opt/miniconda3/envs", "/opt/conda/envs"):
            candidate = os.path.expanduser(os.path.join(prefix, named_env, "bin", "python"))
            if os.path.isfile(candidate):
                return candidate
    executable = os.path.join("Scripts", "python.exe") if platform.system() == "Windows" else os.path.join("bin", "python")
    env_names = (".venv-mps", ".venv") if platform.system() == "Darwin" else (".venv",)
    for env_name in env_names:
        local_python = os.path.join(SADTALKER_DIR, env_name, executable)
        if os.path.isfile(local_python):
            return local_python
    if os.getenv("CONDA_PREFIX"):
        candidate = os.path.join(os.environ["CONDA_PREFIX"], executable)
        if os.path.isfile(candidate):
            return candidate
    return sys.executable


@lru_cache(maxsize=8)
def _python_has_sadtalker_deps(python_path: str) -> tuple[bool, str, dict]:
    probe = (
        "import json, sys, types, cv2, torch; "
        "from torchvision.transforms import functional as tv_functional; "
        "tv_compat = types.ModuleType('torchvision.transforms.functional_tensor'); "
        "tv_compat.rgb_to_grayscale = tv_functional.rgb_to_grayscale; "
        "sys.modules.setdefault('torchvision.transforms.functional_tensor', tv_compat); "
        "import basicsr, facexlib, safetensors, scipy, librosa; "
        "from PIL import Image; "
        "assert hasattr(Image, 'ANTIALIAS'), 'SadTalker requires Pillow<10'; "
        "print(json.dumps({'cuda': torch.cuda.is_available(), "
        "'mps': torch.backends.mps.is_available()}))"
    )
    try:
        check = subprocess.run(
            [python_path, "-c", probe], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=120,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        if check.returncode == 0:
            capabilities = json.loads(check.stdout.strip().splitlines()[-1])
            return True, "", capabilities
        return False, (check.stderr or check.stdout or "unknown error").strip(), {}
    except Exception as error:
        return False, f"無法檢查依賴：{error}", {}


def get_status() -> dict:
    requested = os.getenv("SADTALKER_DEVICE", "auto").lower()
    if requested not in ("auto", "cpu", "cuda", "mps"):
        return {"available": False, "device": requested, "reason": "SADTALKER_DEVICE 請設為 auto、cpu、cuda 或 mps。"}
    required = [
        "inference.py",
        "checkpoints/SadTalker_V0.0.2_256.safetensors",
        "checkpoints/mapping_00229-model.pth.tar",
        "gfpgan/weights/alignment_WFLW_4HG.pth",
        "gfpgan/weights/detection_Resnet50_Final.pth",
    ]
    missing = [name for name in required if not os.path.isfile(os.path.join(SADTALKER_DIR, name))]
    if missing:
        return {"available": False, "device": requested, "reason": "SadTalker 原始碼或模型尚未安裝。"}
    if not shutil.which("ffmpeg"):
        return {"available": False, "device": requested, "reason": "SadTalker 需要 FFmpeg，請先安裝。"}
    python_path = _find_python()
    ready, reason, capabilities = _python_has_sadtalker_deps(python_path)
    device = ("cuda" if capabilities.get("cuda") else "mps" if capabilities.get("mps") else "cpu") if requested == "auto" else requested
    if device in ("cuda", "mps") and not capabilities.get(device, False):
        ready = False
        reason = f"此 SadTalker 環境無法使用 {device.upper()}；請確認專用 PyTorch 環境已安裝且可見 GPU。"
    return {"available": ready, "device": device, "python": python_path,
            "reason": "" if ready else "SadTalker 的獨立 Python 環境未就緒：" + reason[-300:]}


def generate_video(
    audio_path: str,
    batch_size: int | None = None,
    use_persistent: bool | None = None,
    avatar_image_path: str | None = None,
) -> str | None:
    """Generate a talking portrait using the configured CPU, CUDA or MPS runtime."""
    status = get_status()
    if not status["available"]:
        print(f"[Video Service] {status['reason']}")
        return None
    actual_audio = audio_path
    if audio_path.startswith("/uploads/"):
        actual_audio = os.path.join(os.path.dirname(UPLOAD_DIR), audio_path.lstrip("/"))
    if not os.path.isfile(actual_audio) or not avatar_image_path or not os.path.isfile(avatar_image_path):
        return None
    os.makedirs(GENERATED_DIR, exist_ok=True)
    name = f"video_{uuid.uuid4().hex[:8]}.mp4"
    output = os.path.join(GENERATED_DIR, name)
    env = os.environ.copy()
    env["SADTALKER_DEVICE"] = status["device"]
    env["PYTHONIOENCODING"] = "utf-8"
    if status["device"] == "mps":
        env["PYTORCH_ENABLE_MPS_FALLBACK"] = "1"
    selected_batch = _resolve_batch_size(batch_size)
    try:
        with tempfile.TemporaryDirectory(prefix="portrait_", dir=GENERATED_DIR) as work:
            portrait = os.path.join(work, "portrait.png")
            # Upstream SadTalker recognizes JPEG/PNG input. Normalize WEBP and EXIF rotation too.
            with Image.open(avatar_image_path) as image:
                ImageOps.exif_transpose(image).convert("RGB").save(portrait)
            if _use_persistent_mode(use_persistent):
                ready, reason = _ensure_sadtalker_server(status["python"], env)
                if ready:
                    ok, reason = _generate_via_sadtalker_server(
                        actual_audio, portrait, output, int(selected_batch),
                    )
                    if ok:
                        return f"/uploads/generated/{name}"
                print(f"[Video Service] Persistent runtime unavailable, using subprocess ({reason})")
            results = os.path.join(work, "results")
            cmd = [
                status["python"], "inference.py",
                "--driven_audio", actual_audio, "--source_image", portrait,
                "--result_dir", results, "--still", "--preprocess", "crop",
                "--batch_size", selected_batch,
            ]
            if status["device"] == "cpu":
                cmd.append("--cpu")
            result = subprocess.run(
                cmd, cwd=SADTALKER_DIR, env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=900,
            )
            if result.returncode != 0:
                print(f"[Video Service] SadTalker failed: {result.stderr[-2000:]}")
                return None
            videos = glob.glob(os.path.join(results, "*.mp4"))
            if not videos:
                print("[Video Service] SadTalker returned no video.")
                return None
            shutil.move(videos[0], output)
            return f"/uploads/generated/{name}"
    except Exception as error:
        print(f"[Video Service] {error}")
        return None
