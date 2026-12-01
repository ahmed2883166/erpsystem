"""TOTP enrollment, recovery codes and short-lived pre-authentication challenges."""
import base64
import io
import secrets
import time
from datetime import timedelta
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
import pyotp
import qrcode
from qrcode.image.svg import SvgPathImage
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.utils import timezone

_SESSION_USER = "mfa_pending_user_id"
_SESSION_BACKEND = "mfa_pending_backend"
_SESSION_STARTED = "mfa_pending_started"
_SESSION_ATTEMPTS = "mfa_pending_attempts"
_SESSION_ENROLLMENT = "mfa_pending_enrollment"
_CHALLENGE_SECONDS = 300
_MAX_ATTEMPTS = 5
_RECOVERY_CODE_COUNT = 10


def requires_mfa(user):
    """Require MFA for company administrators, accountants, and operational managers."""
    if user.totp_enabled:
        return True
    if not getattr(user, "pk", None):
        return False
    from companies.models import CompanyMembership

    privileged_roles = (
        "admin",
        "accountant",
        "hr_manager",
        "purchasing_manager",
        "sales_manager",
        "warehouse_manager",
    )
    return CompanyMembership.objects.filter(
        user_id=user.pk,
        is_active=True,
        company__is_active=True,
        role__in=privileged_roles,
    ).exists()


def _fernet():
    keys = [
        str(key).strip()
        for key in (getattr(settings, "MFA_ENCRYPTION_KEYS", ()) or ())
        if str(key).strip()
    ]
    legacy_key = getattr(settings, "MFA_ENCRYPTION_KEY", "")
    if legacy_key and legacy_key.strip() and legacy_key.strip() not in keys:
        keys.append(legacy_key.strip())
    if not keys:
        raise ImproperlyConfigured("MFA_ENCRYPTION_KEYS or MFA_ENCRYPTION_KEY is required for protected users.")
    try:
        return MultiFernet([Fernet(key.encode("ascii")) for key in keys])
    except (ValueError, UnicodeEncodeError) as exc:
        raise ImproperlyConfigured("MFA encryption keys must be valid Fernet keys.") from exc


def check_user_mfa_lock(user_id, limit=10, window=900):
    """Reject MFA challenges while the account-wide failure window is locked."""
    from core.models import MfaFailure

    failure = MfaFailure.objects.filter(user_id=user_id).only("locked_until").first()
    if failure and failure.locked_until and failure.locked_until > timezone.now():
        raise PermissionError("تم تعليق التحقق مؤقتاً بسبب كثرة المحاولات. حاول بعد 15 دقيقة.")


def record_mfa_failure(user_id, limit=10, window=900):
    """Atomically count failures per user across sessions and application processes."""
    from core.models import MfaFailure

    now = timezone.now()
    with transaction.atomic():
        failure, _ = MfaFailure.objects.get_or_create(
            user_id=user_id,
            defaults={"window_started_at": now},
        )
        failure = MfaFailure.objects.select_for_update().get(pk=failure.pk)
        if now - failure.window_started_at >= timedelta(seconds=window):
            failure.failure_count = 0
            failure.window_started_at = now
            failure.locked_until = None
        failure.failure_count += 1
        if failure.failure_count >= limit:
            failure.locked_until = now + timedelta(seconds=window)
        failure.save(update_fields=("failure_count", "window_started_at", "locked_until", "updated_at"))


def clear_mfa_failures(user_id):
    """Clear account-wide MFA failures only after a successful verification."""
    from core.models import MfaFailure

    MfaFailure.objects.filter(user_id=user_id).delete()


def encrypt_totp_secret(secret):
    return _fernet().encrypt(secret.encode("ascii")).decode("ascii")


def decrypt_totp_secret(encrypted):
    try:
        return _fernet().decrypt(encrypted.encode("ascii")).decode("ascii")
    except (InvalidToken, ValueError, UnicodeEncodeError) as exc:
        raise ImproperlyConfigured("Stored MFA secret cannot be decrypted; check MFA_ENCRYPTION_KEYS and the retained previous keys.") from exc


def _new_secret():
    return pyotp.random_base32()


def _new_recovery_codes():
    """Return one-time plaintext codes and their non-reversible password hashes."""
    codes = [secrets.token_hex(10).upper() for _ in range(_RECOVERY_CODE_COUNT)]
    return codes, [make_password(code) for code in codes]


