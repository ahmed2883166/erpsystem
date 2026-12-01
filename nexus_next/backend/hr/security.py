"""Encryption and keyed lookup helpers for employee-sensitive identifiers."""
import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


_ENCRYPTED_PREFIX = "enc:v1:"


def _fernet():
    keys = [
        str(key).strip()
        for key in (getattr(settings, "FIELD_ENCRYPTION_KEYS", ()) or ())
        if str(key).strip()
    ]
    legacy_key = getattr(settings, "FIELD_ENCRYPTION_KEY", "")
    if legacy_key and legacy_key.strip() and legacy_key.strip() not in keys:
        keys.append(legacy_key.strip())
    if not keys:
        raise ImproperlyConfigured("FIELD_ENCRYPTION_KEYS or FIELD_ENCRYPTION_KEY is required for employee-sensitive data.")
    try:
        return MultiFernet([Fernet(key.encode("ascii")) for key in keys])
    except (ValueError, UnicodeEncodeError) as exc:
        raise ImproperlyConfigured("FIELD encryption keys must be valid Fernet keys.") from exc


def encrypt_sensitive_value(value):
    if value in (None, ""):
        return value or ""
    value = str(value)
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
        raise ImproperlyConfigured("Sensitive employee data cannot be decrypted; check FIELD_ENCRYPTION_KEYS and the retained previous keys.") from exc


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
