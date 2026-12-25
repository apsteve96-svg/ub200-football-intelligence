from ub200_intelligence.identity import (
    audit_team_identities, normalize_team_name, resolve_exact_team_id,
)


def test_normalization_handles_accents_and_punctuation():
    assert normalize_team_name("Atlético-Madrid") == "atletico madrid"


def test_duplicate_team_ids_are_flagged_not_auto_merged():
    teams = [("fd:64", "Liverpool FC"), ("fd:7118", "Liverpool F.C.")]
    collisions = audit_team_identities(teams)
    assert len(collisions) == 1
    assert collisions[0].team_ids == ("fd:64", "fd:7118")
    assert resolve_exact_team_id("Liverpool", teams) is None


def test_unique_exact_identity_resolves():
    assert resolve_exact_team_id("Arsenal FC", [("fd:57", "Arsenal FC")]) == "fd:57"
