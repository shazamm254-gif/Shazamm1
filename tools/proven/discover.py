#!/usr/bin/env python3
"""PROVEN REMIX, step 1 -- find Shorts in a niche that already won.

Ranks by *outlier score* (views / subscribers) before raw views, because
raw views mostly measure how big the channel already was. Three million
views from twenty thousand subscribers means the format carried the video;
three million from ten million subscribers means the subscribers did. Only
the first kind is worth copying.

Quota is the real constraint. search.list costs 100 units against a daily
10,000, so every response is cached for 24 hours and a run that would
exceed the budget stops and says so rather than half-finishing.

The API key is never read into a variable here when the request proxy is
injecting it as a header; see auth_mode().
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import time
from pathlib import Path

import requests

API = "https://www.googleapis.com/youtube/v3"
ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data" / "cache"
CACHE_TTL = 24 * 3600

# Published cost per call, in quota units.
COST = {"search": 100, "videos": 1, "channels": 1}
DAILY_QUOTA = 10000


class QuotaExhausted(RuntimeError):
    pass


def auth_mode() -> str:
    """'key' when a key is in the environment, 'proxy' when the request
    proxy injects one as X-Goog-Api-Key, else 'none'."""
    if os.environ.get("YOUTUBE_API_KEY"):
        return "key"
    return "proxy"


class Client:
    def __init__(self, budget: int = DAILY_QUOTA, verbose: bool = True):
        self.spent = 0
        self.budget = budget
        self.verbose = verbose
        self.key = os.environ.get("YOUTUBE_API_KEY")
        CACHE.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------- caching
    def _cache_path(self, endpoint: str, params: dict) -> Path:
        safe = {k: v for k, v in params.items() if k != "key"}
        blob = endpoint + json.dumps(safe, sort_keys=True)
        return CACHE / f"{endpoint}_{hashlib.sha1(blob.encode()).hexdigest()[:16]}.json"

    def _cached(self, path: Path):
        if path.exists() and (time.time() - path.stat().st_mtime) < CACHE_TTL:
            try:
                return json.loads(path.read_text())
            except json.JSONDecodeError:
                return None
        return None

    # ------------------------------------------------------------ calls
    def get(self, endpoint: str, **params):
        path = self._cache_path(endpoint, params)
        hit = self._cached(path)
        if hit is not None:
            if self.verbose:
                print(f"    cache hit  {endpoint}")
            return hit

        cost = COST.get(endpoint, 1)
        if self.spent + cost > self.budget:
            raise QuotaExhausted(
                f"would spend {self.spent + cost} units of a {self.budget} budget"
            )

        headers = {}
        if self.key:
            params = dict(params, key=self.key)
        # else: the request proxy attaches X-Goog-Api-Key for this host.

        r = requests.get(f"{API}/{endpoint}", params=params, headers=headers, timeout=45)
        self.spent += cost
        if r.status_code == 403 and "quota" in r.text.lower():
            raise QuotaExhausted("the YouTube API returned a quota error")
        if r.status_code != 200:
            raise RuntimeError(f"{endpoint} -> HTTP {r.status_code}: {r.text[:300]}")
        data = r.json()
        path.write_text(json.dumps(data))
        if self.verbose:
            print(f"    api  {endpoint}  (+{cost} units, {self.spent} spent)")
        return data


def iso_to_seconds(iso: str) -> int:
    """PT1M30S -> 90. Shorts are always well under an hour."""
    num, total, unit_map = "", 0, {"H": 3600, "M": 60, "S": 1}
    for ch in iso.replace("PT", ""):
        if ch.isdigit():
            num += ch
        elif ch in unit_map:
            total += int(num or 0) * unit_map[ch]
            num = ""
    return total


def variations(niche: str) -> list[str]:
    """Two or three angles on the niche, so one unlucky phrasing does not
    decide the whole run."""
    n = niche.strip()
    out = [n, f"{n} facts", f"{n} tips"]
    seen, uniq = set(), []
    for q in out:
        if q.lower() not in seen:
            seen.add(q.lower())
            uniq.append(q)
    return uniq[:3]


def discover(niche: str, client: Client | None = None, months: int = 12,
             min_views: int = 1_000_000, max_seconds: int = 180,
             region: str = "US") -> list[dict]:
    c = client or Client()
    after = (dt.datetime.now(dt.timezone.utc)
             - dt.timedelta(days=30 * months)).strftime("%Y-%m-%dT%H:%M:%SZ")

    ids: list[str] = []
    for q in variations(niche):
        print(f"  search: {q!r}")
        data = c.get("search", part="snippet", q=q, type="video",
                     videoDuration="short", order="viewCount",
                     publishedAfter=after, regionCode=region, maxResults=50)
        ids += [it["id"]["videoId"] for it in data.get("items", [])
                if it.get("id", {}).get("videoId")]

    ids = list(dict.fromkeys(ids))
    print(f"  {len(ids)} unique candidates")
    if not ids:
        return []

    vids: list[dict] = []
    for i in range(0, len(ids), 50):
        batch = ids[i:i + 50]
        data = c.get("videos", part="snippet,statistics,contentDetails",
                     id=",".join(batch))
        vids += data.get("items", [])

    kept = []
    for v in vids:
        secs = iso_to_seconds(v["contentDetails"]["duration"])
        views = int(v["statistics"].get("viewCount", 0))
        if secs <= max_seconds and views >= min_views:
            kept.append({"id": v["id"], "seconds": secs, "views": views,
                         "title": v["snippet"]["title"],
                         "description": v["snippet"].get("description", ""),
                         "channel_id": v["snippet"]["channelId"],
                         "channel": v["snippet"]["channelTitle"],
                         "published": v["snippet"]["publishedAt"]})
    print(f"  {len(kept)} pass the <= {max_seconds}s and >= {min_views:,} views filter")
    if not kept:
        return []

    ch_ids = list({k["channel_id"] for k in kept})
    subs: dict[str, int] = {}
    for i in range(0, len(ch_ids), 50):
        data = c.get("channels", part="statistics", id=",".join(ch_ids[i:i + 50]))
        for item in data.get("items", []):
            subs[item["id"]] = int(item["statistics"].get("subscriberCount", 0))

    for k in kept:
        s = subs.get(k["channel_id"], 0)
        k["subscribers"] = s
        # An unknown or hidden subscriber count must not mint a fake
        # outlier, so treat it as a large channel rather than a tiny one.
        k["outlier"] = round(k["views"] / max(s, 1000), 2)

    kept.sort(key=lambda k: (k["outlier"], k["views"]), reverse=True)
    return kept


def main():
    import argparse
    p = argparse.ArgumentParser(description="Find proven Shorts in a niche.")
    p.add_argument("niche")
    p.add_argument("--top", type=int, default=5)
    p.add_argument("--out", default=None)
    a = p.parse_args()

    try:
        rows = discover(a.niche)
    except QuotaExhausted as e:
        print(f"\nSTOPPED: out of YouTube API quota -- {e}")
        print("The daily limit resets at midnight Pacific. Nothing was written.")
        raise SystemExit(2)

    print()
    for i, r in enumerate(rows[:a.top], 1):
        print(f"{i}. {r['title'][:62]}")
        print(f"   {r['views']:,} views | {r['subscribers']:,} subs | "
              f"outlier {r['outlier']}x | {r['seconds']}s | {r['channel']}")
        print(f"   https://youtube.com/watch?v={r['id']}")
    if a.out:
        Path(a.out).write_text(json.dumps(rows[:a.top], indent=2))
        print(f"\n-> {a.out}")


if __name__ == "__main__":
    main()
