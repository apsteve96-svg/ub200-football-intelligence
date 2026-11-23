#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

LASSIPRONO_DB="${LASSIPRONO_DB:-$HOME/lassiprono/data/lassiprono.db}"
PRONOS_ENGINE_DB="${PRONOS_ENGINE_DB:-$HOME/pronos-engine/pronos.db}"
TARGET_DB="${UB200_DB:-$ROOT/data/ub200_intelligence.db}"

args=()
if [[ -f "$LASSIPRONO_DB" ]]; then
  args+=(--lassiprono-db "$LASSIPRONO_DB")
  echo "Source LassiProno détectée : $LASSIPRONO_DB"
else
  echo "Source LassiProno absente : $LASSIPRONO_DB"
fi

if [[ -f "$PRONOS_ENGINE_DB" ]]; then
  args+=(--pronos-engine-db "$PRONOS_ENGINE_DB")
  echo "Source Pronos Engine détectée : $PRONOS_ENGINE_DB"
else
  echo "Source Pronos Engine absente : $PRONOS_ENGINE_DB"
fi

if [[ ${#args[@]} -eq 0 ]]; then
  echo "ERREUR : aucune base source détectée. Définis LASSIPRONO_DB et/ou PRONOS_ENGINE_DB."
  exit 2
fi

mkdir -p "$(dirname "$TARGET_DB")"
if [[ -f "$TARGET_DB" ]]; then
  backup="${TARGET_DB}.backup.$(date -u +%Y%m%dT%H%M%SZ)"
  cp -p "$TARGET_DB" "$backup"
  echo "Sauvegarde de la base cible : $backup"
fi

echo
echo "=== IMPORT DES DONNÉES SPORTIVES ==="
python -m ub200_intelligence migrate "${args[@]}" --db "$TARGET_DB"

echo
echo "=== CONTRÔLE DES DONNÉES ==="
python -m ub200_intelligence status --db "$TARGET_DB"
