"""Flask API server for URIS Consult application."""
import os
import sys
import re
import shutil
import asyncio
import hmac
import tempfile
import mimetypes
import logging
import threading
import time
from flask import Flask, jsonify, request, send_from_directory, g

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import (DB_PATH, DOCS_DIR, API_PORT, API_TOKEN, ADMIN_LOGIN,
                    ADMIN_PASSWORD, MAX_FILE_SIZE)
from config.documents import DOC_PREFIXES
from services import auth as auth_service
from services import db
from shared import HR_DOC_TYPES

app = Flask(__name__)

# Тело запроса ограничено: файл до 20 МБ + 1 МБ на multipart-обвязку
app.config['MAX_CONTENT_LENGTH'] = MAX_FILE_SIZE + 1024 * 1024

_logger = logging.getLogger(__name__)
logging.getLogger('werkzeug').setLevel(logging.ERROR)

MIME_OVERRIDES = {
    '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
    '.png': 'image/png', '.gif': 'image/gif',
    '.bmp': 'image/bmp', '.pdf': 'application/pdf',
}

# ID анкеты и имя файла — только буквы, цифры, дефис и подчёркивание.
# Без этой проверки worker_id='..' уводит пути за пределы DOCS_DIR.
SAFE_ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
SAFE_FILENAME_RE = re.compile(r'^[A-Za-z0-9_.-]{1,128}$')
SAFE_LOGIN_RE = re.compile(r'^[A-Za-z0-9_.-]{3,32}$')

ROLE_LEVELS = {'specialist': 1, 'manager': 2, 'admin': 3}
PUBLIC_ENDPOINTS = {'auth_login'}
ANY_SESSION_ENDPOINTS = {'auth_logout', 'auth_me'}
ADMIN_ENDPOINTS = {'list_users', 'create_user', 'delete_user'}

_loop: asyncio.AbstractEventLoop | None = None
_loop_lock = threading.Lock()


def _current_session() -> dict | None:
    """Найти живую сессию по токену из заголовка."""
    token = request.headers.get('X-Session-Token', '')
    if not token:
        return None
    return run_async(db.get_session(auth_service.hash_token(token)))


def _required_role() -> str:
    """Минимальная роль для текущего маршрута.

    Политика собрана здесь, а не в обработчиках: новый маршрут по умолчанию
    считается мутирующим и требует `manager`, а чтение — любую сессию.
    """
    endpoint = request.endpoint
    if endpoint in ADMIN_ENDPOINTS:
        return 'admin'
    if endpoint in ANY_SESSION_ENDPOINTS or request.method in ('GET', 'HEAD', 'OPTIONS'):
        return 'specialist'
    return 'manager'


@app.before_request
def _guard_request():
    """Bootstrap-токен, проверка пути, сессия и роль — до обработчика."""
    if API_TOKEN:
        token = request.headers.get('X-API-Token', '')
        if not token or not hmac.compare_digest(token.encode(), API_TOKEN.encode()):
            return jsonify({"error": "Unauthorized"}), 401

    args = request.view_args or {}
    worker_id = args.get('worker_id')
    if worker_id is not None and not SAFE_ID_RE.match(worker_id):
        return jsonify({"error": "Invalid worker_id"}), 400

    filename = args.get('filename')
    if filename is not None and (not SAFE_FILENAME_RE.match(filename)
                                 or '..' in filename):
        return jsonify({"error": "Invalid filename"}), 400

    login = args.get('login')
    if login is not None and not SAFE_LOGIN_RE.match(login):
        return jsonify({"error": "Invalid login"}), 400

    endpoint = request.endpoint
    if endpoint is None or endpoint in PUBLIC_ENDPOINTS:
        return None

    session = _current_session()
    if session is None:
        return jsonify({"error": "Unauthorized"}), 401

    required = _required_role()
    if ROLE_LEVELS.get(session['role'], 0) < ROLE_LEVELS[required]:
        return jsonify({"error": "Forbidden"}), 403
    g.session = session


def _ensure_loop():
    """Гарантировать наличие одного event loop в фоновом потоке."""
    global _loop
    if _loop is None:
        with _loop_lock:
            if _loop is None:
                _loop = asyncio.new_event_loop()
                t = threading.Thread(target=_loop.run_forever, daemon=True, name="api-event-loop")
                t.start()


