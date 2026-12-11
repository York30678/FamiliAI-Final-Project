"""Local scene generation and masked editing on Apple MPS, CUDA or CPU."""

import importlib.util
import io
import math
import os
import threading
from pathlib import Path

from PIL import Image, ImageDraw

MODEL = os.getenv("LOCAL_IMAGE_MODEL", "stable-diffusion-v1-5/stable-diffusion-inpainting")
_PIPELINE = None
_LOCK = threading.Lock()


def get_status() -> dict:
    installed = all(importlib.util.find_spec(name) is not None
                    for name in ("torch", "diffusers", "transformers", "accelerate"))
    device = "cpu"
    reason = ""
    if installed:
        try:
            import torch
            if torch.backends.mps.is_available():
                device = "mps"
            elif torch.cuda.is_available():
                device = "cuda"
        except (ImportError, OSError):
            installed = False
            reason = "本機生圖套件無法載入，請重新安裝 local-images 套件。"
    return {
        "available": installed, "device": device, "model": MODEL,
        "reason": reason or ("" if installed else "本機生圖尚未安裝，請執行 uv sync --extra speech --extra local-images。"),
    }


def _get_pipeline():
    global _PIPELINE
    if _PIPELINE is None:
        status = get_status()
        if not status["available"]:
            raise RuntimeError(status["reason"])
        import torch
        from diffusers import StableDiffusionInpaintPipeline
        if status["device"] == "cpu":
            torch.set_num_threads(max(1, int(os.getenv("LOCAL_IMAGE_THREADS", "4"))))
        dtype = torch.float32 if status["device"] == "cpu" else torch.float16
        cache = Path(__file__).resolve().parents[1] / "runtime" / "image-models"
        pipeline = StableDiffusionInpaintPipeline.from_pretrained(
            MODEL, torch_dtype=dtype, variant="fp16", use_safetensors=True,
            cache_dir=str(cache),
        ).to(status["device"])
        pipeline.vae.enable_slicing()
        pipeline.set_progress_bar_config(disable=True)
        _PIPELINE = pipeline
    return _PIPELINE


def _edit_mask(size, regions):
    if not isinstance(regions, list) or not regions:
        raise ValueError("無法定位要修改的位置，請說明是哪個人物、衣服或物件。")
    mask = Image.new("L", size, 0)
    draw = ImageDraw.Draw(mask)
    for region in regions:
        if not isinstance(region, list) or len(region) != 4:
            raise ValueError("修改位置格式錯誤，請重新說明要修改的細節。")
        if any(isinstance(value, bool) or not isinstance(value, (int, float))
               or not math.isfinite(value) for value in region):
            raise ValueError("修改位置座標無效，請重新說明。")
        # Gemini sometimes emits its standard 0..1000 boxes despite normalized instructions.
        scale = 1000.0 if max(abs(value) for value in region) > 2 else 1.0
        left, top, right, bottom = [max(0.0, min(1.0, value / scale)) for value in region]
        left, right = sorted((left, right))
        top, bottom = sorted((top, bottom))
        if left >= right or top >= bottom:
            raise ValueError("修改區域為空，請重新說明要修改的細節。")
        width, height = size
        # Pillow rectangles include their final pixel.
        rectangle = (int(left * width), int(top * height),
                     min(width - 1, math.ceil(right * width) - 1),
                     min(height - 1, math.ceil(bottom * height) - 1))
        draw.rectangle(rectangle, fill=255)
    return mask


def generate_image(prompt: str, current_image_path: str | None = None, regions=None) -> bytes:
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("無法整理圖片描述，請再說明想畫的場景。")
    with _LOCK:
        if current_image_path:
            with Image.open(current_image_path) as source:
                original = source.convert("RGB")
            mask = _edit_mask(original.size, regions)
        else:
            original = Image.new("RGB", (512, 512), (230, 225, 215))
            mask = Image.new("L", original.size, 255)
        pipeline = _get_pipeline()
        import torch
        with torch.inference_mode():
            result = pipeline(
                prompt=prompt.strip(),
                negative_prompt="text, watermark, cartoon, deformed hands, distorted face",
                image=original.resize((512, 512), Image.Resampling.LANCZOS),
                mask_image=mask.resize((512, 512), Image.Resampling.NEAREST),
                width=512, height=512,
                num_inference_steps=int(os.getenv("LOCAL_IMAGE_STEPS", "25")),
                guidance_scale=7.5,
            )
        if any(result.nsfw_content_detected or []):
            raise RuntimeError("模型未提供這次的場景圖，請換一種描述後重試。")
        generated = result.images[0].convert("RGB").resize(original.size, Image.Resampling.LANCZOS)
        # Keep every original pixel outside the selected edit regions.
        output = Image.composite(generated, original, mask) if current_image_path else generated
        buffer = io.BytesIO()
        output.save(buffer, format="PNG")
        return buffer.getvalue()
