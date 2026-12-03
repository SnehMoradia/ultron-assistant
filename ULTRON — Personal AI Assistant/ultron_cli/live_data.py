"""Live internet data fetchers for news, weather, markets, search, and YouTube RSS."""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import requests

from .config import DATA_DIR

DEFAULT_TIMEOUT = 8
USER_AGENT = "UltronAssistant/1.0 (+https://ollama.com)"

# Google News topic feed keys (official topic endpoints on news.google.com/rss)
NEWS_TOPIC_PATHS: dict[str, str] = {
    "world": "headlines/section/topic/WORLD",
    "india": "headlines/section/topic/NATION",
    "nation": "headlines/section/topic/NATION",
    "business": "headlines/section/topic/BUSINESS",
    "finance": "headlines/section/topic/BUSINESS",
    "tech": "headlines/section/topic/TECHNOLOGY",
    "technology": "headlines/section/topic/TECHNOLOGY",
    "science": "headlines/section/topic/SCIENCE",
    "sports": "headlines/section/topic/SPORTS",
    "entertainment": "headlines/section/topic/ENTERTAINMENT",
    "health": "headlines/section/topic/HEALTH",
}

WMO_WEATHER_CODES: dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}

SYMBOL_LABELS: dict[str, str] = {
    "^NSEI": "NIFTY 50",
    "^BSESN": "SENSEX",
    "^GSPC": "S&P 500",
    "^IXIC": "NASDAQ",
    "INR=X": "USD/INR",
    "GC=F": "Gold Futures",
}


def _clean_text(raw: str) -> str:
    """Strip HTML tags and unescape entities cleanly."""
    no_tags = re.sub(r"<[^>]+>", " ", raw or "")
    return re.sub(r"\s+", " ", html.unescape(no_tags)).strip()


FALLBACK_TOPIC_FEEDS: dict[str, tuple[str, str]] = {
    "top": ("https://feeds.bbci.co.uk/news/rss.xml", "BBC News"),
    "world": ("https://feeds.bbci.co.uk/news/world/rss.xml", "BBC News"),
    "india": ("https://timesofindia.indiatimes.com/rssfeedstopstories.cms", "Times of India"),
    "nation": ("https://timesofindia.indiatimes.com/rssfeedstopstories.cms", "Times of India"),
    "business": ("https://feeds.bbci.co.uk/news/business/rss.xml", "BBC Business"),
    "finance": ("https://feeds.bbci.co.uk/news/business/rss.xml", "BBC Business"),
    "tech": ("https://feeds.bbci.co.uk/news/technology/rss.xml", "BBC Tech"),
    "technology": ("https://feeds.bbci.co.uk/news/technology/rss.xml", "BBC Tech"),
    "science": ("https://feeds.bbci.co.uk/news/science_and_environment/rss.xml", "BBC Science"),
    "health": ("https://feeds.bbci.co.uk/news/health/rss.xml", "BBC Health"),
    "entertainment": ("https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml", "BBC Entertainment"),
}

NEWS_CACHE_TTL_SECONDS = 180


def _read_news_cache(cache_key: str) -> dict[str, Any] | None:
    cache_file = DATA_DIR / "cache" / f"{cache_key}.json"
    if not cache_file.exists():
        return None
    try:
        payload = json.loads(cache_file.read_text(encoding="utf-8"))
        if time.time() - float(payload.get("ts", 0)) <= NEWS_CACHE_TTL_SECONDS:
            return payload.get("data")
    except (OSError, ValueError, TypeError):
        pass
    return None


def _write_news_cache(cache_key: str, data: dict[str, Any]) -> None:
    cache_file = DATA_DIR / "cache" / f"{cache_key}.json"
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(
            json.dumps({"ts": time.time(), "data": data}),
            encoding="utf-8",
        )
    except OSError:
        pass


def _parse_google_news_rss(
    xml_text: str, limit: int = 8, default_source: str = ""
) -> list[dict[str, str]]:
    """Parse RSS 2.0 XML into structured headline entries."""
    root = ET.fromstring(xml_text)
    items: list[dict[str, str]] = []
    for item in root.findall("./channel/item"):
        title = _clean_text(item.findtext("title", ""))
        link = (item.findtext("link", "") or "").strip()
        pub_date = _clean_text(item.findtext("pubDate", ""))
        source_el = item.find("source")
        source = _clean_text(source_el.text if source_el is not None and source_el.text else "") or default_source
        if not title:
            continue
        items.append(
            {
                "title": title,
                "source": source,
                "published": pub_date,
                "link": link,
            }
        )
        if len(items) >= limit:
            break
    return items


