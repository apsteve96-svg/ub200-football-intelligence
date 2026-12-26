from datetime import datetime, timedelta, timezone

import pytest

from ub200_intelligence.decision import Quote, build_decision


NOW = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)


def high_confidence():
    return dict(sample_size=500, calibration_matches=500, ece=0.02,
                data_coverage=1.0, source_quality=1.0, data_age_minutes=10.0, market_validation={"1X2": {"sample_size": 300, "ece": 0.03}})


def test_most_likely_result_is_not_automatically_best_value():
    probs = {"1X2": {"1": 0.60, "N": 0.25, "2": 0.15}}
    quotes = [
        Quote("1X2", "1", 1.50, "book", NOW),
        Quote("1X2", "N", 4.20, "book", NOW),
        Quote("1X2", "2", 7.00, "book", NOW),
    ]
    result = build_decision(probs, quotes, as_of=NOW, **high_confidence())
    assert result.most_likely_result["selection"] == "1"
    assert result.best_value["selection"] == "N"


def test_no_odds_means_no_value_claim():
    result = build_decision(
        {"1X2": {"1": 0.55, "N": 0.25, "2": 0.20}}, [],
        as_of=NOW, **high_confidence(),
    )
    assert result.most_likely_result["selection"] == "1"
    assert result.best_value is None
    assert result.status == "no_value_found"


def test_low_confidence_forces_abstention_even_when_value_candidate_exists():
    probs = {"1X2": {"1": 0.60, "N": 0.25, "2": 0.15}}
    quotes = [
        Quote("1X2", "1", 1.9, "book", NOW),
        Quote("1X2", "N", 4.2, "book", NOW),
        Quote("1X2", "2", 7.0, "book", NOW),
    ]
    result = build_decision(
        probs, quotes, as_of=NOW, sample_size=40, calibration_matches=20,
        ece=0.15, data_coverage=0.5, source_quality=0.5,
        data_age_minutes=10.0,
        market_validation={"1X2": {"sample_size": 300, "ece": 0.03}},
    )
    assert result.best_value is None
    assert result.status == "abstain_low_confidence"


def test_stale_odds_are_ignored():
    probs = {"1X2": {"1": 0.6, "N": 0.25, "2": 0.15}}
    quotes = [
        Quote("1X2", "1", 2.0, "book", NOW - timedelta(hours=8)),
        Quote("1X2", "N", 4.2, "book", NOW - timedelta(hours=8)),
        Quote("1X2", "2", 7.0, "book", NOW - timedelta(hours=8)),
    ]
    result = build_decision(probs, quotes, as_of=NOW, **high_confidence())
    assert result.best_value is None


def test_rejects_future_quotes_and_bad_probability_sums():
    with pytest.raises(ValueError):
        build_decision(
            {"1X2": {"1": 0.7, "N": 0.2, "2": 0.2}}, [],
            as_of=NOW, **high_confidence(),
        )


def test_explanations_are_always_returned():
    result = build_decision(
        {"1X2": {"1": 0.55, "N": 0.25, "2": 0.20}}, [],
        as_of=NOW, **high_confidence(),
    )
    assert len(result.explanations) >= 2
    assert any("probabilité" in sentence for sentence in result.explanations)


def test_incomplete_bookmaker_market_is_not_used_for_value():
    probs = {"1X2": {"1": 0.60, "N": 0.25, "2": 0.15}}
    quotes = [
        Quote("1X2", "1", 1.80, "book", NOW),
        Quote("1X2", "N", 4.20, "book", NOW),
    ]
    result = build_decision(probs, quotes, as_of=NOW, **high_confidence())
    assert result.most_likely_result["selection"] == "1"
    assert result.best_value is None
    assert result.status == "no_value_found"


def test_value_is_rejected_without_market_specific_oos_validation():
    probs = {"1X2": {"1": 0.60, "N": 0.25, "2": 0.15}}
    quotes = [
        Quote("1X2", "1", 1.50, "book", NOW),
        Quote("1X2", "N", 4.20, "book", NOW),
        Quote("1X2", "2", 7.00, "book", NOW),
    ]
    confidence = high_confidence()
    confidence.pop("market_validation")
    result = build_decision(probs, quotes, as_of=NOW, **confidence)
    assert result.best_value is None
    assert result.status == "no_value_found"
    assert any("validation hors échantillon propre" in item for item in result.explanations)
