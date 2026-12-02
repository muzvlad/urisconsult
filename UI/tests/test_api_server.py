"""Тесты адреса API: приоритет источников (спека 064)."""
import sys
import types

import pytest

from src import config as config_module
from src.config import _builtin_api_server, _get_api_server


class TestServerPriority:
    """env var > .env рядом с EXE > адрес, вшитый в EXE > ошибка."""

    def test_env_var_wins(self, monkeypatch):
        monkeypatch.setenv("API_SERVER", "http://env-server:56755")
        monkeypatch.setattr(config_module, "_read_env_value",
                            lambda key: "http://file-server:56755")
        monkeypatch.setattr(config_module, "_builtin_api_server",
                            lambda: "http://builtin:56755")
        assert _get_api_server() == "http://env-server:56755"

    def test_env_file_wins_over_builtin(self, monkeypatch):
        monkeypatch.delenv("API_SERVER", raising=False)
        monkeypatch.setattr(config_module, "_read_env_value",
                            lambda key: "http://file-server:56755")
        monkeypatch.setattr(config_module, "_builtin_api_server",
                            lambda: "http://builtin:56755")
        assert _get_api_server() == "http://file-server:56755"

    def test_builtin_used_as_last_resort(self, monkeypatch):
        monkeypatch.delenv("API_SERVER", raising=False)
        monkeypatch.setattr(config_module, "_read_env_value", lambda key: "")
        monkeypatch.setattr(config_module, "_builtin_api_server",
                            lambda: "http://builtin:56755")
        assert _get_api_server() == "http://builtin:56755"

    def test_no_server_anywhere_raises(self, monkeypatch):
        monkeypatch.delenv("API_SERVER", raising=False)
        monkeypatch.setattr(config_module, "_read_env_value", lambda key: "")
        monkeypatch.setattr(config_module, "_builtin_api_server", lambda: "")
        with pytest.raises(RuntimeError):
            _get_api_server()


class TestBuiltinServer:
    def test_reads_generated_module(self, monkeypatch):
        module = types.ModuleType("src._api_secret")
        module.API_SERVER = "http://builtin:56755"
        monkeypatch.setitem(sys.modules, "src._api_secret", module)
        assert _builtin_api_server() == "http://builtin:56755"

    def test_missing_module_returns_empty(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "src._api_secret", None)
        assert _builtin_api_server() == ""
