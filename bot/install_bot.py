"""
Установка Telegram-бота: venv, зависимости, .env и рабочие папки.

Запускается из install_bot.bat. Использует только стандартную библиотеку,
поэтому работает до установки зависимостей.

Главное правило: существующий bot/.env никогда не изменяется.
Файл создаётся только при отсутствии.
"""
from __future__ import annotations

import argparse
import os
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

MIN_PYTHON = (3, 11)
BASE_DIR = Path(__file__).resolve().parent
VENV_DIR = BASE_DIR / ".venv"
LEGACY_VENV_DIR = BASE_DIR / "venv"
ENV_FILE = BASE_DIR / ".env"
REQUIREMENTS_FILE = BASE_DIR / "requirements.txt"
USERS_DOCS_DIR = BASE_DIR / "Users" / "docs"

PIP_RETRIES = "5"
PIP_TIMEOUT = "120"
PIP_MIRROR = "https://mirrors.aliyun.com/pypi/simple/"
PIP_MIRROR_HOST = "mirrors.aliyun.com"

PLACEHOLDER_TOKEN = "YOUR_BOT_TOKEN_HERE"
OLD_PLACEHOLDER_TOKEN = "YOUR_TOKEN_HERE"
API_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,}$")


def render_env_template(api_token: str) -> str:
    """Шаблон нового bot/.env. Существующий файл не трогаем."""
    return (
        "# Конфигурация бота. Файл создан install_bot.bat.\n"
        "# Правки в этом файле установщик не перезаписывает.\n"
        "\n"
        "# Токен из @BotFather. Без него бот не запустится.\n"
        f"BOT_TOKEN={PLACEHOLDER_TOKEN}\n"
        "\n"
        "# Учётка администратора UI. Пароль — только ASCII (латиница, цифры,\n"
        "# символы). Кириллица ломает compare_digest и вход в UI.\n"
        "ADMIN_LOGIN=admin\n"
        "ADMIN_PASSWORD=\n"
        "\n"
        "# Порт HTTP-API. UI ходит на этот же порт.\n"
        "API_PORT=56755\n"
        "\n"
        "# Bootstrap-токен API. Сгенерирован установщиком; UI берёт его\n"
        "# из этого же файла. Меняйте только на ASCII-строку.\n"
        f"API_TOKEN={api_token}\n"
        "\n"
        "# Адрес API для UI. Нужен при сборке EXE или для удалённого UI.\n"
        "# API_SERVER=http://127.0.0.1:56755\n"
        "\n"
        "# Сетевая папка для БД и документов. Пусто — локальная bot/Users.\n"
        "# NETWORK_SERVER=\\\\server\\share\n"
    )


def parse_env(text: str) -> dict:
    """Разобрать .env в словарь. Комментарии и пустые строки пропускаются."""
    values = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def read_env(env_file=None) -> dict:
    """Прочитать .env. Отсутствующий файл — пустой словарь."""
    path = Path(env_file or ENV_FILE)
    if not path.exists():
        return {}
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return {}
    return parse_env(text)


def is_ascii(value: str) -> bool:
    """True, если строка состоит только из ASCII-символов."""
    return all(ord(char) < 128 for char in value)


def env_warnings(values: dict) -> list:
    """Предупреждения по уже существующему .env. Файл при этом не меняется."""
    warnings = []
    token = (values.get("BOT_TOKEN") or "").strip()
    if not token or token in (PLACEHOLDER_TOKEN, OLD_PLACEHOLDER_TOKEN):
        warnings.append(
            "BOT_TOKEN не заполнен — впишите токен от @BotFather в bot/.env"
        )
    if not (values.get("ADMIN_LOGIN") or "").strip() or not (
        values.get("ADMIN_PASSWORD") or ""
    ).strip():
        warnings.append(
            "ADMIN_LOGIN/ADMIN_PASSWORD не заполнены — вход администратора в UI недоступен"
        )
    admin_password = values.get("ADMIN_PASSWORD") or ""
    if admin_password and not is_ascii(admin_password):
        warnings.append(
            "ADMIN_PASSWORD содержит не-ASCII символы — вход в UI будет падать"
        )
    api_token = values.get("API_TOKEN") or ""
    if api_token and not is_ascii(api_token):
        warnings.append(
            "API_TOKEN содержит не-ASCII символы — заголовок X-API-Token сломается"
        )
    return warnings


def ensure_env(env_file=None, api_token_factory=None, log=print):
    """Создать .env только при отсутствии.

    Возвращает (created, warnings). Существующий файл читается, но не пишется.
    """
    path = Path(env_file or ENV_FILE)
    if path.exists():
        return False, env_warnings(read_env(path))

    factory = api_token_factory or (lambda: secrets.token_urlsafe(32))
    path.write_text(render_env_template(factory()), encoding="utf-8", newline="\n")
    log(f"Создан {path.name}")
    return True, []


def python_is_supported(version_info=None) -> bool:
    """Проверить, что интерпретатор не старее MIN_PYTHON."""
    info = version_info if version_info is not None else sys.version_info
    return tuple(info[:2]) >= MIN_PYTHON


