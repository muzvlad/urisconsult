# -*- coding: utf-8 -*-
"""
Скрипт для создания исполняемого файла из Python приложения.
Поддерживает новую модульную структуру в src/.
"""

import subprocess
import sys
import os
import csv
import json
import shutil
import re
import time
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
EXE_NAME = "[Search]Driver"
EXE_PATH = BASE_DIR / "dist" / f"{EXE_NAME}.exe"


def install_pyinstaller() -> bool:
    """Установка PyInstaller если он не установлен."""
    try:
        import PyInstaller
        print("PyInstaller already installed")
        return True
    except ImportError:
        print("Installing PyInstaller...")
        result = subprocess.run([sys.executable, "-m", "pip", "install", "pyinstaller"],
                                capture_output=True, text=True, encoding='utf-8')
        if result.returncode == 0:
            print("PyInstaller successfully installed")
            return True
        else:
            print("Error installing PyInstaller:")
            print(result.stderr)
            return False


def clean_build_dirs() -> bool:
    """Очистка папок сборки. False — что-то удалить не удалось."""
    ok = True
    for dir_name in ['build', 'dist', '__pycache__']:
        path = BASE_DIR / dir_name
        if not path.exists():
            continue
        try:
            shutil.rmtree(path)
            print(f"Cleaned: {dir_name}/")
        except OSError as e:
            # Показать, какой именно файл заблокирован
            print(f"[WARN] Не удалось удалить {dir_name}/: {e}")
            _find_locked_files(path)
            # Попробовать удалить файлы по одному
            if _delete_tree_item_by_item(path):
                print(f"Cleaned (by item): {dir_name}/")
            else:
                ok = False

    # Удаляем .spec файлы только в папке UI, не в текущем каталоге запуска
    for file in BASE_DIR.glob('*.spec'):
        try:
            file.unlink()
            print(f"Cleaned: {file.name}")
        except OSError as e:
            print(f"[WARN] Не удалось удалить {file.name}: {e}")
            ok = False
    return ok


def _find_locked_files(root: Path) -> None:
    """Найти и показать заблокированные файлы в дереве."""
    for item in root.rglob('*'):
        if item.is_file():
            try:
                os.rename(str(item), str(item))
            except OSError as e:
                print(f"       [LOCKED] {item.relative_to(root)}: {e}")

    # Проверить, не заблокирована ли сама папка
    try:
        os.rename(str(root), str(root))
    except OSError as e:
        print(f"       [LOCKED] сама папка {root.name}: {e}")


def _who_locks_folder(root: Path) -> list[str]:
    """Вернуть список строк: PID имя_процесса — что держит папку/файлы (Windows)."""
    if os.name != 'nt':
        return []
    lockers = []
    try:
        # 1. handle.exe (Sysinternals), если есть в PATH
        where = shutil.which('handle')
        if where:
            result = subprocess.run(
                [where, '-p', str(root)],
                capture_output=True, text=True, encoding='cp866', errors='replace', timeout=15
            )
            for line in result.stdout.splitlines():
                if str(root) in line:
                    lockers.append(line.strip())
            if lockers:
                return lockers
    except (OSError, subprocess.SubprocessError):
        pass

    # 2. openfiles.exe (встроен в Windows) — показывает открытые файлы по сети/локально
    try:
        result = subprocess.run(
            ['openfiles', '/query', '/fo', 'csv', '/nh'],
            capture_output=True, text=True, encoding='cp866', errors='replace', timeout=15
        )
        for row in csv.reader(result.stdout.splitlines()):
            if len(row) >= 3 and str(root) in row[2]:
                lockers.append(f"PID {row[0]}  File: {row[2]}")
        if lockers:
            return lockers
    except (OSError, subprocess.SubprocessError):
        pass

    # 3. PowerShell Get-Handle (Windows 10+)
    try:
        path_escaped = str(root).replace('\\', '\\\\')
        ps_script = f'''
$path = "{path_escaped}"
Get-Process | ForEach-Object {{
    $proc = $_
    try {{
        $handles = Get-Handle -ProcessId $proc.Id -ErrorAction SilentlyContinue 2>$null | Where-Object {{ $_.Path -like "*$path*" }}
        if ($handles) {{
            Write-Host "PID $($proc.Id)  $($proc.ProcessName)"
            $handles | ForEach-Object {{ Write-Host "    $($_.Type)  $($_.Path)" }}
        }}
    }} catch {{}}
}}
'''
        result = subprocess.run(
            ['powershell', '-NoProfile', '-Command', ps_script],
            capture_output=True, text=True, encoding='cp866', errors='replace', timeout=30
        )
        for line in result.stdout.splitlines():
            line = line.strip()
            if line:
                lockers.append(line)
    except (OSError, subprocess.SubprocessError):
        pass
    return lockers


