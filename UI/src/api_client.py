"""
HTTP client for the URIS Consult API server.
Uses only stdlib: urllib, json, pathlib.
"""
from __future__ import annotations
import json
import logging
import os
import urllib.request
import urllib.error
import urllib.parse
import time
from pathlib import Path
from typing import Optional, List, Dict, Any, Callable

from src.models import Worker

logger = logging.getLogger(__name__)


class APIError(Exception):
    """Ошибка HTTP-ответа API с кодом и текстом сервера."""

    def __init__(self, code: int, message: str = ""):
        super().__init__(f"HTTP {code}: {message}" if message else f"HTTP {code}")
        self.code = code
        self.message = message


def _error_text(e: urllib.error.HTTPError) -> str:
    """Текст ошибки из тела ответа API."""
    try:
        body = e.read().decode("utf-8", errors="replace")
        data = json.loads(body)
        if isinstance(data, dict):
            return str(data.get("error", body))
    except Exception:
        pass
    return getattr(e, "reason", "") or ""


class APIClient:
    """Drop-in replacement for DatabaseService that talks to the API server."""

    # Метаданные кэша (ETag, Last-Modified) хранятся рядом с файлом
    CACHE_META_SUFFIX = ".meta.json"

    def __init__(self, base_url: str, token: str = ""):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.session_token: str = ""
        # Вызывается при ответе сервера 401/403: сессия истекла или вытеснена
        # новым входом (политика — одна сессия на логин).
        self.on_unauthorized: Optional[Callable[[int], None]] = None
        self._cache_dir = Path(os.path.expanduser("~")) / ".urisconsult_cache"
        self._cache_dir.mkdir(exist_ok=True)

    @staticmethod
    def _request_timeout() -> float:
        """Таймаут запроса из конфига; при ошибке — безопасное значение."""
        try:
            from src.config import get_config
            return float(get_config().db_timeout)
        except Exception:
            return 10.0

    def _notify_unauthorized(self, code: int) -> None:
        """Сообщить приложению об истечении сессии (401/403)."""
        if code not in (401, 403):
            return
        callback = self.on_unauthorized
        if callback is None:
            return
        try:
            callback(code)
        except Exception:
            logger.warning("on_unauthorized callback failed", exc_info=True)

    def _open(self, req: urllib.request.Request, timeout: Optional[float] = None):
        """Открыть запрос с bootstrap-токеном и сессией пользователя."""
        if timeout is None:
            timeout = self._request_timeout()
        if self.token:
            req.add_header("X-API-Token", self.token)
        if self.session_token:
            req.add_header("X-Session-Token", self.session_token)
        
        # Логируем запрос для диагностики
        try:
            from src.logging_config import diagnostic_log
            diagnostic_log(f"API REQUEST {req.get_method()} {req.full_url}")
        except Exception:
            pass
        
        try:
            resp = urllib.request.urlopen(req, timeout=timeout)
            try:
                from src.logging_config import diagnostic_log
                diagnostic_log(f"API RESPONSE {resp.status}")
            except Exception:
                pass
            return resp
        except urllib.error.HTTPError as e:
            try:
                from src.logging_config import diagnostic_log
                diagnostic_log(f"API HTTP ERROR {e.code}: {e.reason}")
            except Exception:
                pass
            raise
        except Exception as e:
            try:
                from src.logging_config import diagnostic_log
                diagnostic_log(f"API CONNECTION ERROR: {e}")
            except Exception:
                pass
            raise

    # ── Аутентификация и пользователи ──

    def login(self, login: str, password: str) -> dict:
        """Войти и запомнить сессионный токен в клиенте."""
        result = self._post("/api/auth/login", {"login": login, "password": password})
        self.session_token = str(result.get("session_token", ""))
        return result

    def logout(self) -> bool:
        """Завершить сессию на сервере и в клиенте."""
        try:
            result = self._post("/api/auth/logout", {})
            return bool(result.get("ok"))
        finally:
            self.session_token = ""

    def me(self) -> dict:
        """Проверить текущую сессию."""
        data = self._get("/api/auth/me")
        return data if isinstance(data, dict) else {}

    def list_users(self) -> List[dict]:
        """Список пользователей (только админ)."""
        data = self._get("/api/users")
        return data if isinstance(data, list) else []

    def create_user(self, login: str, password: str, role: str) -> bool:
        """Создать пользователя с ролью specialist или manager."""
        result = self._post("/api/users", {"login": login, "password": password,
                                           "role": role})
        return bool(result.get("ok"))

    def delete_user(self, login: str) -> bool:
        """Удалить пользователя."""
        result = self._delete(f"/api/users/{urllib.parse.quote(login, safe='')}")
        return bool(result.get("ok"))

    def _get(self, path: str) -> dict | list | None:
        """GET с одним повтором при сетевой ошибке (операция идемпотентна)."""
        url = self.base_url + path
        last_error: Optional[Exception] = None
        for attempt in range(2):
            try:
                req = urllib.request.Request(url)
                with self._open(req) as resp:
                    return json.loads(resp.read().decode())
            except urllib.error.HTTPError as e:
                logger.warning("GET %s → %s", url, e.code)
                self._notify_unauthorized(e.code)
                raise APIError(e.code, _error_text(e)) from e
            except Exception as e:
                last_error = e
                if attempt == 0:
                    logger.warning("GET %s failed (%s), retry", url, e)
                    time.sleep(0.4)
                    continue
                raise ConnectionError(f"Cannot reach server: {e}") from e
        raise ConnectionError(f"Cannot reach server: {last_error}")

    def _put(self, path: str, data: dict = None) -> dict:
        url = self.base_url + path
        body = json.dumps(data or {}).encode()
        try:
            req = urllib.request.Request(url, data=body, method="PUT")
            req.add_header("Content-Type", "application/json")
            with self._open(req) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            logger.warning("PUT %s → %s", url, e.code)
            self._notify_unauthorized(e.code)
            raise APIError(e.code, _error_text(e)) from e
        except Exception as e:
            raise ConnectionError(f"Cannot reach server: {e}") from e

    def _delete(self, path: str) -> dict:
        url = self.base_url + path
        try:
            req = urllib.request.Request(url, method="DELETE")
            with self._open(req) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            logger.warning("DELETE %s → %s", url, e.code)
            self._notify_unauthorized(e.code)
            raise APIError(e.code, _error_text(e)) from e
        except Exception as e:
            raise ConnectionError(f"Cannot reach server: {e}") from e

    def _post(self, path: str, data: dict) -> dict:
        url = self.base_url + path
        body = json.dumps(data).encode()
        try:
            req = urllib.request.Request(url, data=body, method="POST")
            req.add_header("Content-Type", "application/json")
            with self._open(req) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            logger.warning("POST %s → %s", url, e.code)
            self._notify_unauthorized(e.code)
            raise APIError(e.code, _error_text(e)) from e
        except Exception as e:
            raise ConnectionError(f"Cannot reach server: {e}") from e

    # ── Workers ──

    def get_workers(self, status: Optional[str] = None, search: Optional[str] = None,
                    date_from: Optional[str] = None, date_to: Optional[str] = None,
                    archived: str = "0") -> List[Worker]:
        params = {"archived": archived}
        if status:
            params["status"] = status
        if search:
            params["search"] = search
        if date_from:
            params["date_from"] = date_from
        if date_to:
            params["date_to"] = date_to
        qs = "?" + urllib.parse.urlencode(params)
        data = self._get(f"/api/workers{qs}")
        if not data:
            return []
        return [_dict_to_worker(d) for d in data]

    def get_worker(self, worker_id: str) -> Optional[Worker]:
        try:
            data = self._get(f"/api/workers/{worker_id}")
        except APIError as e:
            if e.code == 404:
                return None
            raise
        if not data:
            return None
        return _dict_to_worker(data)

    def get_documents(self, worker_id: str) -> Dict[str, List[Dict[str, str]]]:
        try:
            data = self._get(f"/api/workers/{worker_id}/documents")
        except APIError as e:
            if e.code == 404:
                return {}
            raise
        return data if isinstance(data, dict) else {}

    def _upload_document(self, worker_id: str, doc_type: str,
                         file_path: Path, old_filename: str = "") -> bool:
        """Отправить файл на API; с old_filename — замена, без него — добавление."""
        url = self.base_url + f"/api/workers/{worker_id}/documents"
        try:
            boundary = "----urisconsult" + str(id(file_path))
            parts = [f"--{boundary}\r\nContent-Disposition: form-data; name=\"doc_type\"\r\n\r\n{doc_type}\r\n"]
            if old_filename:
                parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"old_filename\"\r\n\r\n{old_filename}\r\n")
            parts.append(
                f"--{boundary}\r\n"
                f"Content-Disposition: form-data; name=\"file\"; filename=\"{file_path.name}\"\r\n"
                f"Content-Type: application/octet-stream\r\n\r\n"
            )
            head = "".join(parts).encode()
            tail = f"\r\n--{boundary}--\r\n".encode()
            body = head + file_path.read_bytes() + tail

            req = urllib.request.Request(url, data=body, method="POST")
            req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
            with self._open(req, 60) as resp:
                result = json.loads(resp.read().decode())
            if result.get("ok") and old_filename:
                self._drop_cache(worker_id, old_filename)
            return bool(result.get("ok"))
        except urllib.error.HTTPError as e:
            logger.warning("upload_document %s failed: %s", url, e.code)
            raise APIError(e.code, _error_text(e)) from e
        except APIError:
            raise
        except Exception as e:
            logger.warning("upload_document %s failed: %s", url, e)
            return False

    def replace_document(self, worker_id: str, doc_type: str,
                         old_filename: str, file_path: Path) -> bool:
        """Перезалить документ: заменить файл с тем же именем."""
        return self._upload_document(worker_id, doc_type, file_path, old_filename)

    def add_document(self, worker_id: str, doc_type: str, file_path: Path) -> bool:
        """Добавить новый документ (HR-вложение)."""
        return self._upload_document(worker_id, doc_type, file_path)

    def delete_hr_document(self, worker_id: str, filename: str) -> bool:
        """Удалить конкретное HR-вложение."""
        result = self._delete(
            f"/api/workers/{worker_id}/documents/{urllib.parse.quote(filename, safe='')}"
        )
        self._drop_cache(worker_id, filename)
        return bool(result.get("ok"))

    def _drop_cache(self, worker_id: str, filename: str) -> None:
        """Удалить кэшированный файл — после перезаливки содержимое изменилось."""
        if not filename:
            return
        target = self._cache_dir / worker_id / filename
        try:
            target.unlink(missing_ok=True)
            self._cache_meta_path(target).unlink(missing_ok=True)
        except OSError as e:
            logger.warning("Не удалось удалить кэш %s/%s: %s", worker_id, filename, e)

    def _cache_meta_path(self, target: Path) -> Path:
        """Путь к файлу метаданных кэша."""
        return target.with_name(target.name + self.CACHE_META_SUFFIX)

    def _read_cache_meta(self, target: Path) -> dict:
        """Прочитать метаданные кэша (ETag, Last-Modified)."""
        try:
            data = json.loads(self._cache_meta_path(target).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _write_cache_meta(self, target: Path, meta: dict) -> None:
        """Сохранить метаданные кэша."""
        try:
            self._cache_meta_path(target).write_text(
                json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        except OSError as e:
            logger.warning("Не удалось сохранить метаданные кэша %s: %s", target, e)

    def get_meetings(self, worker_id: str) -> List[dict]:
        try:
            data = self._get(f"/api/workers/{worker_id}/meetings")
        except APIError as e:
            if e.code == 404:
                return []
            raise
        return data if isinstance(data, list) else []

    def add_meeting(self, worker_id: str, date: str, note: str) -> bool:
        resp = self._post(f"/api/workers/{worker_id}/meetings", {"date": date, "note": note})
        return bool(resp)

    def get_notes(self, worker_id: str) -> List[dict]:
        try:
            data = self._get(f"/api/workers/{worker_id}/notes")
        except APIError as e:
            if e.code == 404:
                return []
            raise
        return data if isinstance(data, list) else []

    def add_note(self, worker_id: str, text: str) -> bool:
        return bool(self._post(f"/api/workers/{worker_id}/notes", {"text": text}))

    def update_note(self, worker_id: str, note_id: int, text: str) -> bool:
        return bool(self._put(f"/api/workers/{worker_id}/notes/{note_id}", {"text": text}))

    def delete_note(self, worker_id: str, note_id: int) -> bool:
        return bool(self._delete(f"/api/workers/{worker_id}/notes/{note_id}"))

    def set_legal_entity(self, worker_id: str, value: str) -> bool:
        return bool(self._put(f"/api/workers/{worker_id}/legal-entity",
                              {"legal_entity": value}))

    def set_hr_status(self, worker_id: str, status: str, date_value: str = "") -> bool:
        return bool(self._put(f"/api/workers/{worker_id}/hr-status",
                              {"hr_status": status, "hr_status_date": date_value}))

    def set_documents_signed(self, worker_id: str, value: str) -> bool:
        return bool(self._put(f"/api/workers/{worker_id}/documents-signed",
                              {"documents_signed": value}))

    def archive_worker(self, worker_id: str) -> bool:
        return bool(self._post(f"/api/workers/{worker_id}/archive", {}))

    def unarchive_worker(self, worker_id: str) -> bool:
        return bool(self._post(f"/api/workers/{worker_id}/unarchive", {}))

    def get_pending_count(self) -> int:
        try:
            data = self._get("/api/pending/count")
        except APIError as e:
            if e.code == 404:
                return 0
            raise
        return data.get("count", 0) if isinstance(data, dict) else 0

    def accept_worker(self, worker_id: str) -> bool:
        resp = self._put(f"/api/workers/{worker_id}/accept")
        return bool(resp)

    def reject_worker(self, worker_id: str, reasons: List[Dict[str, str]]) -> bool:
        resp = self._put(f"/api/workers/{worker_id}/reject", {"reasons": reasons})
        return bool(resp)

    def update_worker(self, worker: Worker) -> bool:
        resp = self._put(f"/api/workers/{worker.id}", worker.to_dict())
        return bool(resp)

    def delete_worker(self, worker_id: str) -> bool:
        resp = self._delete(f"/api/workers/{worker_id}")
        return bool(resp)

    def download_file(self, worker_id: str, filename: str,
                      timeout: float = 60.0) -> Optional[Path]:
        """Скачать файл в локальный кэш.

        Кэш версионированный: сервер отдаёт ETag/Last-Modified, повторный
        запрос уходит условным (If-None-Match). Файл не менялся — сервер
        отвечает 304, локальная копия остаётся актуальной. Бот перезалил файл
        под тем же именем — ETag изменился, UI получает новую версию.
        """
        target = self._cache_dir / worker_id / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        url = self.base_url + f"/docs/{worker_id}/{filename}"

        req = urllib.request.Request(url)
        meta = self._read_cache_meta(target)
        if target.exists():
            if meta.get("etag"):
                req.add_header("If-None-Match", meta["etag"])
            if meta.get("last_modified"):
                req.add_header("If-Modified-Since", meta["last_modified"])

        try:
            with self._open(req, timeout) as resp:
                target.write_bytes(resp.read())
                self._write_cache_meta(target, {
                    "etag": resp.headers.get("ETag", ""),
                    "last_modified": resp.headers.get("Last-Modified", ""),
                })
                return target
        except urllib.error.HTTPError as e:
            if e.code == 304:
                # Файл на сервере не менялся — кэш актуален
                return target if target.exists() else None
            if e.code == 404:
                # Файла больше нет на сервере — кэш устарел
                self._drop_cache(worker_id, filename)
                return None
            logger.warning("Download %s failed: HTTP %s", url, e.code)
            return target if target.exists() else None
        except Exception as e:
            logger.warning("Download %s failed: %s", url, e)
            # Сервер недоступен — показываем последнюю известную версию
            return target if target.exists() else None


def _dict_to_worker(d: dict) -> Worker:
    """Construct a Worker from an API dict (no sqlite3.Row needed)."""
    w = Worker(
        id=d.get("id", ""),
        name=d.get("name", ""),
        citizenship=d.get("citizenship", ""),
        gender=d.get("gender", ""),
        position=d.get("position", ""),
        object=d.get("object", ""),
        customer=d.get("customer", ""),
        object_address=d.get("object_address", ""),
        manager=d.get("manager", ""),
        phone_main=d.get("phone_main", ""),
        phone_additional=d.get("phone_additional", ""),
        email=d.get("email", ""),
        date=d.get("date", ""),
        registration=d.get("registration", ""),
        marital_status=d.get("marital_status", ""),
        relatives_json=d.get("relatives_json", "[]"),
        telegram_id=d.get("telegram_id"),
        telegram_username=d.get("telegram_username", ""),
        created_at=d.get("created_at", ""),
        updated_at=d.get("updated_at", ""),
        status=d.get("status", "pending"),
        rejection_reasons=d.get("rejection_reasons", "[]"),
        legal_entity=d.get("legal_entity", ""),
        hr_status=d.get("hr_status", "not_processed") or "not_processed",
        hr_status_date=d.get("hr_status_date", ""),
        documents_signed=d.get("documents_signed", "0"),
        archived_at=d.get("archived_at", ""),
    )
    return w


# ── Backward-compatible helper ──

_api_client: Optional[APIClient] = None


def get_db_service() -> APIClient:
    global _api_client
    if _api_client is None:
        from src.config import API_SERVER, API_TOKEN
        from src.logging_config import diagnostic_log
        diagnostic_log(f"API URL: {API_SERVER}")
        _api_client = APIClient(API_SERVER, API_TOKEN)
    return _api_client
