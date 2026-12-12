import subprocess
import os
import sys
import platform
import uuid
import json
import time
import urllib.request
import urllib.error
import mimetypes
import shutil
from functools import lru_cache

INDEX_TTS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "external", "index-tts")
WRAPPER_SCRIPT = os.path.join(os.path.dirname(__file__), "tts_wrapper.py")
UPLOAD_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads")
GENERATED_DIR = os.path.join(UPLOAD_DIR, "generated")
SUPPORTED_VOICE_SAMPLE_EXTENSIONS = {".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aac", ".mp4", ".webm"}

# IndexTTS2 使用自己的 venv
_INDEX_TTS_PYTHON = os.path.join(
    INDEX_TTS_DIR, ".venv",
    "Scripts" if platform.system() == "Windows" else "bin",
    "python.exe" if platform.system() == "Windows" else "python"
)
_INDEX_TTS_BIN = os.path.dirname(_INDEX_TTS_PYTHON)

_CHECKPOINT_DIR = os.path.join(INDEX_TTS_DIR, "checkpoints")
_REQUIRED_PATHS = [
    os.path.join(_CHECKPOINT_DIR, "config.yaml"),
    os.path.join(_CHECKPOINT_DIR, "gpt.pth"),
    os.path.join(_CHECKPOINT_DIR, "s2mel.pth"),
    os.path.join(_CHECKPOINT_DIR, "qwen0.6bemo4-merge"),
]
_REQUIRED_AUX_PATHS = [
    os.path.join(_CHECKPOINT_DIR, "hf_cache", "w2v-bert-2.0", "config.json"),
    os.path.join(_CHECKPOINT_DIR, "hf_cache", "w2v-bert-2.0", "model.safetensors"),
    os.path.join(_CHECKPOINT_DIR, "hf_cache", "semantic_codec_model.safetensors"),
    os.path.join(_CHECKPOINT_DIR, "hf_cache", "campplus_cn_common.bin"),
    os.path.join(_CHECKPOINT_DIR, "hf_cache", "bigvgan", "config.json"),
    os.path.join(_CHECKPOINT_DIR, "hf_cache", "bigvgan", "bigvgan_generator.pt"),
]

# 預設情緒向量（可直接在這裡改）。順序固定為：
# [happy, angry, sad, afraid, disgusted, melancholic, surprised, calm]
DEFAULT_EMO_VECTOR = [0.4, 0.0, 0.0, 0.0, 0.0, 0.0, 0.1, 0.2]
# IndexTTS emo_alpha：用於整體縮放 emotion control 強度（0.0~1.0）
DEFAULT_EMO_ALPHA = 0.65

# IndexTTS2 進階生成參數（可直接在後端調整）。
DEFAULT_GENERATION_CONFIG = {
    "do_sample": True,
    "top_p": 0.8,
    "top_k": 30,
    "temperature": 0.8,
    "length_penalty": 0.0,
    "num_beams": 3,
    "repetition_penalty": 10.0,
    "max_mel_tokens": 1500,
    "max_text_tokens_per_segment": 232,
}


def _get_default_emo_vector() -> list[float]:
    """取得預設 emo vector，支援用環境變數 TTS_DEFAULT_EMO_VECTOR 覆蓋。"""
    raw = os.environ.get("TTS_DEFAULT_EMO_VECTOR")
    if not raw:
        return DEFAULT_EMO_VECTOR.copy()

    parsed: list[float] | None = None
    try:
        if raw.strip().startswith("["):
            candidate = json.loads(raw)
        else:
            candidate = [v.strip() for v in raw.split(",")]
        parsed = [float(v) for v in candidate]
    except Exception:
        parsed = None

    if not parsed or len(parsed) != 8:
        print(
            "[TTS Service] TTS_DEFAULT_EMO_VECTOR 格式錯誤，"
            "需為 8 個數字（JSON 陣列或逗號字串），改用 DEFAULT_EMO_VECTOR"
        )
        return DEFAULT_EMO_VECTOR.copy()

    return parsed