def run_async(coro):
    """Выполнить корутину на общем event loop (без asyncio.run на каждый запрос)."""
    _ensure_loop()
    future = asyncio.run_coroutine_threadsafe(coro, _loop)
    return future.result(timeout=30)


def _valid_iso_date(value: str) -> bool:
    """Проверить дату в формате YYYY-MM-DD."""
    from datetime import datetime
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        return False
    try:
        datetime.strptime(value, '%Y-%m-%d')
        return True
    except ValueError:
        return False


def _valid_meeting_date(value: str) -> bool:
    """Проверить дату встречи: дд.мм.гггг или дд.мм.гггг чч:мм."""
    from datetime import datetime
    if not isinstance(value, str):
        return False
    for fmt, pattern in (
        ('%d.%m.%Y %H:%M', r'\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}'),
        ('%d.%m.%Y', r'\d{2}\.\d{2}\.\d{4}'),
    ):
        if re.fullmatch(pattern, value):
            try:
                datetime.strptime(value, fmt)
                return True
            except ValueError:
                return False
    return False


def _valid_hr_date(value: str) -> bool:
    """????????? HR-????: ??.??.???? ??? YYYY-MM-DD."""
    from shared import is_valid_hr_date

    return is_valid_hr_date(value)
    for fmt, pattern in (('%d.%m.%Y', r'\d{2}\.\d{2}\.\d{4}'),
                         ('%Y-%m-%d', r'\d{4}-\d{2}-\d{2}')):
        if re.fullmatch(pattern, value):
            try:
                datetime.strptime(value, fmt)
                return True
            except ValueError:
                return False
    return False


# ─── Аутентификация и пользователи UI ───────────────────────────────

# Ограничение подбора пароля: счётчик неудачных попыток в памяти процесса.
LOGIN_WINDOW_SECONDS = 300      # окно в 5 минут
LOGIN_MAX_ATTEMPTS = 10         # неудачных попыток на пару (IP, логин)
LOGIN_MAX_PER_IP = 30           # неудачных попыток с одного IP
_login_failures: dict[tuple[str, str], list[float]] = {}
_login_lock = threading.Lock()


def _prune_login_failures(now: float) -> None:
    """Убрать попытки, вышедшие за окно."""
    stale = [key for key, stamps in _login_failures.items()
             if not stamps or now - stamps[-1] > LOGIN_WINDOW_SECONDS]
    for key in stale:
        del _login_failures[key]


def _login_retry_after(login: str, ip: str) -> int:
    """Сколько секунд нельзя пробовать вход (0 — можно)."""
    now = time.monotonic()
    with _login_lock:
        _prune_login_failures(now)
        key_stamps = _login_failures.get((ip, login), [])
        ip_count = sum(len(stamps) for (i, _login), stamps in _login_failures.items()
                       if i == ip)
        if len(key_stamps) < LOGIN_MAX_ATTEMPTS and ip_count < LOGIN_MAX_PER_IP:
            return 0
        oldest = min(stamps[0] for (i, _login), stamps in _login_failures.items()
                     if i == ip and stamps)
        return max(1, int(LOGIN_WINDOW_SECONDS - (now - oldest)))


def _record_login_failure(login: str, ip: str) -> None:
    """Запомнить неудачную попытку входа."""
    with _login_lock:
        _prune_login_failures(time.monotonic())
        _login_failures.setdefault((ip, login), []).append(time.monotonic())


def _clear_login_failures(login: str, ip: str) -> None:
    """Сбросить счётчик после успешного входа."""
    with _login_lock:
        _login_failures.pop((ip, login), None)


