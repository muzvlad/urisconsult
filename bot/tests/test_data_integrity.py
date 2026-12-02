"""Тесты целостности данных бота и API (спека 070).

Проверяются: валидация правок анкеты, атомарность операций «файл + БД»,
даты документов (created_at/updated_at) и сохранение файлов multi-file
документов.
"""
import asyncio
import io
import os
import sqlite3
import sys
from unittest.mock import AsyncMock, MagicMock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import api_server  # noqa: E402
from services import db  # noqa: E402
from handlers.registration import validate_edit_value  # noqa: E402

# Минимальная сигнатура JPEG: API проверяет содержимое файла по magic-байтам
JPEG_BYTES = b'\xff\xd8\xff\xe0\x00\x10JFIF\x00'


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    """Временная БД с подменёнными путями."""
    db_file = tmp_path / "test_users.db"
    users_dir = tmp_path / "Users"
    users_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(db, "DB_PATH", str(db_file))
    monkeypatch.setattr(db, "USERS_DIR", str(users_dir))
    asyncio.run(db.init_db())
    return str(db_file)


@pytest.fixture
def api_env(tmp_path, monkeypatch):
    """API с временной БД и временным каталогом документов."""
    db_file = tmp_path / "test_users.db"
    users_dir = tmp_path / "Users"
    users_dir.mkdir(parents=True, exist_ok=True)
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(db, "DB_PATH", str(db_file))
    monkeypatch.setattr(db, "USERS_DIR", str(users_dir))
    monkeypatch.setattr(api_server, "DOCS_DIR", str(docs_dir))
    monkeypatch.setattr(api_server, "_current_session",
                        lambda: {"role": "admin", "login": "test"})
    asyncio.run(db.init_db())

    client = api_server.app.test_client()
    headers = {}
    if api_server.API_TOKEN:
        headers["X-API-Token"] = api_server.API_TOKEN
    return client, headers, docs_dir


def _create_worker(worker_id="00001", **fields):
    data = {"id": worker_id, "name": "Иванов Иван", "telegram_id": 111,
            "telegram_username": "ivan"}
    data.update(fields)
    asyncio.run(db.save_worker(data))
    return data


# ─── Валидация правок анкеты (M1) ────────────────────────────────────

class TestValidateEditValue:
    def test_valid_category_is_accepted(self):
        ok, error = validate_edit_value("citizenship", "Патент")
        assert ok and error == ""

    def test_unknown_category_is_rejected(self):
        ok, error = validate_edit_value("citizenship", "Инопланетянин")
        assert not ok
        assert "Патент" in error

    def test_valid_gender_is_accepted(self):
        assert validate_edit_value("gender", "Мужской")[0]
        assert validate_edit_value("gender", "Женский")[0]

    def test_unknown_gender_is_rejected(self):
        ok, error = validate_edit_value("gender", "Муж")
        assert not ok
        assert "Мужской" in error

    def test_valid_date_is_accepted(self):
        assert validate_edit_value("date", "01.01.1990")[0]

    def test_invalid_date_is_rejected(self):
        ok, error = validate_edit_value("date", "1990-01-01")
        assert not ok
        assert "ДД.ММ.ГГГГ" in error

    def test_short_phone_is_rejected(self):
        ok, error = validate_edit_value("phone_main", "123")
        assert not ok
        assert "10 цифр" in error

    def test_empty_main_phone_is_rejected(self):
        assert not validate_edit_value("phone_main", "")[0]

    def test_valid_phone_is_accepted(self):
        assert validate_edit_value("phone_main", "+7 999 123-45-67")[0]

    def test_optional_phone_can_be_skipped(self):
        assert validate_edit_value("phone_additional", "")[0]
        assert validate_edit_value("phone_additional", "Не указан")[0]
        assert not validate_edit_value("phone_additional", "123")[0]

    def test_other_fields_have_no_restrictions(self):
        assert validate_edit_value("position", "Любая должность")[0]
        assert validate_edit_value("manager", "Петров П.П.")[0]


