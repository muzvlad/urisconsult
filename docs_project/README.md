# URIS Consult

Система кадрового учёта: Telegram-бот собирает анкеты сотрудников и документы,
десктопное приложение помогает обрабатывать анкеты. UI работает с данными только
через HTTP API, который запускается вместе с ботом.

## Архитектура

```
urisconsult/
├── shared/
│   └── __init__.py             # Схема БД v8 (единый источник истины)
├── bot/                        # Telegram-бот + Flask API
│   ├── bot.py                  # Точка входа, polling и API на :56755
│   ├── api_server.py           # HTTP API для UI (29 маршрутов)
│   ├── utils.py                # Общие утилиты и валидаторы
│   ├── log_context.py          # Contextvars для worker_id/user_id
│   ├── middleware.py           # Rate limiting (5 сообщений / 10 секунд)
│   ├── seed_test_data.py       # Генерация тестовых анкет
│   ├── backup_db.py            # Бэкап БД
│   ├── config/
│   │   ├── __init__.py         # Пути, .env, API_PORT, ADMIN_*, ensure_dirs
│   │   └── documents.py        # Типы документов, потоки и HR-типы
│   ├── handlers/
│   │   ├── commands.py         # /start, /cancel, обработка отклонений
│   │   ├── registration.py     # FSM регистрации
│   │   ├── documents.py        # Загрузка/пропуск документов
│   │   └── confirmation.py     # Подтверждение и редактирование
│   ├── keyboards/
│   ├── services/
│   │   ├── db.py               # SQLite (WAL, миграции, схема v8)
│   │   ├── auth.py             # PBKDF2, токены и TTL сессий UI
│   │   ├── db_saver.py         # Сохранение анкеты
│   │   ├── file_saver.py       # Сохранение файлов и валидация
│   │   └── fsm_storage.py      # SQLiteStorage для FSM
│   └── Users/
│       ├── users.db            # БД (локальный fallback)
│       └── docs/{worker_id}/   # Документы сотрудников
├── UI/                         # Десктопное приложение (Tkinter)
│   ├── db_viewer.py            # Точка входа: splash, вход, запуск
│   ├── build_exe.py            # Сборка PyInstaller
│   ├── src/
│   │   ├── main.py             # Главное окно и карточка сотрудника
│   │   ├── api_client.py       # HTTP-клиент API (stdlib urllib)
│   │   ├── auth_session.py     # Локальное хранение сессии UI
│   │   ├── permissions.py      # Роли и гейтинг кнопок
│   │   ├── models.py           # Worker, WorkerDocument, WorkerMeeting
│   │   ├── services.py         # Документы, Telegram, PDF/Excel
│   │   ├── widgets.py          # Список, фото, документы, колокольчик
│   │   ├── dialogs.py          # Вход, пользователи, встречи, заметки, скрепка
│   │   ├── config.py           # API_SERVER, HR-статусы, форматирование дат
│   │   └── logging_config.py   # Логирование
│   └── tests/                  # 77 тестов
├── docs_project/
│   ├── README.md               # Этот файл
│   ├── BOT.md                  # Документация бота и API
│   ├── UI.md                   # Документация UI
│   ├── CHANGELOG.md            # История версий
│   ├── specs/                  # Активные спеки
│   ├── specs/archives/         # Заархивированные спеки (001–065)
│   └── tests/                  # 246 тестов (bot/tests + docs_project/tests)
├── pyproject.toml
└── .gitignore
```

## Компоненты

### Telegram-бот

Бот ведёт пошаговую анкету:

1. ФИО, гражданство (6 категорий), пол
2. Дата рождения, менеджер, объект, заказчик
3. Адрес объекта, должность, телефоны
4. Для категории «Россия» — семейное положение и родственники
5. Документы по категории (9-16 штук, зависят от потока)
6. Подтверждение с возможностью редактирования полей и документов

Данные сохраняются в SQLite. Параллельно с polling бот поднимает Flask API
на `0.0.0.0:56755`, через который UI читает и изменяет анкеты.

**Запуск:**

```bat
bot\install_bot.bat
bot\start_bot.bat
```

Установщик находит или ставит Python 3.11+, создаёт `bot\.venv`, устанавливает
зависимости и создаёт `bot\.env` только при отсутствии. Существующий `.env`
не изменяется — на сервере с готовой конфигурацией обновление безопасно.

Вручную:

```bash
cd bot
.venv\Scripts\activate
pip install -r requirements.txt
python bot.py
```

Бот должен быть запущен до UI: без API-сервера UI не получит данные.

### Десктопное приложение

Tkinter-клиент для поиска, просмотра и обработки анкет.

