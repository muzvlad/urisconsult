# URIS Consult

Система кадрового учёта: Telegram-бот собирает анкеты сотрудников и документы,
десктопное приложение помогает обрабатывать анкеты. UI работает с данными только
через HTTP API, который запускается вместе с ботом.

## Структура проекта

```
urisconsult/
├── bot/                    # Telegram-бот + Flask API (порт 56755)
├── UI/                     # Десктопное приложение на Tkinter
├── shared/                 # Единая схема БД (SQLite, v8) — источник истины
├── docs_project/           # Документация, спеки, чейнджлог, тесты
└── memory.md               # Важные архитектурные решения
```

## Как это работает

1. **Клиент пишет боту** — пошагово заполняет анкету (ФИО, гражданство, должность, документы).
2. **Бот сохраняет в SQLite** и параллельно поднимает HTTP API на `0.0.0.0:56755`.
3. **HR открывает десктопное приложение** — входит по логину/паролю, данные получает через API.
4. **HR видит новые анкеты** (колокольчик показывает количество `pending`).
5. **Принимает или отклоняет** — при отклонении выбирает поля и замечания, бот шлёт их клиенту в Telegram.
6. **Клиент исправляет** через `/start` — анкета снова становится `pending`.
7. **Дополнительно**: встречи с уведомлениями, комментарии, HR-статус, архив, экспорт PDF/Excel, HR-вложения (трудовой договор, уведомление).

## Быстрый старт

### 1. Установка бота

Windows: запустите `bot\install_bot.bat`. Установщик находит или ставит
Python 3.11+, создаёт `bot\.venv`, устанавливает зависимости и готовит
`bot\Users\docs`.

`bot\.env` создаётся только при отсутствии. **Существующий файл установщик не
изменяет**: не дописывает ключи и не перезаписывает значения. Сервер с уже
настроенным `.env` можно обновлять безопасно.

Если `.env` создан установщиком, впишите в него токен и пароль администратора:

```env
BOT_TOKEN=ваш_токен_от_BotFather
ADMIN_LOGIN=admin
ADMIN_PASSWORD=сложный_пароль
# опционально:
# API_TOKEN=сложная_строка  # bootstrap-токен для всех запросов API
# API_SERVER=http://host:56755
# NETWORK_SERVER=\\server\share
```

`ADMIN_LOGIN`/`ADMIN_PASSWORD` — учётка администратора UI (в БД не хранится).
Остальных пользователей админ создаёт в диалоге «Пользователи».

### 2. Запуск бота (обязательно первым)

Запустите `bot\start_bot.bat`. Либо вручную:

```bash
cd bot
.venv\Scripts\activate
pip install -r requirements.txt
python bot.py
```

Бот поднимет API на порту 56755.

### 3. Запуск UI

В новом терминале:

```bash
cd UI
run.bat
```

> Бот должен быть запущен до UI. Без API-сервера UI не получит данные.

## Сборка EXE для HR

```bash
cd UI
# адрес и токен можно задать явно, иначе берутся из bot/.env:
set UI_BUILD_API_SERVER=http://host:56755
set UI_BUILD_API_TOKEN=ваш_токен
build_exe.bat
```

Результат: `UI/dist/[Search]Driver.exe`. Адрес API и токен вшиваются в бандл;
переопределить на машине можно переменными `API_SERVER`/`API_TOKEN` или `.env`
рядом с EXE.

## Архитектура в двух словах

- **Единый порт** — 56755 (Flask API в фоновом потоке бота). У Telegram-бота long polling, у UI своего порта нет.
- **shared/__init__.py** — единственный источник истины для схемы БД. Миграции выполняются через `PRAGMA user_version`.
- **API — мост**. UI не имеет прямого доступа к БД, все операции идут по HTTP.
- **Доступ**: `X-API-Token` — опциональный bootstrap-секрет приложения; `X-Session-Token` — сессия пользователя (24 ч, хранится в SQLite). Роли: `specialist`, `manager`, `admin`.
- **Безопасность**: `worker_id`/`filename` проверяются по regexp, тип файла — по magic bytes, лимит тела запроса — 20 МБ.

## Конфигурация (bot/.env)

```env
BOT_TOKEN=              # обязательно
ADMIN_LOGIN=            # логин администратора UI
ADMIN_PASSWORD=         # пароль администратора UI
NETWORK_SERVER=         # путь к сетевой папке; пусто — локально bot/Users/
API_SERVER=             # адрес API для UI; также читается из env
API_TOKEN=              # опциональный bootstrap-токен, заголовок X-API-Token
API_PORT=56755          # порт API
```

> Если `NETWORK_SERVER` недоступен, бот пишет предупреждение и использует локальную `bot/Users/`.

## Тесты

```bash
# Все тесты (330)
python -m pytest -q

# Бот + API (247)
python -m pytest docs_project/tests bot/tests -q

# UI (83)
python -m pytest UI/tests -q
```

Перед коммитом: `python -m pytest -q` и `python -m compileall bot UI/src shared`.

## Документация

- `docs_project/BOT.md` — бот, FSM, потоки документов, API
- `docs_project/UI.md` — UI, роли, виджеты, диалоги, сервисы
- `docs_project/CHANGELOG.md` — история версий
- `docs_project/specs/` — активные спеки
- `docs_project/specs/archives/` — заархивированные спеки (001–065)

## Требования

- Python 3.11+
- Windows (UI на Tkinter, сборка EXE под Windows)
- Telegram Bot Token
- Зависимости бота: `aiogram 3.x`, `aiohttp`, `aiosqlite`, `Flask`, `python-dotenv`, `pydantic`, `Pillow`, `aiofiles`
- Зависимости UI: `Pillow`, `reportlab`, `pymupdf`, `openpyxl`

---

Если что-то непонятно — смотрите `docs_project/UI.md` и `docs_project/BOT.md`.