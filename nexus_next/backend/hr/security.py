"""Encryption and keyed lookup helpers for employee-sensitive identifiers."""
import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


_ENCRYPTED_PREFIX = "enc:v1:"


def _fernet():
    key = getattr(settings, "FIELD_ENCRYPTION_KEY", "")
    if not key:
        raise ImproperlyConfigured("FIELD_ENCRYPTION_KEY is required for employee-sensitive data.")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise ImproperlyConfigured("FIELD_ENCRYPTION_KEY must be a valid Fernet key.") from exc


def encrypt_sensitive_value(value):
    if value in (None, ""):
        return value or ""
    value = str(value)
    if value.startswith(_ENCRYPTED_PREFIX):
        return value
    return _ENCRYPTED_PREFIX + _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_sensitive_value(value):
    if value in (None, ""):
        return value or ""
    if not str(value).startswith(_ENCRYPTED_PREFIX):
        raise ImproperlyConfigured("Sensitive employee data is stored without encryption; run the encryption migration.")
    try:
        token = str(value)[len(_ENCRYPTED_PREFIX):]
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeEncodeError) as exc:
        raise ImproperlyConfigured("Sensitive employee data cannot be decrypted; check FIELD_ENCRYPTION_KEY.") from exc


def normalize_sensitive_value(value):
    return str(value or "").strip().upper()


def sensitive_value_hash(value):
    normalized = normalize_sensitive_value(value)
    if not normalized:
        return ""
    key = getattr(settings, "FIELD_HASH_KEY", "")
    if not key:
        raise ImproperlyConfigured("FIELD_HASH_KEY is required for employee-sensitive data lookup.")
    return hmac.new(key.encode("utf-8"), normalized.encode("utf-8"), hashlib.sha256).hexdigest()