def _delete_tree_item_by_item(root: Path) -> bool:
    """Пытаться удалить файлы и папки по одному, пропуская заблокированные."""
    all_ok = True
    # Сначала файлы
    for item in sorted(root.rglob('*'), key=lambda p: len(p.parts), reverse=True):
        if item.is_file():
            try:
                item.unlink()
            except OSError:
                all_ok = False
    # Потом папки (снизу вверх)
    for item in sorted(root.rglob('*'), key=lambda p: len(p.parts), reverse=True):
        if item.is_dir():
            try:
                item.rmdir()
            except OSError:
                all_ok = False
    # В финале — сама корневая папка
    try:
        root.rmdir()
    except OSError:
        all_ok = False
    return all_ok


def running_pids(exe_path: Path | None = None) -> list[str]:
    """PID запущенных копий собранного EXE (только Windows)."""
    path = Path(exe_path or EXE_PATH)
    if os.name != 'nt':
        return []
    try:
        result = subprocess.run(
            ['tasklist', '/FO', 'CSV', '/NH', '/FI', f'IMAGENAME eq {path.name}'],
            capture_output=True, text=True, encoding='cp866', errors='replace',
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return []

    pids = []
    for row in csv.reader(result.stdout.splitlines()):
        if len(row) >= 2 and row[0].lower() == path.name.lower():
            pid = row[1].strip()
            if pid.isdigit():
                pids.append(pid)
    return pids


def stop_running_exe(exe_path: Path | None = None) -> bool:
    """Закрыть запущенный EXE, чтобы PyInstaller мог перезаписать файл.

    Сразу принудительно (/F), ждём до 5 сек.
    True — процессов не осталось.
    """
    path = Path(exe_path or EXE_PATH)
    pids = running_pids(path)
    if not pids:
        return True

    print(f"[INFO] {path.name} запущен (PID {', '.join(pids)}) — принудительно закрываю...")
    try:
        subprocess.run(
            ['taskkill', '/F', '/IM', path.name],
            capture_output=True, text=True, timeout=20
        )
    except (OSError, subprocess.SubprocessError):
        pass

    for _ in range(10):
        time.sleep(0.5)
        if not running_pids(path):
            print(f"[INFO] {path.name} успешно закрыт")
            return True
    print(f"[WARN] {path.name} не удалось закрыть за 5 сек")
    return False


def prepare_build() -> bool:
    """Освободить dist/build. False — файлы заняты и закрыть их не удалось."""
    for attempt in range(5):  # больше попыток
        if clean_build_dirs():
            return True
        if attempt == 0:
            # Попробовать закрыть наш EXE
            if stop_running_exe():
                continue
        # Показать, кто держит папку
        lockers = _who_locks_folder(BASE_DIR / 'dist')
        if lockers:
            print(f"[INFO] Папку dist держат:")
            for line in lockers:
                print(f"       {line}")
        else:
            print(f"[INFO] Попытка {attempt + 1}/5: папка dist занята (нет PID в tasklist/handle)")
        time.sleep(2.0)  # больше пауза — дать антивирусу/индексатору отпустить

    # Последняя попытка: переименовать занятую папку dist в dist.old.<timestamp>
    dist = BASE_DIR / 'dist'
    if dist.exists():
        old_name = BASE_DIR / f'dist.old.{int(time.time())}'
        try:
            dist.rename(old_name)
            print(f"[INFO] Папка dist переименована в {old_name.name} — PyInstaller создаст новую.")
            build = BASE_DIR / 'build'
            if build.exists():
                try:
                    shutil.rmtree(build, ignore_errors=True)
                except OSError:
                    pass
            return True
        except OSError as e:
            print(f"[WARN] Не удалось переименовать dist: {e}")

    # Фоллбек: собрать в временную папку
    print("[INFO] Пробую собрать во временную директорию...")
    return False  # вызовет фоллбек в create_executable


def write_version_from_changelog() -> str:
    """
    Прочитать последнюю версию из docs_project/CHANGELOG.md
    и записать её в UI/src/_version.py для встраивания в EXE.
    Возвращает строку версии (например "1.28").
    """
    base_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(base_dir)  # корень проекта
    changelog_path = os.path.join(project_root, 'docs_project', 'CHANGELOG.md')
    version_py = os.path.join(base_dir, 'src', '_version.py')

    version = "0.0.0-dev"
    if os.path.exists(changelog_path):
        try:
            with open(changelog_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    m = re.match(r'^##\s+v?(\d+(?:\.\d+)+)', line)
                    if m:
                        version = m.group(1)
                        break
        except Exception as e:
            print(f"[WARN] Не удалось прочитать CHANGELOG.md: {e}")

    try:
        with open(version_py, "w", encoding="utf-8") as f:
            f.write(f'# Auto-generated by build_exe.py — не редактировать вручную\n')
            f.write(f'APP_VERSION = "{version}"\n')
        print(f"Версия из CHANGELOG.md записана в _version.py: {version}")
    except Exception as e:
        print(f"[WARN] Не удалось записать _version.py: {e}")

    return version


def _read_env_value(env_path: str, key: str) -> str:
    """Значение ключа из .env-файла. Кавычки и BOM снимаются."""
    if not os.path.exists(env_path):
        return ""
    try:
        with open(env_path, "r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line.startswith(f"{key}="):
                    continue
                value = line.split("=", 1)[1].strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                    value = value[1:-1]
                return value
    except OSError:
        pass
    return ""


def read_build_api_token(env_path: str | None = None) -> tuple[str, str]:
    """
    Прочитать API-токен для вшивки в EXE.

    Приоритет: переменная окружения UI_BUILD_API_TOKEN → API_TOKEN →
    строка API_TOKEN= в bot/.env. Возвращает (токен, источник).
    """
    for name in ("UI_BUILD_API_TOKEN", "API_TOKEN"):
        value = os.environ.get(name, "").strip()
        if value:
            return value, f"переменная окружения {name}"
    if env_path is None:
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env_path = os.path.join(project_root, "bot", ".env")
    token = _read_env_value(env_path, "API_TOKEN")
    if token:
        return token, os.path.basename(os.path.dirname(env_path)) + "/.env"
    return "", ""


def read_build_api_server(env_path: str | None = None) -> tuple[str, str]:
    """
    Прочитать адрес API-сервера для вшивки в EXE.

    Приоритет: переменная окружения UI_BUILD_API_SERVER → API_SERVER →
    строка API_SERVER= в bot/.env. Возвращает (адрес, источник).
    """
    for name in ("UI_BUILD_API_SERVER", "API_SERVER"):
        value = os.environ.get(name, "").strip()
        if value:
            return value, f"переменная окружения {name}"
    if env_path is None:
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env_path = os.path.join(project_root, "bot", ".env")
    server = _read_env_value(env_path, "API_SERVER")
    if server:
        return server, os.path.basename(os.path.dirname(env_path)) + "/.env"
    return "", ""


def write_api_secret(token: str, server: str = "", target: str | None = None) -> str:
    """Создать сгенерированный модуль с токеном и адресом API — он уедет в бандл EXE."""
    if target is None:
        target = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "src", "_api_secret.py")
    with open(target, "w", encoding="utf-8") as f:
        f.write("# Auto-generated by build_exe.py — не редактировать вручную\n")
        f.write(f"API_TOKEN = {json.dumps(token)}\n")
        f.write(f"API_SERVER = {json.dumps(server)}\n")
    return target


def remove_api_secret(target: str | None = None) -> None:
    """Удалить сгенерированный модуль — секрет не должен лежать в исходниках."""
    if target is None:
        target = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "src", "_api_secret.py")
    try:
        os.remove(target)
    except OSError:
        pass


def create_executable(dist_dir: Path | None = None) -> bool:
    """Создание полностью автономного exe файла.

    Если dist_dir задан — собирать туда (фоллбек), иначе в BASE_DIR/dist.
    """
    if not install_pyinstaller():
        return False

    try:
        base_dir = BASE_DIR
        project_root = base_dir.parent
        src_dir = base_dir / 'src'
        bot_config_dir = project_root / 'bot' / 'config'
        fonts_dir = base_dir / 'assets' / 'fonts'
        icon_ico_path = base_dir / 'icon.ico'
        icon_png_path = base_dir / 'icon.png'
        db_viewer = base_dir / 'db_viewer.py'

        target_dist = Path(dist_dir) if dist_dir else base_dir / 'dist'

        cmd = [
            sys.executable, '-m', 'PyInstaller',
            '--onefile',
            '--windowed',
            '--name=[Search]Driver',
            f'--icon={icon_ico_path}',
            '--noconfirm',
            '--clean',
            f'--distpath={target_dist}',
            f'--workpath={base_dir / "build"}',
            f'--specpath={base_dir}',
            f'--add-data={src_dir}{os.pathsep}src',
            f'--add-data={bot_config_dir}{os.pathsep}bot_config',
            f'--add-data={fonts_dir}{os.pathsep}fonts',
            f'--add-data={icon_ico_path}{os.pathsep}.',
            f'--add-data={icon_png_path}{os.pathsep}.',
            f'--paths={project_root}',
            '--hidden-import=tkinter',
            '--hidden-import=PIL',
            '--hidden-import=PIL.Image',
            '--hidden-import=PIL.ImageTk',
            '--hidden-import=PIL._tkinter_finder',
            '--hidden-import=reportlab',
            '--hidden-import=reportlab.pdfgen',
            '--hidden-import=reportlab.lib.pagesizes',
            '--hidden-import=reportlab.pdfbase',
            '--hidden-import=reportlab.pdfbase.ttfonts',
            '--hidden-import=reportlab.lib.utils',
            '--hidden-import=urllib.request',
            '--hidden-import=urllib.parse',
            '--hidden-import=json',
            '--hidden-import=threading',
            '--hidden-import=concurrent.futures',
            '--hidden-import=src',
            '--hidden-import=src.config',
            '--hidden-import=src._api_secret',
            '--hidden-import=src.api_client',
            '--hidden-import=src.auth_session',
            '--hidden-import=src.permissions',
            '--hidden-import=src.models',
            '--hidden-import=src.services',
            '--hidden-import=src.widgets',
            '--hidden-import=src.dialogs',
            '--hidden-import=src.main',
            '--hidden-import=src.logging_config',
            '--hidden-import=shared',
            '--hidden-import=fitz',
            '--hidden-import=openpyxl',
            '--hidden-import=et_xmlfile',
            str(db_viewer)
        ]

        print("\n" + "=" * 50)
        print("Creating executable...")
        print("=" * 50)
        print(f"Dist path: {target_dist}")
        print("Command:", ' '.join(cmd))

        result = subprocess.run(cmd, cwd=base_dir, encoding='utf-8', errors='replace')

        if result.returncode == 0:
            exe_path = target_dist / '[Search]Driver.exe'
            if exe_path.exists():
                size_mb = exe_path.stat().st_size / 1024 / 1024
                print(f"\nExecutable created successfully!")
                print(f"Path: {exe_path}")
                print(f"Size: {size_mb:.1f} MB")
                print(f"\nFile can run on any Windows computer without Python!")
                return True
            else:
                print("Executable not found after build")
                return False
        else:
            print("Error creating exe file (see PyInstaller output above)")
            return False

    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
        return False


def main():
    print("=" * 50)
    print("Build URIS Consult DB Viewer to EXE")
    print("=" * 50)

    # СНАЧАЛА: убить любые запущенные копии нашего EXE
    print("[INFO] Проверка и закрытие запущенных копий [Search]Driver.exe...")
    stop_running_exe()

    # Записать версию из CHANGELOG.md в код перед сборкой
    app_version = write_version_from_changelog()
    print(f"Сборка версии: {app_version}")

    # Подготовить папки: почистить dist/build
    prepared = prepare_build()

    token, source = read_build_api_token()
    if token:
        print(f"API-токен вшивается в EXE (источник: {source}, значение скрыто)")
    else:
        print("[ВНИМАНИЕ] API-токен не найден — EXE будет без встроенного токена.")
        print("          Задайте UI_BUILD_API_TOKEN или API_TOKEN в окружении,")
        print("          либо строку API_TOKEN= в bot/.env и пересоберите.")

    server, server_source = read_build_api_server()
    if server:
        print(f"API_SERVER вшивается в EXE: {server} (источник: {server_source})")
    else:
        print("[ВНИМАНИЕ] API_SERVER не найден — EXE потребует .env рядом или")
        print("          переменную окружения API_SERVER. Задайте UI_BUILD_API_SERVER,")
        print("          API_SERVER в окружении или строку API_SERVER= в bot/.env.")

    try:
        write_api_secret(token, server)

        if prepared:
            # Обычная сборка в BASE_DIR/dist
            if create_executable():
                print("\nDone! Application built to exe file.")
                print("File is in 'dist' folder")
            else:
                print("\nError creating exe file.")
        else:
            # Фоллбек: собрать во временную папку
            import tempfile
            with tempfile.TemporaryDirectory(prefix='uris_build_') as tmp:
                tmp_dist = Path(tmp) / 'dist'
                print(f"[INFO] Обычная dist недоступна — собираю во временную папку: {tmp_dist}")
                if create_executable(dist_dir=tmp_dist):
                    exe_src = tmp_dist / '[Search]Driver.exe'
                    target = BASE_DIR / 'dist' / '[Search]Driver.exe'
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(exe_src, target)
                    size_mb = target.stat().st_size / 1024 / 1024
                    print(f"\nExecutable created successfully (via temp)!")
                    print(f"Path: {target}")
                    print(f"Size: {size_mb:.1f} MB")
                else:
                    print("\nError creating exe file even in temp directory.")

    finally:
        remove_api_secret()

    input("\nPress Enter to exit...")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"\nFATAL ERROR: {e}")
        import traceback
        traceback.print_exc()
        input("\nPress Enter to exit...")