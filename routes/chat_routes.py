"""FamiliAI photo conversations and iterative scene editing."""

import os
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from flask import Blueprint, current_app, g, jsonify, request
from services import data_service, gemini_service, tts_service, video_service

chat_bp = Blueprint("chat", __name__)
UPLOAD_DIR = Path(__file__).resolve().parents[1] / "uploads"
GENERATED_DIR = UPLOAD_DIR / "generated"
_MEDIA_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="familiai-media")
_MEDIA_STATE_LOCK = threading.Lock()
_PENDING_MEDIA = set()
_MEDIA_ERRORS = {}


@chat_bp.before_request
def validate_chat_request():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify(error="請傳送 JSON 物件"), 400
    elder_id = request.view_args.get("elder_id") or payload.get("elder_id")
    if not isinstance(elder_id, str) or not elder_id.strip():
        return jsonify(error="缺少 elder_id"), 400
    g.chat_lock = data_service.elder_lock(elder_id)
    g.chat_lock.acquire()
    g.elder = data_service.get_elder(elder_id)
    if not g.elder:
        return jsonify(error="找不到此長者"), 404
    filename = request.args.get("photo_filename") or payload.get("photo_filename")
    if filename:
        if not isinstance(filename, str) or not data_service.owns_photo(elder_id, filename):
            return jsonify(error="此照片不屬於這位長者"), 404
        g.photo_path = UPLOAD_DIR / "photos" / filename
        if request.method == "POST" and not g.photo_path.is_file():
            return jsonify(error="找不到指定照片，請重新上傳"), 404
    g.photo_filename = filename


@chat_bp.teardown_request
def unlock_chat_request(error):
    lock = g.pop("chat_lock", None)
    if lock is not None:
        lock.release()


def _call_without_profile_lock(function, *args, **kwargs):
    """Keep long model requests from blocking profile deletion or other actions."""
    lock = getattr(g, "chat_lock", None)
    if lock is None:
        return function(*args, **kwargs)
    lock.release()
    try:
        return function(*args, **kwargs)
    finally:
        lock.acquire()


def _profile_photo_exists(elder_id, filename=None):
    elder = data_service.get_elder(elder_id)
    return bool(elder and (filename is None or data_service.owns_photo(elder_id, filename)))


def _discard_generated_media(*urls):
    for url in urls:
        path = data_service._resolve_upload_url_to_path(url)
        if path:
            try:
                os.remove(path)
            except OSError:
                current_app.logger.exception("Could not remove stale generated media")


def _attach_reply_media(elder_id, message_id, filename, *, audio_url=None, video_url=None):
    with data_service.elder_lock(elder_id):
        if not _profile_photo_exists(elder_id, filename):
            return False
        history = data_service.get_chat_history(elder_id, photo_filename=filename)
        if not any(message.get("id") == message_id for message in history):
            return False
        return bool(data_service.update_chat_media(message_id, audio_url, video_url))


def _generate_reply_media(app, elder_id, message_id, filename, text):
    audio_url = video_url = None
    audio_attached = video_attached = False
    error_message = None
    with app.app_context():
        try:
            config = data_service.get_assistant_config(elder_id) or {}
            if not config.get("consent_granted") or not config.get("voice_sample_audio_path"):
                return
            audio_url = tts_service.generate_voice(
                text, speaker_sample_path=config["voice_sample_audio_path"],
            )
            if not audio_url:
                error_message = "熟悉聲音未產生，請檢查 IndexTTS2 環境與聲音樣本。"
                return
            if not _attach_reply_media(elder_id, message_id, filename, audio_url=audio_url):
                _discard_generated_media(audio_url)
                audio_url = None
                return
            audio_attached = True

            if config.get("avatar_image_path"):
                try:
                    video_url = video_service.generate_video(
                        audio_url, avatar_image_path=config["avatar_image_path"],
                    )
                except Exception:
                    app.logger.exception("Companion portrait video generation failed")
                if video_url:
                    if not _attach_reply_media(elder_id, message_id, filename, video_url=video_url):
                        _discard_generated_media(video_url)
                        video_url = None
                        return
                    video_attached = True
                else:
                    error_message = "說話肖像影片未產生；語音仍可播放。"
        except Exception:
            error_message = (
                "說話肖像影片未能產生；語音仍可播放。"
                if audio_attached else "熟悉聲音未能產生；文字回覆已保留。"
            )
            app.logger.exception("Companion media generation failed")
        finally:
            if audio_url and not audio_attached:
                _discard_generated_media(audio_url)
            if video_url and not video_attached:
                _discard_generated_media(video_url)
            with _MEDIA_STATE_LOCK:
                _PENDING_MEDIA.discard(message_id)
                if error_message:
                    _MEDIA_ERRORS[message_id] = error_message


