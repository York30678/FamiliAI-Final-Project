"""Photo and consented companion assets, plus Whisper transcription."""

import os
import uuid
from flask import Blueprint, request, jsonify
from PIL import Image, UnidentifiedImageError
from services import data_service, stt_service

upload_bp = Blueprint("upload", __name__)
UPLOAD_DIR = data_service.UPLOAD_DIR
PHOTO_DIR = os.path.join(UPLOAD_DIR, "photos")
AUDIO_DIR = os.path.join(UPLOAD_DIR, "audio")
ASSISTANT_AVATAR_DIR = os.path.join(UPLOAD_DIR, "avatars")
ASSISTANT_VOICE_DIR = os.path.join(UPLOAD_DIR, "voice_samples")
MAX_IMAGE_SIZE_BYTES = 8 * 1024 * 1024
MAX_AUDIO_SIZE_BYTES = 20 * 1024 * 1024
ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".ogg", ".webm", ".mp4"}


def _save_upload(directory, prefix, image=False):
    file = request.files.get("file")
    if not file or not file.filename:
        raise ValueError("缺少檔案")
    ext = os.path.splitext(file.filename)[1].lower()
    allowed = ALLOWED_IMAGE_EXTS if image else ALLOWED_AUDIO_EXTS
    if ext not in allowed:
        raise ValueError("不支援的圖片格式" if image else "不支援的音訊格式")
    file.stream.seek(0, os.SEEK_END)
    size = file.stream.tell()
    file.stream.seek(0)
    maximum = MAX_IMAGE_SIZE_BYTES if image else MAX_AUDIO_SIZE_BYTES
    if size == 0 or size > maximum:
        raise ValueError("圖片請介於 1 byte 到 8MB" if image else "音訊請介於 1 byte 到 20MB")
    if image:
        try:
            Image.open(file.stream).verify()
        except (UnidentifiedImageError, OSError, ValueError):
            raise ValueError("無法讀取圖片，請選擇有效的 jpg/png/webp 圖片")
        finally:
            file.stream.seek(0)
    os.makedirs(directory, exist_ok=True)
    filename = f"{prefix}_{uuid.uuid4().hex[:8]}{ext}"
    file.save(os.path.join(directory, filename))
    return filename


@upload_bp.route("/api/upload/photo", methods=["POST"])
def upload_photo():
    elder_id = (request.form.get("elder_id") or "").strip()
    if not elder_id:
        return jsonify(error="缺少 elder_id"), 400
    with data_service.elder_lock(elder_id):
        if not data_service.get_elder(elder_id):
            return jsonify(error="找不到此長者"), 404
        try:
            filename = _save_upload(PHOTO_DIR, elder_id, image=True)
        except ValueError as error:
            return jsonify(error=str(error)), 400
        try:
            data_service.add_photo_to_elder(elder_id, filename)
        except Exception:
            os.remove(os.path.join(PHOTO_DIR, filename))
            raise
    return jsonify(filename=filename, path=f"/uploads/photos/{filename}", message="照片上傳成功"), 201


@upload_bp.route("/api/upload/photo/<filename>", methods=["DELETE"])
def delete_photo(filename):
    elder_id = (request.args.get("elder_id") or "").strip()
    if not elder_id:
        return jsonify(error="缺少 elder_id"), 400
    with data_service.elder_lock(elder_id):
        if not data_service.owns_photo(elder_id, filename):
            return jsonify(error="找不到此長者的照片"), 404
        media_urls = set()
        for message in data_service.get_chat_history(elder_id, filename):
            media_urls.update(message.get(field) for field in ("image_url", "audio_url", "video_url"))
        data_service.remove_photo_from_elder(elder_id, filename)
        media_urls.add(f"/uploads/photos/{filename}")
        for url in media_urls:
            path = data_service._resolve_upload_url_to_path(url)
            if path:
                try:
                    os.remove(path)
                except FileNotFoundError:
                    pass
    return jsonify(message="照片與相關聊天記憶已刪除")


@upload_bp.route("/api/upload/voice", methods=["POST"])
def upload_voice():
    try:
        filename = _save_upload(AUDIO_DIR, "voice")
    except ValueError as error:
        return jsonify(error=str(error)), 400
    filepath = os.path.join(AUDIO_DIR, filename)
    try:
        text = stt_service.transcribe_audio(filepath)
    except Exception as error:
        return jsonify(error=f"語音轉文字失敗：{error}"), 503
    finally:
        os.remove(filepath)
    return jsonify(text=text, message="語音轉文字成功")


def _upload_assistant_asset(directory, image):
    elder_id = (request.form.get("elder_id") or "").strip()
    if not elder_id:
        return jsonify(error="缺少 elder_id"), 400
    with data_service.elder_lock(elder_id):
        if not data_service.get_elder(elder_id):
            return jsonify(error="找不到此長者"), 404
        if request.form.get("consent_granted", "").lower() != "true":
            return jsonify(error="使用聲音或肖像前，請先取得素材本人的同意"), 400
        try:
            filename = _save_upload(directory, f"{elder_id}_assistant", image=image)
        except ValueError as error:
            return jsonify(error=str(error)), 400
    category = os.path.basename(directory)
    return jsonify(filename=filename, path=f"/uploads/{category}/{filename}", message="角色素材上傳成功"), 201


@upload_bp.route("/api/upload/assistant/avatar", methods=["POST"])
def upload_assistant_avatar():
    return _upload_assistant_asset(ASSISTANT_AVATAR_DIR, image=True)


@upload_bp.route("/api/upload/assistant/voice-sample", methods=["POST"])
def upload_assistant_voice_sample():
    return _upload_assistant_asset(ASSISTANT_VOICE_DIR, image=False)
