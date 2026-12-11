"""FamiliAI local application."""

import os
from pathlib import Path

from dotenv import load_dotenv
load_dotenv(Path(__file__).with_name(".env"))
os.environ.setdefault("HF_HOME", str(Path(__file__).parent / "runtime" / "huggingface"))

from flask import Flask, jsonify, send_from_directory
from werkzeug.exceptions import HTTPException
from routes.elder_routes import elder_bp
from routes.upload_routes import upload_bp
from routes.chat_routes import chat_bp
from services import gemini_service, local_image_service, stt_service, tts_service, video_service


def create_app():
    app = Flask(__name__, static_folder="static")
    app.config["MAX_CONTENT_LENGTH"] = 21 * 1024 * 1024
    app.register_blueprint(elder_bp)
    app.register_blueprint(upload_bp)
    app.register_blueprint(chat_bp)
    upload_dir = Path(__file__).parent / "uploads"
    upload_dir.mkdir(exist_ok=True)

    @app.get("/api/status")
    def status():
        stt = stt_service.get_status()
        local_image = local_image_service.get_status()
        image_ready = (local_image["available"] if gemini_service.IMAGE_BACKEND == "local"
                       else gemini_service.is_configured())
        tts_ready = tts_service._HAS_GPU and tts_service._check_tts_runtime_ready()[0]
        video_ready = bool(
            video_service._HAS_GPU
            and (Path(video_service.SADTALKER_DIR) / "inference.py").exists()
            and (Path(video_service.SADTALKER_DIR) / "checkpoints" / "SadTalker_V0.0.2_256.safetensors").is_file()
        )
        messages = []
        if not gemini_service.is_configured():
            messages.append("尚未設定 Gemini 金鑰，照片聊天與場景生成暫時無法使用。")
        if not stt["available"]:
            messages.append(stt["reason"])
        if gemini_service.IMAGE_BACKEND == "local":
            messages.append(
                f"場景圖使用本機模型（{local_image['device'].upper()}），首次使用會下載模型。"
                if image_ready else local_image["reason"]
            )
        if not tts_ready:
            messages.append("熟悉聲音尚未啟用，需要 Apple MPS 或 CUDA、IndexTTS2 模型與經同意的聲音樣本。")
        if not video_ready:
            messages.append("說話肖像尚未啟用，需要 SadTalker 模型與經同意的肖像。")
        return jsonify(
            gemini_configured=gemini_service.is_configured(), stt_available=stt["available"],
            tts_available=bool(tts_ready), video_available=video_ready, messages=messages,
            chat_model=gemini_service.MODEL,
            image_backend=gemini_service.IMAGE_BACKEND, image_available=image_ready,
            image_model=local_image["model"] if gemini_service.IMAGE_BACKEND == "local" else gemini_service.IMAGE_MODEL,
            image_device=local_image["device"] if gemini_service.IMAGE_BACKEND == "local" else "api",
            whisper_model=stt["model"],
        )

    @app.get("/uploads/<path:filename>")
    def upload(filename):
        return send_from_directory(upload_dir, filename)

    @app.get("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    @app.errorhandler(HTTPException)
    def http_error(error):
        if error.code == 413:
            return jsonify(error="檔案過大，圖片請小於 8 MB，錄音請小於 20 MB。"), 413
        return jsonify(error=error.description), error.code

    return app


if __name__ == "__main__":
    create_app().run(
        host=os.getenv("FLASK_HOST", "127.0.0.1"),
        port=int(os.getenv("FLASK_PORT", "5000")),
        debug=os.getenv("FLASK_DEBUG", "0") == "1",
    )