def fetch_news(
    query: str | None = None,
    topic: str | None = None,
    limit: int = 8,
    hl: str = "en-IN",
    gl: str = "IN",
    ceid: str = "IN:en",
) -> dict[str, Any]:
    """Fetch live headlines from Google News RSS with cache and RSS fallbacks."""
    params = f"hl={quote_plus(hl)}&gl={quote_plus(gl)}&ceid={quote_plus(ceid)}"
    label = "Top Headlines"
    topic_key = topic.lower().strip() if topic else ""

    if topic_key in NEWS_TOPIC_PATHS:
        url = f"https://news.google.com/rss/{NEWS_TOPIC_PATHS[topic_key]}?{params}"
        label = f"{topic_key.title()} Headlines"
    elif query and query.strip():
        q = query.strip()
        url = f"https://news.google.com/rss/search?q={quote_plus(q)}&{params}"
        label = f"News for '{q}'"
    elif topic and topic.strip():
        t = topic.strip()
        url = f"https://news.google.com/rss/search?q={quote_plus(t)}&{params}"
        label = f"News for '{t}'"
    else:
        url = f"https://news.google.com/rss?{params}"

    cache_key = hashlib.sha256(f"{url}|{limit}".encode("utf-8")).hexdigest()[:16]
    cached = _read_news_cache(cache_key)
    if cached is not None:
        return cached

    primary_error = ""
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=DEFAULT_TIMEOUT)
        resp.raise_for_status()
        items = _parse_google_news_rss(resp.text, limit=limit)
        res = {"ok": True, "label": label, "items": items}
        _write_news_cache(cache_key, res)
        return res
    except (requests.RequestException, ET.ParseError) as exc:
        primary_error = str(exc)

    # Fallback RSS for topic/top feeds or Hacker News for free-form queries
    fallback = FALLBACK_TOPIC_FEEDS.get(topic_key) or (
        FALLBACK_TOPIC_FEEDS["top"] if not (query and query.strip()) else None
    )
    if fallback:
        fb_url, fb_source = fallback
        try:
            fb_resp = requests.get(fb_url, headers={"User-Agent": USER_AGENT}, timeout=DEFAULT_TIMEOUT)
            fb_resp.raise_for_status()
            items = _parse_google_news_rss(fb_resp.text, limit=limit, default_source=fb_source)
            res = {"ok": True, "label": f"{label} ({fb_source})", "items": items}
            _write_news_cache(cache_key, res)
            return res
        except (requests.RequestException, ET.ParseError):
            pass

    if query and query.strip():
        hn_hits = _fetch_hn_search(query.strip(), limit=limit)
        if hn_hits:
            items = [
                {"title": h["title"], "source": h["source"], "published": "", "link": h["url"]}
                for h in hn_hits
            ]
            res = {"ok": True, "label": f"{label} (Hacker News)", "items": items}
            _write_news_cache(cache_key, res)
            return res

    return {"ok": False, "label": label, "items": [], "error": primary_error}


def format_news(result: dict[str, Any]) -> str:
    """Format fetched news result into concise text."""
    if not result.get("ok"):
        return f"{result.get('label', 'News')}: Unavailable ({result.get('error', 'error')})."
    items = result.get("items") or []
    if not items:
        return f"{result.get('label', 'News')}: No headlines returned."
    lines = [f"{result['label']}:"]
    for idx, item in enumerate(items, 1):
        src = f" [{item['source']}]" if item.get("source") else ""
        pub = f" ({item['published']})" if item.get("published") else ""
        lines.append(f"{idx}. {item['title']}{src}{pub}")
    return "\n".join(lines)


def detect_city_from_ip() -> str:
    """Best-effort city detection via ipwho.is when no default city is configured."""
    try:
        resp = requests.get("https://ipwho.is/", headers={"User-Agent": USER_AGENT}, timeout=5)
        resp.raise_for_status()
        data = resp.json()
        if data.get("success") and data.get("city"):
            return str(data["city"])
    except (requests.RequestException, ValueError):
        pass
    return "New Delhi"