@app.route('/api/auth/login', methods=['POST'])
def auth_login():
    """Проверить креды и выдать сессию на 24 часа."""
    data = request.get_json(silent=True) or {}
    login = str(data.get('login', '')).strip()
    password = str(data.get('password', ''))
    role = None
    # IP из remote_addr: X-Forwarded-For клиент подделывает сам
    ip = request.remote_addr or 'unknown'

    retry_after = _login_retry_after(login, ip)
    if retry_after:
        response = jsonify({"error": "Too many login attempts"})
        response.status_code = 429
        response.headers['Retry-After'] = str(retry_after)
        return response

    if (ADMIN_LOGIN and ADMIN_PASSWORD
            and hmac.compare_digest(login, ADMIN_LOGIN)
            and hmac.compare_digest(password, ADMIN_PASSWORD)):
        role = 'admin'
    else:
        user = run_async(db.get_ui_user(login))
        if user and auth_service.verify_password(password, user['password_hash']):
            role = user['role']

    if role is None:
        _record_login_failure(login, ip)
        return jsonify({"error": "Invalid credentials"}), 401

    _clear_login_failures(login, ip)
    token = auth_service.new_session_token()
    expires_at = auth_service.session_expiry()
    run_async(db.create_session(auth_service.hash_token(token), login, role, expires_at))
    return jsonify({"session_token": token, "login": login,
                    "role": role, "expires_at": expires_at})


@app.route('/api/auth/logout', methods=['POST'])
def auth_logout():
    """Завершить текущую сессию."""
    token = request.headers.get('X-Session-Token', '')
    run_async(db.delete_session(auth_service.hash_token(token)))
    return jsonify({"ok": True})


@app.route('/api/auth/me', methods=['GET'])
def auth_me():
    """Данные текущего пользователя."""
    session = g.session
    return jsonify({"login": session['login'], "role": session['role'],
                    "expires_at": session['expires_at']})


@app.route('/api/users', methods=['GET'])
def list_users():
    """Список пользователей (админ не хранится в БД)."""
    return jsonify(run_async(db.list_ui_users()))


@app.route('/api/users', methods=['POST'])
def create_user():
    """Создать пользователя с ролью specialist или manager."""
    data = request.get_json(silent=True) or {}
    login = str(data.get('login', '')).strip()
    password = str(data.get('password', ''))
    role = str(data.get('role', ''))
    if not SAFE_LOGIN_RE.match(login) or len(password) < 8 or role not in ('specialist', 'manager'):
        return jsonify({"error": "Invalid user data"}), 400
    if not run_async(db.create_ui_user(login, auth_service.hash_password(password), role)):
        return jsonify({"error": "User already exists"}), 409
    return jsonify({"ok": True})


@app.route('/api/users/<login>', methods=['DELETE'])
def delete_user(login):
    """Удалить пользователя и все его сессии."""
    if not run_async(db.delete_ui_user(login)):
        return jsonify({"error": "User not found"}), 404
    return jsonify({"ok": True})


# ─── Workers ───────────────────────────────────────────────────────────

@app.route('/api/workers', methods=['GET'])
def list_workers():
    status = request.args.get('status')
    search = request.args.get('search')
    archived = request.args.get('archived', '0')
    date_from = request.args.get('date_from') or None
    date_to = request.args.get('date_to') or None

    if archived not in ('0', '1', 'all'):
        return jsonify({"error": "Invalid archived"}), 400
    if date_from and not _valid_iso_date(date_from):
        return jsonify({"error": "Invalid date_from"}), 400
    if date_to and not _valid_iso_date(date_to):
        return jsonify({"error": "Invalid date_to"}), 400

    try:
        if search:
            workers = run_async(db.search_workers(search, archived, date_from, date_to))
        elif status:
            workers = run_async(db.get_workers_by_status(status, archived, date_from, date_to))
        else:
            workers = run_async(db.get_all_workers(archived, date_from, date_to))
        return jsonify(workers)
    except Exception as e:
        logging.getLogger(__name__).error("list_workers error: %s", e)
        return jsonify({"error": "Internal error"}), 500


@app.route('/api/workers/<worker_id>', methods=['GET'])
def get_worker(worker_id):
    try:
        worker = run_async(db.get_worker(worker_id))
        if not worker:
            return jsonify({"error": "Worker not found"}), 404
        return jsonify(worker)
    except Exception as e:
        _logger.error("get_worker(%s) error: %s", worker_id, e)
        return jsonify({"error": "Internal error"}), 500


@app.route('/api/workers/<worker_id>/documents', methods=['GET'])
def get_worker_documents(worker_id):
    try:
        docs = run_async(db.get_worker_documents(worker_id))
        return jsonify(docs)
    except Exception as e:
        _logger.error("get_worker_documents(%s) error: %s", worker_id, e)
        return jsonify({"error": "Internal error"}), 500