**Возможности:**

- Вход по логину/паролю, роли `specialist` / `manager` / `admin`
- Поиск и фильтр по периоду (день, неделя, месяц, прошлый месяц, год, произвольный)
- Список анкет с бейджами статуса бота и HR-статуса
- Просмотр карточки, фото и документов
- Принятие и отклонение анкет с отправкой замечаний в Telegram
- Редактирование полей, юр. лица и замена документов
- Встречи с уведомлениями в Telegram
- Комментарии по сотруднику
- HR-статус с датой приёма/увольнения
- Архив и возврат из архива
- HR-вложения в карточке: трудовой договор и уведомление
- Экспорт карточки в PDF и списка в Excel
- Колокольчик новых анкет (обновление раз в 15 секунд)

**Запуск:**

```bash
cd UI
run.bat
```

**Сборка EXE:**

```bash
cd UI
# адрес и токен берутся из bot/.env; можно переопределить перед сборкой:
set UI_BUILD_API_SERVER=http://host:56755
set UI_BUILD_API_TOKEN=ваш_токен
build_exe.bat
```

Результат: `UI/dist/[Search]Driver.exe`. Адрес API и токен вшиваются в бандл;
на машине их можно переопределить переменными `API_SERVER`/`API_TOKEN` или
`.env` рядом с EXE.

### Роли пользователей UI

Три роли: «Специалист» (только просмотр, поиск, сортировка и скачивание),
«Руководство» (полный доступ к карточкам и документам) и «Админ» (дополнительно
управляет пользователями). Админ задаётся парой `ADMIN_LOGIN` / `ADMIN_PASSWORD`
в `bot/.env`; остальных пользователей создаёт админ. Полная матрица прав —
в `docs_project/UI.md` (раздел «Роли и права»).

В карточке сотрудника под скрепкой хранятся HR-вложения «Трудовой договор» и
«Уведомление». Бот их не запрашивает и не показывает.

## Поток обработки анкеты

```
Клиент отправляет анкету
        ↓
   workers.status = pending
        ↓
   Колокольчик в UI показывает количество новых
        ↓
   Админ открывает анкету
        ↓
   ┌─ Принять → accepted
   │
   └─ Отклонить → выбор полей и комментариев
                ↓
        Бот отправляет замечания в Telegram
                ↓
        Клиент исправляет через /start
                ↓
        status = pending
```

Дополнительно ведутся `hr_status` и `archived_at`; они не меняют статус бота.

## Хранение данных

