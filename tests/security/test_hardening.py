"""Regression tests for body size limits, origin checks, production secrets, and demo mode."""

import pytest
from httpx import AsyncClient
from pydantic import ValidationError
from starlette.requests import Request

from app.config import Settings
from app.core.errors import ForbiddenOriginError
from app.core.rate_limit import InMemorySlidingWindowLimiter
from app.core.security import verify_same_origin
from app.dependencies import is_demo_request


@pytest.mark.asyncio
async def test_invalid_and_negative_content_length_returns_400(client: AsyncClient) -> None:
    res_bad = await client.post(
        "/api/v1/assistant/chat",
        content=b"{}",
        headers={"Content-Type": "application/json", "Content-Length": "abc"},
    )
    assert res_bad.status_code == 400
    assert res_bad.json()["error"]["code"] == "INVALID_CONTENT_LENGTH"

    res_neg = await client.post(
        "/api/v1/assistant/chat",
        content=b"{}",
        headers={"Content-Type": "application/json", "Content-Length": "-5"},
    )
    assert res_neg.status_code == 400
    assert res_neg.json()["error"]["code"] == "INVALID_CONTENT_LENGTH"


@pytest.mark.asyncio
async def test_oversized_body_without_content_length_returns_413(client: AsyncClient) -> None:
    async def _gen():
        yield b'{"message":"'
        yield b"a" * 17000
        yield b'"}'

    res = await client.post(
        "/api/v1/assistant/chat",
        content=_gen(),
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code == 413
    assert res.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_verify_same_origin_production_requires_origin_or_referer() -> None:
    prod = Settings(
        APP_ENV="production",
        APP_SECRET="prod-secret-key-at-least-32-characters-long",  # noqa: S106
    )
    req_none = Request({"type": "http", "headers": [(b"host", b"breathemap.app")]})
    with pytest.raises(ForbiddenOriginError):
        verify_same_origin(req_none, prod)

    req_ref_ok = Request(
        {
            "type": "http",
            "headers": [
                (b"host", b"breathemap.app"),
                (b"referer", b"https://breathemap.app/assistant"),
            ],
        }
    )
    verify_same_origin(req_ref_ok, prod)

    req_ref_bad = Request(
        {
            "type": "http",
            "headers": [
                (b"host", b"breathemap.app"),
                (b"referer", b"https://evil.example.com/phish"),
            ],
        }
    )
    with pytest.raises(ForbiddenOriginError):
        verify_same_origin(req_ref_bad, prod)


def test_production_rejects_default_app_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_SECRET", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, APP_ENV="production")


def test_demo_mode_off_ignores_header() -> None:
    req = Request({"type": "http", "headers": [(b"x-breathemap-demo", b"true")]})
    off_settings = Settings(DEMO_MODE="off")
    allow_settings = Settings(DEMO_MODE="allow")
    assert is_demo_request(req, off_settings) is False
    assert is_demo_request(req, allow_settings) is True


@pytest.mark.asyncio
async def test_assistant_rejects_oversized_recent_turns_item(client: AsyncClient) -> None:
    res = await client.post(
        "/api/v1/assistant/chat",
        json={"message": "Air now?", "recent_turns": ["x" * 501]},
    )
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


def test_rate_limiter_prunes_stale_keys_over_1000() -> None:
    limiter = InMemorySlidingWindowLimiter()
    for i in range(1005):
        limiter._history[f"stale:{i}"] = [0.0]
    limiter.check_and_record("fresh", max_requests=5, window_seconds=60)
    assert len(limiter._history) == 1
