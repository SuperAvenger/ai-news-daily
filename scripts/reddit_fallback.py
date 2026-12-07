#!/usr/bin/env python3
"""Reddit fetcher with resilient multi-tier fallback (JSON -> Arctic Shift -> RSS -> Google News)."""

from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote_plus

import feedparser
import requests

from scripts import fetch_and_push_base as app

SUBREDDITS = ("artificial", "MachineLearning", "LocalLLaMA", "singularity")
ARCTIC_SHIFT_URL = "https://arctic-shift.photon-reddit.com/api/posts/search"
GOOGLE_NEWS_RSS_TEMPLATE = (
    "https://news.google.com/rss/search?q=site:reddit.com/r/{subreddit}+when:1d"
    "&hl=en-US&gl=US&ceid=US:en"
)
ARCTIC_SHIFT_DELAY_SECONDS = float(os.environ.get("ARCTIC_SHIFT_DELAY_SECONDS", "0.35"))

LAST_REDDIT_STATS: dict[str, dict[str, Any]] = {}


def _entry_link(entry: Any) -> str:
    link = str(entry.get("link", "") or "").strip()
    if link:
        return link
    for candidate in entry.get("links", []) or []:
        href = str(candidate.get("href", "") or "").strip()
        if href:
            return href
    return ""


def _parse_reddit_post_row(row: dict[str, Any], subreddit: str, now: datetime) -> dict[str, Any] | None:
    title = str(row.get("title") or "").strip()
    if not title or row.get("stickied") or row.get("removed_by_category"):
        return None
    try:
        created_utc = int(float(row.get("created_utc", 0)))
    except (TypeError, ValueError):
        return None
    if created_utc <= 0:
        return None
    published = datetime.fromtimestamp(created_utc, tz=timezone.utc)
    if not app.is_recent(published, now):
        return None
    link = str(row.get("url") or "").strip()
    if not link:
        permalink = str(row.get("permalink") or "").strip()
        link = f"https://www.reddit.com{permalink}" if permalink.startswith("/") else permalink
    elif link.startswith("/"):
        link = f"https://www.reddit.com{link}"
    if not link:
        return None
    return app._item(
        title=title,
        link=link,
        source=f"r/{subreddit}",
        published_at=published,
        score=row.get("score", 0),
        comments=row.get("num_comments", 0),
        summary=app._clean_html(str(row.get("selftext") or "")),
    )


def _fetch_subreddit_json(subreddit: str, now: datetime) -> list[dict[str, Any]]:
    data = app._get_json(
        f"https://www.reddit.com/r/{subreddit}/hot.json?limit=15",
        params={"raw_json": 1},
    )
    items: list[dict[str, Any]] = []
    for post in data.get("data", {}).get("children", []):
        row = post.get("data", {})
        parsed = _parse_reddit_post_row(row, subreddit, now)
        if parsed:
            items.append(parsed)
    return items


def _fetch_subreddit_arctic_shift(subreddit: str, now: datetime) -> list[dict[str, Any]]:
    """Fetch recent subreddit posts via Arctic Shift public mirror API (cloud-IP friendly)."""
    cutoff = int((now - timedelta(hours=app.LOOKBACK_HOURS)).timestamp())
    params = {
        "subreddit": subreddit,
        "after": cutoff,
        "limit": 25,
        "sort": "desc",
    }
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            response = requests.get(
                ARCTIC_SHIFT_URL,
                params=params,
                headers=app.HEADERS,
                timeout=app.REQUEST_TIMEOUT,
            )
            if response.status_code in (422, 429, 500, 502, 503, 504) and attempt == 0:
                time.sleep(max(ARCTIC_SHIFT_DELAY_SECONDS, 0.5))
                continue
            response.raise_for_status()
            payload = response.json()
            rows = payload.get("data", []) if isinstance(payload, dict) else []
            items: list[dict[str, Any]] = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                parsed = _parse_reddit_post_row(row, subreddit, now)
                if parsed:
                    items.append(parsed)
            items.sort(key=lambda r: (r.get("score", 0), r["published_at"]), reverse=True)
            return items[:15]
        except (requests.RequestException, TypeError, ValueError) as exc:
            last_exc = exc
            if attempt == 0:
                time.sleep(max(ARCTIC_SHIFT_DELAY_SECONDS, 0.5))
    if last_exc is not None:
        raise last_exc
    return []


