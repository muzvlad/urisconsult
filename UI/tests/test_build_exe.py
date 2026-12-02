"""Тесты вшивки API-токена в собранный EXE (спека 061)."""
import ast
import os
import subprocess

import build_exe


class TestReadBuildApiToken:
    def test_from_environment(self, monkeypatch):
        monkeypatch.delenv("API_TOKEN", raising=False)
        monkeypatch.setenv("UI_BUILD_API_TOKEN", "env-token")
        token, source = build_exe.read_build_api_token(env_path="")
        assert token == "env-token"
        assert "UI_BUILD_API_TOKEN" in source

    def test_api_token_env_is_second_source(self, monkeypatch):
        monkeypatch.delenv("UI_BUILD_API_TOKEN", raising=False)
        monkeypatch.setenv("API_TOKEN", "plain-env-token")
        token, source = build_exe.read_build_api_token(env_path="")
        assert token == "plain-env-token"
        assert "API_TOKEN" in source

    def test_from_bot_env_file(self, monkeypatch, tmp_path):
        monkeypatch.delenv("UI_BUILD_API_TOKEN", raising=False)
        monkeypatch.delenv("API_TOKEN", raising=False)
        env_path = tmp_path / ".env"
        env_path.write_text("BOT_TOKEN=123:abc\nAPI_TOKEN=file-token\n", encoding="utf-8")
        token, source = build_exe.read_build_api_token(env_path=str(env_path))
        assert token == "file-token"
        assert source.endswith(".env")

    def test_quotes_are_stripped(self, monkeypatch, tmp_path):
        monkeypatch.delenv("UI_BUILD_API_TOKEN", raising=False)
        monkeypatch.delenv("API_TOKEN", raising=False)
        env_path = tmp_path / ".env"
        env_path.write_text('API_TOKEN="file-token"\n', encoding="utf-8")
        token, _ = build_exe.read_build_api_token(env_path=str(env_path))
        assert token == "file-token"

    def test_token_missing(self, monkeypatch, tmp_path):
        monkeypatch.delenv("UI_BUILD_API_TOKEN", raising=False)
        monkeypatch.delenv("API_TOKEN", raising=False)
        token, source = build_exe.read_build_api_token(
            env_path=str(tmp_path / "missing.env"))
        assert token == ""
        assert source == ""


class TestReadBuildApiServer:
    def test_from_environment(self, monkeypatch):
        monkeypatch.delenv("API_SERVER", raising=False)
        monkeypatch.setenv("UI_BUILD_API_SERVER", "http://env-server:56755")
        server, source = build_exe.read_build_api_server(env_path="")
        assert server == "http://env-server:56755"
        assert "UI_BUILD_API_SERVER" in source

    def test_api_server_env_is_second_source(self, monkeypatch):
        monkeypatch.delenv("UI_BUILD_API_SERVER", raising=False)
        monkeypatch.setenv("API_SERVER", "http://plain-env:56755")
        server, source = build_exe.read_build_api_server(env_path="")
        assert server == "http://plain-env:56755"
        assert "API_SERVER" in source

    def test_from_bot_env_file(self, monkeypatch, tmp_path):
        monkeypatch.delenv("UI_BUILD_API_SERVER", raising=False)
        monkeypatch.delenv("API_SERVER", raising=False)
        env_path = tmp_path / ".env"
        env_path.write_text("API_SERVER=http://file-server:56755\n", encoding="utf-8")
        server, source = build_exe.read_build_api_server(env_path=str(env_path))
        assert server == "http://file-server:56755"
        assert source.endswith(".env")

    def test_quotes_are_stripped(self, monkeypatch, tmp_path):
        monkeypatch.delenv("UI_BUILD_API_SERVER", raising=False)
        monkeypatch.delenv("API_SERVER", raising=False)
        env_path = tmp_path / ".env"
        env_path.write_text('API_SERVER="http://quoted:56755"\n', encoding="utf-8")
        server, _ = build_exe.read_build_api_server(env_path=str(env_path))
        assert server == "http://quoted:56755"

    def test_server_missing(self, monkeypatch, tmp_path):
        monkeypatch.delenv("UI_BUILD_API_SERVER", raising=False)
        monkeypatch.delenv("API_SERVER", raising=False)
        server, source = build_exe.read_build_api_server(
            env_path=str(tmp_path / "missing.env"))
        assert server == ""
        assert source == ""