def _get_default_emo_alpha() -> float:
    """取得預設 emo alpha，支援用環境變數 TTS_DEFAULT_EMO_ALPHA 覆蓋。"""
    raw = os.environ.get("TTS_DEFAULT_EMO_ALPHA")
    if raw is None:
        return DEFAULT_EMO_ALPHA

    try:
        parsed = float(raw)
    except Exception:
        print(
            "[TTS Service] TTS_DEFAULT_EMO_ALPHA 格式錯誤，"
            "需為 0.0~1.0 的數字，改用 DEFAULT_EMO_ALPHA"
        )
        return DEFAULT_EMO_ALPHA

    if parsed < 0.0 or parsed > 1.0:
        print(
            "[TTS Service] TTS_DEFAULT_EMO_ALPHA 超出範圍（0.0~1.0），"
            "改用 DEFAULT_EMO_ALPHA"
        )
        return DEFAULT_EMO_ALPHA

    return parsed


def _clamp(name: str, value: float, low: float, high: float) -> float:
    if value < low or value > high:
        print(
            f"[TTS Service] {name} 超出範圍（{low}~{high}），"
            f"已自動調整為邊界值"
        )
    return max(low, min(high, value))


def _to_int(name: str, value, default: int) -> int:
    try:
        return int(value)
    except Exception:
        print(f"[TTS Service] {name} 格式錯誤，改用預設值 {default}")
        return default


def _to_float(name: str, value, default: float) -> float:
    try:
        return float(value)
    except Exception:
        print(f"[TTS Service] {name} 格式錯誤，改用預設值 {default}")
        return default


def _looks_like_supported_audio(path: str) -> bool:
    ext = os.path.splitext(path)[1].lower()
    if ext in SUPPORTED_VOICE_SAMPLE_EXTENSIONS:
        return True

    guessed, _ = mimetypes.guess_type(path)
    return bool(guessed and guessed.startswith("audio/"))


def _normalize_generation_config(overrides: dict | None = None) -> dict:
    cfg = DEFAULT_GENERATION_CONFIG.copy()
    if overrides:
        cfg.update(overrides)

    env_map = {
        "do_sample": "TTS_GEN_DO_SAMPLE",
        "top_p": "TTS_GEN_TOP_P",
        "top_k": "TTS_GEN_TOP_K",
        "temperature": "TTS_GEN_TEMPERATURE",
        "length_penalty": "TTS_GEN_LENGTH_PENALTY",
        "num_beams": "TTS_GEN_NUM_BEAMS",
        "repetition_penalty": "TTS_GEN_REPETITION_PENALTY",
        "max_mel_tokens": "TTS_GEN_MAX_MEL_TOKENS",
        "max_text_tokens_per_segment": "TTS_GEN_MAX_TEXT_TOKENS_PER_SEGMENT",
    }
    for key, env_name in env_map.items():
        raw = os.environ.get(env_name)
        if raw is not None:
            cfg[key] = raw

    do_sample = _to_bool(cfg.get("do_sample"), DEFAULT_GENERATION_CONFIG["do_sample"])
    cfg["do_sample"] = bool(do_sample)

    cfg["top_p"] = _clamp(
        "top_p",
        _to_float("top_p", cfg.get("top_p"), DEFAULT_GENERATION_CONFIG["top_p"]),
        0.0,
        1.0,
    )
    cfg["top_k"] = int(_clamp(
        "top_k",
        _to_int("top_k", cfg.get("top_k"), DEFAULT_GENERATION_CONFIG["top_k"]),
        0,
        100,
    ))
    cfg["temperature"] = _clamp(
        "temperature",
        _to_float("temperature", cfg.get("temperature"), DEFAULT_GENERATION_CONFIG["temperature"]),
        0.1,
        2.0,
    )
    cfg["length_penalty"] = _clamp(
        "length_penalty",
        _to_float("length_penalty", cfg.get("length_penalty"), DEFAULT_GENERATION_CONFIG["length_penalty"]),
        -2.0,
        2.0,
    )
    cfg["num_beams"] = int(_clamp(
        "num_beams",
        _to_int("num_beams", cfg.get("num_beams"), DEFAULT_GENERATION_CONFIG["num_beams"]),
        1,
        10,
    ))
    cfg["repetition_penalty"] = _clamp(
        "repetition_penalty",
        _to_float(
            "repetition_penalty",
            cfg.get("repetition_penalty"),
            DEFAULT_GENERATION_CONFIG["repetition_penalty"],
        ),
        0.1,
        20.0,
    )
    cfg["max_mel_tokens"] = int(_clamp(
        "max_mel_tokens",
        _to_int(
            "max_mel_tokens",
            cfg.get("max_mel_tokens"),
            DEFAULT_GENERATION_CONFIG["max_mel_tokens"],
        ),
        50,
        1815,
    ))
    cfg["max_text_tokens_per_segment"] = int(_clamp(
        "max_text_tokens_per_segment",
        _to_int(
            "max_text_tokens_per_segment",
            cfg.get("max_text_tokens_per_segment"),
            DEFAULT_GENERATION_CONFIG["max_text_tokens_per_segment"],
        ),
        20,
        600,
    ))

    return cfg


