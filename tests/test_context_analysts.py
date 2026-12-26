from datetime import datetime, timedelta, timezone

import pytest

from ub200_intelligence.context_analysts import (
    ContextEvidence,
    compare_context_panels,
    score_context_analyst,
    score_context_panel,
)


NOW = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)


def item(key, score=80, *, age=1, quality=1.0, status="confirmed", sample=5):
    return ContextEvidence(
        key=key, score=score, weight=1.0, source_quality=quality,
        collected_at=NOW - timedelta(hours=age), status=status,
        sample_size=sample, source_name="test-provider",
    )


def test_reported_injury_evidence_reduces_confidence_not_score():
    confirmed = score_context_analyst(
        "availability", [item("availability_index", 30)], as_of=NOW
    )
    reported = score_context_analyst(
        "availability",
        [item("availability_index", 30, status="reported")],
        as_of=NOW,
    )
    assert confirmed.score == reported.score
    assert confirmed.confidence > reported.confidence
    assert reported.reported_count == 1


def test_future_evidence_is_excluded_to_prevent_leakage():
    result = score_context_analyst(
        "lineup",
        [ContextEvidence("confirmed_starters", 95, 1, 1.0, NOW + timedelta(minutes=1))],
        as_of=NOW,
    )
    assert result.score is None
    assert result.evidence_count == 0


def test_stale_evidence_reduces_confidence_and_is_flagged():
    fresh = score_context_analyst(
        "schedule_fatigue", [item("rest_advantage", 70, age=1)], as_of=NOW
    )
    stale = score_context_analyst(
        "schedule_fatigue", [item("rest_advantage", 70, age=500)], as_of=NOW
    )
    assert fresh.score == stale.score
    assert fresh.confidence > stale.confidence
    assert stale.stale_count == 1


def test_missing_analysts_remain_unavailable():
    panel = score_context_panel({}, as_of=NOW)
    assert len(panel) == 6
    assert all(result.score is None for result in panel.values())


def test_invalid_evidence_is_rejected():
    with pytest.raises(ValueError):
        item("availability_index", 101)


def test_comparison_is_home_perspective():
    home = score_context_panel(
        {"availability": [item("availability_index", 90)]}, as_of=NOW
    )
    away = score_context_panel(
        {"availability": [item("availability_index", 40)]}, as_of=NOW
    )
    diff = compare_context_panels(home, away)
    assert diff["availability"] == 50
    assert diff["lineup"] is None
