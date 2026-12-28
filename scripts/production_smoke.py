"""Live read-only production checks. Never print API credentials."""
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


def check_metricool() -> None:
    token = os.getenv("METRICOOL_API_TOKEN", "").strip()
    user_id = os.getenv("METRICOOL_USER_ID", "").strip()
    blog_id = os.getenv("METRICOOL_BLOG_ID", "").strip()
    if not (token and user_id and blog_id):
        print("NON CONFIGURÉ — Metricool REST fallback (METRICOOL_API_TOKEN requis)")
        return
    response = requests.get(
        "https://app.metricool.com/api/admin/simpleProfiles",
        params={"userId": user_id},
        headers={"X-Mc-Auth": token, "Accept": "application/json"},
        timeout=TIMEOUT,
    )
    if response.status_code != 200:
        print(f"ALERTE — Metricool REST : HTTP {response.status_code}; fallback non validé")
        return
    try:
        payload = response.json()
    except ValueError:
        print("ALERTE — Metricool REST : réponse JSON invalide")
        return
    rows = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        print("ALERTE — Metricool REST : catalogue de marques inattendu")
        return
    brand = next(
        (item for item in rows if str(item.get("id") or item.get("blogId")) == blog_id),
        None,
    )
    if brand is None:
        print(f"ALERTE — Metricool REST : marque blogId={blog_id} non accessible")
        return
    print(
        f"OK — Metricool REST : marque {brand.get('label') or blog_id} accessible; "
        "programmation Facebook activable"
    )


def check_telegram() -> None:
    candidates = [
        ("TELEGRAM_BOT_TOKEN", os.getenv("TELEGRAM_BOT_TOKEN", "").strip()),
        ("BOT_TOKEN (legacy)", os.getenv("TELEGRAM_BOT_TOKEN_LEGACY", "").strip()),
    ]
    candidates = [(name, token) for name, token in candidates if token]
    if not candidates:
        raise RuntimeError("Secret manquant : TELEGRAM_BOT_TOKEN")
    selected_name = None
    selected_token = None
    failures = []
    for name, token in candidates:
        token_id, separator, token_secret = token.partition(":")
        if not (separator and token_id.isdecimal() and len(token_secret) >= 20):
            failures.append(f"{name}: format atypique")
            continue
        base = f"https://api.telegram.org/bot{token}"
        try:
            me = requests.get(f"{base}/getMe", timeout=TIMEOUT)
            payload = me.json()
        except (requests.RequestException, ValueError):
            failures.append(f"{name}: getMe non joignable")
            continue
        if me.status_code == 200 and payload.get("ok"):
            selected_name, selected_token = name, token
            bot = payload["result"]
            break
        description = str(payload.get("description") or "erreur non précisée")[:100]
        failures.append(f"{name}: HTTP {me.status_code} — {description}")
    if selected_token is None:
        raise RuntimeError("Telegram : aucun token valide — " + " ; ".join(failures))
    base = f"https://api.telegram.org/bot{selected_token}"
    chat_id = str(CONFIG["telegram"]["channel_id"])
    chat = requests.get(f"{base}/getChat", params={"chat_id": chat_id}, timeout=TIMEOUT)
    try:
        chat_payload = chat.json()
    except ValueError as exc:
        raise RuntimeError(f"Telegram : réponse getChat invalide (HTTP {chat.status_code})") from exc
    if chat.status_code != 200 or not chat_payload.get("ok"):
        description = str(chat_payload.get("description") or "erreur non précisée")[:180]
        raise RuntimeError(f"Telegram : canal inaccessible (HTTP {chat.status_code}) — {description}")
    channel = chat_payload["result"]
    username = channel.get("username")
    expected = CONFIG["telegram"]["channel_url"].rstrip("/").split("/")[-1].lstrip("@")
    if username and username.lower() != expected.lower():
        raise RuntimeError("Telegram : le canal résolu ne correspond pas au canal UB200 configuré")
    membership = requests.get(
        f"{base}/getChatMember",
        params={"chat_id": chat_id, "user_id": bot["id"]},
        timeout=TIMEOUT,
    )
    try:
        membership_payload = membership.json()
    except ValueError as exc:
        raise RuntimeError(f"Telegram : réponse getChatMember invalide (HTTP {membership.status_code})") from exc
    if membership.status_code != 200 or not membership_payload.get("ok"):
        description = str(membership_payload.get("description") or "erreur non précisée")[:180]
        raise RuntimeError(f"Telegram : vérification des droits impossible — {description}")
    member = membership_payload["result"]
    if member.get("status") not in ("administrator", "creator"):
        raise RuntimeError("Telegram : le bot doit être administrateur du canal")
    if member.get("can_post_messages") is not True:
        raise RuntimeError("Telegram : le bot n'a pas le droit can_post_messages")
    print(f"OK — Telegram : token valide via {selected_name}; bot @{bot.get('username', 'sans_username')}")
    print("OK — Telegram : canal UB200 accessible")
    print("OK — Telegram : administrateur avec droit de publication (aucun message envoyé)")


def main() -> int:
    print("UB200 — contrôles réels, lecture seule")
    publication_disabled = os.getenv("UB200_DISABLE_PUBLICATION", "true").strip().lower() in {
        "1", "true", "yes", "on",
    }
    failures: list[str] = []
    checks = [("football-data.org", check_football_data, True)]
    if publication_disabled:
        print("IGNORÉ — Telegram et Metricool : publications désactivées en production.")
    else:
        checks.extend([
            ("Metricool", check_metricool, False),
            ("Telegram", check_telegram, True),
        ])
    for name, check, required in checks:
        try:
            check()
        except (RuntimeError, requests.RequestException, ValueError) as exc:
            level = "ÉCHEC" if required else "ALERTE"
            print(f"{level} — {name}: {exc}", file=sys.stderr)
            if required:
                failures.append(name)
    if failures:
        print("ÉCHEC — contrôles obligatoires : " + ", ".join(failures), file=sys.stderr)
        return 1
    for name in (
        "FOOTBALLDATA_IO_API", "SPORTMONKS_API_KEY", "THE_ODDS_API_KEY",
        "GEMINI_API_KEY", "OPENAI_API_KEY",
    ):
        print(f"{'CONFIGURÉ' if os.getenv(name, '').strip() else 'ABSENT'} — {name}")
    print("OK — contrôles principaux terminés ; aucune publication effectuée")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
