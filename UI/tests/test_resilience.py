"""Тесты устойчивости UI к сетевым сбоям (спека 067)."""
import io
import urllib.error
from unittest.mock import Mock

import pytest

from src.api_client import APIClient, APIError
from src.models import Worker

tk = pytest.importorskip("tkinter")


@pytest.fixture(scope="module")
def tk_root():
    """Один Tk-корень на модуль: повторное создание Tk нестабильно."""
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tk недоступен")
    root.withdraw()
    yield root
    try:
        root.destroy()
    except tk.TclError:
        pass


@pytest.fixture
def client():
    return APIClient("http://localhost:56755", token="")


def _http_error(code, body=b'{"error":"err"}'):
    return urllib.error.HTTPError("http://localhost:56755/x", code, "err", {},
                                   io.BytesIO(body))


class TestUnauthorizedHandling:
    def test_401_calls_on_unauthorized(self, client, monkeypatch):
        calls = []
        client.on_unauthorized = calls.append

        def fake_urlopen(req, timeout=None):
            raise _http_error(401, b'{"error":"Unauthorized"}')

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

        with pytest.raises(APIError) as exc:
            client._get("/api/workers")
        assert exc.value.code == 401
        assert calls == [401]

    def test_403_calls_on_unauthorized(self, client, monkeypatch):
        calls = []
        client.on_unauthorized = calls.append

        def fake_urlopen(req, timeout=None):
            raise _http_error(403)

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

        with pytest.raises(APIError):
            client._put("/api/workers/1", {"name": "x"})
        assert calls == [403]

    def test_other_errors_do_not_call_callback(self, client, monkeypatch):
        calls = []
        client.on_unauthorized = calls.append

        def fake_urlopen(req, timeout=None):
            raise _http_error(404)

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

        with pytest.raises(APIError):
            client._get("/api/workers/404")
        assert calls == []

    def test_broken_callback_does_not_hide_original_error(self, client, monkeypatch):
        def bad_callback(code):
            raise RuntimeError("callback broken")

        client.on_unauthorized = bad_callback

        def fake_urlopen(req, timeout=None):
            raise _http_error(401)

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

        with pytest.raises(APIError) as exc:
            client._get("/api/workers")
        assert exc.value.code == 401


class TestRetries:
    def test_get_is_retried_once_on_network_error(self, client, monkeypatch):
        attempts = []

        def fake_urlopen(req, timeout=None):
            attempts.append(req.full_url)
            if len(attempts) == 1:
                raise urllib.error.URLError("connection reset")
            return io.BytesIO(b'{"ok": true}')

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        monkeypatch.setattr("src.api_client.time.sleep", lambda _seconds: None)

        assert client._get("/api/workers") == {"ok": True}
        assert len(attempts) == 2

    def test_get_gives_up_after_second_failure(self, client, monkeypatch):
        attempts = []

        def fake_urlopen(req, timeout=None):
            attempts.append(req.full_url)
            raise urllib.error.URLError("connection reset")

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        monkeypatch.setattr("src.api_client.time.sleep", lambda _seconds: None)

        with pytest.raises(ConnectionError):
            client._get("/api/workers")
        assert len(attempts) == 2

    def test_mutations_are_not_retried(self, client, monkeypatch):
        attempts = []

        def fake_urlopen(req, timeout=None):
            attempts.append((req.get_method(), req.full_url))
            raise urllib.error.URLError("connection reset")

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        monkeypatch.setattr("src.api_client.time.sleep", lambda _seconds: None)

        with pytest.raises(ConnectionError):
            client._put("/api/workers/1", {"name": "x"})
        with pytest.raises(ConnectionError):
            client._post("/api/workers/1/notes", {"text": "x"})
        with pytest.raises(ConnectionError):
            client._delete("/api/workers/1")
        assert len(attempts) == 3


class TestTimeout:
    def test_timeout_taken_from_config(self, client, monkeypatch):
        from src.config import get_config

        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["timeout"] = timeout
            return io.BytesIO(b"{}")

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        client._get("/api/workers")

        assert captured["timeout"] == get_config().db_timeout
        assert captured["timeout"] == 10.0

    def test_explicit_timeout_wins(self, client, monkeypatch):
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["timeout"] = timeout
            return io.BytesIO(b"{}")

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        client._open(_request(), timeout=60)

        assert captured["timeout"] == 60


def _request():
    import urllib.request
    return urllib.request.Request("http://localhost:56755/api/workers")


