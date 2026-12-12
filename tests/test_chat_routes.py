"""Photo-chat regressions using model doubles, without external API calls."""

from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app import create_app
from routes import chat_routes, upload_routes
from services import data_service, gemini_service, tts_service


@pytest.fixture
def chat_system(monkeypatch, tmp_path):
    directory = tmp_path / "data"
    uploads = tmp_path / "uploads"
    photos = uploads / "photos"
    generated = uploads / "generated"
    photos.mkdir(parents=True)
    generated.mkdir()
    monkeypatch.setattr(data_service, "PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(data_service, "UPLOAD_DIR", str(uploads))
    monkeypatch.setattr(data_service, "DATA_DIR", str(directory))
    for attribute, filename in (("ELDERS_FILE", "elders.json"), ("CHATS_FILE", "chats.json"),
                                ("CHAT_MEMORIES_FILE", "chat_memories.json")):
        monkeypatch.setattr(data_service, attribute, str(directory / filename))
    monkeypatch.setattr(chat_routes, "UPLOAD_DIR", uploads)
    monkeypatch.setattr(chat_routes, "GENERATED_DIR", generated)
    monkeypatch.setattr(upload_routes, "PHOTO_DIR", str(photos))
    monkeypatch.setattr(gemini_service, "chat_with_elder", Mock(return_value="那天和誰一起去呢？"))
    monkeypatch.setattr(gemini_service, "generate_photo_opening", Mock(return_value="您想先聊哪個細節？"))
    monkeypatch.setattr(gemini_service, "summarize_memory_state", Mock(return_value={
        "facts": {}, "confirmed_details": [], "scene_hypothesis": {},
    }))
    monkeypatch.setattr(gemini_service, "generate_iterative_memory_image", Mock(return_value=(
        b"fake generated scene", {"operation": "edit", "scene_title": "海邊"},
    )))
    app = create_app()
    app.config.update(TESTING=True)
    elder = data_service.save_elder({"name": "測試長者"})
    for filename in ("beach.png", "home.png"):
        (photos / filename).write_bytes(b"fake original photo")
        data_service.add_photo_to_elder(elder["id"], filename)
    return SimpleNamespace(client=app.test_client(), elder_id=elder["id"],
                           photos=photos, generated=generated)


def _snapshot(elder_id, filename, person):
    return data_service.save_chat_memory_snapshot(elder_id, {
        "rolling_summary": f"{person}是長者的同學",
        "facts": {"people": [person]}, "confirmed_details": [f"{person}穿藍色"],
        "entities": [{"id": "person_1", "name": person, "type": "person"},
                     {"id": "event_1", "name": "郊遊", "type": "event"}],
        "relations": [{"source": "person_1", "target": "event_1", "relationship": "參加"}],
        "scene_hypothesis": {"scene_description": "兩位同學在海邊"},
    }, photo_filename=filename)


def test_confirmed_memory_is_available_when_selecting_another_photo(chat_system):
    system = chat_system
    _snapshot(system.elder_id, "beach.png", "阿雲")
    response = system.client.post("/api/chat/photo-opening", json={
        "elder_id": system.elder_id, "photo_filename": "home.png",
    })
    assert response.status_code == 200
    memory = gemini_service.generate_photo_opening.call_args.args[2]
    assert memory["facts"]["people"] == ["阿雲"]
    assert memory["confirmed_details"] == ["阿雲穿藍色"]


def test_deleting_one_photo_removes_its_memory_and_retains_other_photo(chat_system):
    system = chat_system
    _snapshot(system.elder_id, "beach.png", "阿雲")
    _snapshot(system.elder_id, "home.png", "阿珍")
    data_service.save_chat_message(system.elder_id, "user", "阿珍也一起去", photo_filename="home.png")
    response = system.client.delete(f"/api/upload/photo/home.png?elder_id={system.elder_id}")
    assert response.status_code == 200
    response = system.client.post("/api/chat", json={
        "elder_id": system.elder_id, "photo_filename": "beach.png", "message": "接著聊那天",
    })
    assert response.status_code == 200
    memory = gemini_service.chat_with_elder.call_args.kwargs["memory_state"]
    assert memory["facts"]["people"] == ["阿雲"]
    assert "阿珍" not in str(memory)
    assert data_service.get_chat_history(system.elder_id, "home.png") == []
    assert not (system.photos / "home.png").exists()


def test_scene_correction_edits_existing_scene_from_same_photo(chat_system, monkeypatch):
    system = chat_system
    for filename, photo in (("home_scene.png", "home.png"), ("beach_scene.png", "beach.png")):
        (system.generated / filename).write_bytes(b"prior scene")
        data_service.save_chat_message(system.elder_id, "assistant", "AI 示意圖",
                                      image_url=f"/uploads/generated/{filename}", photo_filename=photo)
    state = {"facts": {"people": ["阿雲"]}, "confirmed_details": ["我穿花上衣", "阿雲穿藍色"],
             "scene_hypothesis": {"scene_description": "兩位同學在海邊"}}
    monkeypatch.setattr(gemini_service, "summarize_memory_state", Mock(return_value=state))
    response = system.client.post("/api/chat", json={
        "elder_id": system.elder_id, "photo_filename": "home.png", "message": "我穿花上衣",
    })
    assert response.status_code == 200
    gemini_service.generate_iterative_memory_image.assert_not_called()
    response = system.client.post("/api/chat/image", json={
        "elder_id": system.elder_id, "photo_filename": "home.png",
        "correction": "我穿花上衣",
    })
    assert response.status_code == 200
    request = gemini_service.generate_iterative_memory_image.call_args.kwargs
    assert request["current_image_path"] == str(system.generated / "home_scene.png")
    assert request["correction"] == "我穿花上衣"
    url = response.get_json()["image_url"]
    assert (system.generated / Path(url).name).read_bytes() == b"fake generated scene"
    assert response.get_json()["operation"] == "edit"


@pytest.mark.parametrize("failed_step", ["memory", "image"])
def test_partial_memory_or_image_failure_keeps_conversation(chat_system, monkeypatch, failed_step):
    system = chat_system
    if failed_step == "memory":
        monkeypatch.setattr(gemini_service, "summarize_memory_state", Mock(side_effect=RuntimeError("test failure")))
    else:
        monkeypatch.setattr(gemini_service, "summarize_memory_state", Mock(return_value={
            "facts": {}, "confirmed_details": ["我穿花上衣"],
            "scene_hypothesis": {"scene_description": "海邊"},
        }))
        monkeypatch.setattr(gemini_service, "generate_iterative_memory_image", Mock(side_effect=RuntimeError("test failure")))
    response = system.client.post("/api/chat", json={
        "elder_id": system.elder_id, "photo_filename": "beach.png", "message": "我穿花上衣",
    })
    assert response.status_code == 200
    if failed_step == "memory":
        assert response.get_json()["warnings"]
    else:
        assert response.get_json()["warnings"] == []
        pending = system.client.post("/api/chat/image", json={
            "elder_id": system.elder_id, "photo_filename": "beach.png", "defer_image": True,
        }).get_json()
        assert pending["image_pending"] is True
        failed_image = system.client.post("/api/chat/image", json={
            "elder_id": system.elder_id, "photo_filename": "beach.png",
            "snapshot_id": pending["memory_snapshot"]["id"],
        })
        assert failed_image.status_code == 503
    history = data_service.get_chat_history(system.elder_id, "beach.png")
    assert [(entry["role"], entry["content"]) for entry in history] == [
        ("user", "我穿花上衣"), ("assistant", "那天和誰一起去呢？"),
    ]


def test_missing_and_unowned_photo_are_rejected_without_model_calls(chat_system):
    system = chat_system
    for photo in ("unknown.png", "../../private.png"):
        response = system.client.post("/api/chat", json={
            "elder_id": system.elder_id, "photo_filename": photo, "message": "聊聊",
        })
        assert response.status_code == 404
    response = system.client.post("/api/chat", json={"elder_id": system.elder_id, "message": "聊聊"})
    assert response.status_code == 400
    gemini_service.chat_with_elder.assert_not_called()


def test_non_object_json_is_rejected_with_client_error(chat_system):
    for payload in ([1], "profile", 12, True):
        response = chat_system.client.post("/api/chat", json=payload)
        assert response.status_code == 400


def test_aggregated_graph_disambiguates_photo_local_entity_ids(chat_system):
    system = chat_system
    _snapshot(system.elder_id, "beach.png", "阿雲")
    _snapshot(system.elder_id, "home.png", "阿珍")
    response = system.client.post("/api/chat", json={
        "elder_id": system.elder_id, "photo_filename": "home.png", "message": "接著聊",
    })
    assert response.status_code == 200
    memory = gemini_service.chat_with_elder.call_args.kwargs["memory_state"]
    identifiers = [entity["id"] for entity in memory["entities"]]
    assert len(set(identifiers)) == len(identifiers)
    for relation in memory["relations"]:
        assert relation["source"] in identifiers and relation["target"] in identifiers



def test_aggregated_graph_omits_dangling_relations(chat_system):
    system = chat_system
    data_service.save_chat_memory_snapshot(system.elder_id, {
        "facts": {}, "entities": [{"id": "person_1", "name": "阿雲", "type": "person"}],
        "relations": [{"source": "person_1", "target": "missing_event", "relationship": "參加"}],
    }, photo_filename="beach.png")
    response = system.client.post("/api/chat", json={
        "elder_id": system.elder_id, "photo_filename": "home.png", "message": "接著聊",
    })
    assert response.status_code == 200
    memory = gemini_service.chat_with_elder.call_args.kwargs["memory_state"]
    identifiers = {entity["id"] for entity in memory["entities"]}
    assert all(relation["source"] in identifiers and relation["target"] in identifiers
               for relation in memory["relations"])

def test_media_failure_preserves_model_reply(chat_system, monkeypatch):
    system = chat_system
    voice_folder = Path(data_service.UPLOAD_DIR) / "voice_samples"
    voice_folder.mkdir()
    sample = voice_folder / f"{system.elder_id}_assistant_sample.wav"
    sample.write_bytes(b"voice sample")
    data_service.update_assistant_config(system.elder_id, {
        "consent_granted": True, "voice_sample_audio": f"/uploads/voice_samples/{sample.name}",
    })
    monkeypatch.setattr(tts_service, "generate_voice", Mock(side_effect=RuntimeError("media unavailable")))
    response = system.client.post("/api/chat", json={
        "elder_id": system.elder_id, "photo_filename": "beach.png", "message": "聊聊",
    })
    assert response.status_code == 200
    history = data_service.get_chat_history(system.elder_id, "beach.png")
    assert [(entry["role"], entry["content"]) for entry in history] == [
        ("user", "聊聊"), ("assistant", "那天和誰一起去呢？"),
    ]


def test_retrying_failed_scene_edit_does_not_duplicate_user_correction(chat_system, monkeypatch):
    system = chat_system
    data_service.save_chat_message(system.elder_id, "assistant", "您想修改哪個細節？", photo_filename="beach.png")
    monkeypatch.setattr(gemini_service, "summarize_memory_state", Mock(side_effect=RuntimeError("temporary failure")))
    payload = {"elder_id": system.elder_id, "photo_filename": "beach.png", "correction": "我穿花上衣"}
    for _ in range(2):
        response = system.client.post("/api/chat/image", json=payload)
        assert response.status_code == 503
    history = data_service.get_chat_history(system.elder_id, "beach.png")
    assert [message["content"] for message in history if message["role"] == "user"] == ["我穿花上衣"]


def test_safari_mp4_recording_upload_is_accepted(chat_system, monkeypatch, tmp_path):
    import io
    from services import stt_service
    monkeypatch.setattr(upload_routes, "AUDIO_DIR", str(tmp_path / "audio"))
    transcribe = Mock(return_value="這是我和同學在海邊")
    monkeypatch.setattr(stt_service, "transcribe_audio", transcribe)
    response = chat_system.client.post("/api/upload/voice", data={
        "file": (io.BytesIO(b"mp4 recording"), "voice.mp4", "audio/mp4"),
    })
    assert response.status_code == 200
    assert response.get_json()["text"] == "這是我和同學在海邊"
    transcribe.assert_called_once()
    assert list((tmp_path / "audio").iterdir()) == []


def test_chat_does_not_start_scene_until_user_requests_it(chat_system, monkeypatch):
    system = chat_system
    monkeypatch.setattr(gemini_service, "summarize_memory_state", Mock(return_value={
        "confirmed_details": ["我穿花上衣"],
        "scene_hypothesis": {"scene_description": "兩位同學在海邊"},
    }))
    response = system.client.post("/api/chat", json={
        "elder_id": system.elder_id, "photo_filename": "beach.png",
        "message": "我穿花上衣", "defer_image": True,
    })
    result = response.get_json()
    assert response.status_code == 200 and "image_pending" not in result
    assert result["message"]["content"]
    gemini_service.generate_iterative_memory_image.assert_not_called()
    # The explicit scene action still renders the user's requested image.
    rendered = system.client.post("/api/chat/image", json={
        "elder_id": system.elder_id, "photo_filename": "beach.png",
        "snapshot_id": result["memory_snapshot"]["id"],
    })
    assert rendered.get_json()["status"] == "ready"
    assert rendered.get_json()["image_url"]


@pytest.mark.parametrize("change", ["new_turn", "delete_photo", "delete_profile", "clear_history"])
def test_inflight_scene_releases_profile_and_discards_stale_results(chat_system, monkeypatch, change):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    system = chat_system
    data_service.save_chat_message(system.elder_id, "user", "海邊", photo_filename="beach.png")
    snapshot = _snapshot(system.elder_id, "beach.png", "阿雲")
    started, release = Event(), Event()

    def render(*args, **kwargs):
        started.set()
        assert release.wait(5)
        return b"stale image", {"operation": "generate"}

    monkeypatch.setattr(gemini_service, "generate_iterative_memory_image", render)
    app = system.client.application

    def request_image():
        with app.test_client() as client:
            return client.post("/api/chat/image", json={
                "elder_id": system.elder_id, "photo_filename": "beach.png",
                "snapshot_id": snapshot["id"],
            })

    def change_state():
        with app.test_client() as client:
            if change == "new_turn":
                return client.post("/api/chat", json={
                    "elder_id": system.elder_id, "photo_filename": "beach.png",
                    "message": "再聊另一個細節", "defer_image": True,
                })
            if change == "delete_photo":
                return client.delete(f"/api/upload/photo/beach.png?elder_id={system.elder_id}")
            if change == "delete_profile":
                return client.delete(f"/api/elders/{system.elder_id}")
            return client.delete(f"/api/chat/history/{system.elder_id}?scope=all")

    with ThreadPoolExecutor(max_workers=2) as workers:
        image = workers.submit(request_image)
        try:
            assert started.wait(2)
            changed = workers.submit(change_state).result(timeout=2)
            assert changed.status_code == 200
        finally:
            release.set()
        result = image.result(timeout=2)
    assert result.get_json()["status"] == "superseded"
    assert list(system.generated.glob("scene_*.png")) == []


def test_full_media_response_and_deferred_scene_through_chat_api(chat_system, monkeypatch):
    from PIL import Image
    from services import video_service
    system = chat_system
    uploads = Path(data_service.UPLOAD_DIR)
    (uploads / "voice_samples").mkdir()
    (uploads / "avatars").mkdir()
    voice = uploads / "voice_samples" / f"{system.elder_id}_voice.wav"
    avatar = uploads / "avatars" / f"{system.elder_id}_portrait.png"
    voice.write_bytes(b"consented sample")
    Image.new("RGB", (16, 16), "white").save(avatar)
    data_service.update_assistant_config(system.elder_id, {
        "consent_granted": True,
        "voice_sample_audio": f"/uploads/voice_samples/{voice.name}",
        "avatar_image": f"/uploads/avatars/{avatar.name}",
    })
    monkeypatch.setattr(tts_service, "generate_voice", Mock(return_value="/uploads/generated/reply.wav"))
    monkeypatch.setattr(video_service, "generate_video", Mock(return_value="/uploads/generated/reply.mp4"))
    monkeypatch.setattr(gemini_service, "summarize_memory_state", Mock(return_value={
        "confirmed_details": ["花上衣"],
        "scene_hypothesis": {"scene_description": "海邊"},
    }))
    response = system.client.post("/api/chat", json={
        "elder_id": system.elder_id, "photo_filename": "beach.png",
        "message": "我穿花上衣", "defer_image": True,
    }).get_json()
    assert response["message"]["media_pending"] is True
    assert "image_pending" not in response
    assert response["warnings"] == []
    deadline = time.monotonic() + 3
    media_message = None
    while time.monotonic() < deadline:
        history = system.client.get(
            f"/api/chat/history/{system.elder_id}?photo_filename=beach.png",
        ).get_json()
        media_message = next(item for item in history if item["id"] == response["message"]["id"])
        if not media_message["media_pending"]:
            break
        time.sleep(0.01)
    assert media_message["audio_url"].endswith(".wav")
    assert media_message["video_url"].endswith(".mp4")
    image = system.client.post("/api/chat/image", json={
        "elder_id": system.elder_id, "photo_filename": "beach.png",
        "snapshot_id": response["memory_snapshot"]["id"],
    })
    assert image.status_code == 200
    assert image.get_json()["status"] == "ready"


def test_profile_delete_does_not_wait_for_photo_opening(chat_system, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    system = chat_system
    started, release = Event(), Event()

    def slow_opening(*args, **kwargs):
        started.set()
        assert release.wait(5)
        return "這是一張測試照片。"

    monkeypatch.setattr(gemini_service, "generate_photo_opening", slow_opening)
    app = system.client.application

    def open_photo():
        with app.test_client() as client:
            return client.post("/api/chat/photo-opening", json={
                "elder_id": system.elder_id, "photo_filename": "beach.png",
            })

    def delete_profile():
        with app.test_client() as client:
            return client.delete(f"/api/elders/{system.elder_id}")

    try:
        with ThreadPoolExecutor(max_workers=2) as workers:
            opening = workers.submit(open_photo)
            assert started.wait(2)
            deleted = workers.submit(delete_profile).result(timeout=2)
            assert deleted.status_code == 200
            release.set()
            assert opening.result(timeout=2).status_code == 404
    finally:
        release.set()
    assert data_service.get_elder(system.elder_id) is None
