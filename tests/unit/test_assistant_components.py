"""Unit tests for assistant facts, validator, fallback templates, and quota manager."""

from datetime import UTC, datetime

import pytest

from app.assistant.facts import (
    FactsBundle,
    build_facts_json,
    build_user_reports_block,
    estimate_tokens,
    extract_allowed_numbers,
)
from app.assistant.fallback import build_quick_reply
from app.assistant.gemini_client import AssistantDraft, FakeGeminiClient, RealGeminiClient
from app.assistant.intents import Intent
from app.assistant.quota import QuotaManager
from app.assistant.validator import validate_draft
from app.config import Settings
from app.core.errors import StorageUnavailableError
from app.storage.memory_store import MemoryStore


def test_facts_budget_and_reports_truncation() -> None:
    bundle = FactsBundle()
    for i in range(120):
        bundle.add_fact(f"metric_{i}", f"some-long-value-{i}-" + "x" * 30, unit="µg/m³")

    facts_json = build_facts_json(bundle)
    assert estimate_tokens(facts_json) <= 1500

    reports = [{"category": "smoke", "description": f"Report {i}: " + "a" * 200} for i in range(8)]
    block = build_user_reports_block(reports)
    lines = block.splitlines()
    assert len(lines) == 5
    assert all(len(line) <= 140 for line in lines)


def test_validator_rules() -> None:
    bundle = FactsBundle()
    bundle.add_fact("pm25", 142.4, unit="µg/m³")
    bundle.add_fact("duration_min", 30, unit="min")
    facts_json = build_facts_json(bundle)
    allowed = extract_allowed_numbers(facts_json)
    valid_ids = bundle.valid_ids()

    good = AssistantDraft(
        summary="PM2.5 is around 142 µg/m³ for your 30 min outing.",
        recommendation="Consider a shorter session with lower estimated exposure.",
        reasons=["PM2.5 is 142.4 µg/m³."],
        caveats=["Modelled data."],
        used_fact_ids=["F1", "F2"],
    )
    ok, err = validate_draft(good, allowed_numbers=allowed, valid_fact_ids=valid_ids)
    assert ok is True
    assert err is None

    # Invented number fails
    bad_num = good.model_copy(update={"summary": "PM2.5 is 999 µg/m³ today."})
    ok, err = validate_draft(bad_num, allowed_numbers=allowed, valid_fact_ids=valid_ids)
    assert ok is False and err == "validator_ungrounded_number"

    # Banned word fails
    bad_word = good.model_copy(update={"recommendation": "This route is completely safe."})
    ok, err = validate_draft(bad_word, allowed_numbers=allowed, valid_fact_ids=valid_ids)
    assert ok is False and err == "validator_banned_phrase"

    # Bad fact ID fails
    bad_id = good.model_copy(update={"used_fact_ids": ["F99"]})
    ok, err = validate_draft(bad_id, allowed_numbers=allowed, valid_fact_ids=valid_ids)
    assert ok is False and err == "validator_invalid_fact_id"

    # URL fails
    bad_url = good.model_copy(update={"caveats": ["See https://example.com"]})
    ok, err = validate_draft(bad_url, allowed_numbers=allowed, valid_fact_ids=valid_ids)
    assert ok is False and err == "validator_url"


def test_fallback_quick_replies_for_all_intents() -> None:
    sample_cards = [
        {
            "type": "air_summary",
            "data": {"band": "Poor", "index": 240, "pm25": 102, "source": "Demo"},
        },
        {
            "type": "time_window",
            "data": {
                "cleanest": {
                    "start_time": "2026-11-25T13:00:00",
                    "end_time": "2026-11-25T16:00:00",
                    "avg_pm25": 68.0,
                },
                "worst": {
                    "start_time": "2026-11-25T21:00:00",
                    "end_time": "2026-11-25T00:00:00",
                    "avg_pm25": 150.0,
                },
            },
        },
        {
            "type": "activity_advice",
            "data": {"summary": "Advice for Jog at L4", "advice": "Shorten session."},
        },
        {
            "type": "route_comparison",
            "data": {
                "options": [
                    {
                        "mode": "metro",
                        "status": "available",
                        "dose_ug": 40.0,
                        "duration_min": 30,
                        "is_estimated": True,
                    },
                    {
                        "mode": "car",
                        "status": "available",
                        "dose_ug": 90.0,
                        "duration_min": 20,
                        "is_estimated": False,
                    },
                ],
                "departure_suggestion": {"time": "2026-11-25T14:30:00", "reduction_pct": 35},
            },
        },
        {"type": "home_tips", "data": [{"title": "Keep windows closed"}]},
        {"type": "reports", "data": [{"id": "1", "category": "smoke"}]},
        {"type": "glossary", "data": {"term": "pm25", "definition": "Fine particles."}},
    ]
    for intent in (
        Intent.AIR_NOW,
        Intent.BEST_TIME,
        Intent.ACTIVITY_ADVICE,
        Intent.ROUTE_COMPARE,
        Intent.HOME_TIPS,
        Intent.REPORTS_NEARBY,
        Intent.REPORT_HELP,
        Intent.EXPLAIN,
    ):
        reply = build_quick_reply(intent, cards=sample_cards)
        assert reply["summary"]
        assert reply["recommendation"]


