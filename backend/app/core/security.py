from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.exceptions import ValidationRejectedError

_PASSWORD_HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4, hash_len=32, salt_len=16)

_COMMON_WEAK_PASSWORDS = {
    "password1234",
    "admin1234567",
    "changeme1234",
    "123456789012",
    "qwerty123456",
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def hash_password(password: str, min_length: int = 12) -> str:
    """Validate password complexity and hash with Argon2id."""
    if len(password) < min_length:
        raise ValidationRejectedError(
            f"Password must be at least {min_length} characters long.",
            code="weak_password",
            status_code=400,
        )
    if password.lower().strip() in _COMMON_WEAK_PASSWORDS:
        raise ValidationRejectedError("Password is too common.", code="weak_password", status_code=400)
    if password.isalpha() or password.isdigit():
        raise ValidationRejectedError(
            "Password must include a mix of character classes.",
            code="weak_password",
            status_code=400,
        )
    return _PASSWORD_HASHER.hash(password)


def verify_password(password: str, password_hash: str) -> tuple[bool, bool]:
    """Return (is_valid, needs_rehash)."""
    try:
        valid = _PASSWORD_HASHER.verify(password_hash, password)
        return valid, _PASSWORD_HASHER.check_needs_rehash(password_hash)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False, False


def generate_opaque_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(raw_token: str) -> str:
    """Store only SHA-256 hashes of session, CSRF, and reset tokens in PostgreSQL."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def constant_time_compare(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def expiry_from_now(minutes: int) -> datetime:
    return utc_now() + timedelta(minutes=minutes)
