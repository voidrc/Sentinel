"""Integration tests against a live Sentinel deployment.

Skipped unless SENTINEL_LIVE_API points at a running API, e.g.:
    SENTINEL_LIVE_API=http://localhost:8090 \
    SENTINEL_LIVE_USER=admin SENTINEL_LIVE_PASS=... \
    .venv/bin/pytest services/core/tests/test_api_live.py
"""

from __future__ import annotations

import json
import os
import urllib.request

import pytest

BASE = os.environ.get("SENTINEL_LIVE_API")
USER = os.environ.get("SENTINEL_LIVE_USER", "admin")
PASS = os.environ.get("SENTINEL_LIVE_PASS", "")

pytestmark = pytest.mark.skipif(
    not BASE, reason="set SENTINEL_LIVE_API to run live API tests"
)


def _req(path: str, token: str | None = None, method: str = "GET",
         body: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}


@pytest.fixture(scope="module")
def token() -> str:
    code, body = _req("/api/auth/login", method="POST",
                      body={"username": USER, "password": PASS})
    assert code == 200, body
    return body["token"]


def test_unauthenticated_rejected() -> None:
    code, _ = _req("/api/stats")
    assert code == 401


def test_login_and_stats(token: str) -> None:
    code, body = _req("/api/stats", token=token)
    assert code == 200
    assert body["targets"] >= 0
    assert body["suspects"] >= 0


def test_targets_list(token: str) -> None:
    code, body = _req("/api/targets", token=token)
    assert code == 200 and isinstance(body, list)


def test_internal_reports_requires_token() -> None:
    code, _ = _req("/api/internal/reports", method="POST",
                   body={"tracking_code_hash": "x"})
    assert code == 403


def test_metrics_no_auth() -> None:
    req = urllib.request.Request(BASE + "/api/metrics")
    with urllib.request.urlopen(req, timeout=10) as resp:
        text = resp.read().decode()
    assert "sentinel_targets_total" in text
