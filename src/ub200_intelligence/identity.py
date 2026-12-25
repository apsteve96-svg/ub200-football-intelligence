"""Conservative team identity auditing; never fuzzy-merge teams automatically."""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable


def normalize_team_name(name: str) -> str:
    value = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    value = value.casefold().replace("&", " and ")
    value = re.sub(r"[^a-z0-9]+", " ", value)
    value = " ".join(value.split())
    value = re.sub(r"\b([a-z])\s+([a-z])\b", r"\1\2", value)
    return value


@dataclass(frozen=True, slots=True)
class TeamIdentityCollision:
    normalized_name: str
    team_ids: tuple[str, ...]
    display_names: tuple[str, ...]


def _provider_namespace(team_id: str) -> str:
    """Return the provider namespace without interpreting provider-specific IDs."""
    namespace, separator, _ = str(team_id).partition(":")
    return namespace if separator else "__unscoped__"


def audit_team_identities(teams: Iterable[tuple[str, str]]) -> tuple[TeamIdentityCollision, ...]:
    """Find duplicate normalized names within one provider namespace.

    One exact name represented once by football-data.org and once by a public
    archive is a normal cross-source alias, not an identity collision. Multiple
    IDs with that name inside the same provider remain ambiguous and are blocked.
    """
    grouped: dict[str, dict[str, list[tuple[str, str]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for team_id, name in teams:
        normalized = normalize_team_name(name)
        if normalized:
            team_id = str(team_id)
            grouped[normalized][_provider_namespace(team_id)].append(
                (team_id, str(name))
            )
    collisions = []
    for normalized, namespaces in grouped.items():
        duplicate_rows = [
            row
            for rows in namespaces.values()
            if len({team_id for team_id, _ in rows}) > 1
            for row in rows
        ]
        if duplicate_rows:
            collisions.append(TeamIdentityCollision(
                normalized_name=normalized,
                team_ids=tuple(sorted({team_id for team_id, _ in duplicate_rows})),
                display_names=tuple(sorted({name for _, name in duplicate_rows})),
            ))
    return tuple(sorted(collisions, key=lambda item: item.normalized_name))


def resolve_exact_team_id(name: str, teams: Iterable[tuple[str, str]]) -> str | None:
    """Resolve only a unique exact normalized name; return None on ambiguity or absence."""
    normalized = normalize_team_name(name)
    matches = {str(team_id) for team_id, team_name in teams
               if normalize_team_name(team_name) == normalized}
    return next(iter(matches)) if len(matches) == 1 else None