def fetch_weather(city: str | None = None) -> dict[str, Any]:
    """Fetch live current weather and today's forecast from Open-Meteo."""
    target_city = (city or "").strip() or detect_city_from_ip()
    try:
        geo_resp = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": target_city, "count": 1, "language": "en", "format": "json"},
            headers={"User-Agent": USER_AGENT},
            timeout=DEFAULT_TIMEOUT,
        )
        geo_resp.raise_for_status()
        geo_data = geo_resp.json()
        results = geo_data.get("results") or []
        if not results:
            return {"ok": False, "city": target_city, "error": f"City '{target_city}' not found."}

        loc = results[0]
        fc_resp = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": loc["latitude"],
                "longitude": loc["longitude"],
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "timezone": "auto",
                "forecast_days": 2,
            },
            headers={"User-Agent": USER_AGENT},
            timeout=DEFAULT_TIMEOUT,
        )
        fc_resp.raise_for_status()
        fc = fc_resp.json()
        cur = fc.get("current", {})
        daily = fc.get("daily", {})

        code = int(cur.get("weather_code", -1))
        condition = WMO_WEATHER_CODES.get(code, f"Code {code}")
        resolved_name = ", ".join(p for p in [loc.get("name"), loc.get("country")] if p)

        return {
            "ok": True,
            "city": resolved_name or target_city,
            "condition": condition,
            "temp_c": cur.get("temperature_2m"),
            "feels_like_c": cur.get("apparent_temperature"),
            "humidity_pct": cur.get("relative_humidity_2m"),
            "wind_kmh": cur.get("wind_speed_10m"),
            "max_c": (daily.get("temperature_2m_max") or [None])[0],
            "min_c": (daily.get("temperature_2m_min") or [None])[0],
            "rain_prob_pct": (daily.get("precipitation_probability_max") or [None])[0],
            "timezone": fc.get("timezone", ""),
        }
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        return {"ok": False, "city": target_city, "error": str(exc)}


def format_weather(result: dict[str, Any]) -> str:
    """Format fetched weather data into concise text."""
    if not result.get("ok"):
        return f"Weather ({result.get('city', 'unknown')}): Unavailable ({result.get('error', 'error')})."
    return (
        f"Weather for {result['city']}: {result['condition']}, "
        f"{result['temp_c']}°C (feels like {result['feels_like_c']}°C), "
        f"High/Low {result['max_c']}°C / {result['min_c']}°C, "
        f"Humidity {result['humidity_pct']}%, Wind {result['wind_kmh']} km/h, "
        f"Rain chance {result['rain_prob_pct']}%."
    )


def _fetch_yahoo_quote(symbol: str) -> dict[str, Any]:
    """Fetch a single quote snapshot from Yahoo Finance chart API."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote_plus(symbol)}"
    try:
        resp = requests.get(
            url,
            params={"interval": "1d", "range": "2d"},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=DEFAULT_TIMEOUT,
        )
        resp.raise_for_status()
        chart = resp.json().get("chart") or {}
        results = chart.get("result") or []
        if not results:
            return {"ok": False, "symbol": symbol, "error": "No data"}
        meta = results[0].get("meta") or {}
        price = meta.get("regularMarketPrice")
        prev = meta.get("chartPreviousClose") or meta.get("previousClose")
        change_pct = None
        if isinstance(price, (int, float)) and isinstance(prev, (int, float)) and prev:
            change_pct = ((price - prev) / prev) * 100.0
        label = SYMBOL_LABELS.get(symbol, meta.get("shortName") or symbol)
        return {
            "ok": True,
            "symbol": symbol,
            "label": label,
            "price": price,
            "currency": meta.get("currency", ""),
            "change_pct": change_pct,
        }
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        return {"ok": False, "symbol": symbol, "error": str(exc)}


def _fetch_coingecko_prices(crypto_ids: list[str]) -> list[dict[str, Any]]:
    """Fetch live crypto prices from CoinGecko in USD and INR."""
    if not crypto_ids:
        return []
    try:
        resp = requests.get(
            "https://api.coingecko.com/api/v3/simple/price",
            params={
                "ids": ",".join(crypto_ids),
                "vs_currencies": "usd,inr",
                "include_24hr_change": "true",
            },
            headers={"User-Agent": USER_AGENT},
            timeout=DEFAULT_TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()
        out: list[dict[str, Any]] = []
        for cid in crypto_ids:
            entry = data.get(cid)
            if not isinstance(entry, dict):
                continue
            out.append(
                {
                    "id": cid,
                    "usd": entry.get("usd"),
                    "inr": entry.get("inr"),
                    "change_24h": entry.get("usd_24h_change"),
                }
            )
        return out
    except (requests.RequestException, ValueError):
        return []


def fetch_markets(
    symbols: list[str] | None = None,
    crypto_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Fetch market indices/stocks and crypto prices concurrently."""
    sym_list = symbols if symbols is not None else ["^NSEI", "^BSESN", "^GSPC", "INR=X"]
    cry_list = crypto_ids if crypto_ids is not None else ["bitcoin", "ethereum"]

    with ThreadPoolExecutor(max_workers=6) as pool:
        quote_futures = [pool.submit(_fetch_yahoo_quote, s) for s in sym_list]
        crypto_future = pool.submit(_fetch_coingecko_prices, cry_list)
        quotes = [f.result() for f in quote_futures]
        cryptos = crypto_future.result()

    return {"quotes": quotes, "cryptos": cryptos}


