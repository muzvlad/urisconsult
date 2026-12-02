# Спека 066 — сборка UI EXE при занятом файле

## Проблема

На сервере сборка `UI/build_exe.bat` падает:

```
PermissionError: [WinError 5] Отказано в доступе:
'C:\telegram\data\urisconsult\UI\dist\[Search]Driver.exe'
```

PyInstaller не может удалить старый EXE, потому что файл занят: приложение
запущено (в том числе свёрнутым), либо файл держит антивирус. `build_exe.bat`
делает `rmdir /s /q dist 2>nul` и молча продолжает, а `build_exe.py` чистит
каталоги через `shutil.rmtree(..., ignore_errors=True)` — ошибка нигде не
видна до самого PyInstaller.

## Решение

1. `UI/build_exe.py`:
   - `running_pids()` — PID запущенных копий `[Search]Driver.exe` через
     `tasklist /FO CSV`;
   - `stop_running_exe()` — закрыть приложение: сначала обычный `taskkill`
     (штатное закрытие), затем `/F`; ждать до 5 секунд;
   - `prepare_build()` — закрыть EXE и очистить `dist`/`build` с повторами;
     если освободить не удалось — понятная ошибка и выход без запуска
     PyInstaller;
   - `clean_build_dirs()` возвращает результат, не скрывает ошибки и удаляет
     `.spec` только в папке `UI`, а не в текущем каталоге запуска.
2. `UI/build_exe.bat`: убрано молчаливое `rmdir`/`del` — очисткой управляет
   Python и сообщает причину.
3. `bot/install_bot.py`: недоступная сетевая шара в `NETWORK_SERVER`
   (`WinError 1326`) больше не валит установку. Локальные `Users/docs`
   создаются, бот сам откатится на локальную БД. `main` ловит `OSError`.
4. Тесты:
   - `UI/tests/test_build_exe.py` — разбор `tasklist`, вызов `taskkill`,
     успешная и неуспешная очистка;
   - `bot/tests/test_install_bot.py` — недоступный `NETWORK_SERVER` не мешает
     созданию локальных папок.

## Критерии приёмки

- Запущенный `[Search]Driver.exe` закрывается перед сборкой, сборка проходит.
- Если файл занят и закрыть не удалось — сообщение называет файл и действие,
  PyInstaller не запускается.
- Недоступная шара в `.env` не прерывает установку бота.
- `python -m pytest -q` зелёный.