def _queue_reply_media(elder_id, message_id, filename, text, enabled=True):
    if not enabled:
        return False
    config = data_service.get_assistant_config(elder_id) or {}
    if not config.get("consent_granted") or not config.get("voice_sample_audio_path"):
        return False
    with _MEDIA_STATE_LOCK:
        _PENDING_MEDIA.add(message_id)
        _MEDIA_ERRORS.pop(message_id, None)
    app = current_app._get_current_object()
    try:
        _MEDIA_EXECUTOR.submit(_generate_reply_media, app, elder_id, message_id, filename, text)
    except Exception:
        with _MEDIA_STATE_LOCK:
            _PENDING_MEDIA.discard(message_id)
        current_app.logger.exception("Could not queue companion media")
        return False
    return True


def _with_media_state(messages):
    with _MEDIA_STATE_LOCK:
        for message in messages:
            message_id = message.get("id")
            message["media_pending"] = message_id in _PENDING_MEDIA
            if message_id in _MEDIA_ERRORS:
                message["media_warning"] = _MEDIA_ERRORS[message_id]
    return messages


def _memory_context(elder_id):
    """Use latest memory per photo, so deleting a photo removes its recall."""
    latest = {}
    for snapshot in data_service.list_chat_memory_history(elder_id):
        latest[snapshot.get("photo_filename")] = snapshot
    result = {"facts": {}, "confirmed_details": [], "entities": [], "relations": [],
              "pending_conflicts": [], "open_questions": []}
    summaries = []
    for filename, state in latest.items():
        summaries.append(f"照片 {filename}：" + state.get("rolling_summary", ""))
        for key in ("confirmed_details", "pending_conflicts", "open_questions"):
            for value in state.get(key, []):
                if value not in result[key]:
                    result[key].append(value)
        for entity in state.get("entities", []):
            result["entities"].append({
                **entity, "id": f"{filename}:{entity.get('id', '')}", "photo_filename": filename,
            })
        entity_ids = {entity.get("id") for entity in state.get("entities", []) if entity.get("id")}
        for relation in state.get("relations", []):
            if relation.get("source") not in entity_ids or relation.get("target") not in entity_ids:
                continue
            result["relations"].append({
                **relation, "source": f"{filename}:{relation.get('source', '')}",
                "target": f"{filename}:{relation.get('target', '')}", "photo_filename": filename,
            })
        for key, values in state.get("facts", {}).items():
            target = result["facts"].setdefault(key, [])
            for value in values:
                if value not in target:
                    target.append(value)
    result["rolling_summary"] = "\n".join(summaries)
    return result


def _update_memory(elder, filename):
    history = data_service.get_chat_history(elder["id"], photo_filename=filename)
    previous = data_service.get_latest_chat_memory(elder["id"], photo_filename=filename)
    source_message_id = _last_conversation_id(history)
    summarized = _call_without_profile_lock(
        gemini_service.summarize_memory_state, elder, history, previous,
    )
    if not _profile_photo_exists(elder["id"], filename):
        return None
    current_history = data_service.get_chat_history(elder["id"], photo_filename=filename)
    if _last_conversation_id(current_history) != source_message_id:
        return None
    fields = ("rolling_summary", "facts", "confirmed_details", "pending_conflicts",
              "entities", "relations", "open_questions", "scene_hypothesis", "confidence")
    state = {key: summarized[key] for key in fields if key in summarized}
    state["source_message_id"] = source_message_id
    state["delta"] = gemini_service.diff_memory_state(previous, state)
    return data_service.save_chat_memory_snapshot(elder["id"], state, photo_filename=filename)


