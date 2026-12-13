import argparse
import importlib
import json
import os
import shutil
import sys
import threading
import time
import traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _prepare_runtime() -> str:
    root_dir = os.path.dirname(os.path.dirname(__file__))
    sadtalker_dir = os.path.join(root_dir, "external", "SadTalker")
    os.chdir(sadtalker_dir)
    if sadtalker_dir not in sys.path:
        sys.path.insert(0, sadtalker_dir)
    return sadtalker_dir


SADTALKER_DIR = _prepare_runtime()


def _load_sadtalker_modules():
    # BasicSR still imports this helper from an old TorchVision module path.
    # TorchVision 0.17+ moved it into `transforms.functional` and removed the
    # old module, so provide the one-function compatibility module before
    # SadTalker imports BasicSR.
    try:
        importlib.import_module("torchvision.transforms.functional_tensor")
    except ModuleNotFoundError:
        import types
        from torchvision.transforms import functional

        compatibility = types.ModuleType("torchvision.transforms.functional_tensor")
        compatibility.rgb_to_grayscale = functional.rgb_to_grayscale
        sys.modules["torchvision.transforms.functional_tensor"] = compatibility

    preprocess_mod = importlib.import_module("src.utils.preprocess")
    audio2coeff_mod = importlib.import_module("src.test_audio2coeff")
    animate_mod = importlib.import_module("src.facerender.animate")
    batch_mod = importlib.import_module("src.generate_batch")
    facerender_batch_mod = importlib.import_module("src.generate_facerender_batch")
    init_path_mod = importlib.import_module("src.utils.init_path")
    return {
        "CropAndExtract": preprocess_mod.CropAndExtract,
        "Audio2Coeff": audio2coeff_mod.Audio2Coeff,
        "AnimateFromCoeff": animate_mod.AnimateFromCoeff,
        "get_data": batch_mod.get_data,
        "get_facerender_data": facerender_batch_mod.get_facerender_data,
        "init_path": init_path_mod.init_path,
    }


class SadTalkerRuntime:
    def __init__(self):
        import torch
        requested = os.getenv("SADTALKER_DEVICE", "auto")
        device = (
            "cuda" if torch.cuda.is_available()
            else "mps" if torch.backends.mps.is_available()
            else "cpu"
        ) if requested == "auto" else requested
        if device not in ("cpu", "cuda", "mps"):
            raise ValueError("SADTALKER_DEVICE must be auto, cpu, cuda or mps")
        self.device = device
        modules = _load_sadtalker_modules()
        self.get_data = modules["get_data"]
        self.get_facerender_data = modules["get_facerender_data"]
        sadtalker_paths = modules["init_path"]("checkpoints", os.path.join("src", "config"), 256, False, "crop")
        self.preprocess_model = modules["CropAndExtract"](sadtalker_paths, device)
        self.audio_to_coeff = modules["Audio2Coeff"](sadtalker_paths, device)
        self.animate_from_coeff = modules["AnimateFromCoeff"](sadtalker_paths, device)

    def generate(
        self,
        source_image: str,
        driven_audio: str,
        output_path: str,
        batch_size: int = 2,
        still: bool = True,
        preprocess: str = "crop",
        pose_style: int = 0,
    ) -> str:
        result_root = os.path.join(os.path.dirname(output_path), f"sadtalker_srv_temp_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}")
        os.makedirs(result_root, exist_ok=True)

        first_frame_dir = os.path.join(result_root, "first_frame_dir")
        os.makedirs(first_frame_dir, exist_ok=True)

        first_coeff_path, crop_pic_path, crop_info = self.preprocess_model.generate(
            source_image,
            first_frame_dir,
            preprocess,
            source_image_flag=True,
            pic_size=256,
        )
        if first_coeff_path is None:
            raise RuntimeError("failed to extract source coeff")

        batch = self.get_data(first_coeff_path, driven_audio, self.device, None, still=still)
        coeff_path = self.audio_to_coeff.generate(batch, result_root, pose_style, None)

        data = self.get_facerender_data(
            coeff_path,
            crop_pic_path,
            first_coeff_path,
            driven_audio,
            batch_size,
            None,
            None,
            None,
            expression_scale=1.0,
            still_mode=still,
            preprocess=preprocess,
            size=256,
        )

        result = self.animate_from_coeff.generate(
            data,
            result_root,
            source_image,
            crop_info,
            enhancer=None,
            background_enhancer=None,
            preprocess=preprocess,
            img_size=256,
        )

        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        shutil.move(result, output_path)
        shutil.rmtree(result_root, ignore_errors=True)
        return output_path


class _Handler(BaseHTTPRequestHandler):
    runtime = None
    infer_lock = threading.Lock()

    def _send_json(self, code: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._send_json(200, {"ok": True})
            return
        self._send_json(404, {"ok": False, "error": "not_found"})

    def do_POST(self):
        if self.path != "/generate":
            self._send_json(404, {"ok": False, "error": "not_found"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8"))
            source_image = data["source_image"]
            driven_audio = data["driven_audio"]
            output_path = data["output_path"]
            batch_size = int(data.get("batch_size", 2))
            still = bool(data.get("still", True))
            preprocess = data.get("preprocess", "crop")
            pose_style = int(data.get("pose_style", 0))
        except Exception as e:
            self._send_json(400, {"ok": False, "error": f"bad_request: {e}"})
            return

        try:
            with self.infer_lock:
                start = time.perf_counter()
                result_path = self.runtime.generate(
                    source_image=source_image,
                    driven_audio=driven_audio,
                    output_path=output_path,
                    batch_size=batch_size,
                    still=still,
                    preprocess=preprocess,
                    pose_style=pose_style,
                )
                elapsed = round(time.perf_counter() - start, 2)
            self._send_json(200, {"ok": True, "output_path": result_path, "elapsed_sec": elapsed})
        except Exception as e:
            traceback.print_exc()
            self._send_json(500, {"ok": False, "error": str(e)})

    def log_message(self, fmt, *args):
        return


def serve(host: str, port: int):
    runtime = SadTalkerRuntime()
    _Handler.runtime = runtime
    print(f"SadTalker server ready on http://{host}:{port}")
    server = ThreadingHTTPServer((host, port), _Handler)
    server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Persistent SadTalker server")
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8899)
    args = parser.parse_args()

    if not args.serve:
        parser.error("--serve is required")

    serve(args.host, args.port)
