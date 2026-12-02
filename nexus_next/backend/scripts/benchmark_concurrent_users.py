"""Concurrent authenticated HTTP benchmark against an isolated million-entry database."""

# Requests are restricted to a validated loopback HTTP(S) origin before opening a URL.
# ruff: noqa: S310
import atexit
import concurrent.futures
import http.cookiejar
import json
import logging
import math
import os
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
import sys

# When executed as ``python scripts/...py``, Python puts the scripts folder
# (not the Django project root) at sys.path[0]. Add the backend root so that
# ``config.settings`` and the Django apps resolve exactly as they do via manage.py.
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django
django.setup()

from django.db import connection
from accounts.models import User
from companies.models import Company, CompanyMembership
from accounting.models import ChartOfAccount

logger = logging.getLogger(__name__)


def require_isolated_benchmark_database():
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database()")
        database_name = cursor.fetchone()[0]
    if not (
        database_name.endswith("benchmark")
        or database_name.endswith("nexus_test")
        or os.getenv("ALLOW_BENCHMARK_DATABASE") == "1"
    ):
        raise SystemExit(
            f"Refusing benchmark writes to database {database_name!r}; "
            "use an isolated *benchmark or nexus_test database."
        )


def deactivate_benchmark_users(usernames):
    try:
        for user in User.objects.filter(username__in=usernames):
            user.is_active = False
            user.set_unusable_password()
            user.save(update_fields=["is_active", "password"])
        CompanyMembership.objects.filter(user__username__in=usernames).update(is_active=False)
    except Exception:  # noqa: BLE001 - cleanup must not hide the benchmark's original result.
        logger.debug("Benchmark user cleanup failed; preserving the benchmark result.", exc_info=True)


def _validated_base_url(value):
    parsed = urllib.parse.urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise SystemExit("BENCHMARK_BASE_URL must be a loopback HTTP(S) URL without credentials/query/fragment.")
    return value.rstrip("/")


BASE = _validated_base_url(os.getenv("BENCHMARK_BASE_URL", "http://127.0.0.1:8000"))
PASSWORD = secrets.token_urlsafe(32)
ITERATIONS = int(os.getenv("BENCHMARK_ITERATIONS", "5"))
if ITERATIONS < 1:
    raise SystemExit("BENCHMARK_ITERATIONS must be a positive integer.")


def client():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar)), jar


def call_once(opener, url, method="GET", payload=None, headers=None):
    parsed = urllib.parse.urlsplit(url)
    base = urllib.parse.urlsplit(BASE)
    if (
        parsed.scheme != base.scheme
        or parsed.hostname != base.hostname
        or parsed.port != base.port
        or parsed.username
        or parsed.password
    ):
        raise ValueError("Benchmark requests must stay on the validated loopback origin.")
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    started = time.perf_counter()
    try:
        with opener.open(req, timeout=30) as response:
            return response.status, time.perf_counter() - started, response.read(), None
    except urllib.error.HTTPError as exc:
        return exc.code, time.perf_counter() - started, exc.read(), None
    except (TimeoutError, socket.timeout) as exc:
        return None, time.perf_counter() - started, b"", f"timeout: {exc}"
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            return None, time.perf_counter() - started, b"", f"timeout: {exc.reason}"
        return None, time.perf_counter() - started, b"", f"network error: {exc.reason}"


def call(opener, url, method="GET", payload=None, headers=None):
    """Retry a timed-out request exactly once; never retry a completed HTTP response."""
    total_duration = 0.0
    last = (None, 0.0, b"", "request was not attempted")
    for attempt in range(2):
        last = call_once(opener, url, method, payload, headers)
        total_duration += last[1]
        if last[3] is None or not last[3].startswith("timeout:") or attempt == 1:
            break
    return last[0], total_duration, last[2], last[3]


def pct(values, fraction):
    values = sorted(values)
    return round(values[min(len(values)-1, math.ceil(fraction*len(values))-1)]*1000, 1) if values else 0


