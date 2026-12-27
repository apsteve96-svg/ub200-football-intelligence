from datetime import datetime, timedelta, timezone

from ub200_intelligence.analyst_consensus import AnalystForecast, fit_analyst_consensus


START = datetime(2024, 1, 1, tzinfo=timezone.utc)


def row(i, analyst, probs, outcome):
    return AnalystForecast(
        fixture_id=f"fx-{i}", kickoff=START + timedelta(days=i),
        issued_at=START + timedelta(days=i) - timedelta(hours=3), analyst=analyst, probabilities=probs, outcome=outcome,
    )


def make_dataset(n=240):
    records = []
    for i in range(n):
        outcome = "H" if i % 3 != 0 else "A"
        # Analyst alpha is informative; beta is deliberately noisy.
        alpha = (0.72, 0.16, 0.12) if outcome == "H" else (0.12, 0.16, 0.72)
        beta = (0.34, 0.33, 0.33)
        records.extend([row(i, "alpha", alpha, outcome), row(i, "beta", beta, outcome)])
    return records


def test_learns_weights_from_older_matches_and_reports_future_validation():
    result = fit_analyst_consensus(make_dataset(), minimum_validation_fixtures=60)
    assert result.status == "validated_candidate"
    assert result.validation_fixtures >= 60
    assert result.weights["alpha"] > result.weights["beta"]
    assert abs(sum(result.weights.values()) - 1.0) < 1e-5
    assert result.consensus_brier is not None
    assert result.confidence > 0
    assert result.analysts["alpha"].score_0_100 > result.analysts["beta"].score_0_100
    assert result.analysts["alpha"].weight > result.analysts["beta"].weight


def test_refuses_to_learn_from_too_little_history():
    result = fit_analyst_consensus(make_dataset(40))
    assert result.status == "insufficient_evidence"
    assert result.weights == {}
    assert result.confidence == 0


def test_single_analyst_cannot_claim_consensus():
    records = [row(i, "only", (0.6, 0.2, 0.2), "H") for i in range(220)]
    result = fit_analyst_consensus(records)
    assert result.status == "insufficient_evidence"


def test_invalid_probabilities_rejected():
    try:
        row(0, "alpha", (0.7, 0.2, 0.2), "H")
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_validation_is_chronological_and_not_in_training():
    records = make_dataset()
    result = fit_analyst_consensus(records)
    assert result.validation_fixtures == 72



def test_default_holdout_gate_refuses_small_validation_sample():
    result = fit_analyst_consensus(make_dataset())
    assert result.status == "insufficient_validation_evidence"
    assert result.weights == {}
    assert result.validation_fixtures == 72