def format_markets(result: dict[str, Any]) -> str:
    """Format market quotes and crypto snapshot concisely."""
    lines = ["Market Snapshot:"]
    for q in result.get("quotes") or []:
        if not q.get("ok"):
            lines.append(f"- {q.get('symbol')}: unavailable")
            continue
        chg = f" ({q['change_pct']:+.2f}%)" if isinstance(q.get("change_pct"), (int, float)) else ""
        price = f"{q['price']:,.2f}" if isinstance(q.get("price"), (int, float)) else str(q.get("price"))
        cur = f" {q['currency']}" if q.get("currency") else ""
        lines.append(f"- {q['label']} [{q['symbol']}]: {price}{cur}{chg}")

    for c in result.get("cryptos") or []:
        usd = f"${c['usd']:,.2f}" if isinstance(c.get("usd"), (int, float)) else "N/A"
        inr = f"₹{c['inr']:,.0f}" if isinstance(c.get("inr"), (int, float)) else "N/A"
        chg = f" ({c['change_24h']:+.2f}% 24h)" if isinstance(c.get("change_24h"), (int, float)) else ""
        lines.append(f"- {c['id'].title()}: {usd} / {inr}{chg}")

    return "\n".join(lines)


def _fetch_wikipedia_search(query: str, limit: int = 3) -> list[dict[str, str]]:
    """Query Wikipedia search API for background facts."""
    try:
        resp = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srlimit": limit,
                "format": "json",
            },
            headers={"User-Agent": USER_AGENT},
            timeout=DEFAULT_TIMEOUT,
        )
        resp.raise_for_status()
        hits = (resp.json().get("query") or {}).get("search") or []
        return [
            {
                "title": _clean_text(h.get("title", "")),
                "snippet": _clean_text(h.get("snippet", "")),
                "source": "Wikipedia",
            }
            for h in hits
        ]
    except (requests.RequestException, ValueError):
        return []


def _fetch_hn_search(query: str, limit: int = 3) -> list[dict[str, str]]:
    """Query Hacker News Algolia search API for tech discussions."""
    try:
        resp = requests.get(
            "https://hn.algolia.com/api/v1/search",
            params={"query": query, "hitsPerPage": limit},
            headers={"User-Agent": USER_AGENT},
            timeout=DEFAULT_TIMEOUT,
        )
        resp.raise_for_status()
        hits = resp.json().get("hits") or []
        out: list[dict[str, str]] = []
        for h in hits:
            title = _clean_text(h.get("title") or h.get("story_title") or "")
            if not title:
                continue
            out.append(
                {
                    "title": title,
                    "url": h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID', '')}",
                    "source": "Hacker News",
                }
            )
        return out
    except (requests.RequestException, ValueError):
        return []