class TestApiSecretFile:
    def test_write_and_remove(self, tmp_path):
        target = str(tmp_path / "_api_secret.py")
        build_exe.write_api_secret("secret-token", "http://builtin:56755", target=target)
        with open(target, encoding="utf-8") as f:
            content = f.read()
        assert "secret-token" in content
        assert "http://builtin:56755" in content
        build_exe.remove_api_secret(target=target)
        assert not os.path.exists(target)

    def test_write_without_server(self, tmp_path):
        target = str(tmp_path / "_api_secret.py")
        build_exe.write_api_secret("secret-token", target=target)
        with open(target, encoding="utf-8") as f:
            content = f.read()
        assert 'API_SERVER = ""' in content

    def test_remove_missing_file_is_safe(self, tmp_path):
        build_exe.remove_api_secret(target=str(tmp_path / "_api_secret.py"))

    def test_generated_module_is_valid_python(self, tmp_path):
        target = str(tmp_path / "_api_secret.py")
        build_exe.write_api_secret('to"ken\\x', target=target)
        with open(target, encoding="utf-8") as f:
            module = ast.parse(f.read())
        value = ast.literal_eval(module.body[0].value)
        assert value == 'to"ken\\x'


class TestPrepareBuild:
    def test_running_pids_parses_tasklist(self, monkeypatch):
        output = '"[Search]Driver.exe","1234","Console","1","12 345 КБ"\r\n'
        monkeypatch.setattr(build_exe.os, "name", "nt")
        monkeypatch.setattr(
            build_exe.subprocess, "run",
            lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=output, stderr=""),
        )
        assert build_exe.running_pids() == ["1234"]

    def test_running_pids_empty(self, monkeypatch):
        monkeypatch.setattr(build_exe.os, "name", "nt")
        monkeypatch.setattr(
            build_exe.subprocess, "run",
            lambda *a, **k: subprocess.CompletedProcess(
                a, 0, stdout="INFO: No tasks are running\r\n", stderr=""),
        )
        assert build_exe.running_pids() == []

    def test_stop_running_exe_uses_taskkill(self, monkeypatch):
        calls = []
        state = {"pids": ["111"]}

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if cmd[0] == "tasklist":
                out = (
                    '"[Search]Driver.exe","111","Console","1","1 КБ"\r\n'
                    if state["pids"] else "INFO: No tasks are running\r\n"
                )
                return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
            if cmd[0] == "taskkill":
                state["pids"] = []
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        monkeypatch.setattr(build_exe.os, "name", "nt")
        monkeypatch.setattr(build_exe.subprocess, "run", fake_run)
        monkeypatch.setattr(build_exe.time, "sleep", lambda *_: None)

        assert build_exe.stop_running_exe() is True
        assert any(call[0] == "taskkill" for call in calls)

    def test_prepare_build_cleans_when_free(self, monkeypatch):
        monkeypatch.setattr(build_exe, "clean_build_dirs", lambda: True)
        assert build_exe.prepare_build() is True

    def test_prepare_build_fails_when_locked(self, monkeypatch, tmp_path):
        monkeypatch.setattr(build_exe, "clean_build_dirs", lambda: False)
        monkeypatch.setattr(build_exe, "stop_running_exe", lambda: True)
        monkeypatch.setattr(build_exe.time, "sleep", lambda *_: None)
        monkeypatch.setattr(build_exe, "BASE_DIR", tmp_path)
        # dist не существует — rename не сработает
        assert build_exe.prepare_build() is False

    def test_clean_build_dirs_reports_locked_file(self, tmp_path, monkeypatch):
        dist = tmp_path / "dist"
        dist.mkdir()
        (dist / "locked.exe").write_text("x", encoding="utf-8")
        monkeypatch.setattr(build_exe, "BASE_DIR", tmp_path)

        def fail(path):
            raise PermissionError("locked")

        monkeypatch.setattr(build_exe.shutil, "rmtree", fail)
        # item-by-item deletion should succeed in test env
        assert build_exe.clean_build_dirs() is True
