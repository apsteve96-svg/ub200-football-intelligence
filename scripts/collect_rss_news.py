"""Collect UB200 RSS/Atom team-news feeds and persist feed cache/health.

RSS content is retained as reported evidence only; it never confirms injuries,
suspensions or official lineups by itself.
"""
from __future__ import annotations

import json
import os

from ub200_intelligence.postgres_store import open_store
from ub200_intelligence.providers.rss_news import RSSNewsCollector


def main() -> int:
    if os.getenv("UB200_ENV", "development").lower() == "production" and not os.getenv("UB200_DATABASE_URL", "").strip():
        raise SystemExit("UB200_DATABASE_URL is required in production")
    store = open_store()
    collector = RSSNewsCollector(store=store, timeout=12.0, max_workers=8, cache_hours=24.0)
    articles, reports = collector.collect_with_report()
    summary = {
        "feeds_total": len(reports),
        "feeds_ok": sum(row.get("status") in {"updated", "unchanged", "empty"} for row in reports),
        "feeds_failed": sum(row.get("status") == "failed" for row in reports),
        "articles": len(articles),
        "latest_published_at": max(
            (item.published_at for item in articles if item.published_at), default=None
        ).isoformat() if any(item.published_at for item in articles) else None,
        "feeds": reports,
        "policy": "reported_only_not_confirmed",
    }
    print("UB200 RSS COLLECTION — " + json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0 if summary["feeds_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
