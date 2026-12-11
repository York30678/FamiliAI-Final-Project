"""Thread-safe JSON storage for FamiliAI profiles, photo chats and confirmed memories."""

import json
import os
import tempfile
import threading
import uuid
from datetime import datetime
from functools import wraps
from json import JSONDecodeError

PROJECT_ROOT = os.path.dirname(os.path.dirname(__file__))
DATA_DIR = os.environ.get("FAMILIAI_DATA_DIR", os.path.join(PROJECT_ROOT, "runtime", "data"))
UPLOAD_DIR = os.path.join(PROJECT_ROOT, "uploads")
ELDERS_FILE = os.path.join(DATA_DIR, "elders.json")
CHATS_FILE = os.path.join(DATA_DIR, "chats.json")
CHAT_MEMORIES_FILE = os.path.join(DATA_DIR, "chat_memories.json")
DEFAULT_ASSISTANT_NAME = "FamiliAI"
_LOCK = threading.RLock()
_ELDER_LOCKS = {}


def elder_lock(elder_id: str):
    """Serialize a profile's chat, updates and deletions, including external AI work."""
    with _LOCK:
        return _ELDER_LOCKS.setdefault(elder_id, threading.RLock())


def _locked(function):
    @wraps(function)
    def synchronized(*args, **kwargs):
        with _LOCK:
            return function(*args, **kwargs)
    return synchronized


def _read_json_list_file(path: str) -> list | None:
    try:
        with open(path, encoding="utf-8") as file:
            value = json.load(file)
    except (FileNotFoundError, JSONDecodeError):
        return None
    return value if isinstance(value, list) else None