def _next_document_index(worker_id: str, doc_type: str, ext: str) -> int:
    """Первый свободный индекс для multi-file документа.

    FileSaver.save_document с индексом 1 перезаписал бы уже существующий файл,
    поэтому добавление HR-вложения ищет имя, которого ещё нет.
    """
    prefix = DOC_PREFIXES.get(doc_type, 'doc')
    entries = run_async(db.get_worker_documents(worker_id)).get(doc_type, [])
    taken = set()
    for entry in entries:
        if isinstance(entry, dict):
            taken.add(entry.get('filename', ''))
        else:
            taken.add(str(entry))
    worker_dir = os.path.join(DOCS_DIR, worker_id)
    index = 1
    while True:
        candidate = f"{prefix}{ext}" if index <= 1 else f"{prefix}_{index}{ext}"
        if candidate not in taken and not os.path.exists(os.path.join(worker_dir, candidate)):
            return index
        index += 1


@app.route('/api/workers/<worker_id>/documents', methods=['POST'])
def upload_document(worker_id):
    """Загрузка/перезаливка документа из UI. multipart: doc_type, file, old_filename(optional)."""
    try:
        from services.file_saver import FileSaver

        doc_type = request.form.get('doc_type', '')
        old_filename = request.form.get('old_filename', '') or None
        file_storage = request.files.get('file')
        if not file_storage:
            return jsonify({"error": "No file"}), 400
        # Тип документа должен быть известен: иначе файл сохранится под
        # префиксом по умолчанию и появится в БД как документ неизвестного типа
        if doc_type not in DOC_PREFIXES:
            return jsonify({"error": "Invalid doc_type"}), 400
        if old_filename is not None:
            if not SAFE_FILENAME_RE.match(old_filename) or '..' in old_filename:
                return jsonify({"error": "Invalid old_filename"}), 400
            # Перезаливать можно только файл этой анкеты с тем же типом
            owner = _document_owner(_registered_documents(worker_id), old_filename)
            if owner is None:
                return jsonify({"error": "File not found"}), 404
            if owner != doc_type:
                return jsonify({"error": "Invalid doc_type"}), 400

        tmp_dir = tempfile.mkdtemp(prefix='ui_doc_')
        try:
            src_ext = os.path.splitext(file_storage.filename or '')[-1].lower()
            tmp_path = os.path.join(tmp_dir, 'upload' + (src_ext or '.jpg'))
            file_storage.save(tmp_path)

            is_valid, err = FileSaver.validate_file(tmp_path, os.path.getsize(tmp_path))
            if not is_valid:
                return jsonify({"error": err}), 400

            is_valid, err = FileSaver.check_magic(tmp_path)
            if not is_valid:
                return jsonify({"error": err}), 400

            worker_dir = os.path.join(DOCS_DIR, worker_id)
            os.makedirs(worker_dir, exist_ok=True)
            if old_filename:
                # Перезаливка: файл перезаписывается под старым именем.
                # Пишем рядом с целевым файлом и переименовываем — читатель
                # никогда не увидит половину файла.
                final_name = os.path.basename(old_filename)
                staged_path = os.path.join(worker_dir, f'.upload_{final_name}')
                shutil.copy2(tmp_path, staged_path)
                try:
                    replaced = run_async(db.replace_document(worker_id, doc_type, old_filename))
                    if replaced:
                        os.replace(staged_path, os.path.join(worker_dir, final_name))
                finally:
                    if os.path.exists(staged_path):
                        os.remove(staged_path)
                if not replaced:
                    return jsonify({"error": "File not found"}), 404
            else:
                index = _next_document_index(worker_id, doc_type, src_ext)
                filename = FileSaver.save_document(tmp_path, worker_id, doc_type, index)
                # Без записи в БД документ не виден в карточке: убираем файл
                if not run_async(db.add_document(worker_id, doc_type, filename)):
                    saved_path = os.path.join(worker_dir, filename)
                    if os.path.exists(saved_path):
                        os.remove(saved_path)
                    return jsonify({"error": "Failed to register document"}), 500

            # Обновляем дату редактирования анкеты
            worker = run_async(db.get_worker(worker_id))
            if worker:
                run_async(db.save_worker({**worker, 'updated_at': db.now_msk().isoformat()}))

            return jsonify({"ok": True})
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
    except Exception as e:
        _logger.error("upload_document(%s) error: %s", worker_id, e)
        return jsonify({"error": "Internal error"}), 500


