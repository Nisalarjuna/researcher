"""
Internet-wide & multi-social research engine (Python stdlib only).
Collects live signals from Google Trends, Google News, Reddit, Hacker News,
Wikipedia Most-Read, YouTube Data API (optional), and Apify TikTok/IG/FB/X (optional).
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any

USER_AGENT = "MuseControlRoom/1.0 (+https://github.com/muse-control-room)"
TIMEOUT = 12


def _fetch_text(url: str, headers: dict[str, str] | None = None) -> str:
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _fetch_json(url: str, headers: dict[str, str] | None = None) -> Any:
    return json.loads(_fetch_text(url, headers=headers))


def _clean_html(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text or "").strip()


def fetch_google_trends(geo: str = "US") -> list[dict[str, Any]]:
    url = f"https://trends.google.com/trending/rss?geo={urllib.parse.quote(geo)}"
    items: list[dict[str, Any]] = []
    try:
        xml_text = _fetch_text(url)
        root = ET.fromstring(xml_text)
        for item in root.findall(".//item")[:20]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            traffic = ""
            for child in item:
                if child.tag.endswith("approx_traffic"):
                    traffic = (child.text or "").strip()
            if title:
                items.append({
                    "source": "Google Trends",
                    "platform": "Search",
                    "title": title,
                    "url": link,
                    "metric": traffic or "Trending",
                    "snippet": f"Breakout search trend ({traffic})" if traffic else "Breakout search trend",
                })
    except Exception as exc:
        items.append({"source": "Google Trends", "error": str(exc)})
    return items


def fetch_google_news(query: str, limit: int = 5) -> list[dict[str, Any]]:
    url = (
        "https://news.google.com/rss/search?q="
        + urllib.parse.quote(query)
        + "&hl=en-US&gl=US&ceid=US:en"
    )
    items: list[dict[str, Any]] = []
    try:
        xml_text = _fetch_text(url)
        root = ET.fromstring(xml_text)
        for item in root.findall(".//item")[:limit]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            desc = _clean_html(item.findtext("description") or "")[:220]
            if title:
                items.append({
                    "source": "Google News",
                    "platform": "Web/News",
                    "title": title,
                    "url": link,
                    "metric": pub,
                    "snippet": desc,
                })
    except Exception:
        pass
    return items


def fetch_reddit_subreddit(subreddit: str, limit: int = 5) -> list[dict[str, Any]]:
    url = f"https://www.reddit.com/r/{urllib.parse.quote(subreddit)}/hot.json?limit={limit}"
    items: list[dict[str, Any]] = []
    try:
        data = _fetch_json(url, headers={"User-Agent": "python:researcher:v1.0"})
        for child in data.get("data", {}).get("children", []):
            post = child.get("data", {})
            if post.get("stickied"):
                continue
            title = (post.get("title") or "").strip()
            score = post.get("score", 0)
            comments = post.get("num_comments", 0)
            permalink = post.get("permalink", "")
            selftext = (post.get("selftext") or "")[:220].replace("\n", " ").strip()
            if title:
                items.append({
                    "source": f"Reddit r/{subreddit}",
                    "platform": "Reddit",
                    "title": title,
                    "url": f"https://www.reddit.com{permalink}",
                    "metric": f"{score} upvotes · {comments} comments",
                    "score_num": int(score),
                    "snippet": selftext or f"Hot on r/{subreddit}",
                })
    except Exception:
        pass

    if not items:
        for row in fetch_google_news(f"site:reddit.com/r/{subreddit}", limit=limit):
            row["source"] = f"Reddit (Search) r/{subreddit}"
            row["platform"] = "Reddit"
            items.append(row)
    return items


def fetch_hacker_news(limit: int = 12) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    try:
        ids = _fetch_json("https://hacker-news.firebaseio.com/v0/topstories.json")[:limit]
        for story_id in ids:
            try:
                story = _fetch_json(f"https://hacker-news.firebaseio.com/v0/item/{story_id}.json")
                title = (story.get("title") or "").strip()
                if title:
                    items.append({
                        "source": "Hacker News",
                        "platform": "Tech/Web",
                        "title": title,
                        "url": story.get("url") or f"https://news.ycombinator.com/item?id={story_id}",
                        "metric": f"{story.get('score', 0)} pts",
                        "score_num": int(story.get("score", 0)),
                        "snippet": f"HN discussion ({story.get('descendants', 0)} comments)",
                    })
            except Exception:
                continue
    except Exception:
        pass
    return items


def fetch_wikipedia_trending(limit: int = 15) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    url = f"https://en.wikipedia.org/api/rest_v1/feed/featured/{now.year}/{now.month:02d}/{now.day:02d}"
    items: list[dict[str, Any]] = []
    try:
        data = _fetch_json(url)
        articles = data.get("mostread", {}).get("articles", [])[:limit]
        for art in articles:
            title = (art.get("normalizedtitle") or art.get("title") or "").replace("_", " ").strip()
            if not title or title.startswith("Main Page") or "Special:" in title:
                continue
            views = art.get("views", 0)
            extract = (art.get("extract") or "")[:220].strip()
            page_url = art.get("content_urls", {}).get("desktop", {}).get("page", "")
            items.append({
                "source": "Wikipedia Most-Read",
                "platform": "Encyclopedia/Facts",
                "title": title,
                "url": page_url,
                "metric": f"{views:,} views/day",
                "score_num": int(views),
                "snippet": extract,
            })
    except Exception:
        pass
    return items


def fetch_youtube_search(query: str, api_key: str, limit: int = 5) -> list[dict[str, Any]]:
    if not api_key:
        return []
    url = (
        "https://www.googleapis.com/youtube/v3/search?part=snippet&type=video&order=viewCount"
        f"&maxResults={limit}&q={urllib.parse.quote(query)}&key={urllib.parse.quote(api_key)}"
    )
    items: list[dict[str, Any]] = []
    try:
        data = _fetch_json(url)
        for row in data.get("items", []):
            vid_id = row.get("id", {}).get("videoId", "")
            snip = row.get("snippet", {})
            title = (snip.get("title") or "").strip()
            if title and vid_id:
                items.append({
                    "source": "YouTube Data API",
                    "platform": "YouTube",
                    "title": title,
                    "url": f"https://www.youtube.com/watch?v={vid_id}",
                    "metric": snip.get("channelTitle", "YouTube"),
                    "snippet": (snip.get("description") or "")[:220],
                })
    except Exception:
        pass
    return items


def fetch_autocomplete(query: str, youtube: bool = False) -> list[str]:
    ds = "&ds=yt" if youtube else ""
    url = f"https://suggestqueries.google.com/complete/search?client=firefox{ds}&q={urllib.parse.quote(query)}"
    try:
        data = _fetch_json(url)
        if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list):
            return [str(x).strip() for x in data[1][:8] if str(x).strip()]
    except Exception:
        pass
    return []


def fetch_apify_social_trends(apify_token: str, queries: list[str]) -> list[dict[str, Any]]:
    """
    Optional $5/mo free-tier Apify connector for TikTok / IG / FB / X.
    Only runs if apify_token is configured. Uses lightweight synchronous dataset fetch
    on already-run or quick actor calls if desired; kept safe with short timeout.
    """
    if not apify_token:
        return []
    # Query user's recent Apify actor runs if any exist, so it costs $0 extra unless triggered
    items: list[dict[str, Any]] = []
    try:
        runs_url = f"https://api.apify.com/v2/actor-runs?token={urllib.parse.quote(apify_token)}&limit=5&status=SUCCEEDED"
        runs = _fetch_json(runs_url).get("data", {}).get("items", [])
        for run in runs[:3]:
            ds_id = run.get("defaultDatasetId")
            if not ds_id:
                continue
            ds_url = f"https://api.apify.com/v2/datasets/{ds_id}/items?token={urllib.parse.quote(apify_token)}&limit=5"
            rows = _fetch_json(ds_url)
            for r in rows:
                text = r.get("text") or r.get("caption") or r.get("title") or ""
                url = r.get("url") or r.get("webVideoUrl") or ""
                if text:
                    items.append({
                        "source": "Apify Social Dataset",
                        "platform": "TikTok/IG/FB/X",
                        "title": text[:120],
                        "url": url,
                        "metric": str(r.get("diggCount") or r.get("likesCount") or r.get("playCount") or "Social"),
                        "snippet": text[:220],
                    })
    except Exception:
        pass
    return items


def run_research(pages: list[dict[str, Any]], config: dict[str, Any]) -> dict[str, Any]:
    """
    Run internet-wide + per-page research concurrently.
    Returns global signals and per-page matched signals.
    """
    yt_key = (config.get("youtube_api_key") or "").strip()
    apify_token = (config.get("apify_token") or "").strip()

    global_signals: list[dict[str, Any]] = []
    page_signals: dict[str, list[dict[str, Any]]] = {p["id"]: [] for p in pages}
    seo_keywords: dict[str, list[str]] = {p["id"]: [] for p in pages}

    with ThreadPoolExecutor(max_workers=12) as pool:
        futures: dict[Any, tuple[str, str]] = {}
        futures[pool.submit(fetch_google_trends, "US")] = ("sig", "__global__")
        futures[pool.submit(fetch_hacker_news, 10)] = ("sig", "__global__")
        futures[pool.submit(fetch_wikipedia_trending, 15)] = ("sig", "__global__")
        if apify_token:
            futures[pool.submit(fetch_apify_social_trends, apify_token, [])] = ("sig", "__global__")

        for page in pages:
            pid = page["id"]
            for sub in page.get("subreddits", [])[:3]:
                futures[pool.submit(fetch_reddit_subreddit, sub, 5)] = ("sig", pid)
            for q in page.get("research_queries", [])[:2]:
                futures[pool.submit(fetch_google_news, q, 4)] = ("sig", pid)
                futures[pool.submit(fetch_google_news, f"{q} (site:tiktok.com OR site:instagram.com OR site:youtube.com OR site:facebook.com)", 3)] = ("sig", pid)
                futures[pool.submit(fetch_autocomplete, q, True)] = ("seo", pid)
                futures[pool.submit(fetch_autocomplete, q, False)] = ("seo", pid)
                if yt_key:
                    futures[pool.submit(fetch_youtube_search, q, yt_key, 4)] = ("sig", pid)

        for fut in as_completed(futures):
            kind, target = futures[fut]
            try:
                res = fut.result()
                if kind == "seo":
                    for kw in res:
                        if kw not in seo_keywords[target]:
                            seo_keywords[target].append(kw)
                else:
                    clean = [x for x in res if "error" not in x]
                    if target == "__global__":
                        global_signals.extend(clean)
                    else:
                        page_signals[target].extend(clean)
            except Exception:
                continue

    all_sigs = global_signals + [x for arr in page_signals.values() for x in arr]
    has_src = lambda prefix: any(str(x.get("source", "")).startswith(prefix) for x in all_sigs)

    return {
        "researched_at": datetime.now(timezone.utc).isoformat(),
        "sources_active": {
            "google_trends": has_src("Google Trends"),
            "google_news": has_src("Google News"),
            "reddit": any(x.get("platform") == "Reddit" for x in all_sigs),
            "hacker_news": has_src("Hacker News"),
            "wikipedia": has_src("Wikipedia"),
            "youtube_autocomplete": any(bool(v) for v in seo_keywords.values()),
            "google_autocomplete": any(bool(v) for v in seo_keywords.values()),
            "youtube_api": has_src("YouTube Data API"),
            "apify_socials": has_src("Apify"),
        },
        "global_signals": global_signals[:40],
        "page_signals": {k: v[:18] for k, v in page_signals.items()},
        "seo_keywords": {k: v[:20] for k, v in seo_keywords.items()},
    }
