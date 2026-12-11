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

SADTALKER_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "external", "SadTalker")
UPLOAD_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads")
GENERATED_DIR = os.path.join(UPLOAD_DIR, "generated")
SADTALKER_BATCH_SIZE = os.environ.get("SADTALKER_BATCH_SIZE", "16")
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
    """檢查是否有 CUDA GPU 可用"""
    try:
        import torch
        return torch.cuda.is_available()
    except ImportError:
        return False


_HAS_GPU = _check_gpu()
_SYSTEM = platform.system()

if not _HAS_GPU:
    print(f"[Video Service] ⚠️ 未偵測到 CUDA GPU，影片生成將跳過（系統：{_SYSTEM}）")
else:
    print(f"[Video Service] ✅ GPU 環境就緒（系統：{_SYSTEM}）")


def _find_python() -> str:
    """自動找到適合的 Python 路徑，優先使用目前啟動服務的同一個環境"""
    env_python = os.environ.get("SADTALKER_PYTHON")
    if env_python and os.path.exists(env_python):
        return env_python

    # 若有指定 conda env 名稱，優先使用該環境
    conda_env_name = os.environ.get("SADTALKER_CONDA_ENV")
    if conda_env_name:
        conda_named_candidates = [
            os.path.expanduser(f"~/.conda/envs/{conda_env_name}/bin/python"),
            f"/opt/miniconda3/envs/{conda_env_name}/bin/python",
            f"/opt/conda/envs/{conda_env_name}/bin/python",
        ]
        for path in conda_named_candidates:
            if os.path.exists(path):
                return path

    # 如果當前 shell 在 conda 環境中，優先沿用該環境的 python
    conda_prefix = os.environ.get("CONDA_PREFIX")
    if conda_prefix:
        conda_python = os.path.join(
            conda_prefix,
            "Scripts" if platform.system() == "Windows" else "bin",
            "python.exe" if platform.system() == "Windows" else "python",
        )
        if os.path.exists(conda_python):
            return conda_python

    sadtalker_local_venv = os.path.join(
        SADTALKER_DIR,
        ".venv",
        "Scripts" if platform.system() == "Windows" else "bin",
        "python.exe" if platform.system() == "Windows" else "python",
    )
    if os.path.exists(sadtalker_local_venv):
        return sadtalker_local_venv

    if os.path.exists(sys.executable):
        return sys.executable

    project_root = os.path.dirname(os.path.dirname(__file__))
    venv_python = os.path.join(project_root, ".venv", "bin", "python")
    if os.path.exists(venv_python):
        return venv_python

    candidates = [
        # 備用：常見 conda 路徑
        os.path.expanduser("~/.conda/envs/bestai/bin/python"),
        "/opt/miniconda3/envs/bestai/bin/python",
        "/opt/conda/envs/bestai/bin/python",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path

    # 最後回退
    return sys.executable


def _python_has_sadtalker_deps(python_path: str) -> tuple[bool, str]:
    try:
        check = subprocess.run(
            [python_path, "-c", "import cv2, torch; print('ok')"],
            capture_output=True,
            text=True,
        )
    except Exception as e:
        return False, f"無法檢查依賴：{e}"

    if check.returncode == 0:
        return True, ""

    reason = (check.stderr or check.stdout or "unknown error").strip()
    return False, reason


def _iter_python_fallback_candidates(preferred_env_name: str | None = None) -> list[str]:
    candidates: list[str] = []

    def _add(path: str | None):
        if not path:
            return
        if path not in candidates:
            candidates.append(path)

    if preferred_env_name:
        _add(os.path.expanduser(f"~/.conda/envs/{preferred_env_name}/bin/python"))
        _add(f"/opt/miniconda3/envs/{preferred_env_name}/bin/python")
        _add(f"/opt/conda/envs/{preferred_env_name}/bin/python")

    # 常見可用環境優先
    for env_name in ("bestai", "geneface_py310", "torch"):
        _add(os.path.expanduser(f"~/.conda/envs/{env_name}/bin/python"))
        _add(f"/opt/miniconda3/envs/{env_name}/bin/python")
        _add(f"/opt/conda/envs/{env_name}/bin/python")

    _add(shutil.which("python3"))
    _add(shutil.which("python"))
    _add(sys.executable)

    return [path for path in candidates if os.path.exists(path)]


def _select_python_with_sadtalker_deps(initial_python: str) -> tuple[str | None, str]:
    deps_ok, reason = _python_has_sadtalker_deps(initial_python)
    if deps_ok:
        return initial_python, ""

    preferred_env_name = os.environ.get("SADTALKER_CONDA_ENV") or os.environ.get("CONDA_DEFAULT_ENV")
    tried = [initial_python]
    for candidate in _iter_python_fallback_candidates(preferred_env_name=preferred_env_name):
        if candidate == initial_python:
            continue
        ok, _ = _python_has_sadtalker_deps(candidate)
        tried.append(candidate)
        if ok:
            return candidate, ""

    tried_text = ", ".join(tried)
    return None, f"initial_error={reason}; tried={tried_text}"


def generate_video(
    audio_path: str,
    batch_size: int | None = None,
    use_persistent: bool | None = None,
    avatar_image_path: str | None = None,
) -> str | None:
    """Generate talking head video using SadTalker based on provided audio."""
    if not _HAS_GPU:
        print("[Video Service] 跳過影片生成（需要 CUDA GPU）")
        return None

    os.makedirs(GENERATED_DIR, exist_ok=True)

    # We must resolve the audio_path to an absolute path for SadTalker
    # audio_path from tts_service is usually in the form of "/uploads/generated/voice_xxx.wav"
    # We need to map it to the physical file system path if it starts with /uploads
    actual_audio_path = audio_path
    if audio_path.startswith("/uploads"):
        actual_audio_path = os.path.join(os.path.dirname(UPLOAD_DIR), audio_path.lstrip("/"))

    if not os.path.exists(actual_audio_path):
        print(f"[Video Service] Audio file not found: {actual_audio_path}")
        return None

    selected_avatar_image = avatar_image_path
    if not selected_avatar_image or not os.path.isfile(selected_avatar_image):
        return None

    python_path = _find_python()
    selected_python, deps_reason = _select_python_with_sadtalker_deps(python_path)
    if not selected_python:
        print(f"[Video Service] SadTalker Python: {python_path}")
        print(f"[Video Service] 缺少 SadTalker 依賴（至少需 cv2/torch）：{deps_reason}")
        return None
    if selected_python != python_path:
        print(f"[Video Service] SadTalker Python fallback: {python_path} -> {selected_python}")
    python_path = selected_python

    print(f"[Video Service] SadTalker Python: {python_path}")
    selected_batch_size = _resolve_batch_size(batch_size)
    selected_batch_int = int(selected_batch_size)

    final_video_name = f"video_{uuid.uuid4().hex[:8]}.mp4"
    final_video_path = os.path.join(GENERATED_DIR, final_video_name)

    env = os.environ.copy()

    if _use_persistent_mode(use_persistent):
        ready, reason = _ensure_sadtalker_server(python_path, env)
        if ready:
            print(f"[Video Service] Using persistent SadTalker server (port={SADTALKER_SERVER_PORT})")
            ok, err = _generate_via_sadtalker_server(
                audio_path=actual_audio_path,
                source_image=selected_avatar_image,
                output_path=final_video_path,
                batch_size=selected_batch_int,
            )
            if ok:
                print(f"[Video Service] Successfully saved talking head video at {final_video_path}")
                return f"/uploads/generated/{final_video_name}"
            print(f"[Video Service] Persistent server failed, fallback to subprocess ({err})")
        else:
            print(f"[Video Service] Persistent server unavailable, fallback to subprocess ({reason})")

    temp_result_dir = os.path.join(GENERATED_DIR, f"sadtalker_temp_{uuid.uuid4().hex[:8]}")

    cmd = [
        python_path,
        "inference.py",
        "--driven_audio", actual_audio_path,
        "--source_image", selected_avatar_image,
        "--result_dir", temp_result_dir,
        "--still",
        "--preprocess", "crop",
        "--batch_size", selected_batch_size,
    ]


    try:
        print(f"[Video Service] Generating video for {actual_audio_path}...")
        res = subprocess.run(cmd, cwd=SADTALKER_DIR, env=env, capture_output=True, text=True)
        if res.returncode != 0:
            print(f"[Video Service] SadTalker Subprocess failed:\n{res.stderr}")
            return None

        # Find the generated video file in the result_dir
        videos = glob.glob(os.path.join(temp_result_dir, "*.mp4"))
        if not videos:
            print("[Video Service] SadTalker completed but no MP4 found.")
            return None

        shutil.move(videos[0], final_video_path)
        shutil.rmtree(temp_result_dir, ignore_errors=True)

        print(f"[Video Service] Successfully saved talking head video at {final_video_path}")
        return f"/uploads/generated/{final_video_name}"
    except Exception as e:
        print(f"[Video Service] Execution Error: {e}")
        return None
