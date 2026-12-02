"""
Общая схема базы данных для бота и UI.

Единый источник истины для структуры таблиц и для времени записи.
"""
from datetime import datetime, timedelta, timezone

# Москва = UTC+3 круглый год (переход на летнее время отменён с 2014).
MSK = timezone(timedelta(hours=3))


def now_msk() -> datetime:
    """Текущее время по Москве, naive (без смещения в строке).

    Смещение (+03:00) намеренно не записывается: SQLite разбирает такую
    строку как UTC и переводит её назад, из-за чего date(created_at)
    уезжал бы на сутки. Всё, что пишется в БД как время, идёт отсюда.
    """
    return datetime.now(MSK).replace(tzinfo=None)


# Таблицы
WORKERS_TABLE = "workers"
WORKER_DOCUMENTS_TABLE = "worker_documents"
WORKER_MEETINGS_TABLE = "worker_meetings"
WORKER_NOTES_TABLE = "worker_notes"
UI_USERS_TABLE = "ui_users"
UI_SESSIONS_TABLE = "ui_sessions"

# HR-вложения: создаются только из UI, в анкете бота не участвуют.
HR_DOC_TYPES = {
    "ui_labor_contract": "Трудовой договор",
    "ui_notification": "Уведомление",
}


def is_valid_hr_date(value: str) -> bool:
    """????????? HR-????: ??.??.???? ??? YYYY-MM-DD."""
    import re as _re
    from datetime import datetime

    if not isinstance(value, str) or not value:
        return False
    for fmt, pat in (('%d.%m.%Y', r'\d{2}\.\d{2}\.\d{4}'),
                     ('%Y-%m-%d', r'\d{4}-\d{2}-\d{2}')):
        if _re.fullmatch(pat, value):
            try:
                datetime.strptime(value, fmt)
                return True
            except ValueError:
                return False
    return False

# Схема таблицы работников
WORKER_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {WORKERS_TABLE} (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    citizenship TEXT,
    gender TEXT,
    position TEXT,
    object TEXT,
    customer TEXT,
    object_address TEXT,
    manager TEXT,
    phone_main TEXT,
    phone_additional TEXT,
    email TEXT,
    date TEXT,
    registration TEXT,
    marital_status TEXT,
    relatives_json TEXT DEFAULT '[]',
    telegram_id INTEGER,
    telegram_username TEXT,
    created_at TEXT,
    updated_at TEXT,
    status TEXT DEFAULT 'pending',
    rejection_reasons TEXT DEFAULT '[]',
    notified_at TEXT,
    legal_entity TEXT,
    hr_status TEXT DEFAULT 'not_processed',
    hr_status_date TEXT,
    documents_signed TEXT DEFAULT '0',
    archived_at TEXT
)
"""

# Схема таблицы документов
# UNIQUE(worker_id, doc_type) снят: multi-file документы хранят несколько файлов одного типа
# created_at — дата первой загрузки, updated_at — дата последней замены (спека 070)
WORKER_DOCUMENTS_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {WORKER_DOCUMENTS_TABLE} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    worker_id TEXT NOT NULL,
    doc_type TEXT NOT NULL,
    filename TEXT NOT NULL,
    created_at TEXT DEFAULT (datetime('now', '+3 hours')),
    updated_at TEXT DEFAULT (datetime('now', '+3 hours')),
    FOREIGN KEY (worker_id) REFERENCES {WORKERS_TABLE}(id)
)
"""

# Схема таблицы встреч
WORKER_MEETINGS_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {WORKER_MEETINGS_TABLE} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    worker_id TEXT NOT NULL,
    date TEXT,
    note TEXT,
    created_at TEXT DEFAULT (datetime('now', '+3 hours')),
    notified_at TEXT,
    reminded_at TEXT,
    FOREIGN KEY (worker_id) REFERENCES {WORKERS_TABLE}(id)
)
"""

# Схема таблицы комментариев
WORKER_NOTES_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {WORKER_NOTES_TABLE} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    worker_id TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT,
    updated_at TEXT,
    FOREIGN KEY (worker_id) REFERENCES {WORKERS_TABLE}(id)
)
"""

# Пользователи UI и их сессии. Админ в таблице не хранится — только в env бота.
UI_USERS_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {UI_USERS_TABLE} (
    login TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('specialist', 'manager')),
    created_at TEXT NOT NULL
)
"""

UI_SESSIONS_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {UI_SESSIONS_TABLE} (
    token_hash TEXT PRIMARY KEY,
    login TEXT NOT NULL,
    role TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
)
"""

# Миграции: добавление колонок если их нет
MIGRATIONS = [
    ("status", "TEXT DEFAULT 'pending'"),
    ("rejection_reasons", "TEXT DEFAULT '[]'"),
    ("notified_at", "TEXT"),
    ("updated_at", "TEXT"),
    ("customer", "TEXT"),
    ("legal_entity", "TEXT"),
    ("hr_status", "TEXT DEFAULT 'not_processed'"),
    ("hr_status_date", "TEXT"),
    ("documents_signed", "TEXT DEFAULT '0'"),
    ("archived_at", "TEXT"),
]