def _last_conversation_id(history):
    for message in reversed(history):
        is_scene = message.get("role") == "assistant" and message.get("image_url", "").startswith("/uploads/generated/")
        if not is_scene:
            return message["id"]
    return None


def _latest_scene(elder_id, filename):
    history = data_service.get_chat_history(elder_id, photo_filename=filename)
    for message in reversed(history):
        url = message.get("image_url", "")
        if message.get("role") == "assistant" and url.startswith("/uploads/generated/"):
            path = GENERATED_DIR / Path(url).name
            if path.is_file():
                return str(path)
    return None


def _media(elder_id, text, enabled=True):
    config = data_service.get_assistant_config(elder_id)
    if not enabled or not config.get("consent_granted"):
        return None, None
    audio, video = None, None
    try:
        if config.get("voice_sample_audio_path"):
            audio = tts_service.generate_voice(text, speaker_sample_path=config["voice_sample_audio_path"])
        if audio and config.get("avatar_image_path"):
            video = video_service.generate_video(audio, avatar_image_path=config["avatar_image_path"])
    except Exception:
        current_app.logger.exception("Companion media generation failed, preserving text response")
    return audio, video


def _save_reply(elder_id, text, filename=None, image_url=None, enabled=True):
    message = data_service.save_chat_message(
        elder_id, "assistant", text, image_url=image_url, photo_filename=filename,
    )
    if _queue_reply_media(elder_id, message["id"], filename, text, enabled):
        message = {**message, "media_pending": True}
    return message


def _ai_error(error, operation):
    if isinstance(error, ValueError):
        return f"{operation}的描述或修改位置無法確認，請再說明想修改的部分。"
    if getattr(error, "code", None) == 429:
        return f"{operation}的模型配額不足（429），請在 Google AI Studio 檢查配額與計費設定。"
    if getattr(error, "code", None) == 404:
        return f"{operation}的模型目前無法存取（404），請檢查模型名稱與帳號權限。"
    return f"{operation}暫時失敗，請檢查模型設定與網路後重試。"


def _save_scene(elder_id, filename, image_data, info):
    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    name = f"scene_{uuid.uuid4().hex}.png"
    (GENERATED_DIR / name).write_bytes(image_data)
    url = f"/uploads/generated/{name}"
    message = data_service.save_chat_message(
        elder_id, "assistant", "這是依您描述繪製的 AI 示意圖。您可以說說想改哪個細節。",
        image_url=url, photo_filename=filename,
    )
    return {"image_url": url, "scene_info": info, "image_message": message,
            "operation": info.get("operation")}


def _draw_scene(elder_id, filename, snapshot, correction=None):
    image_data, info = gemini_service.generate_iterative_memory_image(
        snapshot, snapshot.get("delta"), current_image_path=_latest_scene(elder_id, filename),
        correction=correction,
    )
    return _save_scene(elder_id, filename, image_data, info)


def _deferred_scene(elder_id, filename, snapshot, correction=None):
    """Release the profile during inference, then commit only a current result."""
    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    history = data_service.get_chat_history(elder_id, photo_filename=filename)
    source_message_id = _last_conversation_id(history)
    if snapshot.get("source_message_id", source_message_id) != source_message_id:
        return {"status": "superseded"}
    current_scene = _latest_scene(elder_id, filename)
    scene_copy = None
    if current_scene:
        with tempfile.NamedTemporaryFile(dir=GENERATED_DIR, suffix=".png", delete=False) as copied:
            copied.write(Path(current_scene).read_bytes())
            scene_copy = copied.name
    g.chat_lock.release()
    try:
        image_data, info = gemini_service.generate_iterative_memory_image(
            snapshot, snapshot.get("delta"), current_image_path=scene_copy, correction=correction,
        )
    finally:
        try:
            if scene_copy:
                Path(scene_copy).unlink(missing_ok=True)
        finally:
            g.chat_lock.acquire()
    latest = data_service.get_latest_chat_memory(elder_id, photo_filename=filename)
    current_history = data_service.get_chat_history(elder_id, photo_filename=filename)
    valid = (
        data_service.get_elder(elder_id)
        and data_service.owns_photo(elder_id, filename)
        and latest and latest["id"] == snapshot["id"]
        and _last_conversation_id(current_history) == source_message_id
    )
    if not valid:
        return {"status": "superseded"}
    return {"status": "ready", **_save_scene(elder_id, filename, image_data, info)}


