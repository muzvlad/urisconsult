"""
Пароли и сессии пользователей UI.

Хеширование — только стандартная библиотека: PBKDF2-HMAC-SHA256 с солью.
Токен сессии случайный; в БД хранится только его хеш.
"""
import hashlib
import hmac
import secrets

from shared import now_msk

ITERATIONS = 200_000
SESSION_TTL_HOURS = 24
ALGORITHM = 'pbkdf2_sha256'


def hash_password(password: str) -> str:
    """Вернуть строку `алгоритм$итерации$соль$хеш` (все байты в hex)."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, ITERATIONS)
    return f'{ALGORITHM}${ITERATIONS}${salt.hex()}${digest.hex()}'


def verify_password(password: str, stored: str) -> bool:
    """Проверить пароль против сохранённого хеша."""
    try:
        algorithm, iterations, salt_hex, digest_hex = stored.split('$')
        if algorithm != ALGORITHM:
            return False
        digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'),
                                     bytes.fromhex(salt_hex), int(iterations))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError, AttributeError):
        return False


def new_session_token() -> str:
    """Сгенерировать токен сессии."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Хеш токена для хранения в БД."""
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def session_expiry() -> str:
    """Момент истечения сессии в формате, принятом в БД (московское время)."""
    from datetime import timedelta
    return (now_msk() + timedelta(hours=SESSION_TTL_HOURS)).isoformat()
