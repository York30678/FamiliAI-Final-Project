import argparse
import io
from indextts.infer_v2 import IndexTTS2
import os
import sys
import traceback
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Windows cp950 無法輸出 emoji，強制 UTF-8
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

def _has_cuda():
    try:
        import torch
        return torch.cuda.is_available()
    except ImportError:
        return False


def _prepare_runtime():
    # 切換到 index-tts 目錄，使用相對路徑避免 Windows 混合斜線問題
    script_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    index_tts_dir = os.path.join(script_dir, "external", "index-tts")
    os.chdir(index_tts_dir)
    sep = ";" if os.name == "nt" else ":"
    os.environ["PATH"] = os.path.dirname(sys.executable) + sep + os.environ.get("PATH", "")


def _create_tts():
    _prepare_runtime()
    cfg_path = "checkpoints/config.yaml"
    model_dir = "checkpoints"

    requested = os.getenv("TTS_DEVICE", "auto").lower()
    if requested not in ("auto", "cpu", "cuda", "mps"):
        raise ValueError("TTS_DEVICE must be auto, cpu, cuda or mps")
    has_gpu = _has_cuda() and requested in ("auto", "cuda")

    return IndexTTS2(
        cfg_path=cfg_path,
        model_dir=model_dir,
        device=None if requested == "auto" else requested,
        use_fp16=has_gpu,
        use_cuda_kernel=has_gpu and os.getenv("TTS_CUDA_KERNEL", "0") == "1",
        use_deepspeed=False,
        # This app supplies an explicit emotion vector, never emotion-text guidance.
        # Avoid loading the unused Qwen model alongside speech/image models on Mac.
        use_qwen_emo=False,
    )


def _str_to_bool(value, default=True):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    normalized = str(value).strip().lower()
    if normalized in {"1", "true", "t", "yes", "y", "on"}:
        return True
    if normalized in {"0", "false", "f", "no", "n", "off"}:
        return False
    return default


def _synthesize_with_tts(
    tts,
    text,
    output_path,
    spk_audio_prompt,
    emo_vector=None,
    emo_alpha=1.0,
    generation_config=None,
):
    print(f"Synthesizing: '{text}' using {spk_audio_prompt}")

    # IndexTTS2's Chinese tokenizer expects Simplified Chinese. Keep the
    # original Traditional Chinese in chat history and convert only its audio
    # input so common Traditional characters do not become unknown tokens.
    try:
        from opencc import OpenCC
        model_text = OpenCC("t2s").convert(text)
    except ImportError:
        model_text = text

    generation_config = generation_config or {}

    try:
        tts.infer(
            spk_audio_prompt=spk_audio_prompt,
            text=model_text,
            output_path=output_path,
            emo_vector=emo_vector,
            emo_alpha=emo_alpha,
            do_sample=bool(generation_config.get("do_sample", True)),
            top_p=float(generation_config.get("top_p", 0.8)),
            top_k=int(generation_config.get("top_k", 30)),
            temperature=float(generation_config.get("temperature", 0.8)),
            length_penalty=float(generation_config.get("length_penalty", 0.0)),
            num_beams=int(generation_config.get("num_beams", 3)),
            repetition_penalty=float(generation_config.get("repetition_penalty", 10.0)),
            max_mel_tokens=int(generation_config.get("max_mel_tokens", 1500)),
            max_text_tokens_per_segment=int(generation_config.get("max_text_tokens_per_segment", 120)),
            verbose=False
        )
    except Exception as e:
        print(f"An error occurred during synthesis: {e}")
        traceback.print_exc()
        return False

    if os.path.exists(output_path):
        print(f"Success! Output saved to {output_path}")
        return True
    else:
        print("Failed to generate output.")
        return False


def synthesize(
    text,
    output_path,
    spk_audio_prompt,
    emo_vector=None,
    emo_alpha=1.0,
    generation_config=None,
):
    tts = _create_tts()
    ok = _synthesize_with_tts(
        tts,
        text,
        output_path,
        spk_audio_prompt,
        emo_vector,
        emo_alpha,
        generation_config,
    )
    if not ok:
        sys.exit(1)