@chat_bp.route("/api/chat/init", methods=["POST"])
def init_chat():
    payload = request.get_json(silent=True) or {}
    config = data_service.get_assistant_config(g.elder["id"])
    greeting = (
        f"{g.elder['name']}您好，我是 AI 陪伴者{config['assistant_name']}。"
        "請在右邊的相簿，選一張您想聊的照片。"
    )
    audio, video = _media(g.elder["id"], greeting, enabled=payload.get("tts_enabled", True))
    return jsonify(message={"role": "assistant", "content": greeting,
                            "audio_url": audio, "video_url": video})


@chat_bp.route("/api/chat/photo-opening", methods=["POST"])
def photo_opening():
    if not g.photo_filename:
        return jsonify(error="請先選擇照片"), 400
    # Revisiting a photo resumes its existing conversation without another model call.
    history = data_service.get_chat_history(g.elder["id"], photo_filename=g.photo_filename)
    if history:
        return jsonify(message=_with_media_state([history[-1]])[0], resumed=True)
    try:
        elder_id, filename = g.elder["id"], g.photo_filename
        memory = _memory_context(elder_id)
        reply = _call_without_profile_lock(
            gemini_service.generate_photo_opening, g.elder, str(g.photo_path), memory,
        )
    except Exception:
        current_app.logger.exception("Photo conversation could not start")
        return jsonify(error="AI 開場失敗，請檢查金鑰、模型設定或網路後重試。"), 503
    if not _profile_photo_exists(elder_id, filename):
        return jsonify(error="此長者或照片已刪除，AI 開場結果已略過。"), 404
    history = data_service.get_chat_history(elder_id, photo_filename=filename)
    if history:
        return jsonify(message=_with_media_state([history[-1]])[0], resumed=True)
    message = _save_reply(
        elder_id, reply, filename, image_url=f"/uploads/photos/{filename}",
        enabled=(request.get_json(silent=True) or {}).get("tts_enabled", True),
    )
    return jsonify(message=message)


@chat_bp.route("/api/chat", methods=["POST"])
def chat():
    payload = request.get_json()
    text = payload.get("message")
    if not g.photo_filename:
        return jsonify(error="請先選擇照片"), 400
    if not isinstance(text, str) or not text.strip():
        return jsonify(error="請輸入或說出想聊的內容"), 400
    text = text.strip()
    elder_id, filename = g.elder["id"], g.photo_filename
    history = data_service.get_chat_history(elder_id, photo_filename=filename)
    source_message_id = _last_conversation_id(history)
    memory_state = _memory_context(elder_id)
    try:
        reply = _call_without_profile_lock(
            gemini_service.chat_with_elder,
            g.elder, history, text, str(g.photo_path), memory_state=memory_state,
        )
    except Exception:
        current_app.logger.exception("Chat model request failed")
        return jsonify(error="AI 回覆失敗，請檢查金鑰、模型設定或網路後重試。"), 503
    if not _profile_photo_exists(elder_id, filename):
        return jsonify(error="此長者或照片已刪除，AI 回覆已略過。"), 404
    current_history = data_service.get_chat_history(elder_id, photo_filename=filename)
    if _last_conversation_id(current_history) != source_message_id:
        return jsonify(error="這張照片的對話已更新，請再送出一次。"), 409
    data_service.save_chat_message(elder_id, "user", text, photo_filename=filename)
    message = _save_reply(elder_id, reply, filename, enabled=payload.get("tts_enabled", True))
    warnings = []
    config = data_service.get_assistant_config(elder_id)
    if payload.get("tts_enabled", True) and config.get("voice_sample_audio_path") and not message.get("media_pending"):
        if not message.get("audio_url"):
            warnings.append("熟悉聲音未產生，請檢查 IndexTTS2 環境與聲音樣本。")
        if config.get("avatar_image_path") and not message.get("video_url"):
            warnings.append("說話肖像未產生，請檢查 SadTalker 環境；回覆文字已保留。")
    result = {"reply": reply, "message": message, "warnings": warnings}
    try:
        snapshot = _update_memory(g.elder, filename)
        if not _profile_photo_exists(elder_id, filename):
            return jsonify(error="此長者或照片已刪除，記憶更新已略過。"), 404
        if snapshot is None:
            result["warnings"].append("對話已儲存；因內容同時更新，本次記憶整理已略過。")
            return jsonify(result)
        result["memory_snapshot"] = snapshot
    except Exception:
        current_app.logger.exception("Memory update failed")
        result["warnings"].append("對話已儲存，這次的記憶整理失敗，下次對話會再整理。")
        return jsonify(result)
    return jsonify(result)