@pytest.mark.asyncio
async def test_quota_manager_limits_and_e36_fallback() -> None:
    store = MemoryStore()
    settings = Settings(
        GEMINI_ENABLED=True,
        GEMINI_API_KEY="fake-key",
        GEMINI_DAILY_LIMIT=2,
        GEMINI_RPM_LIMIT=4,
        ASSISTANT_AI_PER_IP_PER_DAY=5,
    )
    qm = QuotaManager(store, settings)
    now = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)

    # Check before increment does NOT consume quota
    ok, _ = await qm.can_use_ai("u1", now=now)
    assert ok is True
    assert await store.get_count("ai_daily:2026-11-25") == 0

    await qm.record_ai_call("u1", now=now)
    await qm.record_ai_call("u1", now=now)

    ok2, reason2 = await qm.can_use_ai("u1", now=now)
    assert ok2 is False
    assert reason2 == "quota_daily_exhausted"

    # StorageUnavailableError fallback (E36)
    class FailingCounterStore:
        async def increment(self, key: str, window_seconds: int = 86400) -> int:
            raise StorageUnavailableError()

        async def get_count(self, key: str) -> int:
            raise StorageUnavailableError()

    qm_fail = QuotaManager(FailingCounterStore(), settings)
    ok_fb, _ = await qm_fail.can_use_ai("u1", now=now)
    assert ok_fb is True


@pytest.mark.asyncio
async def test_fake_and_real_gemini_client_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_default = FakeGeminiClient()
    draft, err = await fake_default.generate("hi")
    assert err is None and draft is not None and fake_default.call_count == 1

    fake_handler = FakeGeminiClient(handler=lambda _txt: (None, "custom_err"))
    draft_h, err_h = await fake_handler.generate("hi")
    assert draft_h is None and err_h == "custom_err"

    class _Resp:
        def __init__(self, text: str) -> None:
            self.text = text

    valid_json = (
        '{"summary":"S","recommendation":"R","reasons":[],"caveats":[],"used_fact_ids":["F1"]}'
    )

    class _FakeModels:
        def __init__(self, outcomes: list[object]) -> None:
            self._outcomes = outcomes
            self.calls: list[str] = []

        async def generate_content(self, *, model: str, **_kwargs: object) -> object:
            self.calls.append(model)
            outcome = self._outcomes.pop(0)
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

    def _make_client(outcomes: list[object], model: str = "gemini-3.8-flash") -> RealGeminiClient:
        client = RealGeminiClient(api_key="test-key", model=model)
        fake_models = _FakeModels(outcomes)

        class _Aio:
            models = fake_models

        class _Client:
            aio = _Aio()

        monkeypatch.setattr(client, "_client", _Client())
        return client

    c_ok = _make_client([_Resp(valid_json)])
    d_ok, e_ok = await c_ok.generate("prompt")
    assert e_ok is None and d_ok is not None and d_ok.summary == "S"

    c_fb = _make_client([RuntimeError("404 model not found"), _Resp(valid_json)])
    d_fb, e_fb = await c_fb.generate("prompt")
    assert e_fb is None and d_fb is not None

    c_fb_to = _make_client([RuntimeError("404 not found"), TimeoutError()])
    assert await c_fb_to.generate("prompt") == (None, "gemini_timeout")

    c_fb_err = _make_client([RuntimeError("404 not found"), RuntimeError("429 quota exceeded")])
    assert await c_fb_err.generate("prompt") == (None, "gemini_rate_limited")

    assert await _make_client([TimeoutError()]).generate("p") == (None, "gemini_timeout")
    assert await _make_client([_Resp("not-json")]).generate("p") == (None, "gemini_invalid_json")
    assert await _make_client([RuntimeError("boom")]).generate("p") == (None, "gemini_error")