@app.route('/api/workers/<worker_id>/documents/<filename>', methods=['DELETE'])
def delete_hr_document(worker_id, filename):
    """Удалить конкретное HR-вложение: файл и запись в БД."""
    docs = run_async(db.get_worker_documents(worker_id))
    doc_type = None
    for key in HR_DOC_TYPES:
        for entry in docs.get(key, []):
            name = entry.get('filename', '') if isinstance(entry, dict) else str(entry)
            if name == filename:
                doc_type = key
                break
        if doc_type:
            break
    if not doc_type:
        return jsonify({"error": "Attachment not found"}), 404

    path = os.path.join(DOCS_DIR, worker_id, os.path.basename(filename))
    if os.path.isfile(path):
        os.remove(path)
    run_async(db.delete_document(worker_id, filename))
    return jsonify({"ok": True})


@app.route('/api/workers/<worker_id>', methods=['PUT'])
def update_worker(worker_id):
    try:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "Invalid JSON"}), 400
        # Только разрешённые поля: служебные (telegram_id/telegram_username)
        # из API не меняются — их ставит бот при регистрации
        payload = {k: v for k, v in data.items() if k in db.API_EDITABLE_FIELDS}
        payload['id'] = worker_id
        payload['updated_at'] = db.now_msk().isoformat()
        run_async(db.save_worker(payload))
        return jsonify({"ok": True})
    except Exception as e:
        _logger.error("update_worker(%s) error: %s", worker_id, e)
        return jsonify({"error": "Internal error"}), 500


@app.route('/api/workers/<worker_id>', methods=['DELETE'])
def delete_worker(worker_id):
    try:
        # Сначала файлы, потом записи БД: если файлы удалить не удалось,
        # анкета остаётся целой. Раньше ошибка удаления проглатывалась, и
        # клиенту отвечали «удалено», хотя файлы оставались на диске.
        worker_dir = os.path.join(DOCS_DIR, worker_id)
        if os.path.isdir(worker_dir):
            shutil.rmtree(worker_dir)

        run_async(db.delete_worker(worker_id))

        return jsonify({"ok": True})
    except Exception as e:
        _logger.error("delete_worker(%s) error: %s", worker_id, e)
        return jsonify({"error": "Internal error"}), 500


# ─── Status ────────────────────────────────────────────────────────────

@app.route('/api/workers/<worker_id>/accept', methods=['PUT'])
def accept_worker(worker_id):
    try:
        run_async(db.accept_worker(worker_id))
        return jsonify({"ok": True})
    except Exception as e:
        _logger.error("accept_worker(%s) error: %s", worker_id, e)
        return jsonify({"error": "Internal error"}), 500


@app.route('/api/workers/<worker_id>/reject', methods=['PUT'])
def reject_worker(worker_id):
    try:
        data = request.get_json(force=True)
        reasons = data.get('reasons', [])
        run_async(db.reject_worker(worker_id, reasons))
        return jsonify({"ok": True})
    except Exception as e:
        _logger.error("reject_worker(%s) error: %s", worker_id, e)
        return jsonify({"error": "Internal error"}), 500


@app.route('/api/workers/<worker_id>/resubmit', methods=['PUT'])
def resubmit_worker(worker_id):
    try:
        run_async(db.resubmit_worker(worker_id))
        return jsonify({"ok": True})
    except Exception as e:
        _logger.error("resubmit_worker(%s) error: %s", worker_id, e)
        return jsonify({"error": "Internal error"}), 500


@app.route('/api/workers/<worker_id>/archive', methods=['POST'])
def archive_worker(worker_id):
    try:
        ok = run_async(db.archive_worker(worker_id))
        return jsonify({"ok": ok}), (200 if ok else 404)
    except Exception as e:
        _logger.error("archive_worker(%s) error: %s", worker_id, e)
        return jsonify({"error": "Internal error"}), 500


