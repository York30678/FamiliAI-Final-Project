"""Family-assisted profile and familiar companion settings."""

import os

from flask import Blueprint, request, jsonify
from services import data_service

elder_bp = Blueprint("elders", __name__)
PROFILE_FIELDS = ("name", "birth_year", "background", "hobbies", "era_keywords")
ASSISTANT_FIELDS = ("assistant_name", "relationship", "speaking_style", "consent_granted",
                    "avatar_image", "voice_sample_audio")


def _safe_remove_upload_file(upload_url: str) -> bool:
    path = data_service._resolve_upload_url_to_path(upload_url)
    if not path:
        return False
    try:
        os.remove(path)
        return True
    except OSError:
        return False


def _assistant_response(config):
    return {key: value for key, value in config.items()
            if key not in {"avatar_image_path", "voice_sample_audio_path"}}


def _profile_updates(data, require_name=False):
    if not isinstance(data, dict):
        raise ValueError("請提供長者資料")
    if require_name or "name" in data:
        if not isinstance(data.get("name"), str) or not data["name"].strip():
            raise ValueError("姓名為必填")
    for field in ("background", "hobbies"):
        if field in data and not isinstance(data[field], str):
            raise ValueError(f"{field} 必須為文字")
    if "era_keywords" in data and (not isinstance(data["era_keywords"], list) or
            not all(isinstance(item, str) for item in data["era_keywords"])):
        raise ValueError("年代關鍵字必須為文字陣列")
    if data.get("birth_year") is not None and (not isinstance(data["birth_year"], int) or
            isinstance(data["birth_year"], bool)):
        raise ValueError("出生年必須為整數")
    updates = {field: data[field] for field in PROFILE_FIELDS if field in data}
    if "name" in updates:
        updates["name"] = updates["name"].strip()
    return updates


@elder_bp.route("/api/elders", methods=["POST"])
def create_elder():
    try:
        updates = _profile_updates(request.get_json(force=True), require_name=True)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    return jsonify(data_service.save_elder(updates)), 201


@elder_bp.route("/api/elders", methods=["GET"])
def list_elders():
    return jsonify(data_service.load_elders())


@elder_bp.route("/api/elders/<elder_id>", methods=["GET"])
def get_elder(elder_id):
    elder = data_service.get_elder(elder_id)
    if not elder:
        return jsonify(error="找不到此長者"), 404
    return jsonify(elder)


@elder_bp.route("/api/elders/<elder_id>", methods=["PUT"])
def update_elder(elder_id):
    try:
        updates = _profile_updates(request.get_json(force=True))
    except ValueError as error:
        return jsonify(error=str(error)), 400
    with data_service.elder_lock(elder_id):
        elder = data_service.update_elder(elder_id, updates)
    if not elder:
        return jsonify(error="找不到此長者"), 404
    return jsonify(elder)


@elder_bp.route("/api/elders/<elder_id>", methods=["DELETE"])
def delete_elder(elder_id):
    with data_service.elder_lock(elder_id):
        elder = data_service.get_elder(elder_id)
        if not elder:
            return jsonify(error="找不到此長者"), 404
        urls = {f"/uploads/photos/{photo['filename']}" for photo in elder.get("photos", [])}
        config = elder.get("assistant_config") or {}
        urls.update(config.get(field) for field in ("avatar_image", "voice_sample_audio"))
        media = elder.get("init_media") or {}
        urls.update(media.get(field) for field in ("audio_url", "video_url"))
        for message in data_service.get_chat_history(elder_id):
            urls.update(message.get(field) for field in ("image_url", "audio_url", "video_url"))
        deleted = data_service.delete_elder(elder_id)
        removed_files = sum(_safe_remove_upload_file(url) for url in urls if url)
    return jsonify(message="長者資料已刪除", elder_id=elder_id,
                   removed_files=removed_files, deleted_counts=deleted["deleted_counts"])


@elder_bp.route("/api/elders/<elder_id>/assistant", methods=["GET"])
def get_elder_assistant(elder_id):
    config = data_service.get_assistant_config(elder_id)
    if not config:
        return jsonify(error="找不到此長者"), 404
    return jsonify(_assistant_response(config))


@elder_bp.route("/api/elders/<elder_id>/assistant", methods=["PUT"])
def update_elder_assistant(elder_id):
    data = request.get_json(force=True) or {}
    if not isinstance(data, dict):
        return jsonify(error="請提供角色設定"), 400
    updates = {field: data[field] for field in ASSISTANT_FIELDS if field in data}
    if not updates:
        return jsonify(error="缺少可更新欄位"), 400
    try:
        with data_service.elder_lock(elder_id):
            config = data_service.update_assistant_config(elder_id, updates)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    if not config:
        return jsonify(error="找不到此長者"), 404
    return jsonify(_assistant_response(config))
