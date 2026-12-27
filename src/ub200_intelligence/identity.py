"""Canonical club-name normalization and conservative identity resolution.

Normalization creates comparison keys only. It never changes provider IDs or
merges clubs. Cross-provider links must resolve to one canonical team exactly.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable


# Explicit aliases only. Values are stable canonical comparison keys.
_NAME_ALIASES = {
    "manutd": "manchesterunited",
    "manchesterutd": "manchesterunited",
    "manunited": "manchesterunited",
    "mufc": "manchesterunited",
    "mancity": "manchestercity",
    "inter": "internazionale",
    "intermilan": "internazionale",
    "internazionalemilano": "internazionale",
    "psg": "parissaintgermain",
    "parissg": "parissaintgermain",
    "bayernmunich": "bayernmunchen",
    "monchengladbach": "borussiamonchengladbach",
    "athleticbilbao": "athleticclub",
    "wolves": "wolverhamptonwanderers",
    "wolverhampton": "wolverhamptonwanderers",
    "psv": "psveindhoven",
    "benfica": "slbenfica",
    "porto": "fcporto",
    "atleticodemadrid": "atleticomadrid",
    "clubatleticodemadrid": "atleticomadrid",
    "bayer04leverkusen": "bayerleverkusen",
    "racingsantander": "realracingclubsantander",
    "realracingclubdesantander": "realracingclubsantander",
    "sportinglisbon": "sportingcp",
    "sportingclubeportugal": "sportingcp",
    "redbullleipzig": "rbleipzig",
}


def _compact(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.casefold().replace("&", " and ").replace(".", "")
    value = re.sub(r"[^a-z0-9]+", " ", value)
    tokens = value.split()
    # Strip only legal/structural tokens at the edges.
    suffixes = {"fc", "afc", "cf", "sc", "football", "club", "calcio"}
    prefixes = {"fc", "afc", "cf", "sc", "club"}
    while tokens and tokens[-1] in suffixes:
        tokens.pop()
    while tokens and tokens[0] in prefixes:
        tokens.pop(0)
    return "".join(tokens)


def normalize_team_name(name: str) -> str:
    """Return a deterministic comparison key; no fuzzy or substring matching."""
    compact = _compact(name)
    return _NAME_ALIASES.get(compact, compact)


@dataclass(frozen=True, slots=True)
class TeamIdentityCollision:
    normalized_name: str
    team_ids: tuple[str, ...]
    display_names: tuple[str, ...]


def _provider_namespace(team_id: str) -> str:
    namespace, separator, _ = str(team_id).partition(":")
    return namespace if separator else "__unscoped__"


def audit_team_identities(teams: Iterable[tuple[str, str]]) -> tuple[TeamIdentityCollision, ...]:
    """Find duplicate normalized names inside one provider namespace."""
    grouped: dict[str, dict[str, list[tuple[str, str]]]] = defaultdict(lambda: defaultdict(list))
    for team_id, name in teams:
        normalized = normalize_team_name(name)
        if normalized:
            team_id = str(team_id)
            grouped[normalized][_provider_namespace(team_id)].append((team_id, str(name)))
    collisions = []
    for normalized, namespaces in grouped.items():
        duplicate_rows = [
            row for rows in namespaces.values()
            if len({team_id for team_id, _ in rows}) > 1 for row in rows
        ]
        if duplicate_rows:
            collisions.append(TeamIdentityCollision(
                normalized_name=normalized,
                team_ids=tuple(sorted({team_id for team_id, _ in duplicate_rows})),
                display_names=tuple(sorted({name for _, name in duplicate_rows})),
            ))
    return tuple(sorted(collisions, key=lambda item: item.normalized_name))


def build_unique_team_name_index(teams: Iterable[tuple[str, str]]) -> dict[str, str]:
    """Index names resolving to exactly one ID; ambiguous keys are excluded."""
    grouped: dict[str, set[str]] = defaultdict(set)
    for team_id, name in teams:
        key = normalize_team_name(name)
        if key:
            grouped[key].add(str(team_id))
    return {key: next(iter(ids)) for key, ids in grouped.items() if len(ids) == 1}


def resolve_exact_team_id(name: str, teams: Iterable[tuple[str, str]]) -> str | None:
    """Resolve a unique exact normalized name; return None on ambiguity or absence."""
    return build_unique_team_name_index(teams).get(normalize_team_name(name))


def build_canonical_team_name_index(
    teams: Iterable[tuple[str, str]],
    canonical_prefixes: tuple[str, ...] = ("fd:",),
) -> dict[str, str]:
    """Index only canonical UB200 IDs, excluding provider-scoped and archive IDs."""
    canonical = (
        (str(team_id), str(name))
        for team_id, name in teams
        if str(team_id).startswith(canonical_prefixes)
    )
    return build_unique_team_name_index(canonical)


def resolve_provider_team_id(
    provider: str,
    external_team_id: str,
    external_name: str,
    canonical_teams: Iterable[tuple[str, str]],
    persisted_aliases: dict[tuple[str, str], str] | None = None,
) -> str | None:
    """Resolve a provider team to a canonical ID without guessing.

    Existing aliases are accepted only while their external name still matches
    the canonical team's normalized name. Otherwise the resolver fails closed.
    """
    provider_key = str(provider).strip().lower()
    external_id = str(external_team_id).strip()
    external_key = normalize_team_name(external_name)
    if not provider_key or not external_id or not external_key:
        return None
    canonical_rows = [(str(team_id), str(name)) for team_id, name in canonical_teams]
    canonical_by_id = {team_id: name for team_id, name in canonical_rows}
    aliases = persisted_aliases or {}
    existing = aliases.get((provider_key, external_id))
    if existing is not None:
        canonical_name = canonical_by_id.get(str(existing))
        if canonical_name and normalize_team_name(canonical_name) == external_key:
            return str(existing)
        return None
    return resolve_exact_team_id(external_name, canonical_rows)
