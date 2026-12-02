"""
Тесты установщика бота: .env не перезаписывается, версия Python, venv.
"""
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import install_bot as installer  # noqa: E402


def _write_env(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


def test_python_is_supported_requires_311():
    assert installer.python_is_supported((3, 11))
    assert installer.python_is_supported((3, 13))
    assert not installer.python_is_supported((3, 10))
    assert not installer.python_is_supported((2, 7))


def test_parse_env_skips_comments_and_strips_quotes():
    values = installer.parse_env(
        "# комментарий\n"
        "\n"
        "BOT_TOKEN=123:abc\n"
        "API_SERVER=\"http://host:56755\"\n"
        "ADMIN_PASSWORD=\n"
    )
    assert values["BOT_TOKEN"] == "123:abc"
    assert values["API_SERVER"] == "http://host:56755"
    assert values["ADMIN_PASSWORD"] == ""


def test_missing_env_is_created_with_actual_keys(tmp_path):
    env_file = tmp_path / ".env"

    created, warnings = installer.ensure_env(
        env_file, api_token_factory=lambda: "generated_token_value_1234567890"
    )

    assert created is True
    assert warnings == []
    values = installer.read_env(env_file)
    assert values["BOT_TOKEN"] == installer.PLACEHOLDER_TOKEN
    assert values["API_TOKEN"] == "generated_token_value_1234567890"
    assert values["API_PORT"] == "56755"
    assert values["ADMIN_LOGIN"] == "admin"
    assert "ADMIN_PASSWORD" in values


def test_generated_api_token_is_ascii_and_long(tmp_path):
    env_file = tmp_path / ".env"

    installer.ensure_env(env_file)
    token = installer.read_env(env_file)["API_TOKEN"]

    assert len(token) >= 32
    assert installer.is_ascii(token)


def test_existing_env_is_not_modified(tmp_path):
    env_file = tmp_path / ".env"
    original = (
        "# мой рабочий конфиг\r\n"
        "BOT_TOKEN=123:abc\r\n"
        "ADMIN_LOGIN=root\r\n"
        "ADMIN_PASSWORD=secret\r\n"
        "API_TOKEN=tokenvalue\r\n"
        "CUSTOM_KEY=1\r\n"
    )
    env_file.write_bytes(original.encode("utf-8"))

    created, warnings = installer.ensure_env(
        env_file, api_token_factory=lambda: "new-token"
    )

    assert created is False
    assert warnings == []
    assert env_file.read_bytes() == original.encode("utf-8")


def test_readonly_env_is_not_modified(tmp_path):
    env_file = tmp_path / ".env"
    original = "BOT_TOKEN=123:abc\nADMIN_LOGIN=admin\nADMIN_PASSWORD=secret\n"
    env_file.write_bytes(original.encode("utf-8"))
    os.chmod(env_file, stat.S_IREAD)
    try:
        created, _ = installer.ensure_env(env_file)
        assert created is False
        assert env_file.read_bytes() == original.encode("utf-8")
    finally:
        os.chmod(env_file, stat.S_IWRITE)


def test_env_warnings_report_placeholders_and_non_ascii(tmp_path):
    env_file = tmp_path / ".env"
    _write_env(
        env_file,
        "BOT_TOKEN=YOUR_BOT_TOKEN_HERE\n"
        "ADMIN_LOGIN=\n"
        "ADMIN_PASSWORD=пароль\n"
        "API_TOKEN=токен\n",
    )

    created, warnings = installer.ensure_env(env_file)
    text = "\n".join(warnings)

    assert created is False
    assert "BOT_TOKEN" in text
    assert "ADMIN_LOGIN/ADMIN_PASSWORD" in text
    assert "ADMIN_PASSWORD содержит не-ASCII" in text
    assert "API_TOKEN содержит не-ASCII" in text


def test_ensure_venv_reuses_working_environment(tmp_path, monkeypatch):
    venv = tmp_path / ".venv"
    venv.mkdir()
    monkeypatch.setattr(
        installer, "venv_python_works", lambda path, runner=None: True
    )

    def fail_run(*args, **kwargs):
        raise AssertionError("рабочее окружение не должно пересоздаваться")

    result = installer.ensure_venv(
        tmp_path, runner=fail_run, run=fail_run, log=lambda *_: None
    )

    assert result == venv


def test_ensure_venv_reuses_legacy_venv(tmp_path, monkeypatch):
    legacy = tmp_path / "venv"
    legacy.mkdir()
    monkeypatch.setattr(
        installer, "venv_python_works", lambda path, runner=None: True
    )

    result = installer.ensure_venv(
        tmp_path, run=lambda *a, **k: None, log=lambda *_: None
    )

    assert result == legacy


def test_ensure_venv_recreates_broken_environment(tmp_path, monkeypatch):
    venv = tmp_path / ".venv"
    venv.mkdir()
    (venv / "old.txt").write_text("old", encoding="utf-8")

    def fake_works(path, runner=None):
        return (Path(path) / "created.txt").exists()

    def fake_run(args, **kwargs):
        assert not venv.exists()
        venv.mkdir()
        (venv / "created.txt").write_text("new", encoding="utf-8")
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(installer, "venv_python_works", fake_works)

    result = installer.ensure_venv(
        tmp_path, runner=fake_run, run=fake_run, log=lambda *_: None
    )

    assert result == venv
    assert (venv / "created.txt").exists()
    assert not (venv / "old.txt").exists()


def test_install_dependencies_falls_back_to_mirror(tmp_path):
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if "-r" in args:
            ok = "--trusted-host" in args
            return subprocess.CompletedProcess(args, 0 if ok else 1)
        return subprocess.CompletedProcess(args, 0)

    installer.install_dependencies(
        tmp_path / ".venv", run=fake_run, log=lambda *_: None
    )

    install_calls = [call for call in calls if "-r" in call]
    assert len(install_calls) == 2
    assert "--trusted-host" in install_calls[1]


def test_install_dependencies_raises_when_all_indexes_fail(tmp_path):
    def fake_run(args, **kwargs):
        return subprocess.CompletedProcess(args, 1)

    with pytest.raises(RuntimeError):
        installer.install_dependencies(
            tmp_path / ".venv", run=fake_run, log=lambda *_: None
        )


def test_ensure_dirs_creates_local_users_docs(tmp_path):
    installer.ensure_dirs(tmp_path, network_server=None)

    assert (tmp_path / "Users" / "docs").is_dir()


def test_ensure_dirs_ignores_unreachable_network_server(tmp_path, monkeypatch):
    def unreachable(self):
        raise OSError("network path is unavailable")

    monkeypatch.setattr(installer.Path, "is_dir", unreachable)

    installer.ensure_dirs(tmp_path, network_server=r"\\144.76.70.246\urisconsult")

    assert os.path.isdir(tmp_path / "Users" / "docs")


def test_main_rejects_old_python(monkeypatch):
    monkeypatch.setattr(sys, "version_info", (3, 10, 0))

    assert installer.main([]) == 1