class TestProcessEditValue:
    """Правка поля в режиме редактирования анкеты."""

    def _message(self, text):
        message = MagicMock()
        message.text = text
        message.answer = AsyncMock()
        return message

    def _state(self, data):
        state = MagicMock()
        state.get_data = AsyncMock(return_value=data)
        state.update_data = AsyncMock()
        state.set_state = AsyncMock()
        state.clear = AsyncMock()
        return state

    def test_invalid_category_is_not_saved(self):
        from handlers.confirmation import process_edit_value

        message = self._message("Инопланетянин")
        state = self._state({"editing_field": "citizenship", "citizenship": "Патент"})

        asyncio.run(process_edit_value(message, state))

        state.update_data.assert_not_called()
        assert "❌" in message.answer.await_args.args[0]

    def test_invalid_gender_is_not_saved(self):
        from handlers.confirmation import process_edit_value

        message = self._message("Муж")
        state = self._state({"editing_field": "gender", "citizenship": "Патент"})

        asyncio.run(process_edit_value(message, state))

        state.update_data.assert_not_called()

    def test_invalid_date_is_not_saved(self):
        from handlers.confirmation import process_edit_value

        message = self._message("2026-01-01")
        state = self._state({"editing_field": "date", "citizenship": "Патент"})

        asyncio.run(process_edit_value(message, state))

        state.update_data.assert_not_called()

    def test_valid_value_is_saved(self):
        from handlers.confirmation import process_edit_value

        message = self._message("Россия")
        state = self._state({"editing_field": "citizenship", "citizenship": "Патент"})

        asyncio.run(process_edit_value(message, state))

        state.update_data.assert_awaited_once_with(citizenship="Россия")


class TestProcessFixValue:
    """Исправление отклонённой анкеты."""

    def _message(self, text):
        message = MagicMock()
        message.text = text
        message.answer = AsyncMock()
        return message

    def _state(self, data):
        state = MagicMock()
        state.get_data = AsyncMock(return_value=data)
        state.update_data = AsyncMock()
        state.set_state = AsyncMock()
        return state

    def test_invalid_gender_is_not_saved(self):
        from handlers.commands import process_fix_value

        message = self._message("Муж")
        state = self._state({"fix_current_field": "gender", "fix_reasons": [],
                             "fix_index": 0})

        asyncio.run(process_fix_value(message, state))

        state.update_data.assert_not_called()
        assert "❌" in message.answer.await_args.args[0]

    def test_invalid_phone_is_not_saved(self):
        from handlers.commands import process_fix_value

        message = self._message("123")
        state = self._state({"fix_current_field": "phone_main", "fix_reasons": [],
                             "fix_index": 0})

        asyncio.run(process_fix_value(message, state))

        state.update_data.assert_not_called()

    def test_valid_value_is_saved(self):
        from handlers.commands import process_fix_value

        message = self._message("01.01.1990")
        state = self._state({"fix_current_field": "date", "fix_reasons": [],
                             "fix_index": 0})

        asyncio.run(process_fix_value(message, state))

        state.update_data.assert_awaited_once_with(date="01.01.1990")


class TestConfirmationGuard:
    """Неизвестная категория не сохраняется частично (M1)."""

    def test_unknown_category_is_not_saved(self, api_env, monkeypatch):
        from handlers import confirmation

        client, headers, _ = api_env
        _create_worker(citizenship="Патент")

        callback = MagicMock()
        callback.data = "confirm"
        callback.from_user = MagicMock(id=111, username="ivan")
        callback.message = MagicMock()
        callback.message.edit_text = AsyncMock()

        state = MagicMock()
        state.get_data = AsyncMock(return_value={
            "id": "00001", "name": "Иванов Иван", "citizenship": "Инопланетянин",
            "temp_files": [],
        })
        state.clear = AsyncMock()

        asyncio.run(confirmation.process_confirmation(callback, state))

        text = callback.message.edit_text.await_args.args[0]
        assert "не сохранены" in text
        state.clear.assert_not_called()
        worker = asyncio.run(db.get_worker("00001"))
        assert worker["citizenship"] == "Патент"


