"""NIVEAU 1 — Digest macro-économique via RSS gratuits, filtré anti-sensationnalisme."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import feedparser
import requests

FEEDS: list[tuple[str, str]] = [
    ("BCE", "https://www.ecb.europa.eu/rss/press.xml"),
    ("Fed", "https://www.federalreserve.gov/feeds/press_monetary.xml"),
    ("Actu FR", "https://news.google.com/rss/search?q=BCE+taux+inflation&hl=fr&gl=FR&ceid=FR:fr"),
    ("Actu FR", "https://news.google.com/rss/search?q=Fed+taux+directeurs&hl=fr&gl=FR&ceid=FR:fr"),
    ("Actu FR", "https://news.google.com/rss/search?q=croissance+zone+euro+PIB&hl=fr&gl=FR&ceid=FR:fr"),
]

RELEVANT = re.compile(
    r"\b(taux|bce|ecb|fed|fomc|inflation|ipc|cpi|pib|gdp|croissance|emploi|chômage|"
    r"politique monétaire|monetary|interest rate|euro|obligataire)\b", re.I)

SENSATIONAL = re.compile(
    r"(krach|crash|effondrement|panique|catastrophe|séisme|tsunami|apocalypse|"
    r"s'envole|flambe|plonge|dégringole|alerte rouge|bombe|choc|terrifi|urgent|"
    r"you won't believe|plummet|soar|meltdown|bloodbath)", re.I)

MAX_AGE_DAYS = 7


@dataclass
class MacroItem:
    source: str
    title: str
    link: str


def _entry_date(entry) -> datetime | None:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if not parsed:
        return None
    return datetime.fromtimestamp(time.mktime(parsed), tz=timezone.utc)


def collect_macro(max_items: int = 5) -> tuple[list[MacroItem], list[str]]:
    items: list[MacroItem] = []
    errors: list[str] = []
    seen: set[str] = set()
    limit = datetime.now(timezone.utc) - timedelta(days=MAX_AGE_DAYS)

    for source, url in FEEDS:
        try:
            resp = requests.get(url, timeout=15, headers={"User-Agent": "pea-discipline/1.0"})
            resp.raise_for_status()
            feed = feedparser.parse(resp.content)
            for entry in feed.entries[:25]:
                title = re.sub(r"\s+", " ", entry.get("title", "")).strip()
                if not title or not RELEVANT.search(title) or SENSATIONAL.search(title):
                    continue
                dt = _entry_date(entry)
                if dt is not None and dt < limit:
                    continue
                key = re.sub(r"\W+", "", title.lower())[:60]
                if key in seen:
                    continue
                seen.add(key)
                items.append(MacroItem(source, title, entry.get("link", "")))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"[macro] {source} ({url[:60]}…): {type(exc).__name__}: {exc}")

    items.sort(key=lambda i: 0 if i.source in ("BCE", "Fed") else 1)
    return items[:max_items], errors