def main():
    require_isolated_benchmark_database()
    company = Company.objects.filter(code__startswith="BENCH-").order_by("-id").first()
    account = ChartOfAccount.objects.filter(company=company, code="1110").first() if company else None
    if not company or not account:
        raise SystemExit("The million-entry benchmark company/account was not found.")
    suffix = str(int(time.time()))
    usernames = []
    atexit.register(deactivate_benchmark_users, usernames)
    for i in range(100):
        username = f"loadtest-{suffix}-{i+1:02d}"
        User.objects.create_user(username=username, password=PASSWORD)
        usernames.append(username)

    # Authenticate every synthetic user exactly once while it has no protected
    # company role. Then attach the accountant membership and reuse that session
    # across all concurrency stages; repeated logins would correctly trigger MFA.
    authenticated_clients = {}
    for username in usernames:
        opener, jar = client()
        code, _, _, error = call(opener, BASE + "/api/csrf/")
        csrf = next((cookie.value for cookie in jar if cookie.name == "csrftoken"), None)
        if code != 200 or not csrf:
            raise RuntimeError(f"{username}: CSRF setup failed: HTTP {code}; {error or ''}")
        code, _, body, error = call(
            opener, BASE + "/api/auth/login/", "POST",
            {"username": username, "password": PASSWORD},
            {"Content-Type": "application/json", "X-CSRFToken": csrf, "Referer": BASE + "/"},
        )
        if code != 200:
            raise RuntimeError(
                f"{username}: login failed: HTTP {code}; "
                f"{error or body[:200].decode('utf-8', 'replace')}"
            )
        CompanyMembership.objects.create(
            user=User.objects.get(username=username), company=company,
            role=CompanyMembership.Role.ACCOUNTANT, all_branches=True,
        )
        authenticated_clients[username] = opener

    date_query = f"company={company.pk}&date_from=2026-01-01&date_to=2026-12-31"
    endpoints = [
        ("journal_list", f"/api/accounting/journal-entries/?company={company.pk}&page=1&page_size=100"),
        ("journal_summary", f"/api/accounting/journal-entries/summary/?company={company.pk}"),
        ("trial_balance", f"/api/accounting/journal-entries/trial-balance/?{date_query}"),
        ("general_ledger", f"/api/accounting/journal-entries/general-ledger/?{date_query}&account={account.pk}&page=1&page_size=100"),
    ]
    requests_per_user = ITERATIONS * len(endpoints)
    report = {
        "company_id": company.pk,
        "dataset": "1,000,000 journal entries / 2,000,000 journal lines",
        "iterations_per_user": ITERATIONS,
        "retry_policy": "one retry for timeout only",
        "stages": [],
    }

    for count in (10, 20, 30, 50, 100):
        barrier = threading.Barrier(count)
        samples, errors = [], []
        lock = threading.Lock()
        start_stage = time.perf_counter()

        def add_error(record, error_lock=lock, stage_errors=errors):
            with error_lock:
                stage_errors.append(record)

        def worker(username, stage_barrier=barrier, sample_lock=lock, stage_samples=samples):
            attempted = 0
            opener = authenticated_clients[username]
            try:
                stage_barrier.wait(timeout=60)

                for iteration in range(ITERATIONS):
                    for name, path in endpoints:
                        attempted += 1
                        status_code, duration, body, error = call(opener, BASE + path)
                        with sample_lock:
                            stage_samples.append((name, status_code, duration))
                        if status_code != 200:
                            add_error({
                                "user": username, "iteration": iteration + 1,
                                "endpoint": name, "status": status_code,
                                "error": error,
                                "body": body[:200].decode("utf-8", "replace"),
                            })
            except Exception as exc:  # noqa: BLE001 - worker boundary records every failure as request errors.
                # Account for every request this worker did not get to issue.
                remaining = requests_per_user - attempted
                for missing in range(remaining):
                    name = endpoints[(attempted + missing) % len(endpoints)][0]
                    add_error({
                        "user": username, "endpoint": name,
                        "error": f"worker stopped before request: {type(exc).__name__}: {exc}",
                        "not_sent": True,
                    })

        with concurrent.futures.ThreadPoolExecutor(max_workers=count) as pool:
            futures = [pool.submit(worker, username) for username in usernames[:count]]
            # Workers capture their own failures and convert unsent requests into
            # request-level errors; collecting every future ensures no silent loss.
            for future in concurrent.futures.as_completed(futures):
                future.result()

        elapsed = time.perf_counter() - start_stage
        by_name = {}
        for name, _status_code, duration in samples:
            by_name.setdefault(name, []).append(duration)
        stats = {
            name: {
                "responses": len(values),
                "p50_ms": pct(values, .50),
                "p95_ms": pct(values, .95),
                "p99_ms": pct(values, .99),
                "max_ms": round(max(values) * 1000, 1),
            }
            for name, values in by_name.items()
        }
        expected = count * requests_per_user
        completed = sum(1 for _, status_code, _ in samples if status_code == 200)
        errored = len(errors)
        stage = {
            "concurrent_users": count,
            "requests_expected": expected,
            "requests_completed": completed,
            "requests_errored": errored,
            "accounting_check": completed + errored == expected,
            "http_responses_received": len(samples),
            "wall_seconds": round(elapsed, 2),
            "throughput_successful_requests_per_second": round(completed / elapsed, 2) if elapsed else 0,
            "endpoints": stats,
            "error_samples": errors[:20],
        }
        report["stages"].append(stage)
        print(json.dumps(stage, ensure_ascii=False), flush=True)
        if not stage["accounting_check"] or errored:
            report["failed"] = True

    output = Path("concurrent-load-test.json")
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"LOAD_TEST_RESULT={output.resolve()}", flush=True)
    if report.get("failed") or len(report["stages"]) != 5:
        raise SystemExit("Concurrent load test failed; see the JSON artifact.")


if __name__ == "__main__":
    main()
