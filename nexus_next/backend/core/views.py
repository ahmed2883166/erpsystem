import json

from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.exceptions import ImproperlyConfigured
from django.db import DatabaseError, connection
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from core.mfa import begin_mfa_challenge, complete_mfa_challenge, requires_mfa


@require_GET
def health(request):
    payload = {"service": "nexus-api", "status": "ok"}
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        payload["database"] = "ok"
        return JsonResponse(payload)
    except DatabaseError:
        return JsonResponse(
            {"service": "nexus-api", "status": "degraded", "database": "unavailable"},
            status=503,
        )


@ensure_csrf_cookie
def csrf_token(request):
    return JsonResponse({"detail": "CSRF cookie initialized."})


def _employee_profiles_for_session(user):
    """Return only non-sensitive employee identity fields for the signed-in user."""
    from hr.models import Employee

    return list(
        Employee.objects.filter(user_id=user.pk)
        .select_related("branch")
        .order_by("company_id", "pk")
        .values(
            "id",
            "company_id",
            "code",
            "full_name_ar",
            "branch__name_ar",
        )
    )


@require_GET
def session_status(request):
    user = request.user
    if not user.is_authenticated:
        return JsonResponse({"authenticated": False})
    from companies.access import is_platform_owner
    return JsonResponse({
        "authenticated": True,
        "user": {
            "id": user.pk,
            "username": user.get_username(),
            "display_name": getattr(user, "display_name", "") or user.get_username(),
            "email": user.email,
            "totp_enabled": user.totp_enabled,
            "email": user.email,
            "totp_enabled": user.totp_enabled,
            "email": user.email,
            "totp_enabled": user.totp_enabled,
            "employee_profiles": _employee_profiles_for_session(user),
            "is_staff": user.is_staff,
            "is_superuser": user.is_superuser,
            "is_platform_owner": is_platform_owner(user),
            "theme_preference": user.theme_preference,
        },
    })


