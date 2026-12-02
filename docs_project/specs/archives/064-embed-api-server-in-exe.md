# Спека 064 — Вшивка API_SERVER в собранный EXE

## Проблема

- После коммита `dc9d88b` хардкод `API_SERVER` убран из `UI/src/config.py`.
  EXE ищет адрес только в env `API_SERVER` или `.env` рядом с EXE. При двойном
  клике по собранному EXE без `.env` приложение не стартует: `RuntimeError:
  API_SERVER не задан`.
- `build_exe.py` уже вшивает `API_TOKEN` в `src/_api_secret.py`, но `API_SERVER`
  не вшивает. В результате EXE несамодостаточен.

## Решение

1. `UI/build_exe.py`:
   - Читать `API_SERVER` при сборке: `UI_BUILD_API_SERVER` → `API_SERVER` env →
     `API_SERVER=` из `bot/.env`.
   - Записывать `API_SERVER` в `src/_api_secret.py` вместе с `API_TOKEN`.
   - Логировать источник `API_SERVER` (значение не секрет, но логировать кратко);
     значение токена по-прежнему не печатать.
2. `UI/src/config.py`:
   - Добавить `_builtin_api_server()` — читает `API_SERVER` из `_api_secret`.
   - `_get_api_server()` приоритет: env `API_SERVER` → `.env` рядом с EXE →
     вшитый в EXE → `RuntimeError`.
3. Тесты:
   - `UI/tests/test_build_exe.py` — чтение `API_SERVER`, запись/чтение секрета.
   - `UI/tests/test_api_token.py` переименовывать не обязательно; добавить
     покрытие приоритета `API_SERVER` в отдельном файле или расширить существующие
     тесты конфигурации.
4. Документация: `README.md`, `docs_project/UI.md` — описать вшивку адреса.

## Критерии приёмки

- EXE, собранный с доступным `API_SERVER`, запускается двойным кликом без `.env`
  рядом.
- Приоритет `API_SERVER`: env > `.env` рядом с EXE > вшитый в EXE > ошибка.
- `API_TOKEN` поведение не меняется.
- После сборки `src/_api_secret.py` удаляется.
- `python -m pytest -q` зелёный, `python -m compileall bot UI/src shared` проходит.

## Результат

- `UI/build_exe.py`: добавлены `read_build_api_server()` и запись `API_SERVER` в
  `_api_secret.py`; в лог выводится адрес и источник, токен — только источник.
- `UI/src/config.py`: добавлен `_builtin_api_server()`, обновлён приоритет
  `_get_api_server()`.
- Тесты: `UI/tests/test_build_exe.py` дополнен, добавлен
  `UI/tests/test_api_server.py`.
- Документация: `README.md`, `docs_project/README.md`, `docs_project/UI.md`,
  `docs_project/CHANGELOG.md`.
- Проверка: `python -m pytest -q` — 309 passed; `python -m compileall bot UI/src
  shared` — OK.
