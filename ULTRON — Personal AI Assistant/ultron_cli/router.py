"""Intent detection, lightweight NL parsing, and live context enrichment for ULTRON."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .live_data import (
    NEWS_TOPIC_PATHS,
    fetch_markets,
    fetch_morning_brief_context,
    fetch_news,
    fetch_search,
    fetch_weather,
    fetch_youtube_channel_feed,
    format_markets,
    format_news,
    format_search,
    format_weather,
)
from .storage import UltronStore

MAX_FILE_BYTES = 16_384

TICKER_ALIASES: dict[str, str] = {
    "nifty": "^NSEI",
    "nifty50": "^NSEI",
    "sensex": "^BSESN",
    "s&p": "^GSPC",
    "sp500": "^GSPC",
    "nasdaq": "^IXIC",
    "apple": "AAPL",
    "aapl": "AAPL",
    "nvidia": "NVDA",
    "nvda": "NVDA",
    "tesla": "TSLA",
    "tsla": "TSLA",
    "microsoft": "MSFT",
    "msft": "MSFT",
    "google": "GOOGL",
    "googl": "GOOGL",
    "reliance": "RELIANCE.NS",
    "tcs": "TCS.NS",
    "infy": "INFY.NS",
    "infosys": "INFY.NS",
    "hdfc": "HDFCBANK.NS",
    "gold": "GC=F",
    "usdinr": "INR=X",
    "dollar": "INR=X",
}

CRYPTO_ALIASES: dict[str, str] = {
    "bitcoin": "bitcoin",
    "btc": "bitcoin",
    "ethereum": "ethereum",
    "eth": "ethereum",
    "solana": "solana",
    "sol": "solana",
    "dogecoin": "dogecoin",
    "doge": "dogecoin",
    "ripple": "ripple",
    "xrp": "ripple",
}


def parse_relative_date(text: str, today: date | None = None) -> tuple[str, str]:
    """Extract ISO date (YYYY-MM-DD) or clear label from English/Hinglish text."""
    base = today or date.today()
    lower = text.lower()

    iso_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", lower)
    if iso_match:
        return iso_match.group(1), iso_match.group(1)

    if re.search(r"\b(parso|day after tomorrow)\b", lower):
        target = base + timedelta(days=2)
        return target.isoformat(), f"{target.isoformat()} (Day after tomorrow)"
    if re.search(r"\b(kal|tomorrow)\b", lower):
        target = base + timedelta(days=1)
        return target.isoformat(), f"{target.isoformat()} (Tomorrow / Kal)"
    if re.search(r"\b(aaj|today|tonight)\b", lower):
        return base.isoformat(), f"{base.isoformat()} (Today / Aaj)"

    return base.isoformat(), f"{base.isoformat()} (Default today)"


def parse_time_expression(text: str) -> str:
    """Extract a normalized time string from English or Hinglish phrases."""
    lower = text.lower()

    # English 12-hour format: 4 pm, 4:30 pm, 10am
    m12 = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", lower)
    if m12:
        hour = int(m12.group(1))
        minute = int(m12.group(2) or 0)
        ampm = m12.group(3).upper()
        if 1 <= hour <= 12 and 0 <= minute <= 59:
            return f"{hour}:{minute:02d} {ampm}"

    # 24-hour format: 16:30
    m24 = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", lower)
    if m24:
        hour24 = int(m24.group(1))
        minute = int(m24.group(2))
        dt = datetime(2000, 1, 1, hour24, minute)
        return dt.strftime("%I:%M %p").lstrip("0")

    # Hinglish baje format: "shaam 4 baje", "subah 9:30 baje", "4 baje"
    mbaje = re.search(r"(?:(subah|morning|dopahar|afternoon|shaam|evening|raat|night)\s+)?(\d{1,2})(?::(\d{2}))?\s*baje\b", lower)
    if mbaje:
        period = mbaje.group(1) or ""
        hour = int(mbaje.group(2))
        minute = int(mbaje.group(3) or 0)
        if 1 <= hour <= 12 and 0 <= minute <= 59:
            if period in {"shaam", "evening", "raat", "night"}:
                ampm = "PM"
            elif period in {"subah", "morning"}:
                ampm = "AM"
            elif period in {"dopahar", "afternoon"}:
                ampm = "PM" if hour != 12 else "PM"
            else:
                ampm = "PM" if 1 <= hour <= 7 else "AM"
            return f"{hour}:{minute:02d} {ampm}"

    return ""


def clean_schedule_title(raw_text: str) -> str:
    """Strip scheduling boilerplate so a clean title remains."""
    cleaned = raw_text.strip()
    patterns = [
        r"\b(please|pls|kindly|set karo|karo|rakhna|rakho|schedule|add event|set event|set an event|set a|remind me to|remind me)\b",
        r"\b(?:on\s+)?(kal|aaj|parso|today|tomorrow|tonight)\b",
        r"\b(subah|shaam|dopahar|raat|morning|evening|night)\b",
        r"\b(?:on\s+)?\d{4}-\d{2}-\d{2}\b",
        r"\b(?:at\s+)?\d{1,2}(?::\d{2})?\s*(?:am|pm|baje)\b",
    ]
    for pat in patterns:
        cleaned = re.sub(pat, " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.-:")
    return cleaned or raw_text.strip()


def extract_city_from_weather_query(text: str) -> str | None:
    """Try to extract an explicit city name from a weather query."""
    patterns = [
        r"\b(?:weather|temperature|forecast|mausam)\s+(?:in|at|for|of)\s+([a-zA-Z\s]{2,30}?)(?:\?|$|,|\btoday|\baaj|\bkal)",
        r"\b([a-zA-Z]{2,25})\s+(?:ka|ki|me|mein)\s+mausam\b",
        r"\bin\s+([a-zA-Z\s]{2,25})\s+weather\b",
    ]
    for pat in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            city = m.group(1).strip(" ?.,!")
            if city.lower() not in {"today", "tomorrow", "aaj", "kal", "the", "my"}:
                return city
    return None


def extract_news_topic_or_query(text: str) -> tuple[str | None, str | None]:
    """Infer Google News topic or search query from user text."""
    lower = text.lower()
    for topic in NEWS_TOPIC_PATHS:
        if re.search(rf"\b{re.escape(topic)}\b", lower):
            return topic, None

    if re.search(r"\b(ai|artificial intelligence)\b", lower):
        return None, "artificial intelligence"
    if re.search(r"\b(crypto|bitcoin)\b", lower):
        return None, "cryptocurrency bitcoin"
    if re.search(r"\b(stock market|nifty|sensex)\b", lower):
        return None, "stock market india"

    m = re.search(
        r"\b(?:news|headlines|khabar)\s+(?:about|on|for|of|regarding)\s+(.+?)(?:\?|$)",
        text,
        flags=re.IGNORECASE,
    )
    if m:
        return None, m.group(1).strip(" ?.,!")
    return None, None


def extract_at_files(text: str, base_dir: Path) -> tuple[str, list[str]]:
    """Read @filepath references when present and safe, returning text and file snippets."""
    snippets: list[str] = []
    matches = re.findall(r"@([\"'][^\"']+[\"']|[^\s,;]+)", text)
    for raw_ref in matches:
        rel = raw_ref.strip("\"'")
        candidate = Path(rel)
        if not candidate.is_absolute():
            cwd_candidate = (Path.cwd() / rel).resolve()
            candidate = cwd_candidate if cwd_candidate.is_file() else (base_dir / rel).resolve()
        if not candidate.is_file():
            continue
        try:
            raw_bytes = candidate.read_bytes()[:MAX_FILE_BYTES]
            content = raw_bytes.decode("utf-8", errors="replace")
            snippets.append(f"Attached File ({candidate.name}):\n```\n{content}\n```")
        except OSError:
            continue
    return text, snippets


def _detect_market_targets(text: str, cfg: dict[str, Any]) -> tuple[list[str], list[str]]:
    lower = text.lower()
    symbols: list[str] = []
    cryptos: list[str] = []

    for alias, sym in TICKER_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", lower) and sym not in symbols:
            symbols.append(sym)
    for alias, cid in CRYPTO_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", lower) and cid not in cryptos:
            cryptos.append(cid)

    if not symbols and not cryptos:
        symbols = list(cfg.get("market_symbols") or ["^NSEI", "^BSESN", "^GSPC", "INR=X"])
        cryptos = list(cfg.get("crypto_ids") or ["bitcoin", "ethereum"])

    return symbols, cryptos


def enrich_user_prompt(
    user_text: str,
    cfg: dict[str, Any],
    store: UltronStore,
    base_dir: Path,
) -> tuple[str, list[str]]:
    """
    Inspect natural-language user input, trigger any live fetchers or persistence,
    and return (enriched_prompt_for_llm, status_badges).
    """
    lower = user_text.lower()
    context_blocks: list[str] = []
    badges: list[str] = []

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M (%A)")
    context_blocks.append(f"Current Date/Time: {now_str}")

    memory_block = store.format_memory_context(limit=15)
    if memory_block:
        context_blocks.append(memory_block)

    # 1. Explicit memory save
    mem_match = re.match(
        r"^(?:remember(?:\s+that)?|yaad\s+rakh(?:na)?(?:\s+ki)?|note\s+that)\s+(.+)$",
        user_text.strip(),
        flags=re.IGNORECASE,
    )
    if mem_match:
        fact = mem_match.group(1).strip()
        mem_id = store.add_memory(fact)
        badges.append(f"Memory #{mem_id} saved")
        context_blocks.append(f"Action Taken: Saved to Boss's persistent memory (#{mem_id}): {fact}")

    # 2. Calendar / scheduling persistence
    is_schedule_intent = bool(
        re.search(
            r"\b(schedule|set\s+(?:a\s+|an\s+)?(?:meeting|call|event|reminder)|"
            r"(?:meeting|call|event)\s+.*?\b(?:set\s+karo|rakho|rakhna|fix\s+karo)|"
            r"set\s+karo)\b",
            lower,
        )
    )
    is_task_intent = bool(
        re.match(r"^(?:add\s+task|todo:|remind\s+me\s+to|task\s+add)\s+", lower)
    )
    if is_schedule_intent:
        iso_date, date_label = parse_relative_date(user_text)
        ev_time = parse_time_expression(user_text)
        title = clean_schedule_title(user_text)
        ev_id = store.add_event(title=title, event_date=iso_date, event_time=ev_time)
        badges.append(f"Event #{ev_id} saved")
        context_blocks.append(
            f"Action Taken: Saved to local calendar (#{ev_id}): {title} | Date: {date_label} | Time: {ev_time or 'Unscheduled'}"
        )
    elif is_task_intent:
        iso_date, _ = parse_relative_date(user_text)
        title = re.sub(
            r"^(?:add\s+task|todo:|remind\s+me\s+to|task\s+add)\s+",
            "",
            user_text.strip(),
            flags=re.IGNORECASE,
        )
        task_id = store.add_task(title=title, due_date=iso_date if ("today" in lower or "tomorrow" in lower or "kal" in lower or "aaj" in lower) else "")
        badges.append(f"Task #{task_id} saved")
        context_blocks.append(f"Action Taken: Added to local tasks (#{task_id}): {title}")

    # 3. Morning brief (includes weather + schedule + news + markets + YouTube feed)
    is_brief = bool(
        re.search(r"\b(morning\s+brief|daily\s+brief|subah\s+ka\s+brief|aaj\s+ka\s+brief)\b", lower)
    )
    if is_brief:
        badges.append("Live Morning Brief")
        schedule_text = store.format_schedule_context()
        context_blocks.append(fetch_morning_brief_context(cfg, schedule_text))
    else:
        # Individual live intents
        if re.search(r"\b(calendar|schedule|my\s+events|my\s+tasks|to-?do|kya\s+plan|aaj\s+kya\s+hai)\b", lower):
            badges.append("Local Schedule")
            context_blocks.append(store.format_schedule_context())

        if re.search(r"\b(news|headlines|khabar|taaza\s+khabar|taza\s+khabar|current\s+affairs|what'?s\s+happening)\b", lower):
            topic, query = extract_news_topic_or_query(user_text)
            badges.append("Live News")
            news_res = fetch_news(
                query=query,
                topic=topic,
                limit=8,
                hl=cfg.get("news_hl", "en-IN"),
                gl=cfg.get("news_gl", "IN"),
                ceid=cfg.get("news_ceid", "IN:en"),
            )
            context_blocks.append(format_news(news_res))

        if re.search(r"\b(weather|temperature|forecast|mausam|barish)\b", lower):
            city = extract_city_from_weather_query(user_text) or cfg.get("city")
            badges.append("Live Weather")
            context_blocks.append(format_weather(fetch_weather(city)))

        if re.search(
            r"\b(stock|stocks|nifty|sensex|s&p|nasdaq|market|markets|share\s+price|"
            r"bitcoin|btc|eth|ethereum|solana|crypto|usdinr|gold\s+price)\b",
            lower,
        ):
            symbols, cryptos = _detect_market_targets(user_text, cfg)
            badges.append("Live Markets")
            context_blocks.append(format_markets(fetch_markets(symbols=symbols, crypto_ids=cryptos)))

        search_match = re.search(
            r"^(?:search(?:\s+for)?|look\s+up|google|find\s+info\s+on)\s+(.+)$",
            user_text.strip(),
            flags=re.IGNORECASE,
        )
        if search_match or re.search(r"\b(latest\s+on|search\s+karo|who\s+won|current\s+score)\b", lower):
            q = search_match.group(1).strip() if search_match else user_text.strip()
            badges.append("Live Search")
            context_blocks.append(
                format_search(
                    fetch_search(
                        q,
                        hl=cfg.get("news_hl", "en-IN"),
                        gl=cfg.get("news_gl", "IN"),
                        ceid=cfg.get("news_ceid", "IN:en"),
                    )
                )
            )

        if re.search(r"\b(youtube|yt\s+channel|my\s+channel|my\s+videos)\b", lower) and cfg.get("youtube_channel_id"):
            badges.append("YouTube Feed")
            context_blocks.append(fetch_youtube_channel_feed(cfg["youtube_channel_id"]))

    # 4. Attached @files
    _, file_snippets = extract_at_files(user_text, base_dir)
    if file_snippets:
        badges.append(f"{len(file_snippets)} file(s) attached")
        context_blocks.extend(file_snippets)

    live_context = "\n\n".join(context_blocks)
    enriched = f"[LIVE CONTEXT]\n{live_context}\n[/LIVE CONTEXT]\n\nBoss: {user_text}"
    return enriched, badges
