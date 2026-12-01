"""Тесты прав UI, восстановления сессии и HR-вложений (спека 062)."""
import pytest

from src.api_client import APIError
from src.auth_session import clear_session_token, restore_session, save_session_token
from src.permissions import can_edit, is_admin, role_actions, role_label
from src.services import hr_attachment_entries


class TestRoleActions:
    def test_specialist_read_only(self):
        actions = role_actions('specialist')
        assert actions['view'] and actions['download'] and actions['export']
        assert not can_edit('specialist')
        assert not is_admin('specialist')
        assert role_label('specialist') == 'Специалист'
        assert not actions['edit'] and not actions['hr_add'] and not actions['hr_delete']
        assert not actions['users']

    def test_manager_edits_but_not_users(self):
        actions = role_actions('manager')
        assert can_edit('manager')
        assert not is_admin('manager')
        assert role_label('manager') == 'Руководство'
        assert actions['edit'] and actions['hr_add'] and actions['hr_delete']
        assert not actions['users']

    def test_admin_edits_and_manages_users(self):
        actions = role_actions('admin')
        assert can_edit('admin')
        assert is_admin('admin')
        assert role_label('admin') == 'Админ'
        assert actions['edit'] and actions['users']


class FakeApi:
    """Заглушка API для проверки восстановления сессии."""

    def __init__(self, valid_token='saved'):
        self.session_token = ''
        self.valid_token = valid_token
        self.logged_in = []

    def me(self):
        if self.session_token == self.valid_token:
            return {'login': 'root', 'role': 'admin', 'expires_at': '2027-01-01T00:00:00'}
        raise APIError(401, 'Unauthorized')

    def login(self, login, password):
        self.logged_in.append((login, password))
        self.session_token = 'fresh'
        return {'login': login, 'role': 'specialist', 'session_token': 'fresh'}


class FakeDialog:
    """Диалог входа без Tk: сразу логинится заданными кредами."""

    def __init__(self, parent, api):
        self.api = api

    def show(self):
        return self.api.login('spec', 'pass12345')


class TestRestoreSession:
    def test_valid_token_is_reused(self, monkeypatch, tmp_path):
        monkeypatch.setattr('src.auth_session.session_path', lambda: tmp_path / 'session')
        save_session_token('saved')
        api = FakeApi()
        info = restore_session(api, dialog_class=FakeDialog)

        assert info['role'] == 'admin'
        assert api.session_token == 'saved'
        assert api.logged_in == []

    def test_expired_token_shows_login_and_saves_new_one(self, monkeypatch, tmp_path):
        monkeypatch.setattr('src.auth_session.session_path', lambda: tmp_path / 'session')
        save_session_token('expired')
        api = FakeApi()
        info = restore_session(api, dialog_class=FakeDialog)

        assert info['role'] == 'specialist'
        assert api.session_token == 'fresh'
        assert open(tmp_path / 'session', encoding='utf-8').read() == 'fresh'

    def test_no_token_shows_login(self, monkeypatch, tmp_path):
        monkeypatch.setattr('src.auth_session.session_path', lambda: tmp_path / 'session')
        api = FakeApi()
        info = restore_session(api, dialog_class=FakeDialog)

        assert info['role'] == 'specialist'
        clear_session_token()
        assert api.logged_in == [('spec', 'pass12345')]


class TestHrAttachmentEntries:
    LABELS = {
        'ui_labor_contract': 'Трудовой договор',
        'ui_notification': 'Уведомление',
    }

    def test_specialist_has_only_open_and_download(self):
        docs = {
            'ui_labor_contract': [{'filename': 'ui_contract.jpg'}],
            'ui_notification': [],
        }
        entries = hr_attachment_entries(docs, self.LABELS, editable=False)
        labels = [entry[0] for entry in entries]

        assert any('Открыть' in label and 'ui_contract.jpg' in label for label in labels)
        assert any('Скачать' in label and 'ui_contract.jpg' in label for label in labels)
        assert not any('Удалить' in label or 'Добавить' in label for label in labels)

    def test_manager_can_add_and_delete_specific_file(self):
        docs = {
            'ui_labor_contract': [
                {'filename': 'ui_contract.jpg'},
                {'filename': 'ui_contract_2.jpg'},
            ],
            'ui_notification': [],
        }
        entries = hr_attachment_entries(docs, self.LABELS, editable=True)
        actions = [(entry[1], entry[2]) for entry in entries]

        assert ('delete', 'ui_contract_2.jpg') in actions
        assert ('delete', 'ui_contract.jpg') in actions
        assert not any(value in ('ui_contract.jpg', 'ui_contract_2.jpg')
                       for action, value in actions if action == 'add')
        assert ('add', 'ui_notification') in actions
        assert ('add', 'ui_labor_contract') in actions

    def test_unknown_types_are_ignored(self):
        entries = hr_attachment_entries(
            {'passport': [{'filename': 'pas.jpg'}]}, self.LABELS, editable=False
        )
        assert entries == []


class FakeCanvas:
    """Записывает вызовы reportlab, не создавая PDF."""

    def __init__(self):
        self.lines = []

    def setFont(self, *_args):
        pass

    def drawString(self, x, y, text):
        self.lines.append(str(text))

    def drawImage(self, *_args, **_kwargs):
        pass


class TestMainGating:
    """Гейтинг мутаций в главном окне без создания Tk-виджетов."""

    def _app(self, role, monkeypatch):
        from src.main import DBViewerApp

        warnings = []
        monkeypatch.setattr('src.main.show_warning',
                            lambda *args, **kwargs: warnings.append(args))
        app = DBViewerApp.__new__(DBViewerApp)
        app.root = None
        app.actions = role_actions(role)
        return app, warnings

    def test_specialist_is_blocked(self, monkeypatch):
        app, warnings = self._app('specialist', monkeypatch)
        assert app._require_edit() is False
        assert len(warnings) == 1

    def test_manager_and_admin_are_allowed(self, monkeypatch):
        for role in ('manager', 'admin'):
            app, warnings = self._app(role, monkeypatch)
            assert app._require_edit() is True
            assert warnings == []


class TestPdfHrBlock:
    def test_hr_filenames_are_printed(self, sample_worker, monkeypatch):
        from src.services import PDFExportService

        api = FakePdfApi({
            'ui_labor_contract': [{'filename': 'ui_contract.jpg'}],
            'ui_notification': [{'filename': 'ui_notice.pdf'}],
        })
        monkeypatch.setattr('src.api_client.get_db_service', lambda: api)

        service = PDFExportService.__new__(PDFExportService)
        service.config = None
        service.paths = None
        service.doc_service = FakeDocService()
        service._font_name = 'Helvetica'
        service._font_registered = True

        canvas = FakeCanvas()
        service._draw_worker_card(canvas, sample_worker, 800, 595, 842)
        text = '\n'.join(canvas.lines)

        assert 'Документы HR (скрепка)' in text
        assert 'ui_contract.jpg' in text
        assert 'ui_notice.pdf' in text


class FakePdfApi:
    def __init__(self, documents):
        self.documents = documents

    def get_documents(self, worker_id):
        return self.documents

    def get_meetings(self, worker_id):
        return []


class FakeDocService:
    _doc_flows = {}

    def find_photo(self, worker_id):
        return None

    def get_document_label(self, key):
        return key
