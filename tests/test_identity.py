from ub200_intelligence.identity import (
    audit_team_identities,
    build_unique_team_name_index,
    normalize_team_name,
    resolve_exact_team_id,
    resolve_provider_team_id,
)


def test_normalization_handles_accents_and_punctuation():
    assert normalize_team_name("Atlético-Madrid") == "atleticomadrid"


def test_duplicate_team_ids_are_flagged_not_auto_merged():
    teams = [("fd:64", "Liverpool FC"), ("fd:7118", "Liverpool F.C.")]
    collisions = audit_team_identities(teams)
    assert len(collisions) == 1
    assert collisions[0].team_ids == ("fd:64", "fd:7118")
    assert resolve_exact_team_id("Liverpool", teams) is None


def test_same_name_across_provider_namespaces_is_not_a_same_provider_collision():
    teams = [
        ("fd:64", "Liverpool FC"),
        ("public-team:liverpool-fc", "Liverpool FC"),
    ]
    assert audit_team_identities(teams) == ()


def test_normalization_unifies_common_provider_variants_without_fuzzy_matching():
    assert normalize_team_name("Manchester Utd") == normalize_team_name("Man United")
    assert normalize_team_name("Paris SG") == normalize_team_name("Paris Saint-Germain")
    assert normalize_team_name("Bayern Munich") == normalize_team_name("FC Bayern München")
    assert normalize_team_name("Atlético-Madrid") == normalize_team_name("Atletico Madrid")
    assert normalize_team_name("United") != normalize_team_name("Manchester United")


def test_ambiguous_normalized_names_are_excluded_from_index():
    index = build_unique_team_name_index([
        ("fd:1", "Paris Saint-Germain"),
        ("fd:2", "Paris SG"),
        ("fd:3", "Arsenal FC"),
    ])
    assert "parissaintgermain" not in index
    assert index["arsenal"] == "fd:3"


def test_provider_identity_resolves_only_unique_canonical_name():
    canonical = [("fd:57", "Arsenal FC"), ("fd:61", "Chelsea FC")]
    assert resolve_provider_team_id("openligadb", "101", "Arsenal", canonical) == "fd:57"
    assert resolve_provider_team_id("openligadb", "102", "United", canonical) is None


def test_provider_identity_rejects_ambiguous_canonical_names():
    canonical = [("fd:1", "Paris Saint-Germain"), ("fd:2", "Paris SG")]
    assert resolve_provider_team_id("provider-x", "p-1", "PSG", canonical) is None


def test_persisted_alias_must_still_match_external_name():
    canonical = [("fd:57", "Arsenal FC"), ("fd:61", "Chelsea FC")]
    aliases = {("provider-x", "team-9"): "fd:57"}
    assert resolve_provider_team_id(
        "provider-x", "team-9", "Arsenal", canonical, aliases
    ) == "fd:57"
    assert resolve_provider_team_id(
        "provider-x", "team-9", "Chelsea", canonical, aliases
    ) is None


def test_canonical_index_never_promotes_other_provider_ids():
    from ub200_intelligence.identity import build_canonical_team_name_index

    index = build_canonical_team_name_index([
        ("fd:57", "Arsenal FC"),
        ("openligadb-team:101", "Chelsea FC"),
        ("archive:openfootball:arsenal", "Arsenal"),
    ])
    assert index == {"arsenal": "fd:57"}


def test_dotted_legal_suffixes_normalize_like_unpunctuated_suffixes():
    assert normalize_team_name("Liverpool FC") == normalize_team_name("Liverpool F.C.")
    assert normalize_team_name("Sporting C.P.") == normalize_team_name("Sporting CP")