def _check_gpu() -> bool:
    """IndexTTS2 supports CUDA and Apple Silicon MPS."""
    try:
        import torch
        return torch.cuda.is_available() or torch.backends.mps.is_available()
    except ImportError:
        return False


_HAS_GPU = _check_gpu()
_SYSTEM = platform.system()
_NINJA_CHECKED = False
_TTS_SERVER_PROCESS: subprocess.Popen | None = None
_TTS_SERVER_PORT = int(os.environ.get("TTS_SERVER_PORT", "8797"))

print(f"[TTS Service] 實際裝置由 IndexTTS 專用環境檢查後選擇（系統：{_SYSTEM}）。")


def _ensure_dirs():
    os.makedirs(GENERATED_DIR, exist_ok=True)


def _to_bool(value, default: bool | None = None) -> bool | None:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "t", "yes", "y", "on"}:
            return True
        if normalized in {"0", "false", "f", "no", "n", "off"}:
            return False
    return default


def _use_persistent_mode(use_persistent: bool | None = None) -> bool:
    if use_persistent is not None:
        return bool(use_persistent)
    return bool(_to_bool(os.environ.get("TTS_PERSISTENT"), True))


def _ensure_ninja_ready() -> tuple[bool, str]:
    global _NINJA_CHECKED

    if _NINJA_CHECKED:
        return True, ""

    check_cmd = [_INDEX_TTS_PYTHON, "-c", "import ninja"]
    check_res = subprocess.run(check_cmd, cwd=INDEX_TTS_DIR, capture_output=True, text=True)
    if check_res.returncode == 0:
        _NINJA_CHECKED = True
        return True, ""

    print("[TTS Service] Installing missing dependency: ninja")
    install_res = subprocess.run(
        ["uv", "pip", "install", "--python", _INDEX_TTS_PYTHON, "ninja"],
        cwd=os.path.dirname(os.path.dirname(__file__)),
        capture_output=True,
        text=True,
    )
    if install_res.returncode == 0:
        _NINJA_CHECKED = True
        print("[TTS Service] ninja installed successfully")
        return True, ""

    reason = (
        "無法安裝 ninja，BigVGAN CUDA kernel 無法啟用。"
        f" stdout={install_res.stdout[-300:]} stderr={install_res.stderr[-300:]}"
    )
    return False, reason


def _check_tts_runtime_ready() -> tuple[bool, str]:
    if not os.path.exists(_INDEX_TTS_PYTHON):
        return False, (
            "IndexTTS Python 環境不存在，請先在 external/index-tts 建立 .venv 並安裝依賴。"
        )

    missing = [p for p in _REQUIRED_PATHS if not os.path.exists(p)]
    if missing:
        missing_names = ", ".join(os.path.relpath(p, INDEX_TTS_DIR) for p in missing)
        hint = (
            "模型檔案不完整，請在 external/index-tts 執行："
            " `hf download IndexTeam/IndexTTS-2 --local-dir=checkpoints`"
        )
        return False, f"缺少: {missing_names}。{hint}"

    missing_aux = [path for path in _REQUIRED_AUX_PATHS if not os.path.isfile(path)]
    if missing_aux:
        missing_names = ", ".join(os.path.relpath(path, INDEX_TTS_DIR) for path in missing_aux)
        return False, (
            f"IndexTTS2 輔助模型尚未完整下載：{missing_names}。"
            "請重新執行 `bash setup_macos.sh --voice`。"
        )

    return True, ""