def _qr_data_uri(provisioning_uri):
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=5, border=3)
    qr.add_data(provisioning_uri)
    qr.make(fit=True)
    output = io.BytesIO()
    qr.make_image(image_factory=SvgPathImage).save(output)
    encoded = base64.b64encode(output.getvalue()).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


def _matching_counter(secret, token, now=None):
    if len(token) != 6 or not token.isdigit():
        return None
    current = int((time.time() if now is None else now) // 30)
    totp = pyotp.TOTP(secret, digits=6, interval=30)
    for counter in range(current - 1, current + 2):
        if counter >= 0 and secrets.compare_digest(totp.generate_otp(counter), token):
            return counter
    return None


def _clear_challenge(session):
    for key in (_SESSION_USER, _SESSION_BACKEND, _SESSION_STARTED, _SESSION_ATTEMPTS, _SESSION_ENROLLMENT):
        session.pop(key, None)


def begin_mfa_challenge(request, user):
    # Clear any previously authenticated user's session even when this account is locked.
    request.session.flush()
    check_user_mfa_lock(user.pk)
    _fernet()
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
        provisioning_uri = (
            f"otpauth://totp/{label}?secret={secret}&issuer={issuer}"
            "&algorithm=SHA1&digits=6&period=30"
        )
        response.update({
            "secret": secret,
            "provisioning_uri": provisioning_uri,
            "qr_data_uri": _qr_data_uri(provisioning_uri),
        })
    return response


def complete_mfa_challenge(request, token="", recovery_code=""):
    user_id = request.session.get(_SESSION_USER)
    started = request.session.get(_SESSION_STARTED)
    backend = request.session.get(_SESSION_BACKEND)
    if not user_id or not started or not backend or int(time.time()) - int(started) > _CHALLENGE_SECONDS:
        _clear_challenge(request.session)
        raise ValueError("انتهت صلاحية التحقق؛ أعد تسجيل الدخول.")
    check_user_mfa_lock(user_id)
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
    if recovery_code:
        if enrollment or not user.totp_enabled:
            raise ValueError("لا يمكن استخدام كود الاسترداد أثناء الإعداد الأولي.")
        normalized = "".join(recovery_code.split()).upper()
        with transaction.atomic():
            locked_user = User.objects.select_for_update().get(pk=user.pk)
            hashes = list(locked_user.totp_recovery_codes or [])
            matched_index = next(
                (index for index, stored_hash in enumerate(hashes)
                 if check_password(normalized, stored_hash)),
                None,
            )
            if matched_index is not None:
                hashes.pop(matched_index)
                locked_user.totp_recovery_codes = hashes
                locked_user.save(update_fields=["totp_recovery_codes"])
        if matched_index is None:
            record_mfa_failure(user.pk)
            raise ValueError("كود الاسترداد غير صحيح أو سبق استخدامه.")
        clear_mfa_failures(user.pk)
        _clear_challenge(request.session)
        return user, backend, []

    encrypted = user.totp_pending_secret_encrypted if enrollment else user.totp_secret_encrypted
    if not encrypted or (not enrollment and not user.totp_enabled):
        _clear_challenge(request.session)
        raise ValueError("إعداد المصادقة غير مكتمل؛ أعد تسجيل الدخول.")
    counter = _matching_counter(decrypt_totp_secret(encrypted), token)
    if counter is None or counter <= user.totp_last_counter:
        record_mfa_failure(user.pk)
        raise ValueError("رمز التحقق غير صحيح أو سبق استخدامه.")

    recovery_codes = []
    updates = {"totp_last_counter": counter}
    if enrollment:
        recovery_codes, recovery_hashes = _new_recovery_codes()
        updates.update({
            "totp_secret_encrypted": user.totp_pending_secret_encrypted,
            "totp_pending_secret_encrypted": "",
            "totp_enabled": True,
            "totp_recovery_codes": recovery_hashes,
        })
    changed = User.objects.filter(pk=user.pk, totp_last_counter__lt=counter).update(**updates)
    if changed != 1:
        record_mfa_failure(user.pk)
        raise ValueError("رمز التحقق غير صحيح أو سبق استخدامه.")
    clear_mfa_failures(user.pk)
    _clear_challenge(request.session)
    return user, backend, recovery_codes