def venv_python(venv_dir) -> Path:
    """Путь к python внутри виртуального окружения."""
    venv_dir = Path(venv_dir)
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def venv_python_works(venv_dir, runner=None) -> bool:
    """Проверить, что python окружения запускается и подходит по версии."""
    python = venv_python(venv_dir)
    if not python.is_file():
        return False
    run = runner or subprocess.run
    check = (
        "import sys; sys.exit(0 if sys.version_info >= "
        f"({MIN_PYTHON[0]}, {MIN_PYTHON[1]}) else 1)"
    )
    try:
        result = run(
            [str(python), "-c", check],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return getattr(result, "returncode", 1) == 0


def remove_path(path) -> None:
    """Удалить папку окружения, если она есть."""
    shutil.rmtree(Path(path), ignore_errors=True)


def ensure_venv(base_dir=None, runner=None, run=None, log=print) -> Path:
    """Переиспользовать рабочее окружение или создать новое.

    Порядок: .venv (новое имя) → venv (старое имя) → создание .venv.
    Битое окружение удаляется и создаётся заново.
    """
    base = Path(base_dir or BASE_DIR)
    run = run or subprocess.run
    for candidate in (base / ".venv", base / "venv"):
        if not candidate.exists():
            continue
        if venv_python_works(candidate, runner):
            log(f"Использую окружение: {candidate.name}")
            return candidate
        log(f"Окружение {candidate.name} повреждено — пересоздаю")
        remove_path(candidate)

    target = base / ".venv"
    log(f"Создаю окружение {target.name}...")
    result = run(
        [sys.executable, "-m", "venv", str(target)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    if getattr(result, "returncode", 1) != 0 or not venv_python_works(target, runner):
        raise RuntimeError("Не удалось создать виртуальное окружение")
    return target


def install_dependencies(venv_dir, requirements_file=None, run=None, log=print) -> None:
    """Установить зависимости. При сбое PyPI — повторить через зеркало."""
    requirements = Path(requirements_file or REQUIREMENTS_FILE)
    if not requirements.is_file():
        raise RuntimeError(f"Не найден файл зависимостей: {requirements}")

    run = run or subprocess.run
    python = str(venv_python(venv_dir))
    pip_base = [
        python, "-m", "pip", "install",
        "--retries", PIP_RETRIES,
        "--timeout", PIP_TIMEOUT,
    ]

    log("Обновляю pip...")
    run(
        [python, "-m", "pip", "install", "--upgrade", "pip",
         "--retries", PIP_RETRIES, "--timeout", PIP_TIMEOUT],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )

    attempts = (
        ("PyPI", []),
        ("зеркало Aliyun", ["-i", PIP_MIRROR, "--trusted-host", PIP_MIRROR_HOST]),
    )
    for name, extra in attempts:
        log(f"Устанавливаю зависимости ({name})...")
        result = run(pip_base + ["-r", str(requirements)] + extra)
        if getattr(result, "returncode", 1) == 0:
            return
    raise RuntimeError("Не удалось установить зависимости ни с PyPI, ни с зеркала")


def ensure_dirs(base_dir=None, network_server=None) -> None:
    """Создать рабочие папки: локальные и, если задано, на сетевой шаре."""
    base = Path(base_dir or BASE_DIR)
    (base / "Users" / "docs").mkdir(parents=True, exist_ok=True)
    if not network_server:
        return
    try:
        available = Path(network_server).is_dir()
    except OSError:
        # Шара недоступна (нет сети, неверные учётные данные) — это не ошибка
        # установки: бот сам откатится на локальную bot/Users.
        return
    if not available:
        return
    try:
        (Path(network_server) / "bot" / "Users" / "docs").mkdir(
            parents=True, exist_ok=True
        )
    except OSError:
        pass


def main(argv=None) -> int:
    """Точка входа установщика. Возвращает код завершения."""
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser(
        description="Установка Telegram-бота URIS Consult"
    )
    parser.add_argument(
        "--no-deps",
        action="store_true",
        help="не устанавливать зависимости",
    )
    args = parser.parse_args(argv)

    print("=" * 40)
    print("      УСТАНОВКА TELEGRAM-БОТА")
    print("=" * 40)

    if not python_is_supported():
        print(
            "ОШИБКА: нужен Python "
            f"{MIN_PYTHON[0]}.{MIN_PYTHON[1]}+, запущен {sys.version.split()[0]}"
        )
        return 1

    print(f"Python: {sys.version.split()[0]}")
    try:
        venv_dir = ensure_venv()
        if not args.no_deps:
            install_dependencies(venv_dir)
        created, warnings = ensure_env()
        env_values = read_env()
        ensure_dirs(network_server=env_values.get("NETWORK_SERVER", ""))
    except (RuntimeError, OSError) as exc:
        print(f"ОШИБКА: {exc}")
        return 1

    print()
    if created:
        print("Создан bot/.env — впишите BOT_TOKEN и ADMIN_PASSWORD.")
    else:
        print("bot/.env уже существует — файл не изменялся.")
    for warning in warnings:
        print(f"ВНИМАНИЕ: {warning}")
    print()
    print("Установка завершена. Запуск: start_bot.bat")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