@lru_cache(maxsize=4)
def _index_tts_runtime_capabilities(python_path: str) -> tuple[bool, dict, str]:
    probe = (
        "import json, torch, cv2, torchaudio, librosa; "
        "from indextts.infer_v2 import IndexTTS2; "
        "print(json.dumps({'cuda': torch.cuda.is_available(), "
        "'mps': torch.backends.mps.is_available()}))"
    )
    try:
        check = subprocess.run(
            [python_path, "-c", probe], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=60,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        if check.returncode == 0:
            capabilities = json.loads(check.stdout.strip().splitlines()[-1])
            return True, capabilities, ""
        return False, {}, (check.stderr or check.stdout or "unknown error").strip()
    except Exception as error:
        return False, {}, str(error)


def get_status() -> dict:
    requested = os.getenv("TTS_DEVICE", "auto").lower()
    if requested not in ("auto", "cpu", "cuda", "mps"):
        return {"available": False, "device": requested, "reason": "TTS_DEVICE 請設為 auto、cpu、cuda 或 mps。"}
    device = requested
    ready, reason = _check_tts_runtime_ready()
    if ready:
        runtime_ready, capabilities, capability_reason = _index_tts_runtime_capabilities(_INDEX_TTS_PYTHON)
        if not runtime_ready:
            ready, reason = False, f"IndexTTS 專用環境無法載入：{capability_reason[-300:]}"
        elif requested == "auto":
            device = "cuda" if capabilities["cuda"] else "mps" if capabilities["mps"] else "cpu"
        elif requested in ("cuda", "mps") and not capabilities[requested]:
            ready = False
            reason = f"IndexTTS 專用環境無法使用 {requested.upper()}，請改用 TTS_DEVICE=cpu。"
    if ready and not shutil.which("ffmpeg"):
        ready, reason = False, "IndexTTS2 需要 FFmpeg，請先安裝。"
    return {"available": ready, "device": device, "reason": reason}


def _tts_server_url(path: str) -> str:
    return f"http://127.0.0.1:{_TTS_SERVER_PORT}{path}"


def _is_tts_server_healthy(timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(_tts_server_url("/health"), timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _ensure_tts_server(env: dict) -> tuple[bool, str]:
    global _TTS_SERVER_PROCESS

    if _is_tts_server_healthy():
        return True, ""

    if _TTS_SERVER_PROCESS is not None and _TTS_SERVER_PROCESS.poll() is None:
        try:
            _TTS_SERVER_PROCESS.terminate()
        except Exception:
            pass

    cmd = [
        _INDEX_TTS_PYTHON,
        WRAPPER_SCRIPT,
        "--serve",
        "--host",
        "127.0.0.1",
        "--port",
        str(_TTS_SERVER_PORT),
    ]
    _TTS_SERVER_PROCESS = subprocess.Popen(
        cmd,
        cwd=INDEX_TTS_DIR,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )

    deadline = time.time() + 180
    while time.time() < deadline:
        if _is_tts_server_healthy():
            return True, ""
        if _TTS_SERVER_PROCESS.poll() is not None:
            return False, f"TTS server exited early with code {_TTS_SERVER_PROCESS.returncode}"
        time.sleep(0.5)

    return False, "TTS server health check timeout"


def _synthesize_via_server(
    text: str,
    output_path: str,
    emo_vector: list[float],
    emo_alpha: float,
    speaker_sample_path: str,
    generation_config: dict,
    timeout: int = 300,
) -> tuple[bool, str]:
    payload = {
        "text": text,
        "output_path": output_path,
        "spk_audio_prompt": speaker_sample_path,
        "emo_vector": emo_vector,
        "emo_alpha": emo_alpha,
        "generation_config": generation_config,
    }
    req = urllib.request.Request(
        _tts_server_url("/synthesize"),
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            if body.get("ok") and os.path.exists(output_path):
                return True, ""
            return False, body.get("error", "unknown_error")
    except urllib.error.HTTPError as e:
        return False, f"http_error: {e.code}"
    except Exception as e:
        return False, str(e)


def generate_voice(
    text: str,
    emo_vector: list[float] | None = None,
    emo_alpha: float | None = None,
    use_persistent: bool | None = None,
    speaker_sample_path: str | None = None,
    generation_config: dict | None = None,
) -> str | None:
    """
    Generate audio from text using IndexTTS2 subprocess and return the audio URL.
    Returns None if generation fails or environment not supported.
    """
    status = get_status()
    if not status["available"]:
        print(f"[TTS Service] 跳過語音生成（{status['reason']}）")
        return None

    ninja_ready, ninja_reason = (True, "")
    if status["device"] == "cuda" and os.getenv("TTS_CUDA_KERNEL", "0") == "1":
        ninja_ready, ninja_reason = _ensure_ninja_ready()
    if not ninja_ready:
        print(f"[TTS Service] 跳過語音生成（{ninja_reason}）")
        return None

    _ensure_dirs()

    selected_voice_sample = speaker_sample_path
    if not selected_voice_sample or not os.path.isfile(selected_voice_sample):
        return None

    filename = f"voice_{uuid.uuid4().hex[:8]}.wav"
    output_path = os.path.join(GENERATED_DIR, filename)

    cmd = [
        _INDEX_TTS_PYTHON, WRAPPER_SCRIPT,
        "--text", text,
        "--output", output_path,
        "--spk", selected_voice_sample
    ]

    if emo_vector is None:
        emo_vector = _get_default_emo_vector()

    if emo_alpha is None:
        emo_alpha = _get_default_emo_alpha()

    generation_cfg = _normalize_generation_config(generation_config)
    print(
        "[TTS Service] Effective generation config:",
        json.dumps(generation_cfg, ensure_ascii=False, sort_keys=True),
    )

    cmd.append("--emo")
    cmd.extend([str(v) for v in emo_vector])
    cmd.append("--emo-alpha")
    cmd.append(str(emo_alpha))
    cmd.extend([
        "--do-sample", "true" if generation_cfg["do_sample"] else "false",
        "--top-p", str(generation_cfg["top_p"]),
        "--top-k", str(generation_cfg["top_k"]),
        "--temperature", str(generation_cfg["temperature"]),
        "--length-penalty", str(generation_cfg["length_penalty"]),
        "--num-beams", str(generation_cfg["num_beams"]),
        "--repetition-penalty", str(generation_cfg["repetition_penalty"]),
        "--max-mel-tokens", str(generation_cfg["max_mel_tokens"]),
        "--max-text-tokens-per-segment", str(generation_cfg["max_text_tokens_per_segment"]),
    ])

    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    sep = ";" if platform.system() == "Windows" else ":"
    env["PYTHONPATH"] = INDEX_TTS_DIR + sep + env.get("PYTHONPATH", "")
    env["PATH"] = _INDEX_TTS_BIN + sep + env.get("PATH", "")
    env.setdefault("HF_HUB_ETAG_TIMEOUT", "120")
    env.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "120")
    env.setdefault("HF_HOME", os.path.join(_CHECKPOINT_DIR, "hf_cache"))

    persistent_mode = _use_persistent_mode(use_persistent)
    if persistent_mode:
        server_ok, server_reason = _ensure_tts_server(env)
        if server_ok:
            print(f"[TTS Service] Using persistent TTS server (port={_TTS_SERVER_PORT})")
            ok, reason = _synthesize_via_server(
                text,
                output_path,
                emo_vector,
                emo_alpha,
                selected_voice_sample,
                generation_cfg,
            )
            if ok:
                print(f"[TTS Service] Successfully generated audio at {output_path}")
                return f"/uploads/generated/{filename}"
            print(f"[TTS Service] TTS server failed, fallback to subprocess ({reason})")
        else:
            print(f"[TTS Service] Persistent server unavailable, fallback to subprocess ({server_reason})")
    else:
        print("[TTS Service] Persistent mode disabled, using subprocess")

    try:
        print(f"[TTS Service] Starting TTS subprocess for text: {text[:20]}...")
        res = subprocess.run(cmd, cwd=INDEX_TTS_DIR, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        if res.returncode == 0 and os.path.exists(output_path):
            print(f"[TTS Service] Successfully generated audio at {output_path}")
            return f"/uploads/generated/{filename}"
        else:
            print(f"[TTS Service] Subprocess failed with exit code {res.returncode}")
            print(f"[TTS Service] Stdout:\n{res.stdout}")
            print(f"[TTS Service] Stderr:\n{res.stderr}")
            return None
    except Exception as e:
        print(f"[TTS Service] Execution Error: {e}")
        return None