class TestDialogsKeepDataOnFailure:
    def test_edit_dialog_stays_open_when_save_fails(self, tk_root):
        from src.dialogs import EditDialog

        worker = Worker(id="1", name="Иванов Иван")
        received = []

        def on_save(values):
            received.append(values)
            return False

        dialog = EditDialog(tk_root, worker, on_save)
        dialog.entries["name"].delete(0, tk.END)
        dialog.entries["name"].insert(0, "Петров Пётр")
        dialog._save()

        assert received and received[0]["name"] == "Петров Пётр"
        assert dialog.dialog.winfo_exists()  # окно не закрыто
        assert worker.name == "Иванов Иван"  # модель не изменена

    def test_edit_dialog_closes_when_save_succeeds(self, tk_root):
        from src.dialogs import EditDialog

        worker = Worker(id="1", name="Иванов Иван")
        dialog = EditDialog(tk_root, worker, lambda values: True)
        dialog._save()

        assert not dialog.dialog.winfo_exists()

    def test_note_dialog_stays_open_when_save_fails(self, tk_root):
        from src.dialogs import NoteDialog

        worker = Worker(id="1", name="Иванов Иван")
        dialog = NoteDialog(tk_root, worker, lambda text: False)
        dialog.text.insert("1.0", "комментарий")
        dialog._save()

        assert dialog.dialog.winfo_exists()

    def test_legal_entity_dialog_stays_open_when_save_fails(self, tk_root):
        from src.dialogs import LegalEntityDialog

        worker = Worker(id="1", name="Иванов Иван")
        dialog = LegalEntityDialog(tk_root, worker, lambda value: False)
        dialog._save()

        assert dialog.dialog.winfo_exists()

    def test_meeting_dialog_double_click_calls_api_once(self, tk_root, monkeypatch):
        from src.dialogs import MeetingDialog

        api = Mock()
        api.add_meeting.return_value = 1
        monkeypatch.setattr("src.dialogs.get_api_client", lambda: api)

        dialog = MeetingDialog(tk_root, Worker(id="1", name="Иванов"), lambda: None)
        dialog.date_entry.delete(0, tk.END)
        dialog.date_entry.insert(0, "26.10.2026")
        dialog.time_entry.delete(0, tk.END)
        dialog.time_entry.insert(0, "09:30")

        dialog._saving = True  # имитируем уже выполняющийся запрос
        dialog._save()
        api.add_meeting.assert_not_called()

        dialog._saving = False
        dialog._save()
        assert api.add_meeting.call_count == 1


class TestSessionExpiry:
    def test_handle_unauthorized_sets_flag_and_stops_bell(self):
        from src.main import DBViewerApp

        app = Mock()
        app.session_expired = False
        app._bell_stop = Mock()
        app.root = Mock()

        DBViewerApp._handle_unauthorized(app, 401)

        assert app.session_expired is True
        app._bell_stop.set.assert_called_once()
        app.root.after.assert_called_once()

    def test_handle_unauthorized_is_idempotent(self):
        from src.main import DBViewerApp

        app = Mock()
        app.session_expired = True
        app._bell_stop = Mock()
        app.root = Mock()

        DBViewerApp._handle_unauthorized(app, 401)

        app.root.after.assert_not_called()

    def test_force_relogin_clears_session_and_quits(self, monkeypatch):
        from src.main import DBViewerApp

        cleared = []
        monkeypatch.setattr("src.main.clear_session_token", lambda: cleared.append(True))

        app = Mock()
        app.api = Mock()
        app.root = Mock()
        app.logout_requested = False

        DBViewerApp._force_relogin(app)

        assert cleared == [True]
        assert app.api.session_token == ''
        assert app.logout_requested is True
        app.root.quit.assert_called_once()


class TestMutationGuard:
    def test_second_mutation_is_blocked(self):
        from src.main import DBViewerApp

        app = Mock()
        app._mutation_busy = False

        with DBViewerApp._mutation(app) as first:
            assert first is True
            with DBViewerApp._mutation(app) as second:
                assert second is False
        assert app._mutation_busy is False

    def test_busy_flag_is_released_after_error(self):
        from src.main import DBViewerApp

        app = Mock()
        app._mutation_busy = False

        with pytest.raises(RuntimeError):
            with DBViewerApp._mutation(app):
                raise RuntimeError("boom")
        assert app._mutation_busy is False
