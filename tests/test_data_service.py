"""Regressions for consent, photo-scoped deletion and concurrent JSON updates."""

import io
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from services import data_service as data


class ProfileStorageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        directory = root / "data"
        self.patcher = patch.multiple(
            data, PROJECT_ROOT=str(root), DATA_DIR=str(directory),
            UPLOAD_DIR=str(root / "uploads"), ELDERS_FILE=str(directory / "elders.json"),
            CHATS_FILE=str(directory / "chats.json"),
            CHAT_MEMORIES_FILE=str(directory / "chat_memories.json"),
        )
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.elder = data.save_elder({"name": "測試長者"})
        self.elder_id = self.elder["id"]

    def test_legacy_portrait_needs_explicit_consent(self):
        folder = Path(data.UPLOAD_DIR) / "avatars"
        folder.mkdir(parents=True)
        asset = folder / f"{self.elder_id}_assistant_test.png"
        asset.write_bytes(b"test image")
        url = f"/uploads/avatars/{asset.name}"
        legacy = data.load_elders()
        legacy[0]["assistant_config"] = {"avatar_image": url}
        data._write(data.ELDERS_FILE, legacy)
        self.assertIsNone(data.get_assistant_config(self.elder_id)["avatar_image_path"])
        consented = data.update_assistant_config(self.elder_id, {"consent_granted": True})
        self.assertEqual(consented["avatar_image_path"], str(asset.resolve()))
        revoked = data.update_assistant_config(self.elder_id, {"consent_granted": False})
        self.assertIsNone(revoked["avatar_image_path"])

    def test_assistant_asset_must_belong_to_profile(self):
        folder = Path(data.UPLOAD_DIR) / "avatars"
        folder.mkdir(parents=True)
        other = folder / "different_assistant_test.png"
        other.write_bytes(b"test image")
        with self.assertRaises(ValueError):
            data.update_assistant_config(self.elder_id, {
                "consent_granted": True, "avatar_image": f"/uploads/avatars/{other.name}",
            })
        self.assertIsNone(data._resolve_upload_url_to_path("/uploads/../data/elders.json"))

    def test_photo_deletion_removes_its_memory_only(self):
        for name in ("first.png", "second.png"):
            data.add_photo_to_elder(self.elder_id, name)
            data.save_chat_message(self.elder_id, "user", "往事", photo_filename=name)
            data.save_chat_memory_snapshot(self.elder_id, {"facts": {"place": name}}, name)
        self.assertTrue(data.remove_photo_from_elder(self.elder_id, "first.png"))
        self.assertEqual(data.get_chat_history(self.elder_id, "first.png"), [])
        self.assertIsNone(data.get_latest_chat_memory(self.elder_id, "first.png"))
        self.assertEqual(len(data.get_chat_history(self.elder_id, "second.png")), 1)

    def test_global_latest_memory_uses_time_not_photo_turn_count(self):
        data.save_chat_memory_snapshot(self.elder_id, {"facts": {"place": "old"}}, "first.png")
        data.save_chat_memory_snapshot(self.elder_id, {"facts": {"place": "old"}}, "first.png")
        data.save_chat_memory_snapshot(self.elder_id, {"facts": {"place": "new"}}, "second.png")
        self.assertEqual(data.get_latest_chat_memory(self.elder_id)["facts"]["place"], "new")

    def test_threaded_appends_are_preserved_and_file_is_valid(self):
        def append(index):
            data.save_chat_message(self.elder_id, "user", str(index))
        with ThreadPoolExecutor(max_workers=8) as workers:
            list(workers.map(append, range(40)))
        history = data.get_chat_history(self.elder_id)
        self.assertEqual(len(history), 40)
        self.assertEqual({item["content"] for item in history}, {str(i) for i in range(40)})

    def test_profile_routes_require_asset_consent_and_keep_other_photo_owned(self):
        from flask import Flask
        from PIL import Image
        from routes.elder_routes import elder_bp
        from routes import upload_routes
        app = Flask(__name__)
        app.register_blueprint(elder_bp)
        app.register_blueprint(upload_routes.upload_bp)
        client = app.test_client()
        folder = Path(data.UPLOAD_DIR)
        picture = io.BytesIO()
        Image.new("RGB", (8, 8), "white").save(picture, format="PNG")
        asset = picture.getvalue()
        with patch.object(upload_routes, "ASSISTANT_AVATAR_DIR", str(folder / "avatars")), \
                patch.object(upload_routes, "PHOTO_DIR", str(folder / "photos")):
            rejected = client.post("/api/upload/assistant/avatar", data={
                "elder_id": self.elder_id, "file": (io.BytesIO(asset), "portrait.png"),
            })
            self.assertEqual(rejected.status_code, 400)
            uploaded = client.post("/api/upload/assistant/avatar", data={
                "elder_id": self.elder_id, "consent_granted": "true",
                "file": (io.BytesIO(asset), "portrait.png"),
            })
            self.assertEqual(uploaded.status_code, 201)
            url = uploaded.get_json()["path"]
            no_consent = client.put(f"/api/elders/{self.elder_id}/assistant", json={"avatar_image": url})
            self.assertEqual(no_consent.status_code, 400)
            accepted = client.put(f"/api/elders/{self.elder_id}/assistant", json={
                "avatar_image": url, "consent_granted": True,
                "relationship": "孫子", "speaking_style": "慢慢說",
            })
            self.assertEqual(accepted.status_code, 200)
            self.assertEqual(accepted.get_json()["avatar_image"], url)
            self.assertNotIn("avatar_image_path", accepted.get_json())
            photo = client.post("/api/upload/photo", data={
                "elder_id": self.elder_id, "file": (io.BytesIO(asset), "photo.png"),
            }).get_json()["filename"]
            other = data.save_elder({"name": "另一位長者"})
            response = client.delete(f"/api/upload/photo/{photo}?elder_id={other['id']}")
            self.assertEqual(response.status_code, 404)
            self.assertTrue(data.owns_photo(self.elder_id, photo))

    def test_media_attaches_to_existing_reply_without_new_message(self):
        reply = data.save_chat_message(self.elder_id, "assistant", "先保存的回覆")
        updated = data.update_chat_media(reply["id"], audio_url="/uploads/generated/reply.wav")
        self.assertEqual(updated["id"], reply["id"])
        self.assertEqual(updated["content"], "先保存的回覆")
        self.assertEqual(updated["audio_url"], "/uploads/generated/reply.wav")
        self.assertEqual(len(data.get_chat_history(self.elder_id)), 1)
        self.assertIsNone(data.update_chat_media("missing", audio_url="/uploads/generated/missing.wav"))

    def test_deleted_profile_cannot_return_through_backup_recovery(self):
        remaining = data.save_elder({"name": "留下的長者"})
        for elder_id in (self.elder_id, remaining["id"]):
            data.save_chat_message(elder_id, "user", "私人往事")
            data.save_chat_memory_snapshot(elder_id, {"confirmed_details": ["往事"]}, "photo.png")
        data.delete_elder(self.elder_id)
        for path in (data.ELDERS_FILE, data.CHATS_FILE, data.CHAT_MEMORIES_FILE):
            self.assertNotIn(self.elder_id, Path(path + ".bak").read_text(encoding="utf-8"))
            Path(path).write_text("broken", encoding="utf-8")
        self.assertIsNone(data.get_elder(self.elder_id))
        self.assertEqual(data.get_chat_history(self.elder_id), [])
        self.assertEqual(data.list_chat_memory_history(self.elder_id), [])
        self.assertIsNotNone(data.get_elder(remaining["id"]))
        self.assertEqual(len(data.get_chat_history(remaining["id"])), 1)

    def test_deleted_photo_and_memory_stay_deleted_after_primary_corruption(self):
        data.add_photo_to_elder(self.elder_id, "forgotten.png")
        data.save_chat_message(self.elder_id, "user", "私人往事", photo_filename="forgotten.png")
        data.save_chat_memory_snapshot(self.elder_id, {"confirmed_details": ["往事"]}, "forgotten.png")
        data.remove_photo_from_elder(self.elder_id, "forgotten.png")
        for path in (data.ELDERS_FILE, data.CHATS_FILE, data.CHAT_MEMORIES_FILE):
            self.assertNotIn("forgotten.png", Path(path + ".bak").read_text(encoding="utf-8"))
            Path(path).write_text("broken", encoding="utf-8")
        self.assertFalse(data.owns_photo(self.elder_id, "forgotten.png"))
        self.assertEqual(data.get_chat_history(self.elder_id, "forgotten.png"), [])
        self.assertIsNone(data.get_latest_chat_memory(self.elder_id, "forgotten.png"))

    def test_revoked_consent_stays_revoked_after_primary_corruption(self):
        data.update_assistant_config(self.elder_id, {"consent_granted": True})
        data.save_init_media(self.elder_id, "舊聲音", "/uploads/generated/old.wav", None)
        data.update_assistant_config(self.elder_id, {"consent_granted": False})
        Path(data.ELDERS_FILE).write_text("broken", encoding="utf-8")
        self.assertFalse(data.get_assistant_config(self.elder_id)["consent_granted"])
        self.assertIsNone(data.get_init_media(self.elder_id))

    def test_invalid_primary_recovers_previous_valid_backup(self):
        data.save_chat_message(self.elder_id, "user", "first")
        data.save_chat_message(self.elder_id, "user", "second")
        Path(data.CHATS_FILE).write_text("broken", encoding="utf-8")
        self.assertEqual([message["content"] for message in data.load_chats()], ["first"])
        self.assertIsInstance(data._read_json_list_file(data.CHATS_FILE), list)


if __name__ == "__main__":
    unittest.main()