def _fetch_subreddit_rss(subreddit: str, now: datetime) -> list[dict[str, Any]]:
    """Fetch one subreddit through its public Atom feed."""
    url = f"https://www.reddit.com/r/{subreddit}/hot.rss?limit=15"
    response = requests.get(url, headers=app.HEADERS, timeout=app.REQUEST_TIMEOUT)
    response.raise_for_status()
    parsed = feedparser.parse(response.content)
    items: list[dict[str, Any]] = []

    for entry in parsed.entries[:15]:
        title = str(entry.get("title", "") or "").strip()
        link = _entry_link(entry)
        published = app._feed_datetime(entry)
        if not title or not link or not app.is_recent(published, now):
            continue
        summary = app._clean_html(
            str(entry.get("summary", "") or entry.get("content", "") or "")
        )
        items.append(
            app._item(
                title=title,
                link=link,
                source=f"r/{subreddit}",
                published_at=published,
                summary=summary,
            )
        )
    return items


def _fetch_subreddit_google_news(subreddit: str, now: datetime) -> list[dict[str, Any]]:
    """Last-resort RSS discovery via Google News site search for the subreddit."""
    url = GOOGLE_NEWS_RSS_TEMPLATE.format(subreddit=quote_plus(subreddit))
    response = requests.get(url, headers=app.HEADERS, timeout=app.REQUEST_TIMEOUT)
    response.raise_for_status()
    parsed = feedparser.parse(response.content)
    items: list[dict[str, Any]] = []

    for entry in parsed.entries[:10]:
        raw_title = str(entry.get("title", "") or "").strip()
        # Strip trailing " - Reddit" / " - r/..." noise from Google News titles
        title = raw_title.rsplit(" - Reddit", 1)[0].strip() if " - Reddit" in raw_title else raw_title
        link = _entry_link(entry)
        published = app._feed_datetime(entry)
        if not title or not link or not app.is_recent(published, now):
            continue
        summary = app._clean_html(str(entry.get("summary", "") or ""))
        items.append(
            app._item(
                title=title,
                link=link,
                source=f"r/{subreddit}",
                published_at=published,
                summary=summary,
            )
        )
    return items


def fetch_reddit_ai_resilient(
    limit: int = 8, now: datetime | None = None
) -> list[dict[str, Any]]:
    """Fetch Reddit via JSON, falling back through Arctic Shift, RSS, and Google News."""
    current = app._as_utc(now or app.utc_now())
    items: list[dict[str, Any]] = []
    LAST_REDDIT_STATS.clear()

    for idx, subreddit in enumerate(SUBREDDITS):
        rows: list[dict[str, Any]] = []
        backend = "failed"
        try:
            rows = _fetch_subreddit_json(subreddit, current)
            backend = "reddit_json"
        except (requests.RequestException, TypeError, ValueError) as exc:
            print(f"Reddit JSON r/{subreddit} failed: {exc}; trying Arctic Shift / RSS fallbacks")
            if idx > 0 and ARCTIC_SHIFT_DELAY_SECONDS > 0:
                time.sleep(ARCTIC_SHIFT_DELAY_SECONDS)
            fallbacks = (
                ("arctic_shift", _fetch_subreddit_arctic_shift),
                ("reddit_rss", _fetch_subreddit_rss),
                ("google_news_rss", _fetch_subreddit_google_news),
            )
            for fb_name, fb_fn in fallbacks:
                try:
                    rows = fb_fn(subreddit, current)
                    if rows:
                        backend = fb_name
                        print(f"Reddit fallback ({fb_name}) r/{subreddit} recovered {len(rows)} items")
                        break
                    print(f"Reddit fallback ({fb_name}) r/{subreddit} returned 0 items")
                except (requests.RequestException, TypeError, ValueError) as fb_exc:
                    print(f"Reddit fallback ({fb_name}) r/{subreddit} failed: {fb_exc}")

        LAST_REDDIT_STATS[f"r/{subreddit}"] = {"backend": backend, "count": len(rows)}
        items.extend(rows)

    items = app.dedupe_items(items)
    items.sort(
        key=lambda row: (row.get("score", 0), row["published_at"]), reverse=True
    )
    return items[:limit]
