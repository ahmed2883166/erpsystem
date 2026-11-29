"""Time-based one-time password helpers and short-lived pre-authentication challenges."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured

from companies.models import CompanyMembership, PlatformOwner

_SESSION_USER = "mfa_pending_user_id"
_SESSION_BACKEND = "mfa_pending_backend"
_SESSION_STARTED = "mfa_pending_started"
_SESSION_ATTEMPTS = "mfa_pending_attempts"
_SESSION_ENROLLMENT = "mfa_pending_enrollment"
_CHALLENGE_SECONDS = 300
_MAX_ATTEMPTS = 5


def requires_mfa(user):
    return bool(
        user.is_staff or user.is_superuser
        or PlatformOwner.objects.filter(user=user, is_active=True).exists()
        or CompanyMembership.objects.filter(
            user=user, is_active=True, company__is_active=True,
            role__in=(CompanyMembership.Role.ADMIN, CompanyMembership.Role.ACCOUNTANT),
        ).exists()
    )


def _fernet():
    key = getattr(settings, "MFA_ENCRYPTION_KEY", "")
    if not key:
        raise ImproperlyConfigured("MFA_ENCRYPTION_KEY is required for protected users.")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise ImproperlyConfigured("MFA_ENCRYPTION_KEY must be a valid Fernet key.") from exc


def encrypt_totp_secret(secret):
    return _fernet().encrypt(secret.encode("ascii")).decode("ascii")


def decrypt_totp_secret(encrypted):
    try:
        return _fernet().decrypt(encrypted.encode("ascii")).decode("ascii")
    except (InvalidToken, ValueError, UnicodeEncodeError) as exc:
        raise ImproperlyConfigured("Stored MFA secret cannot be decrypted; check MFA_ENCRYPTION_KEY.") from exc


def _new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _counter_code(secret, counter):
    key = base64.b32decode(secret + "=" * ((8 - len(secret) % 8) % 8))
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return f"{number:06d}"


def _matching_counter(secret, token, now=None):
    if len(token) != 6 or not token.isdigit():
        return None
    current = int((time.time() if now is None else now) // 30)
    for counter in range(current - 1, current + 2):
        if counter >= 0 and hmac.compare_digest(_counter_code(secret, counter), token):
            return counter
    return None


def _clear_challenge(session):
    for key in (_SESSION_USER, _SESSION_BACKEND, _SESSION_STARTED, _SESSION_ATTEMPTS, _SESSION_ENROLLMENT):
        session.pop(key, None)


def begin_mfa_challenge(request, user):
    _fernet()
    request.session.flush()
    enrollment = not user.totp_enabled
    if enrollment and not user.totp_pending_secret_encrypted:
        user.totp_pending_secret_encrypted = encrypt_totp_secret(_new_secret())
        user.save(update_fields=["totp_pending_secret_encrypted"])
    request.session[_SESSION_USER] = user.pk
    request.session[_SESSION_BACKEND] = getattr(user, "backend", "django.contrib.auth.backends.ModelBackend")
    request.session[_SESSION_STARTED] = int(time.time())
    request.session[_SESSION_ATTEMPTS] = 0
    request.session[_SESSION_ENROLLMENT] = enrollment
    request.session.set_expiry(_CHALLENGE_SECONDS)
    response = {"authenticated": False, "mfa_required": True, "enrollment_required": enrollment}
    if enrollment:
        secret = decrypt_totp_secret(user.totp_pending_secret_encrypted)
        label = quote(f"Admrail ERP:{user.get_username()}")
        issuer = quote("Admrail ERP")
        response.update({
            "secret": secret,
            "provisioning_uri": f"otpauth://totp/{label}?secret={secret}&issuer={issuer}&algorithm=SHA1&digits=6&period=30",
        })
    return response


def complete_mfa_challenge(request, token):
    user_id = request.session.get(_SESSION_USER)
    started = request.session.get(_SESSION_STARTED)
    backend = request.session.get(_SESSION_BACKEND)
    if not user_id or not started or not backend or int(time.time()) - int(started) > _CHALLENGE_SECONDS:
        _clear_challenge(request.session)
        raise ValueError("انتهت صلاحية التحقق؛ أعد تسجيل الدخول.")
    attempts = int(request.session.get(_SESSION_ATTEMPTS, 0)) + 1
    request.session[_SESSION_ATTEMPTS] = attempts
    if attempts > _MAX_ATTEMPTS:
        _clear_challenge(request.session)
        raise ValueError("تجاوزت عدد محاولات التحقق؛ أعد تسجيل الدخول.")
    User = get_user_model()
    try:
        user = User.objects.get(pk=user_id, is_active=True)
    except User.DoesNotExist:
        _clear_challenge(request.session)
        raise ValueError("تعذر التحقق من الحساب؛ أعد تسجيل الدخول.") from None
    enrollment = bool(request.session.get(_SESSION_ENROLLMENT))
    encrypted = user.totp_pending_secret_encrypted if enrollment else user.totp_secret_encrypted
    if not encrypted or (not enrollment and not user.totp_enabled):
        _clear_challenge(request.session)
        raise ValueError("إعداد المصادقة غير مكتمل؛ أعد تسجيل الدخول.")
    counter = _matching_counter(decrypt_totp_secret(encrypted), token)
    if counter is None or counter <= user.totp_last_counter:
        raise ValueError("رمز التحقق غير صحيح أو سبق استخدامه.")
    # Conditional UPDATE makes replay prevention atomic even when two requests
    # submit the same valid time-step concurrently.
    updates = {"totp_last_counter": counter}
    if enrollment:
        updates.update({
            "totp_secret_encrypted": user.totp_pending_secret_encrypted,
            "totp_pending_secret_encrypted": "",
            "totp_enabled": True,
        })
    changed = get_user_model().objects.filter(
        pk=user.pk, totp_last_counter__lt=counter,
    ).update(**updates)
    if changed != 1:
        raise ValueError("رمز التحقق غير صحيح أو سبق استخدامه.")
    _clear_challenge(request.session)
    return user, backend
