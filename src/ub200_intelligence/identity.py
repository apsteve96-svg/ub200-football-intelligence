"""Canonical club-name normalization and conservative identity resolution.

Names are normalized for matching only. Provider IDs remain namespaced and are
linked explicitly to the canonical UB200 team ID; similar names are never merged.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable


# Explicit, reviewable equivalences for well-known provider naming variants.
# Keys and values are compact normalized names; this is not fuzzy matching.
_NAME_ALIASES = {
    "manutd": "manchesterunited",
    "manchesterutd": "manchesterunited",
    "manunited": "manchesterunited",
    "mufc": "manchesterunited",
    "mancity": "manchestercity",
    "intermilan": "internazionale",
    "internazionalemilano": "internazionale",
    "inter": "internazionale",
    "psg": "parissaintgermain",
    "parissg": "parissaintgermain",
    "bayernmunich": "bayernmunchen",
    "borussiamonchengladbach": "borussiamonchengladbach",
    "monchengladbach": "borussiamonchengladbach",
    "athleticbilbao": "athleticclub",
    "wolves": "wolverhamptonwanderers",
    "wolverhampton": "wolverhamptonwanderers",
    "psv": "psveindhoven",
    "benfica": "slbenfica",
    "porto": "fcporto",
    "realbetis": "realbetisbalompie",
    "ajax": "ajaxamsterdam",
    "atleticodemadrid": "atleticomadrid",
    "clubatleticodemadrid": "atleticomadrid",
    "bayer04leverkusen": "bayerleverkusen",
    "racingsantander": "realracingclubsantander",
    "realracingclubdesantander": "realracingclubsantander",
    "sportinglisbon": "sportingcp",
    "sportingclubeportugal": "sportingcp",
    "redbullleipzig": "rbleipzig",
    "rbleipzig": "rbleipzig",
}


def _fold(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.casefold().replace("&", " and ")
    value = re.sub(r"[^a-z0-9]+", " ", value)
    tokens = value.split()
    # Remove only well-known legal/team suffixes at the edges. Do not erase
    # meaningful words in the middle of a club name.
    suffixes = {"fc", "afc", "cf", "sc", "s.c", "football", "club", "calcio"}
    while tokens and tokens[-1] in suffixes:
        tokens.pop()
    while tokens and tokens[0] in {"fc", "afc", "cf", "sc", "club"}:
        tokens.pop(0)
    return "".join(tokens)


def normalize_team_name(name: str) -> str:
    """Return a stable exact-match key; accents, punctuation and known aliases fold."""
    compact = _fold(name)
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
    """Find duplicate normalized names within a provider namespace."""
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
    """Index only names resolving to exactly one ID; ambiguous keys are excluded."""
    grouped: dict[str, set[str]] = defaultdict(set)
    for team_id, name in teams:
        key = normalize_team_name(name)
        if key:
            grouped[key].add(str(team_id))
    return {key: next(iter(ids)) for key, ids in grouped.items() if len(ids) == 1}


def resolve_exact_team_id(name: str, teams: Iterable[tuple[str, str]]) -> str | None:
    """Resolve a unique exact normalized name; return None on ambiguity or absence."""
    return build_unique_team_name_index(teams).get(normalize_team_name(name))
