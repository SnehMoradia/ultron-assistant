"""Unit tests for ULTRON CLI storage, live data parsers, and intent router."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from ultron_cli.config import DEFAULT_CONFIG
from ultron_cli.live_data import _parse_google_news_rss, fetch_news, format_markets, format_weather
from ultron_cli.router import (
    clean_schedule_title,
    enrich_user_prompt,
    extract_city_from_weather_query,
    extract_news_topic_or_query,
    parse_relative_date,
    parse_time_expression,
)
from ultron_cli.storage import UltronStore


class TestUltronStore(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = UltronStore(Path(self.tmp.name) / "ultron.db")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_memory_crud(self) -> None:
        mid = self.store.add_memory("Boss prefers black coffee")
        mems = self.store.list_memories()
        self.assertEqual(len(mems), 1)
        self.assertEqual(mems[0]["id"], mid)
        self.assertIn("black coffee", mems[0]["content"])
        self.assertTrue(self.store.delete_memory(mid))
        self.assertEqual(self.store.list_memories(), [])

    def test_event_and_task_crud(self) -> None:
        today = date.today().isoformat()
        eid = self.store.add_event("Client Call", today, "4:00 PM")
        tid = self.store.add_task("Publish YouTube short", today)
        ctx = self.store.format_schedule_context(today)
        self.assertIn("Client Call at 4:00 PM", ctx)
        self.assertIn("Publish YouTube short", ctx)
        self.assertTrue(self.store.complete_task(tid))
        self.assertEqual(self.store.list_tasks(include_done=False), [])
        self.assertTrue(self.store.delete_event(eid))


class TestRouterAndParsers(unittest.TestCase):
    def test_hinglish_date_and_time_parsing(self) -> None:
        base = date(2026, 12, 3)
        iso, _ = parse_relative_date("kal shaam 4 baje client call set karo", today=base)
        self.assertEqual(iso, (base + timedelta(days=1)).isoformat())
        self.assertEqual(parse_time_expression("kal shaam 4 baje client call set karo"), "4:00 PM")
        self.assertEqual(parse_time_expression("subah 9:30 baje sync"), "9:30 AM")
        self.assertEqual(clean_schedule_title("kal shaam 4 baje client call set karo"), "client call")

    def test_weather_and_news_extraction(self) -> None:
        self.assertEqual(extract_city_from_weather_query("What is the weather in Mumbai today?"), "Mumbai")
        self.assertEqual(extract_city_from_weather_query("Delhi ka mausam kaisa hai"), "Delhi")
        self.assertEqual(extract_news_topic_or_query("give me tech news"), ("tech", None))
        self.assertEqual(extract_news_topic_or_query("latest news on SpaceX"), (None, "SpaceX"))

    def test_google_news_rss_parser(self) -> None:
        sample_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel>
          <item>
            <title>AI Breakthrough Announced &amp; Tested</title>
            <link>https://example.com/1</link>
            <pubDate>Thu, 03 Dec 2026 05:00:00 GMT</pubDate>
            <source>Example Wire</source>
          </item>
        </channel></rss>"""
        items = _parse_google_news_rss(sample_xml, limit=5)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "AI Breakthrough Announced & Tested")
        self.assertEqual(items[0]["source"], "Example Wire")

    def test_formatters(self) -> None:
        w = format_weather(
            {
                "ok": True,
                "city": "New Delhi, India",
                "condition": "Clear sky",
                "temp_c": 24,
                "feels_like_c": 23,
                "max_c": 26,
                "min_c": 12,
                "humidity_pct": 45,
                "wind_kmh": 8,
                "rain_prob_pct": 0,
            }
        )
        self.assertIn("New Delhi, India", w)
        m = format_markets(
            {
                "quotes": [{"ok": True, "symbol": "^NSEI", "label": "NIFTY 50", "price": 24500.5, "currency": "INR", "change_pct": 0.45}],
                "cryptos": [{"id": "bitcoin", "usd": 95000.0, "inr": 8000000.0, "change_24h": 1.2}],
            }
        )
        self.assertIn("NIFTY 50", m)
        self.assertIn("Bitcoin", m)

    def test_enrich_memory_and_news_with_mock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = UltronStore(Path(tmp) / "ultron.db")
            with patch("ultron_cli.router.fetch_news") as mock_news:
                mock_news.return_value = {
                    "ok": True,
                    "label": "Tech Headlines",
                    "items": [{"title": "Local AI Runs Fast", "source": "Test", "published": "Today", "link": ""}],
                }
                enriched, badges = enrich_user_prompt("give me tech news", dict(DEFAULT_CONFIG), store, Path(tmp))
                self.assertIn("Live News", badges)
                self.assertIn("Local AI Runs Fast", enriched)

            enriched2, badges2 = enrich_user_prompt("yaad rakhna mujhe tea pasand hai", dict(DEFAULT_CONFIG), store, Path(tmp))
            self.assertTrue(any(b.startswith("Memory #") for b in badges2))
            self.assertIn("mujhe tea pasand hai", enriched2)

    def test_fetch_news_fallback_on_rate_limit(self) -> None:
        import requests as req

        class FakeResp:
            def __init__(self, status_code: int, text: str) -> None:
                self.status_code = status_code
                self.text = text

            def raise_for_status(self) -> None:
                if self.status_code >= 400:
                    raise req.HTTPError(f"{self.status_code} Too Many Requests")

        bbc_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel>
          <item><title>Fallback Tech Story</title><link>https://bbc.co.uk/1</link><pubDate>Thu, 03 Dec 2026 06:00:00 GMT</pubDate></item>
        </channel></rss>"""

        def fake_get(url: str, **_: object) -> FakeResp:
            if "news.google.com" in url:
                return FakeResp(429, "")
            return FakeResp(200, bbc_xml)

        with patch("ultron_cli.live_data._read_news_cache", return_value=None), patch(
            "ultron_cli.live_data._write_news_cache"
        ), patch("ultron_cli.live_data.requests.get", side_effect=fake_get):
            res = fetch_news(topic="tech", limit=3)

        self.assertTrue(res["ok"])
        self.assertIn("BBC Tech", res["label"])
        self.assertEqual(res["items"][0]["title"], "Fallback Tech Story")


if __name__ == "__main__":
    unittest.main()