# ─── Даты документов (M3) ───────────────────────────────────────────

class TestDocumentDates:
    def test_replace_keeps_created_at_and_updates_updated_at(self, temp_db):
        asyncio.run(db.save_worker({"id": "00001", "name": "Иван"}))
        asyncio.run(db.save_documents("00001", {"passport": "pas.jpg"}))
        before = (asyncio.run(db.get_worker_documents("00001")))["passport"][0]

        asyncio.run(db.replace_document("00001", "passport", "pas.jpg"))

        after = (asyncio.run(db.get_worker_documents("00001")))["passport"][0]
        assert after["created_at"] == before["created_at"]
        assert after["updated_at"] >= before["updated_at"]

    def test_add_document_sets_both_dates(self, temp_db):
        asyncio.run(db.save_worker({"id": "00001", "name": "Иван"}))
        assert asyncio.run(db.add_document("00001", "passport", "pas.jpg")) is True

        doc = (asyncio.run(db.get_worker_documents("00001")))["passport"][0]
        assert doc["created_at"]
        assert doc["updated_at"] == doc["created_at"]

    def test_reupload_keeps_first_upload_date(self, temp_db):
        asyncio.run(db.save_worker({"id": "00001", "name": "Иван"}))
        asyncio.run(db.save_documents("00001", {"passport": "pas.jpg"}))
        before = (asyncio.run(db.get_worker_documents("00001")))["passport"][0]

        asyncio.run(db.save_documents("00001", {"passport": "pas.jpg"}))

        after = (asyncio.run(db.get_worker_documents("00001")))["passport"][0]
        assert after["created_at"] == before["created_at"]

    def test_api_returns_both_dates(self, api_env):
        client, headers, _ = api_env
        _create_worker()
        asyncio.run(db.save_documents("00001", {"passport": "pas.jpg"}))

        docs = client.get("/api/workers/00001/documents", headers=headers).get_json()
        assert docs["passport"][0]["created_at"]
        assert docs["passport"][0]["updated_at"]


# ─── Multi-file документы (M4) ──────────────────────────────────────

class TestMultiFileDocuments:
    def test_other_files_of_multi_file_type_survive(self, temp_db):
        asyncio.run(db.save_worker({"id": "00001", "name": "Иван"}))
        asyncio.run(db.save_documents("00001",
                                      {"vnzh_work_book": ["trud.jpg", "trud_2.jpg"]}))

        # Перезалит только первый файл — второй не должен выпасть из БД
        asyncio.run(db.save_documents("00001", {"vnzh_work_book": ["trud.jpg"]}))

        docs = asyncio.run(db.get_worker_documents("00001"))
        assert sorted(d["filename"] for d in docs["vnzh_work_book"]) == [
            "trud.jpg", "trud_2.jpg"]

    def test_single_file_type_keeps_one_record(self, temp_db):
        asyncio.run(db.save_worker({"id": "00001", "name": "Иван"}))
        asyncio.run(db.save_documents("00001", {"photo": "photo_v1.jpg"}))
        asyncio.run(db.save_documents("00001", {"photo": "photo_v2.jpg"}))

        docs = asyncio.run(db.get_worker_documents("00001"))
        assert [d["filename"] for d in docs["photo"]] == ["photo_v2.jpg"]


# ─── Миграция v8 → v9 ────────────────────────────────────────────────

