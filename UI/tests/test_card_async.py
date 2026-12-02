"""Тесты неблокирующей карточки и версионированного кэша (спека 068)."""
import io
import json
import urllib.error
from pathlib import Path
from unittest.mock import Mock

import pytest

from src.api_client import APIClient
from src.models import Worker

tk = pytest.importorskip("tkinter")


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Клиент с отдельным каталогом кэша."""
    api = APIClient("http://localhost:56755", token="")
    api._cache_dir = tmp_path / "cache"
    api._cache_dir.mkdir(parents=True, exist_ok=True)
    return api


class _Response(io.BytesIO):
    """Ответ urllib с заголовками."""

    def __init__(self, body: bytes, headers: dict):
        super().__init__(body)
        self.headers = headers
        self.status = 200


def _http_error(code, body=b'{"error":"err"}'):
    return urllib.error.HTTPError("http://localhost:56755/docs/1/passport.jpg",
                                   code, "err", {}, io.BytesIO(body))


class TestVersionedCache:
    def test_first_download_saves_file_and_meta(self, client, monkeypatch):
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["headers"] = dict(req.headers)
            return _Response(b"v1", {"ETag": '"tag-1"', "Last-Modified": "Wed, 02 Dec 2026 10:00:00 GMT"})

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

        path = client.download_file("1", "passport.jpg")

        assert path is not None
        assert path.read_bytes() == b"v1"
        meta = json.loads((path.with_name(path.name + ".meta.json")).read_text(encoding="utf-8"))
        assert meta["etag"] == '"tag-1"'
        assert meta["last_modified"].startswith("Wed")
        # Первый запрос — без условных заголовков
        assert "If-none-match" not in {k.lower() for k in captured["headers"]}

    def test_second_download_sends_conditional_headers(self, client, monkeypatch):
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append({k.lower(): v for k, v in req.headers.items()})
            if len(calls) == 1:
                return _Response(b"v1", {"ETag": '"tag-1"', "Last-Modified": "Wed, 02 Dec 2026 10:00:00 GMT"})
            raise _http_error(304)

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

        client.download_file("1", "passport.jpg")
        path = client.download_file("1", "passport.jpg")

        assert len(calls) == 2
        assert calls[1]["if-none-match"] == '"tag-1"'
        assert calls[1]["if-modified-since"].startswith("Wed")
        # Файл не перезаписан при 304
        assert path.read_bytes() == b"v1"

    def test_changed_file_replaces_cache(self, client, monkeypatch):
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(req)
            if len(calls) == 1:
                return _Response(b"old", {"ETag": '"tag-old"'})
            return _Response(b"new", {"ETag": '"tag-new"'})

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

        first = client.download_file("1", "passport.jpg")
        assert first.read_bytes() == b"old"

        second = client.download_file("1", "passport.jpg")
        assert second.read_bytes() == b"new"
        meta = json.loads((second.with_name(second.name + ".meta.json")).read_text(encoding="utf-8"))
        assert meta["etag"] == '"tag-new"'

    def test_404_drops_cache(self, client, monkeypatch):
        state = {"calls": 0}

        def fake_urlopen(req, timeout=None):
            state["calls"] += 1
            if state["calls"] == 1:
                return _Response(b"v1", {"ETag": '"tag-1"'})
            raise _http_error(404)

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

        path = client.download_file("1", "passport.jpg")
        assert path.exists()

        assert client.download_file("1", "passport.jpg") is None
        assert not path.exists()
        assert not path.with_name(path.name + ".meta.json").exists()

    def test_network_error_returns_cached_copy(self, client, monkeypatch):
        state = {"calls": 0}

        def fake_urlopen(req, timeout=None):
            state["calls"] += 1
            if state["calls"] == 1:
                return _Response(b"v1", {"ETag": '"tag-1"'})
            raise urllib.error.URLError("connection reset")

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

        client.download_file("1", "passport.jpg")
        path = client.download_file("1", "passport.jpg")

        assert path is not None
        assert path.read_bytes() == b"v1"

    def test_download_timeout_is_60_seconds(self, client, monkeypatch):
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["timeout"] = timeout
            return _Response(b"v1", {})

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        client.download_file("1", "passport.jpg")

        assert captured["timeout"] == 60.0


class TestFetchCard:
    def _app(self):
        from src.main import DBViewerApp

        app = DBViewerApp.__new__(DBViewerApp)
        app.api = Mock()
        app.config = Mock()
        app.config.image_extensions = [".jpg", ".png"]
        return app

    def test_fetch_card_collects_data_without_gui(self, tmp_path):
        app = self._app()
        fresh = Worker(id="1", name="Новое")
        app.api.get_worker.return_value = fresh
        app.api.get_meetings.return_value = [{"date": "01.12.2026", "note": "встреча"}]
        app.api.get_notes.return_value = [{"id": 1, "text": "комментарий"}]
        app.api.get_documents.return_value = {
            "passport": [{"filename": "passport.jpg", "created_at": "2026-12-01"}],
            "photo": [{"filename": "photo.jpg", "created_at": ""}],
        }
        doc_path = tmp_path / "passport.jpg"
        doc_path.write_bytes(b"file")
        app.api.download_file.side_effect = lambda worker_id, filename: (
            doc_path if filename == "passport.jpg" else None)

        card = app._fetch_card(Worker(id="1", name="Старое"))

        assert card["worker"] is fresh
        assert card["meetings"] == [{"date": "01.12.2026", "note": "встреча"}]
        assert card["notes"] == [{"id": 1, "text": "комментарий"}]
        assert card["files"]["passport.jpg"] == doc_path
        # Фото и HR-вложения не тянутся в card['files']
        assert "photo.jpg" not in card["files"]

    def test_fetch_card_survives_block_failure(self):
        app = self._app()
        app.api.get_worker.side_effect = RuntimeError("boom")
        app.api.get_meetings.side_effect = RuntimeError("boom")
        app.api.get_notes.side_effect = RuntimeError("boom")
        app.api.get_documents.side_effect = RuntimeError("boom")
        app.api.download_file.side_effect = RuntimeError("boom")

        worker = Worker(id="1", name="Старое")
        card = app._fetch_card(worker)

        assert card["worker"] is worker
        assert card["meetings"] == []
        assert card["notes"] == []
        assert card["documents"] == {}
        assert card["files"] == {}


class TestApplyCard:
    def _app(self):
        from src.main import DBViewerApp

        app = DBViewerApp.__new__(DBViewerApp)
        app.current_worker = Worker(id="1", name="Старое")
        app._card_token = 5
        app._display_worker_details = Mock()
        app._refresh_current_list = Mock()
        app.list_widget = Mock()
        return app

    def _card(self):
        return {"worker": Worker(id="1", name="Новое"), "meetings": [], "notes": [],
                "documents": {}, "files": {}, "photo_path": None}

    def test_stale_response_is_ignored(self):
        app = self._app()

        app._apply_card(self._card(), 4)  # токен устарел

        app._display_worker_details.assert_not_called()

    def test_current_response_is_displayed(self):
        app = self._app()
        card = self._card()

        app._apply_card(card, 5)

        app._display_worker_details.assert_called_once()
        assert app.current_worker is card["worker"]

    def test_card_of_another_worker_is_ignored(self):
        app = self._app()
        card = self._card()
        card["worker"] = Worker(id="2", name="Другой")

        app._apply_card(card, 5)

        app._display_worker_details.assert_not_called()


class TestPhotoWidgetPreloaded:
    def test_preloaded_path_does_not_hit_network(self, tk_root, monkeypatch):
        from src.widgets import PhotoWidget
        from src.services import DocumentService

        monkeypatch.setattr(DocumentService, "find_photo",
                            lambda self, worker_id: pytest.fail("сеть не должна использоваться"))

        widget = PhotoWidget(tk_root, "1", None, path=None, preloaded=True)
        labels = [w.cget("text") for w in widget.winfo_children()
                  if isinstance(w, tk.Label)]
        assert labels == ["Фото не найдено"]
