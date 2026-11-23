from datetime import datetime, timedelta, timezone

import pytest

from ub200_intelligence.domain import (
    Evidence, EvidenceStatus, EvidenceType, Match, OddsQuote
)
from ub200_intelligence.quality import DecisionStatus, assess_evidence


NOW = datetime(2026, 11, 23, 12, tzinfo=timezone.utc)


def evidence(**overrides):
    values = dict(
        evidence_id="e1",
        subject_id="team-1",
        evidence_type=EvidenceType.INJURY,
        status=EvidenceStatus.CONFIRMED,
        source_name="Club official",
        source_url="https://example.test/news",
        published_at=NOW - timedelta(hours=1),
        retrieved_at=NOW - timedelta(minutes=5),
        valid_from=None,
        confidence=1.0,
        details={"player": "Player 1"},
    )
    values.update(overrides)
    return Evidence(**values)


def test_match_requires_timezone_aware_kickoff():
    with pytest.raises(ValueError):
        Match("m1", "league", "home", "away", datetime(2026, 11, 24))


def test_match_rejects_same_team():
    with pytest.raises(ValueError):
        Match("m1", "league", "same", "same", NOW)


def test_odds_quote_rejects_invalid_decimal_price():
    with pytest.raises(ValueError):
        OddsQuote("m1", "book", "1x2", "home", 1.0, NOW)


def test_fresh_confirmed_evidence_is_usable():
    result = assess_evidence([evidence()], now=NOW, require_confirmed_availability=True)
    assert result.status is DecisionStatus.READY
    assert len(result.usable_evidence) == 1


def test_rumour_cannot_be_used_as_confirmed_injury():
    result = assess_evidence(
        [evidence(status=EvidenceStatus.RUMOUR)],
        now=NOW,
        require_confirmed_availability=True,
    )
    assert result.status is DecisionStatus.ABSTAIN
    assert result.usable_evidence == ()


def test_stale_evidence_causes_abstention():
    result = assess_evidence(
        [evidence(published_at=NOW - timedelta(days=5))],
        now=NOW,
    )
    assert result.status is DecisionStatus.ABSTAIN
    assert result.issues[0].code == "stale_evidence"


def test_duplicate_evidence_is_flagged():
    item = evidence()
    result = assess_evidence([item, item], now=NOW)
    assert result.status is DecisionStatus.ABSTAIN
    assert any(issue.code == "duplicate_evidence" for issue in result.issues)