| Ресурс | Путь |
|---|---|
| БД | `bot/Users/users.db` (или `NETWORK_SERVER/bot/Users/users.db`) |
| Документы | `bot/Users/docs/{worker_id}/` (или `NETWORK_SERVER/bot/Users/docs/`) |
| Кэш документов UI | `%USERPROFILE%\.urisconsult_cache\{worker_id}\` |
| Конфиг бота | `bot/.env` |
| Логи бота | `bot/logs/bot.log` |
| Логи UI | `ui_error.log` рядом с EXE или в домашней папке |

### Таблицы БД

Определены в `shared/__init__.py` (единый источник истины, v8):

| Таблица | Описание |
|---|---|
| `workers` | Анкета, статус бота, HR-статус, архив, юр. лицо, заказчик |
| `worker_documents` | Файлы документов; несколько файлов на один `doc_type` разрешено |
| `worker_meetings` | Встречи и отметки об уведомлениях |
| `worker_notes` | Комментарии сотрудника |
| `ui_users` | Пользователи UI (логин, PBKDF2-хеш, роль) |
| `ui_sessions` | Сессии UI (хеш токена, роль, TTL 24 ч) |

### Статусы

| Поле | Значения |
|---|---|
| `status` | `pending`, `accepted`, `rejected` |
| `hr_status` | `not_processed`, `docs_pending`, `employed`, `rejected`, `fired` |
| Архив | `archived_at` пустой или дата архивации |

## API-сервер

Запускается в `bot/bot.py` на порту `56755` (`threaded=True`, порт задаётся
`API_PORT`). UI обращается к нему по HTTP; прямого доступа к SQLite у UI нет.

### Безопасность и доступ

- `X-API-Token` — опциональный bootstrap-токен приложения. Если `API_TOKEN`
  задан в `bot/.env`, он обязателен для всех маршрутов, кроме отсутствующих.
  Собранный EXE получает токен и адрес API при сборке (`UI/build_exe.py`); на
  машине их можно переопределить `.env` рядом с EXE или переменными окружения
  `API_TOKEN`/`API_SERVER`.
- `X-Session-Token` — пользовательская сессия UI (TTL 24 часа, токен хранится
  хешем в SQLite). Без живой сессии мутирующие и читающие API-маршруты дают 401.
- Роли: `specialist` — чтение/скачивание/экспорт; `manager` — мутации карточек,
  документов, встреч, заметок; `admin` — дополнительно пользователи UI.
- Админ задаётся `ADMIN_LOGIN`/`ADMIN_PASSWORD` в `bot/.env`, в БД не хранится.
- Дополнительно: проверка `worker_id`/`filename` по regexp, лимит тела запроса
  20 МБ, проверка magic bytes для загружаемых файлов.

### Основные маршруты

- `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me` — сессии
- `GET/POST /api/users`, `DELETE /api/users/<login>` — пользователи (admin)
- `GET /api/workers`, `GET /api/workers/<id>` — список и карточка
- `PUT /api/workers/<id>`, `DELETE /api/workers/<id>` — изменение и удаление
- `PUT /accept`, `/reject`, `/resubmit` — обработка анкеты
- `POST /archive`, `/unarchive` — архив
- `PUT /legal-entity`, `/hr-status`, `/documents-signed` — служебные поля
- `GET/POST /documents`, `DELETE /documents/<filename>` — файлы и HR-вложения
- `GET /docs/<worker_id>/<filename>` — выдача файла
- `GET /api/pending/count` — счётчик новых
- `GET/POST /meetings`, `GET/POST/PUT/DELETE /notes` — встречи и комментарии

## Решения, оставленные как есть

| Что | Решение | Почему |
|---|---|---|
| **Bootstrap-токен API** | `API_TOKEN` опционален: если задан — проверяется `X-API-Token` | Закрывает порт простым секретом без отдельной PKI. Токен вшивается в EXE при сборке. |
| **Сессии UI в SQLite** | `X-Session-Token`, TTL 24 ч, хеш токена в БД | Сессия переживает рестарт бота и не требует внешнего хранилища. |
| **Админ из env** | `ADMIN_LOGIN`/`ADMIN_PASSWORD` только в `.env` | Админ не зависит от БД и не может быть случайно удалён через UI. |
| **Очистка консоли** | `AutoClearConsoleHandler` в `bot/bot.py` | Косметика для терминала; `bot/logs/bot.log` хранит полную историю. |

## Версионирование схемы БД

БД использует `PRAGMA user_version`. Миграции выполняются один раз при старте.

Текущая версия: **8**.

| Версия | Изменение |
|---|---|
| 0 | Старая схема с документами в `workers` |
| 1 | Нормализованная `worker_documents` |
| 2 | Статусы и причины отклонения |
| 3 | `updated_at` |
| 4 | Снят `UNIQUE(worker_id, doc_type)` — несколько файлов на документ |
| 5 | Заполнены пустые `created_at`/`updated_at` |
| 6 | Заказчик, юр. лицо, HR-статус, архив, встречи, комментарии |
| 7 | `documents_signed` |
| 8 | `ui_users`, `ui_sessions` |

## Тесты

```bash
# Все тесты (323)
python -m pytest -q

# Бот + API (246)
python -m pytest docs_project/tests bot/tests -q

# UI (77)
python -m pytest UI/tests -q
```

## Конфигурация

Файл `bot/.env`:

```env
BOT_TOKEN=ваш_токен_бота
NETWORK_SERVER=
API_SERVER=http://127.0.0.1:56755
API_TOKEN=
API_PORT=56755
ADMIN_LOGIN=
ADMIN_PASSWORD=
```

- `BOT_TOKEN` — токен Telegram-бота
- `NETWORK_SERVER` — путь к сетевой папке; если пуст или недоступен, используется `bot/Users/`
- `API_SERVER` — адрес API для UI; читается из переменной окружения и вшивается в EXE при сборке
- `API_TOKEN` — опциональный bootstrap-токен, заголовок `X-API-Token`
- `API_PORT` — порт API, по умолчанию `56755`
- `ADMIN_LOGIN` / `ADMIN_PASSWORD` — админ UI

`bot\install_bot.bat` создаёт `.env` только при отсутствии и никогда не меняет
существующий файл. `ADMIN_PASSWORD` и `API_TOKEN` — только ASCII.

## Тестовые данные

```bash
cd bot
python seed_test_data.py
```

Создаёт тестовые анкеты с разными статусами и категориями.

## Требования

- Python 3.11+
- Telegram Bot Token

### Зависимости бота

- aiogram 3.x, aiohttp, aiosqlite, Flask
- python-dotenv, pydantic, Pillow, aiofiles

### Зависимости UI

- Pillow
- reportlab (PDF)
- pymupdf