@csrf_protect
@require_POST
def session_login(request):
    try:
        payload = json.loads(request.body or b"{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        return JsonResponse({"detail": "بيانات تسجيل الدخول غير صالحة."}, status=400)
    username = str(payload.get("username", "")).strip()
    password = payload.get("password", "")
    if not username or not isinstance(password, str) or not password:
        return JsonResponse({"detail": "أدخل اسم المستخدم وكلمة المرور."}, status=400)
    user = authenticate(request, username=username, password=password)
    if not user or not user.is_active:
        return JsonResponse({"detail": "اسم المستخدم أو كلمة المرور غير صحيحة."}, status=401)
    enable_mfa = payload.get("enable_mfa", False)
    if not isinstance(enable_mfa, bool):
        return JsonResponse({"detail": "اختيار المصادقة الثنائية غير صالح."}, status=400)
    if requires_mfa(user) or enable_mfa:
        try:
            return JsonResponse(begin_mfa_challenge(request, user))
        except PermissionError as exc:
            return JsonResponse({"detail": str(exc)}, status=429)
        except ImproperlyConfigured:
            return JsonResponse(
                {"detail": "إعداد مفتاح تشفير MFA غير مكتمل؛ تواصل مع مسؤول النظام."},
                status=503,
            )
    login(request, user)
    return JsonResponse(session_user_payload(user))


@csrf_protect
@require_POST
def session_mfa_verify(request):
    try:
        payload = json.loads(request.body or b"{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        return JsonResponse({"detail": "بيانات التحقق غير صالحة."}, status=400)
    token = str(payload.get("token", "")).strip()
    recovery_code = str(payload.get("recovery_code", "")).strip()
    if bool(token) == bool(recovery_code):
        return JsonResponse({"detail": "أدخل رمز المصادقة أو كود استرداد واحدًا فقط."}, status=400)
    try:
        user, backend, recovery_codes = complete_mfa_challenge(
            request, token=token, recovery_code=recovery_code,
        )
    except PermissionError as exc:
        return JsonResponse({"detail": str(exc)}, status=429)
    except ValueError as exc:
        return JsonResponse({"detail": str(exc)}, status=401)
    except ImproperlyConfigured:
        return JsonResponse({"detail": "تعذر فك سر المصادقة؛ تواصل مع مسؤول النظام."}, status=503)
    login(request, user, backend=backend)
    response = session_user_payload(user)
    if recovery_codes:
        response["recovery_codes"] = recovery_codes
    return JsonResponse(response)


def session_user_payload(user):
    from companies.access import is_platform_owner
    return {
        "authenticated": True,
        "user": {
            "id": user.pk,
            "username": user.get_username(),
            "display_name": getattr(user, "display_name", "") or user.get_username(),
            "email": user.email,
            "totp_enabled": user.totp_enabled,
            "employee_profiles": _employee_profiles_for_session(user),
            "is_staff": user.is_staff,
            "is_superuser": user.is_superuser,
            "is_platform_owner": is_platform_owner(user),
            "theme_preference": user.theme_preference,
        },
    }


@csrf_protect
@require_POST
def session_logout(request):
    if not request.user.is_authenticated:
        return JsonResponse({"detail": "لا توجد جلسة دخول نشطة."}, status=401)
    logout(request)
    return JsonResponse({"authenticated": False})


@csrf_protect
@require_http_methods(["PATCH"])
def user_preferences(request):
    """تحديث تفضيلات العرض الخاصة بالمستخدم الحالي دون التأثير على زملائه."""
    if not request.user.is_authenticated:
        return JsonResponse({"detail": "يلزم تسجيل الدخول."}, status=401)
    try:
        payload = json.loads(request.body or b"{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        return JsonResponse({"detail": "بيانات التفضيلات غير صالحة."}, status=400)
    theme = payload.get("theme_preference")
    if theme not in {"light", "dark", "system"}:
        return JsonResponse({"detail": "اختر مظهرًا فاتحًا أو داكنًا أو حسب الجهاز."}, status=400)
    request.user.theme_preference = theme
    request.user.save(update_fields=["theme_preference"])
    return JsonResponse({"theme_preference": request.user.theme_preference})


@csrf_protect
@require_http_methods(["PATCH"])
def user_profile(request):
    """Allow a signed-in user to update only their own display name and email."""
    if not request.user.is_authenticated:
        return JsonResponse({"detail": "يلزم تسجيل الدخول."}, status=401)
    try:
        payload = json.loads(request.body or b"{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        return JsonResponse({"detail": "بيانات الحساب غير صالحة."}, status=400)
    display_name = str(payload.get("display_name", "")).strip()
    email = str(payload.get("email", "")).strip()
    if not display_name or len(display_name) > 160:
        return JsonResponse({"detail": "أدخل اسمًا ظاهرًا صحيحًا لا يتجاوز 160 حرفًا."}, status=400)
    if len(email) > 254 or (email and ("@" not in email or email.startswith("@") or email.endswith("@"))):
        return JsonResponse({"detail": "أدخل بريدًا إلكترونيًا صحيحًا."}, status=400)
    request.user.display_name = display_name
    request.user.email = email
    request.user.save(update_fields=["display_name", "email"])
    return JsonResponse({"user": session_user_payload(request.user)["user"]})


@csrf_protect
@require_POST
def user_change_password(request):
    """Change the authenticated user's own password after verifying the current one."""
    if not request.user.is_authenticated:
        return JsonResponse({"detail": "يلزم تسجيل الدخول."}, status=401)
    try:
        payload = json.loads(request.body or b"{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        return JsonResponse({"detail": "بيانات تغيير كلمة المرور غير صالحة."}, status=400)
    current_password = payload.get("current_password", "")
    new_password = payload.get("new_password", "")
    if not isinstance(current_password, str) or not isinstance(new_password, str) or not current_password or not new_password:
        return JsonResponse({"detail": "أدخل كلمة المرور الحالية والجديدة."}, status=400)
    if not request.user.check_password(current_password):
        return JsonResponse({"detail": "كلمة المرور الحالية غير صحيحة."}, status=400)
    try:
        validate_password(new_password, request.user)
    except DjangoValidationError as exc:
        return JsonResponse({"detail": " ".join(exc.messages)}, status=400)
    request.user.set_password(new_password)
    request.user.save(update_fields=["password"])
    update_session_auth_hash(request, request.user)
    return JsonResponse({"detail": "تم تغيير كلمة المرور."})


@csrf_protect
@require_POST
def user_disable_mfa(request):
    """Disable optional TOTP only after password and fresh TOTP verification."""
    if not request.user.is_authenticated:
        return JsonResponse({"detail": "يلزم تسجيل الدخول."}, status=401)
    try:
        payload = json.loads(request.body or b"{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        return JsonResponse({"detail": "بيانات إيقاف المصادقة غير صالحة."}, status=400)
    password = payload.get("current_password", "")
    token = str(payload.get("token", "")).strip()
    user = request.user
    if not isinstance(password, str) or not user.check_password(password):
        return JsonResponse({"detail": "كلمة المرور الحالية غير صحيحة."}, status=400)
    if not user.totp_enabled or not user.totp_secret_encrypted:
        return JsonResponse({"detail": "المصادقة الثنائية غير مفعّلة على هذا الحساب."}, status=400)
    from companies.models import CompanyMembership
    mandatory_roles = ("admin", "accountant", "hr_manager", "purchasing_manager", "sales_manager", "warehouse_manager")
    if CompanyMembership.objects.filter(
        user=user, is_active=True, company__is_active=True, role__in=mandatory_roles,
    ).exists():
        return JsonResponse({"detail": "لا يمكن إيقاف المصادقة الثنائية؛ فهي إلزامية حسب صلاحيات حسابك."}, status=403)
    try:
        from .mfa import _matching_counter, decrypt_totp_secret
        counter = _matching_counter(decrypt_totp_secret(user.totp_secret_encrypted), token)
    except (ImproperlyConfigured, ValueError):
        return JsonResponse({"detail": "تعذر التحقق من إعداد المصادقة؛ تواصل مع مسؤول النظام."}, status=503)
    if counter is None or counter <= user.totp_last_counter:
        return JsonResponse({"detail": "رمز المصادقة غير صحيح أو سبق استخدامه."}, status=400)
    user.totp_enabled = False
    user.totp_secret_encrypted = ""
    user.totp_pending_secret_encrypted = ""
    user.totp_recovery_codes = []
    user.totp_last_counter = -1
    user.save(update_fields=[
        "totp_enabled", "totp_secret_encrypted", "totp_pending_secret_encrypted",
        "totp_recovery_codes", "totp_last_counter",
    ])
    return JsonResponse({"detail": "تم إيقاف المصادقة الثنائية."})