@app.route('/api/workers/<worker_id>/unarchive', methods=['POST'])
def unarchive_worker(worker_id):
    try:
        ok = run_async(db.unarchive_worker(worker_id))
        return jsonify({"ok": ok}), (200 if ok else 404)
    except Exception as e:
        _logger.error("unarchive_worker(%s) error: %s", worker_id, e)
        return jsonify({"error": "Internal error"}), 500


@app.route('/api/workers/<worker_id>/legal-entity', methods=['PUT'])
def set_legal_entity(worker_id):
    try:
        data = request.get_json(force=True)
        ok = run_async(db.set_legal_entity(worker_id, str(data.get('legal_entity', ''))))
        return jsonify({"ok": ok}), (200 if ok else 404)
    except Exception as e:
        _logger.error("set_legal_entity(%s) error: %s", worker_id, e)
        return jsonify({"error": "Internal error"}), 500


@app.route('/api/workers/<worker_id>/hr-status', methods=['PUT'])
def set_hr_status(worker_id):
    """Изменить HR-статус (внутренний кадровый процесс).

    Доступные статусы: not_processed, docs_pending, employed, rejected,
    fired, notify (Уведомить), mvd_check (На проверке МВД).
    Дата (ДД.ММ.ГГГГ) активна для любого статуса, но не обязательна.
    Меняется только из UI; клиент не видит этих полей.
    """
    try:
        data = request.get_json(force=True)
        status = data.get('hr_status', '')
        date_value = data.get('hr_status_date')
        if isinstance(date_value, str):
            date_value = date_value.strip() or None
        if status not in db.HR_STATUSES:
            return jsonify({"error": "Invalid hr_status"}), 400
        if status in ('employed', 'fired') and not date_value:
            return jsonify({"error": "Date required for this status"}), 400
        if date_value is not None and not _valid_hr_date(date_value):
            return jsonify({"error": "Invalid hr_status_date"}), 400
        ok = run_async(db.set_hr_status(worker_id, status, date_value))
        return jsonify({"ok": ok}), (200 if ok else 400)
    except Exception as e:
        _logger.error("set_hr_status(%s) error: %s", worker_id, e)
        return jsonify({"error": "Internal error"}), 500


@app.route('/api/workers/<worker_id>/documents-signed', methods=['PUT'])
def set_documents_signed(worker_id):
    """Внутренний HR-флаг «Документы подписаны» — меняется только из UI."""
    try:
        data = request.get_json(force=True)
        value = str(data.get('documents_signed', ''))
        ok = run_async(db.set_documents_signed(worker_id, value))
        return jsonify({"ok": ok}), (200 if ok else 404)
    except Exception as e:
        _logger.error("set_documents_signed(%s) error: %s", worker_id, e)
        return jsonify({"error": "Internal error"}), 500


# ─── Pending count ─────────────────────────────────────────────────────

@app.route('/api/pending/count', methods=['GET'])
def pending_count():
    try:
        count = run_async(db.get_pending_count())
        return jsonify({"count": count})
    except Exception as e:
        _logger.error("pending_count error: %s", e)
        return jsonify({"error": "Internal error"}), 500


# ─── Meetings ──────────────────────────────────────────────────────────

@app.route('/api/workers/<worker_id>/meetings', methods=['GET'])
def list_meetings(worker_id):
    try:
        meetings = run_async(db.get_meetings(worker_id))
        return jsonify(meetings)
    except Exception as e:
        _logger.error("list_meetings(%s) error: %s", worker_id, e)
        return jsonify({"error": "Internal error"}), 500


@app.route('/api/workers/<worker_id>/meetings', methods=['POST'])
def add_meeting(worker_id):
    try:
        data = request.get_json(force=True)
        date_value = str(data.get('date', '')).strip()
        note = str(data.get('note', '')).strip()
        if not date_value or not _valid_meeting_date(date_value):
            return jsonify({"error": "Invalid meeting date"}), 400
        meeting_id = run_async(db.add_meeting(worker_id, date_value, note))
        return jsonify({"ok": True, "id": meeting_id})
    except Exception as e:
        _logger.error("add_meeting(%s) error: %s", worker_id, e)
        return jsonify({"error": "Internal error"}), 500


# ─── Notes ─────────────────────────────────────────────────────────────

