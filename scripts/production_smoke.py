"""Read-only production connectivity checks. Never prints credential values."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "config" / "ub200.json").read_text(encoding="utf-8"))
TIMEOUT = 15


def require(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Secret manquant : {name}")
    return value


def check_football_data() -> None:
    key = require("FOOTBALL_DATA_API_KEY")
    response = requests.get(
        "https://api.football-data.org/v4/competitions/PL",
        headers={"X-Auth-Token": key, "User-Agent": "UB200-Production-Smoke/1.0"},
        timeout=TIMEOUT,
    )
    if response.status_code != 200:
        raise RuntimeError(f"football-data.org : HTTP {response.status_code}")
    payload = response.json()
    if payload.get("code") != "PL":
        raise RuntimeError("football-data.org : réponse inattendue")
    print("OK — football-data.org : authentification et compétition PL validées")


def check_telegram() -> None:
    token = require("TELEGRAM_BOT_TOKEN")
    base = f"https://api.telegram.org/bot{token}"
    me = requests.get(f"{base}/getMe", timeout=TIMEOUT)
    if me.status_code != 200 or not me.json().get("ok"):
        raise RuntimeError("Telegram : getMe a échoué (token invalide ou API indisponible)")
    bot = me.json()["result"]
    chat_id = str(CONFIG["telegram"]["channel_id"])
    chat = requests.get(f"{base}/getChat", params={"chat_id": chat_id}, timeout=TIMEOUT)
    if chat.status_code != 200 or not chat.json().get("ok"):
        raise RuntimeError("Telegram : canal inaccessible ; vérifier que le bot est membre/admin")
    channel = chat.json()["result"]
    username = channel.get("username")
    expected = CONFIG["telegram"]["channel_url"].rstrip("/").split("/")[-1].lstrip("@")
    if username and username.lower() != expected.lower():
        raise RuntimeError("Telegram : le canal résolu ne correspond pas au canal UB200 configuré")

    membership = requests.get(
        f"{base}/getChatMember",
        params={"chat_id": chat_id, "user_id": bot["id"]},
        timeout=TIMEOUT,
    )
    if membership.status_code != 200 or not membership.json().get("ok"):
        raise RuntimeError("Telegram : impossible de vérifier les droits du bot dans le canal")
    member = membership.json()["result"]
    if member.get("status") not in ("administrator", "creator"):
        raise RuntimeError("Telegram : le bot doit être administrateur du canal")
    if member.get("can_post_messages") is not True:
        raise RuntimeError("Telegram : le bot n'a pas le droit can_post_messages")

    print(f"OK — Telegram : bot @{bot.get('username', 'sans_username')} authentifié")
    print("OK — Telegram : canal UB200 accessible")
    print("OK — Telegram : bot administrateur avec droit de publication (aucun message envoyé)")


def main() -> int:
    optional = (
        "FOOTBALLDATA_IO_API",
        "SPORTMONKS_API_KEY",
        "ODDS_API_KEY",
        "GEMINI_API_KEY",
        "OPENAI_API_KEY",
        "TELEGRAM_API_ID",
        "TELEGRAM_API_HASH",
    )
    print("UB200 Nation — contrôle de connectivité sans publication")
    for name in optional:
        print(f"{'CONFIGURÉ' if os.getenv(name, '').strip() else 'ABSENT'} — {name}")
    try:
        check_football_data()
        check_telegram()
    except (RuntimeError, requests.RequestException, ValueError) as exc:
        print(f"ÉCHEC — {exc}", file=sys.stderr)
        return 1
    print("SMOKE TEST RÉUSSI — aucune publication ni mise en jeu réelle effectuée")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