class TestMigrationV8ToV9:
    def test_column_added_and_dates_filled(self, tmp_path, monkeypatch):
        db_file = tmp_path / "old.db"
        conn = sqlite3.connect(db_file)
        conn.execute(
            "CREATE TABLE worker_documents (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "worker_id TEXT NOT NULL, doc_type TEXT NOT NULL, filename TEXT NOT NULL, "
            "created_at TEXT DEFAULT (datetime('now', '+3 hours')))"
        )
        conn.execute(
            "INSERT INTO worker_documents (worker_id, doc_type, filename, created_at) "
            "VALUES ('00001', 'passport', 'pas.jpg', '2026-01-01T10:00:00')"
        )
        conn.execute("PRAGMA user_version = 8")
        conn.commit()
        conn.close()

        monkeypatch.setattr(db, "DB_PATH", str(db_file))
        monkeypatch.setattr(db, "USERS_DIR", str(tmp_path / "Users"))
        asyncio.run(db.init_db())

        conn = sqlite3.connect(db_file)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(worker_documents)")}
        row = conn.execute(
            "SELECT created_at, updated_at FROM worker_documents").fetchone()
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        conn.close()

        assert "updated_at" in cols
        assert row[1] == row[0]
        assert version == 9


# ─── Атомарность операций «файл + БД» (M2) ──────────────────────────

class TestUploadAtomicity:
    def test_failed_registration_removes_file(self, api_env, monkeypatch):
        client, headers, docs_dir = api_env
        _create_worker()

        async def fail_add(*args, **kwargs):
            return False

        monkeypatch.setattr(api_server.db, "add_document", fail_add)

        resp = client.post("/api/workers/00001/documents", headers=headers, data={
            "doc_type": "passport",
            "file": (io.BytesIO(JPEG_BYTES), "upload.jpg"),
        }, content_type="multipart/form-data")

        assert resp.status_code == 500
        worker_dir = docs_dir / "00001"
        assert not list(worker_dir.glob("*.jpg")) if worker_dir.exists() else True

    def test_failed_replace_keeps_previous_file(self, api_env, monkeypatch):
        client, headers, docs_dir = api_env
        _create_worker()
        worker_dir = docs_dir / "00001"
        worker_dir.mkdir(parents=True, exist_ok=True)
        (worker_dir / "pas.jpg").write_bytes(b"old")
        asyncio.run(db.save_documents("00001", {"passport": "pas.jpg"}))

        async def fail_replace(*args, **kwargs):
            return False

        monkeypatch.setattr(api_server.db, "replace_document", fail_replace)

        resp = client.post("/api/workers/00001/documents", headers=headers, data={
            "doc_type": "passport",
            "old_filename": "pas.jpg",
            "file": (io.BytesIO(JPEG_BYTES), "upload.jpg"),
        }, content_type="multipart/form-data")

        assert resp.status_code == 404
        assert (worker_dir / "pas.jpg").read_bytes() == b"old"
        # Временный файл не остался в каталоге анкеты
        assert not list(worker_dir.glob(".upload_*"))


class TestDeleteWorkerAtomicity:
    def test_files_deleted_before_db(self, api_env, monkeypatch):
        client, headers, docs_dir = api_env
        _create_worker()
        worker_dir = docs_dir / "00001"
        worker_dir.mkdir(parents=True, exist_ok=True)
        (worker_dir / "pas.jpg").write_bytes(b"data")

        resp = client.delete("/api/workers/00001", headers=headers)

        assert resp.status_code == 200
        assert not worker_dir.exists()
        assert asyncio.run(db.get_worker("00001")) is None

    def test_failed_file_removal_keeps_worker(self, api_env, monkeypatch):
        client, headers, docs_dir = api_env
        _create_worker()
        worker_dir = docs_dir / "00001"
        worker_dir.mkdir(parents=True, exist_ok=True)
        (worker_dir / "pas.jpg").write_bytes(b"data")

        def fail_rmtree(*args, **kwargs):
            raise OSError("файл занят")

        monkeypatch.setattr(api_server.shutil, "rmtree", fail_rmtree)

        resp = client.delete("/api/workers/00001", headers=headers)

        assert resp.status_code == 500
        assert asyncio.run(db.get_worker("00001")) is not None
        assert worker_dir.exists()