@_locked
def _write(path: str, value: list, *, backup_current: bool = False):
    """Replace atomically, using current sanitized data as backup after removals."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump(value, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
        if backup_current or _read_json_list_file(path) is not None:
            # Publish a sanitized backup before the primary removal is committed.
            # Normal appends retain the previous valid file for recovery.
            backup_source = temporary if backup_current else path
            with open(backup_source, "rb") as source, open(temporary + ".bak", "wb") as backup:
                backup.write(source.read())
                backup.flush()
                os.fsync(backup.fileno())
            os.replace(temporary + ".bak", path + ".bak")
        os.replace(temporary, path)
    finally:
        for leftover in (temporary, temporary + ".bak"):
            if os.path.exists(leftover):
                os.remove(leftover)


@_locked
def _read(path: str) -> list:
    value = _read_json_list_file(path)
    if value is None:
        value = _read_json_list_file(path + ".bak")
        if value is None:
            value = []
        _write(path, value)
    return value


def load_elders() -> list[dict]:
    return _read(ELDERS_FILE)


def get_elder(elder_id: str) -> dict | None:
    return next((elder for elder in load_elders() if elder.get("id") == elder_id), None)


def _resolve_upload_url_to_path(url: str | None) -> str | None:
    if not isinstance(url, str):
        return None
    if url.startswith("uploads/"):
        url = "/" + url
    if not url.startswith("/uploads/"):
        return None
    root = os.path.realpath(UPLOAD_DIR)
    resolved = os.path.realpath(os.path.join(PROJECT_ROOT, url.lstrip("/")))
    if resolved.startswith(root + os.sep) and os.path.isfile(resolved):
        return resolved
    return None


def validate_assistant_asset(elder_id: str, url: str | None, category: str) -> str | None:
    """An assistant can only use an existing asset uploaded for the same profile."""
    if not url:
        return None
    if not isinstance(url, str):
        raise ValueError("素材網址格式錯誤")
    normalized = "/" + url.lstrip("/")
    prefix = f"/uploads/{category}/{elder_id}_"
    filename = os.path.basename(normalized)
    if not normalized.startswith(prefix) or normalized != f"/uploads/{category}/{filename}":
        raise ValueError("請選擇上傳給此長者的角色素材")
    if not _resolve_upload_url_to_path(normalized):
        raise ValueError("找不到角色素材，請重新上傳")
    return normalized


def get_assistant_config(elder_id: str) -> dict | None:
    elder = get_elder(elder_id)
    if not elder:
        return None
    config = elder.get("assistant_config") or {}
    if not isinstance(config, dict):
        config = {}
    consent = config.get("consent_granted") is True
    avatar = None
    voice = None
    if consent:
        try:
            avatar = validate_assistant_asset(elder_id, config.get("avatar_image"), "avatars")
        except ValueError:
            pass
        try:
            voice = validate_assistant_asset(elder_id, config.get("voice_sample_audio"), "voice_samples")
        except ValueError:
            pass
    return {
        "assistant_name": (config.get("assistant_name") or "").strip() or DEFAULT_ASSISTANT_NAME,
        "relationship": config.get("relationship") or "",
        "speaking_style": config.get("speaking_style") or "",
        "consent_granted": consent,
        "avatar_image": avatar,
        "voice_sample_audio": voice,
        "avatar_image_path": _resolve_upload_url_to_path(avatar),
        "voice_sample_audio_path": _resolve_upload_url_to_path(voice),
        "avatar_is_default": avatar is None,
        "voice_is_default": voice is None,
        "updated_at": config.get("updated_at"),
    }


@_locked
def update_assistant_config(elder_id: str, updates: dict) -> dict | None:
    elders = load_elders()
    for elder in elders:
        if elder.get("id") != elder_id:
            continue
        current = dict(elder.get("assistant_config") or {})
        consent = updates.get("consent_granted", current.get("consent_granted")) is True
        for field in ("assistant_name", "relationship", "speaking_style"):
            if field in updates:
                if not isinstance(updates[field], str):
                    raise ValueError(f"{field} 必須為文字")
                current[field] = updates[field].strip()
        for field, category in (("avatar_image", "avatars"), ("voice_sample_audio", "voice_samples")):
            if field in updates:
                if updates[field] and not consent:
                    raise ValueError("使用聲音或肖像前，請先取得素材本人的同意")
                current[field] = validate_assistant_asset(elder_id, updates[field], category)
        if "consent_granted" in updates and not isinstance(updates["consent_granted"], bool):
            raise ValueError("consent_granted 必須為布林值")
        current["consent_granted"] = consent
        current["updated_at"] = datetime.now().isoformat()
        elder["assistant_config"] = current
        elder["updated_at"] = current["updated_at"]
        elder.pop("init_media", None)
        _write(ELDERS_FILE, elders, backup_current=True)
        return get_assistant_config(elder_id)
    return None


def get_init_media(elder_id: str) -> dict | None:
    elder = get_elder(elder_id)
    return (elder or {}).get("init_media")


@_locked
def save_init_media(elder_id: str, greeting: str, audio_url: str | None, video_url: str | None) -> dict | None:
    elders = load_elders()
    for elder in elders:
        if elder.get("id") == elder_id:
            media = {"content": greeting, "audio_url": audio_url, "video_url": video_url,
                     "updated_at": datetime.now().isoformat()}
            elder["init_media"] = media
            _write(ELDERS_FILE, elders)
            return media
    return None


@_locked
def clear_init_media(elder_id: str) -> dict | None:
    elders = load_elders()
    for elder in elders:
        if elder.get("id") == elder_id:
            previous = elder.pop("init_media", None)
            _write(ELDERS_FILE, elders, backup_current=True)
            return previous
    return None


@_locked
def save_elder(elder: dict) -> dict:
    elders = load_elders()
    elder = dict(elder)
    elder.update(id=uuid.uuid4().hex[:8], created_at=datetime.now().isoformat())
    elder.setdefault("photos", [])
    elder.setdefault("era_keywords", [])
    elders.append(elder)
    _write(ELDERS_FILE, elders)
    return elder


@_locked
def update_elder(elder_id: str, updates: dict) -> dict | None:
    elders = load_elders()
    for elder in elders:
        if elder.get("id") == elder_id:
            for field in ("name", "birth_year", "background", "hobbies", "era_keywords"):
                if field in updates:
                    elder[field] = updates[field]
            elder["updated_at"] = datetime.now().isoformat()
            _write(ELDERS_FILE, elders)
            return elder
    return None


@_locked
def delete_elder(elder_id: str) -> dict | None:
    elders = load_elders()
    elder = next((record for record in elders if record.get("id") == elder_id), None)
    if not elder:
        return None
    deleted_counts = {
        "chats": clear_chat_history(elder_id), "chat_memories": clear_chat_memories(elder_id),
    }
    _write(ELDERS_FILE, [record for record in elders if record.get("id") != elder_id], backup_current=True)
    return {"elder": elder, "deleted_counts": deleted_counts}


def owns_photo(elder_id: str, filename: str) -> bool:
    elder = get_elder(elder_id)
    return bool(elder and any(photo.get("filename") == filename for photo in elder.get("photos", [])))


@_locked
def add_photo_to_elder(elder_id: str, photo_filename: str) -> dict | None:
    elders = load_elders()
    for elder in elders:
        if elder.get("id") == elder_id:
            if not any(photo.get("filename") == photo_filename for photo in elder.setdefault("photos", [])):
                elder["photos"].append({"filename": photo_filename, "uploaded_at": datetime.now().isoformat()})
                _write(ELDERS_FILE, elders)
            return elder
    return None


@_locked
def remove_photo_from_elder(elder_id: str, photo_filename: str) -> bool:
    elders = load_elders()
    for elder in elders:
        if elder.get("id") == elder_id:
            photos = elder.get("photos", [])
            if not any(photo.get("filename") == photo_filename for photo in photos):
                return False
            elder["photos"] = [photo for photo in photos if photo.get("filename") != photo_filename]
            clear_chat_history(elder_id, photo_filename)
            clear_chat_memories(elder_id, photo_filename)
            _write(ELDERS_FILE, elders, backup_current=True)
            return True
    return False


def load_chats() -> list[dict]:
    return _read(CHATS_FILE)


def get_chat_history(elder_id: str, photo_filename: str | None = None) -> list[dict]:
    chats = [chat for chat in load_chats() if chat.get("elder_id") == elder_id]
    if photo_filename is not None:
        chats = [chat for chat in chats if chat.get("photo_filename") == photo_filename]
    return chats


@_locked
def save_chat_message(elder_id: str, role: str, content: str, image_url: str | None = None,
                      audio_url: str | None = None, video_url: str | None = None,
                      photo_filename: str | None = None) -> dict:
    chats = load_chats()
    message = {"id": uuid.uuid4().hex[:8], "elder_id": elder_id, "role": role,
               "content": content, "timestamp": datetime.now().isoformat()}
    for field, value in (("image_url", image_url), ("audio_url", audio_url),
                         ("video_url", video_url), ("photo_filename", photo_filename)):
        if value:
            message[field] = value
    chats.append(message)
    _write(CHATS_FILE, chats)
    return message


@_locked
def update_chat_media(message_id: str, audio_url: str | None = None,
                      video_url: str | None = None) -> dict | None:
    """Attach generated media to an already saved text reply."""
    chats = load_chats()
    for message in chats:
        if message.get("id") == message_id:
            if audio_url:
                message["audio_url"] = audio_url
            if video_url:
                message["video_url"] = video_url
            _write(CHATS_FILE, chats)
            return message
    return None


@_locked
def clear_chat_history(elder_id: str, photo_filename: str | None = None) -> int:
    chats = load_chats()
    kept = [chat for chat in chats if not (chat.get("elder_id") == elder_id and
            (photo_filename is None or chat.get("photo_filename") == photo_filename))]
    _write(CHATS_FILE, kept, backup_current=True)
    return len(chats) - len(kept)


def load_chat_memories() -> list[dict]:
    return _read(CHAT_MEMORIES_FILE)


def list_chat_memory_history(elder_id: str, photo_filename: str | None = None) -> list[dict]:
    memories = [memory for memory in load_chat_memories() if memory.get("elder_id") == elder_id]
    if photo_filename is not None:
        memories = [memory for memory in memories if memory.get("photo_filename") == photo_filename]
    # turn_index is local to a photo. Timestamps also order snapshots across photos.
    return sorted(memories, key=lambda memory: memory.get("created_at", ""))


def get_latest_chat_memory(elder_id: str, photo_filename: str | None = None) -> dict | None:
    memories = list_chat_memory_history(elder_id, photo_filename)
    return memories[-1] if memories else None


@_locked
def save_chat_memory_snapshot(elder_id: str, snapshot: dict, photo_filename: str | None = None) -> dict:
    memories = load_chat_memories()
    previous = list_chat_memory_history(elder_id, photo_filename)
    record = dict(snapshot or {})
    record.update(id=uuid.uuid4().hex[:8], elder_id=elder_id,
                  turn_index=max((item.get("turn_index", 0) for item in previous), default=0) + 1,
                  created_at=datetime.now().isoformat())
    if photo_filename:
        record["photo_filename"] = photo_filename
    memories.append(record)
    _write(CHAT_MEMORIES_FILE, memories)
    return record


@_locked
def clear_chat_memories(elder_id: str, photo_filename: str | None = None) -> int:
    memories = load_chat_memories()
    kept = [memory for memory in memories if not (memory.get("elder_id") == elder_id and
            (photo_filename is None or memory.get("photo_filename") == photo_filename))]
    _write(CHAT_MEMORIES_FILE, kept, backup_current=True)
    return len(memories) - len(kept)