@app.route('/api/workers/<worker_id>/notes', methods=['GET'])
def list_notes(worker_id):
    try:
        return jsonify(run_async(db.get_worker_notes(worker_id)))
    except Exception as e:
        _logger.error("list_notes(%s) error: %s", worker_id, e)
        return jsonify({"error": "Internal error"}), 500


@app.route('/api/workers/<worker_id>/notes', methods=['POST'])
def add_note(worker_id):
    try:
        data = request.get_json(force=True)
        note_id = run_async(db.add_worker_note(worker_id, str(data.get('text', ''))))
        if note_id is None:
            return jsonify({"error": "Empty note"}), 400
        return jsonify({"ok": True, "id": note_id})
    except Exception as e:
        _logger.error("add_note(%s) error: %s", worker_id, e)
        return jsonify({"error": "Internal error"}), 500


@app.route('/api/workers/<worker_id>/notes/<int:note_id>', methods=['PUT'])
def update_note(worker_id, note_id):
    try:
        data = request.get_json(force=True)
        ok = run_async(db.update_worker_note(note_id, str(data.get('text', '')), worker_id))
        return jsonify({"ok": ok}), (200 if ok else 400)
    except Exception as e:
        _logger.error("update_note(%s) error: %s", note_id, e)
        return jsonify({"error": "Internal error"}), 500


@app.route('/api/workers/<worker_id>/notes/<int:note_id>', methods=['DELETE'])
def delete_note(worker_id, note_id):
    try:
        ok = run_async(db.delete_worker_note(note_id, worker_id))
        return jsonify({"ok": ok}), (200 if ok else 404)
    except Exception as e:
        _logger.error("delete_note(%s) error: %s", note_id, e)
        return jsonify({"error": "Internal error"}), 500


# ─── File serving ──────────────────────────────────────────────────────

def _registered_documents(worker_id: str) -> dict[str, list[dict]]:
    """Документы анкеты из БД: {doc_type: [{filename, created_at}, ...]}."""
    return run_async(db.get_worker_documents(worker_id))


def _document_owner(docs: dict[str, list[dict]], filename: str) -> str | None:
    """Тип документа, которому принадлежит файл (None — файл не зарегистрирован)."""
    for doc_type, entries in docs.items():
        for entry in entries:
            name = entry.get('filename', '') if isinstance(entry, dict) else str(entry)
            if name == filename:
                return doc_type
    return None


@app.route('/docs/<worker_id>/<filename>')
def serve_doc(worker_id, filename):
    # Отдаём только файлы, зарегистрированные в БД анкеты: оставшиеся на
    # диске файлы (сорванная регистрация, чужие файлы) клиенту не показываем
    docs = _registered_documents(worker_id)
    if _document_owner(docs, filename) is None:
        return jsonify({"error": "File not found"}), 404
    worker_dir = os.path.join(DOCS_DIR, worker_id)
    if not os.path.isdir(worker_dir):
        return jsonify({"error": "Worker docs not found"}), 404
    filepath = os.path.join(worker_dir, filename)
    if not os.path.isfile(filepath):
        return jsonify({"error": "File not found"}), 404
    ext = os.path.splitext(filename)[1].lower()
    mime = MIME_OVERRIDES.get(ext) or mimetypes.guess_type(filename)[0] or 'application/octet-stream'
    return send_from_directory(worker_dir, filename, mimetype=mime)


def serve_api(host: str = '0.0.0.0', port: int = API_PORT) -> None:
    """Запустить API на WSGI-сервере (блокирует вызывающий поток).

    Основной вариант — waitress (production-сервер). Если он не установлен,
    используется Werkzeug без debug/reloader: работает так же, как прежний
    app.run, но без режима отладки.
    """
    try:
        from waitress import serve as waitress_serve
    except ImportError:
        waitress_serve = None

    if waitress_serve is not None:
        _logger.info("API: waitress, %s:%s", host, port)
        waitress_serve(app, host=host, port=port, threads=8)
        return

    from werkzeug.serving import make_server
    _logger.info("API: werkzeug (waitress не установлена), %s:%s", host, port)
    make_server(host, port, app, threaded=True).serve_forever()


if __name__ == '__main__':
    serve_api()