def fetch_search(
    query: str,
    limit: int = 4,
    hl: str = "en-IN",
    gl: str = "IN",
    ceid: str = "IN:en",
) -> dict[str, Any]:
    """Run multi-source search across Google News RSS, Wikipedia, and Hacker News."""
    q = query.strip()
    if not q:
        return {"query": q, "news": [], "wiki": [], "hn": []}

    with ThreadPoolExecutor(max_workers=3) as pool:
        news_fut = pool.submit(fetch_news, query=q, limit=limit, hl=hl, gl=gl, ceid=ceid)
        wiki_fut = pool.submit(_fetch_wikipedia_search, q, 3)
        hn_fut = pool.submit(_fetch_hn_search, q, 3)

        news_res = news_fut.result()
        wiki_res = wiki_fut.result()
        hn_res = hn_fut.result()

    return {
        "query": q,
        "news": news_res.get("items") or [],
        "wiki": wiki_res,
        "hn": hn_res,
    }


def format_search(result: dict[str, Any]) -> str:
    """Format multi-source search results concisely."""
    lines = [f"Search Results for '{result.get('query', '')}':"]
    news = result.get("news") or []
    wiki = result.get("wiki") or []
    hn = result.get("hn") or []

    if news:
        lines.append("Recent News:")
        for item in news:
            src = f" [{item['source']}]" if item.get("source") else ""
            pub = f" ({item['published']})" if item.get("published") else ""
            lines.append(f"- {item['title']}{src}{pub}")
    if wiki:
        lines.append("Wikipedia:")
        for item in wiki:
            lines.append(f"- {item['title']}: {item['snippet']}")
    if hn:
        lines.append("Tech / Hacker News:")
        for item in hn:
            lines.append(f"- {item['title']} ({item['url']})")
    if not (news or wiki or hn):
        lines.append("No live search matches found.")
    return "\n".join(lines)


def fetch_youtube_channel_feed(channel_id: str, limit: int = 5) -> str:
    """Fetch latest public uploads from a YouTube channel's Atom RSS feed."""
    cid = channel_id.strip()
    if not cid:
        return "YouTube Snapshot: No channel_id configured (use `/config yt <UC...>` or paste metrics)."
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={quote_plus(cid)}"
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=DEFAULT_TIMEOUT)
        resp.raise_for_status()
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        root = ET.fromstring(resp.text)
        channel_title = _clean_text(root.findtext("atom:title", "", ns))
        entries = root.findall("atom:entry", ns)[:limit]
        if not entries:
            return f"YouTube Snapshot ({channel_title or cid}): No recent videos found in feed."
        lines = [f"YouTube Channel Feed ({channel_title or cid}) — Recent Uploads:"]
        for entry in entries:
            title = _clean_text(entry.findtext("atom:title", "", ns))
            published = _clean_text(entry.findtext("atom:published", "", ns))[:10]
            lines.append(f"- {title} (published {published})")
        lines.append("Note: Live views/CTR analytics require YouTube Studio paste/sync.")
        return "\n".join(lines)
    except (requests.RequestException, ET.ParseError) as exc:
        return f"YouTube Snapshot ({cid}): Feed unavailable ({exc})."


def fetch_morning_brief_context(cfg: dict[str, Any], schedule_text: str) -> str:
    """Gather Weather, News, Markets, YouTube feed, and Schedule in parallel."""
    with ThreadPoolExecutor(max_workers=4) as pool:
        weather_fut = pool.submit(fetch_weather, cfg.get("city"))
        news_fut = pool.submit(
            fetch_news,
            limit=6,
            hl=cfg.get("news_hl", "en-IN"),
            gl=cfg.get("news_gl", "IN"),
            ceid=cfg.get("news_ceid", "IN:en"),
        )
        market_fut = pool.submit(
            fetch_markets,
            cfg.get("market_symbols"),
            cfg.get("crypto_ids"),
        )
        yt_fut = pool.submit(fetch_youtube_channel_feed, cfg.get("youtube_channel_id", ""))

        weather_text = format_weather(weather_fut.result())
        news_text = format_news(news_fut.result())
        market_text = format_markets(market_fut.result())
        yt_text = yt_fut.result()

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M (%A)")
    return "\n\n".join(
        [
            f"Current Date/Time: {now_str}",
            weather_text,
            schedule_text,
            yt_text,
            news_text,
            market_text,
        ]
    )
