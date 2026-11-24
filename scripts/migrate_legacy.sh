#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Support the historical locations used by both projects; explicit env vars win.
first_existing() {
  for candidate in "$@"; do
    if [[ -n "$candidate" && -f "$candidate" ]]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

if [[ -n "${LASSIPRONO_DB:-}" ]]; then
  LASSIPRONO_SOURCE="$LASSIPRONO_DB"
else
  LASSIPRONO_SOURCE="$(first_existing \
    "$HOME/lassiprono/data/lassiprono.db" \
    "$HOME/lassiprono/data/pronos.db" \
    "$HOME/lassiprono/pronos.db" \
    "$HOME/lassiprono/football.db" || true)"
fi

if [[ -n "${PRONOS_ENGINE_DB:-}" ]]; then
  PRONOS_SOURCE="$PRONOS_ENGINE_DB"
else
  PRONOS_SOURCE="$(first_existing \
    "$HOME/pronos-engine/pronos.db" \
    "$HOME/pronos-engine/data/pronos.db" \
    "$HOME/pronos-engine/data/football.db" \
    "$HOME/pronos/pronos.db" \
    "$HOME/pronos/data/pronos.db" || true)"
fi

TARGET_DB="${UB200_DB:-$ROOT/data/ub200_intelligence.db}"
args=()

if [[ -n "$LASSIPRONO_SOURCE" && -f "$LASSIPRONO_SOURCE" ]]; then
  args+=(--lassiprono-db "$LASSIPRONO_SOURCE")
  echo "Source LassiProno détectée : $LASSIPRONO_SOURCE"
else
  echo "Source LassiProno absente. Définis LASSIPRONO_DB si son chemin est différent."
fi

if [[ -n "$PRONOS_SOURCE" && -f "$PRONOS_SOURCE" ]]; then
  args+=(--pronos-engine-db "$PRONOS_SOURCE")
  echo "Source Pronos Engine détectée : $PRONOS_SOURCE"
else
  echo "Source Pronos Engine absente. Définis PRONOS_ENGINE_DB si son chemin est différent."
fi

if [[ ${#args[@]} -eq 0 ]]; then
  echo "ERREUR : aucune base source détectée ; aucune modification effectuée."
  exit 2
fi

mkdir -p "$(dirname "$TARGET_DB")"
if [[ -f "$TARGET_DB" ]]; then
  backup="${TARGET_DB}.backup.$(date -u +%Y%m%dT%H%M%SZ)"
  python - "$TARGET_DB" "$backup" <<'PY'
import sqlite3
import sys

source_path, backup_path = sys.argv[1:3]
with sqlite3.connect(source_path) as source, sqlite3.connect(backup_path) as backup:
    source.backup(backup)
    result = backup.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        raise SystemExit(f"Sauvegarde SQLite invalide : {result}")
PY
  echo "Sauvegarde SQLite vérifiée : $backup"
fi

echo
echo "=== IMPORT DES DONNÉES SPORTIVES (sans toucher aux sources) ==="
python -m ub200_intelligence migrate "${args[@]}" --db "$TARGET_DB"

echo
echo "=== CONTRÔLE DES DONNÉES ==="
python -m ub200_intelligence status --db "$TARGET_DB"
