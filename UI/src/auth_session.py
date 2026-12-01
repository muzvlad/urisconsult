"""
Локальное хранилище токена сессии UI.

Токен живёт в домашней папке пользователя; в лог и в консоль не пишется.
"""
import logging
from pathlib import Path

SESSION_FILENAME = '.urisconsult_session'
_logger = logging.getLogger(__name__)


def session_path() -> Path:
    """Путь к файлу сессии текущего пользователя."""
    return Path.home() / SESSION_FILENAME


def load_session_token() -> str:
    """Прочитать сохранённый токен; пусто, если файла нет."""
    try:
        return session_path().read_text(encoding='utf-8').strip()
    except (OSError, UnicodeError):
        return ''


def save_session_token(token: str) -> None:
    """Сохранить токен сессии."""
    try:
        session_path().write_text(token.strip(), encoding='utf-8')
    except OSError:
        pass


def clear_session_token() -> None:
    """Удалить файл сессии при выходе."""
    try:
        session_path().unlink(missing_ok=True)
    except OSError:
        pass


def restore_session(api, parent=None, dialog_class=None) -> dict:
    """Восстановить живую сессию или показать окно входа.

    При истёкшем токене файл сессии удаляется, чтобы следующий запуск
    сразу предлагал вход, а не ждал таймаута на недействительном токене.
    """
    from src.api_client import APIError

    token = load_session_token()
    if token:
        api.session_token = token
        try:
            info = api.me()
            if isinstance(info, dict) and info.get('role'):
                return info
        except APIError as e:
            if e.code not in (401, 403):
                _logger.warning('Проверка сессии недоступна: %s', e)
        except Exception as e:
            _logger.warning('Проверка сессии недоступна: %s', e)
        clear_session_token()
        api.session_token = ''

    if dialog_class is None:
        from src.dialogs import LoginDialog
        dialog_class = LoginDialog

    info = dialog_class(parent, api).show()
    if not isinstance(info, dict) or not info.get('session_token'):
        raise RuntimeError('Вход в систему не выполнен')

    api.session_token = info['session_token']
    save_session_token(info['session_token'])
    return info