@chat_bp.route("/api/chat/image", methods=["POST"])
def generate_image():
    if not g.photo_filename:
        return jsonify(error="請先選擇照片"), 400
    payload = request.get_json()
    correction = payload.get("correction")
    if correction and not isinstance(correction, str):
        return jsonify(error="修正內容需為文字"), 400
    elder_id, filename = g.elder["id"], g.photo_filename
    requested_snapshot = payload.get("snapshot_id")
    if requested_snapshot:
        if correction:
            return jsonify(error="請先送出聊天修正，再更新場景。"), 400
        snapshot = data_service.get_latest_chat_memory(elder_id, photo_filename=filename)
        if not snapshot or snapshot["id"] != requested_snapshot:
            return jsonify(status="superseded")
        try:
            return jsonify(_deferred_scene(elder_id, filename, snapshot))
        except Exception as error:
            current_app.logger.exception("Deferred scene update failed")
            return jsonify(error=_ai_error(error, "場景更新") + "對話已儲存。"), 503
    history = data_service.get_chat_history(elder_id, photo_filename=filename)
    if not history:
        return jsonify(error="請先聊聊照片中的人物、地點或活動"), 400
    last_message = history[-1]
    repeated_correction = last_message.get("role") == "user" and last_message.get("content") == correction
    if correction and not repeated_correction:
        data_service.save_chat_message(elder_id, "user", correction, photo_filename=filename)
    try:
        snapshot = _update_memory(g.elder, filename)
        if snapshot is None:
            return jsonify(status="superseded")
        if not snapshot.get("confirmed_details"):
            return jsonify(error="請先說說您確認的畫面細節"), 400
        if payload.get("defer_image") is True:
            return jsonify(image_pending=True, memory_snapshot=snapshot)
        result = _draw_scene(elder_id, filename, snapshot, correction)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    except Exception as error:
        current_app.logger.exception("Manual scene generation failed")
        return jsonify(error=_ai_error(error, "場景更新") + "您的對話已儲存。"), 503
    result["message"] = result["image_message"]
    return jsonify(result)


@chat_bp.route("/api/chat/history/<elder_id>", methods=["GET"])
def get_history(elder_id):
    if not g.photo_filename:
        return jsonify(error="缺少 photo_filename"), 400
    return jsonify(_with_media_state(
        data_service.get_chat_history(elder_id, photo_filename=g.photo_filename),
    ))


@chat_bp.route("/api/chat/history/<elder_id>", methods=["DELETE"])
def clear_history(elder_id):
    scope = request.args.get("scope", "photo" if g.photo_filename else "all")
    if scope not in ("all", "photo") or (scope == "photo" and not g.photo_filename):
        return jsonify(error="請指定 all 或照片 photo 刪除範圍"), 400
    filename = g.photo_filename if scope == "photo" else None
    history = data_service.get_chat_history(elder_id, photo_filename=filename)
    count = data_service.clear_chat_history(elder_id, photo_filename=filename)
    memories = data_service.clear_chat_memories(elder_id, photo_filename=filename)
    for message in history:
        for field in ("image_url", "audio_url", "video_url"):
            url = message.get(field, "")
            if url.startswith("/uploads/generated/"):
                (GENERATED_DIR / Path(url).name).unlink(missing_ok=True)
    data_service.clear_init_media(elder_id)
    return jsonify(message="已刪除對話與相關記憶", count=count, memory_count=memories, scope=scope)