class _TTSHandler(BaseHTTPRequestHandler):
    tts_engine = None
    infer_lock = threading.Lock()

    def _send_json(self, code, payload):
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
        if self.path != "/synthesize":
            self._send_json(404, {"ok": False, "error": "not_found"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8"))
            text = data["text"]
            output_path = data["output_path"]
            spk_audio_prompt = data["spk_audio_prompt"]
            emo_vector = data.get("emo_vector")
            emo_alpha = float(data.get("emo_alpha", 1.0))
            generation_config = data.get("generation_config") or {}
            if not isinstance(generation_config, dict):
                raise ValueError("generation_config must be an object")
        except Exception as e:
            self._send_json(400, {"ok": False, "error": f"bad_request: {e}"})
            return

        try:
            with self.infer_lock:
                ok = _synthesize_with_tts(
                    self.tts_engine,
                    text=text,
                    output_path=output_path,
                    spk_audio_prompt=spk_audio_prompt,
                    emo_vector=emo_vector,
                    emo_alpha=emo_alpha,
                    generation_config=generation_config,
                )
            if ok:
                self._send_json(200, {"ok": True, "output_path": output_path})
            else:
                self._send_json(500, {"ok": False, "error": "synthesis_failed"})
        except Exception as e:
            self._send_json(500, {"ok": False, "error": str(e)})

    def log_message(self, format, *args):
        return


def serve(host: str, port: int):
    tts = _create_tts()
    _TTSHandler.tts_engine = tts
    print(f"TTS server ready on http://{host}:{port}")
    server = ThreadingHTTPServer((host, port), _TTSHandler)
    server.serve_forever()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate TTS using IndexTTS2")
    parser.add_argument("--serve", action="store_true", help="Run as long-lived HTTP server")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Server host")
    parser.add_argument("--port", type=int, default=8797, help="Server port")
    parser.add_argument("--text", type=str, help="Text to synthesize")
    parser.add_argument("--output", type=str, help="Output WAV file path")
    parser.add_argument("--spk", type=str, default="examples/voice_01.wav", help="Speaker reference audio")
    parser.add_argument("--emo", type=float, nargs='+', help="8-float emotion vector: [happy, angry, sad, afraid, disgusted, melancholic, surprised, calm]")
    parser.add_argument("--emo-alpha", type=float, default=1.0, help="Emotion scale factor (0.0~1.0)")
    parser.add_argument("--do-sample", type=str, default="true", help="Sampling on/off: true/false")
    parser.add_argument("--top-p", type=float, default=0.8)
    parser.add_argument("--top-k", type=int, default=30)
    parser.add_argument("--temperature", type=float, default=0.8)
    parser.add_argument("--length-penalty", type=float, default=0.0)
    parser.add_argument("--num-beams", type=int, default=3)
    parser.add_argument("--repetition-penalty", type=float, default=10.0)
    parser.add_argument("--max-mel-tokens", type=int, default=1500)
    parser.add_argument("--max-text-tokens-per-segment", type=int, default=120)

    args = parser.parse_args()
    if args.serve:
        serve(args.host, args.port)
    else:
        if not args.text or not args.output:
            parser.error("--text and --output are required unless --serve is used")
        generation_config = {
            "do_sample": _str_to_bool(args.do_sample, True),
            "top_p": args.top_p,
            "top_k": args.top_k,
            "temperature": args.temperature,
            "length_penalty": args.length_penalty,
            "num_beams": args.num_beams,
            "repetition_penalty": args.repetition_penalty,
            "max_mel_tokens": args.max_mel_tokens,
            "max_text_tokens_per_segment": args.max_text_tokens_per_segment,
        }
        synthesize(args.text, args.output, args.spk, args.emo, args.emo_alpha, generation_config)
