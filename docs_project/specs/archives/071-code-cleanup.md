# Спека 071 — Чистка кода: кодировка, мёртвый код, лишние импорты

## Проблема

### 1. Порча кодировки (кириллица заменена на вопросительные знаки) — последствия спеки 063

Кириллица в этих местах заменена на вопросительные знаки — текст стал
нечитаемым:

| Файл | Что испорчено |
|---|---|
| `bot/api_server.py:160` | докстринг `_valid_hr_date` |
| `shared/__init__.py:38` | докстринг `is_valid_hr_date` |
| `docs_project/tests/test_config_documents.py:326` | докстринг теста |
| `docs_project/specs/archives/063-audit-fixes.md` | весь файл (74 строки) |

Спека 063 в архиве — это документ, по которому принимались решения: без
читаемого текста её нельзя ни перепроверить, ни соотнести с кодом.

### 2. Мёртвый код после `return`

- `bot/api_server.py::_valid_hr_date` — после `return is_valid_hr_date(value)`
  осталось 9 строк старой реализации (форматная проверка даты). Код не
  выполняется никогда.
- `bot/services/db.py::set_hr_status` — после `return cursor.rowcount > 0`
  осталось 9 строк бывшей `_valid_hr_date_local`. Этот блок к тому же
  ссылается на `re` и `datetime`, которых в модуле нет: если бы он
  оказался достижимым, он упал бы с `NameError`.

Мёртвый код вводит в заблуждение при чтении и маскирует реальные ошибки:
в `_valid_hr_date` выглядит так, будто формат `ДД.ММ.ГГГГ` проверяется
вторым способом.

### 3. BOM в `UI/src/dialogs.py`

Файл начинается с байтов `EF BB BF`. Python это допускает, но файл
отличается от остальных (все остальные `.py` — UTF-8 без BOM), а
`git diff` показывает невидимый символ в начале файла.

### 4. Неиспользуемые импорты в production-коде

Импорты, которые нигде не используются: они создают ложное впечатление о
зависимостях модуля и мешают при поиске «кто использует `DOC_PREFIXES`».

| Файл | Лишние импорты |
|---|---|
| `bot/api_server.py` | `DB_PATH` |
| `bot/bot.py` | `json`, `get_start_keyboard` |
| `bot/utils.py` | `FIELD_LABELS` |
| `bot/config/documents.py` | `field` (dataclasses) |
| `bot/handlers/confirmation.py` | `ReplyKeyboardRemove`, `get_doc_by_key`, `DOC_LABELS` |
| `bot/handlers/documents.py` | `DOC_FLOWS`, `get_doc_flow`, `get_document_state` |
| `bot/keyboards/inline_kb.py` | `InlineKeyboardButton` |
| `bot/keyboards/reply_kb.py` | `ReplyKeyboardMarkup`, `KeyboardButton`, `InlineKeyboardMarkup`, `InlineKeyboardButton` |
| `bot/services/db.py` | `DOC_PREFIXES` |
| `bot/services/db_saver.py` | `DOC_FLOWS` |
| `UI/src/api_client.py` | `Any` |
| `UI/src/logging_config.py` | `Path` |
| `UI/src/main.py` | `sys`, `get_logger` |
| `UI/src/models.py` | `datetime` |
| `UI/src/services.py` | `json`, `threading`, `Any`, `messagebox` |
| `UI/src/widgets.py` | `Dict` |

`bot/config/__init__.py` не трогаем: там re-export (`# noqa: F401`) —
`from config import DOC_PREFIXES` работает у других модулей.

## Решение

### 1. Кодировка

- Три докстринга переписаны по-русски.
- `docs_project/specs/archives/063-audit-fixes.md` восстановлен по фактическим
  изменениям коммита спеки 063 (содержание правок — дубли prompt в
  `DOC_PROMPTS`, логирование UI вместо `print`, единая
  `shared.is_valid_hr_date`, `DBSaver` без служебных полей, обновление окна
  уведомлений на месте через `reload()`, единый источник `HR_DOC_TYPES`).
  Файл остаётся в архиве: правки по нему уже выполнены и проверены.

### 2. Мёртвый код

- `bot/api_server.py::_valid_hr_date` — только вызов `shared.is_valid_hr_date`.
- `bot/services/db.py::set_hr_status` — только запись в БД.

### 3. BOM

- `UI/src/dialogs.py` сохранён в UTF-8 без BOM.

### 4. Импорты

- Лишние импорты удалены (таблица выше).

### 5. Защита от повтора

`docs_project/tests/test_code_health.py` проверяет production-код:

- нет подпорченных последовательностей вопросительных знаков в `.py` и `.md`;
- нет BOM в `.py`;
- нет недостижимого кода после `return`/`raise` (AST-проверка);
- нет неиспользуемых импортов (re-export с `# noqa: F401` исключаются).

## Критерии приёмки

- [x] В `bot/api_server.py`, `shared/__init__.py`,
      `docs_project/tests/test_config_documents.py` нет подпорченных
      последовательностей вопросительных знаков.
- [x] `docs_project/specs/archives/063-audit-fixes.md` читается: русский текст,
      структура «Проблема / Решение / Критерии приёмки» на месте.
- [x] В `_valid_hr_date` и `set_hr_status` нет кода после `return`.
- [x] `UI/src/dialogs.py` без BOM.
- [x] Лишние импорты удалены; re-export в `bot/config/__init__.py` сохранён.
- [x] `python -m pytest -q` зелёный, `python -m compileall bot UI/src shared`
      без ошибок.

## Тесты

- `docs_project/tests/test_code_health.py`:
  - кодировка: нет подпорченных последовательностей вопросительных знаков в
    production-файлах и в спеках;
  - BOM: нет файлов с `EF BB BF`;
  - AST-проверка недостижимого кода;
  - неиспользуемые импорты в production-модулях.

## Что сделано

- `bot/api_server.py`: докстринг `_valid_hr_date` восстановлен, мёртвый код
  после `return` удалён, лишний импорт `DB_PATH` убран.
- `shared/__init__.py`: докстринг `is_valid_hr_date` восстановлен.
- `bot/services/db.py`: удалён мёртвый код в `set_hr_status`, лишний импорт
  `DOC_PREFIXES` убран.
- `bot/services/db_saver.py`, `bot/utils.py`, `bot/config/documents.py`,
  `bot/handlers/confirmation.py`, `bot/handlers/documents.py`,
  `bot/keyboards/inline_kb.py`, `bot/keyboards/reply_kb.py`, `bot/bot.py`:
  удалены неиспользуемые импорты.
- `UI/src/dialogs.py`: BOM удалён, лишние импорты `get_telegram_service` и
  `get_logger` убраны.
- `UI/src/api_client.py`, `UI/src/logging_config.py`, `UI/src/main.py`,
  `UI/src/models.py`, `UI/src/services.py`, `UI/src/widgets.py`: удалены
  неиспользуемые импорты.
- `docs_project/tests/test_config_documents.py`: восстановлен докстринг теста.
- `docs_project/specs/archives/063-audit-fixes.md`: файл восстановлен по
  фактическим изменениям коммита спеки 063.

## Вне области задачи

- Поведение кода не меняется: это чистка. Рефакторинг архитектуры, новые
  линтеры (ruff/mypy) и CI — отдельная задача.
- `UI/build_exe.py` и `UI/src/_version.py` — пользовательские правки, не
  трогаются.
