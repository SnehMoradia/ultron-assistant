# ULTRON — Personal AI Assistant

Local AI assistant powered by Ollama (`ultron`, built on `gemma3:4b`) with live current news, weather, markets, multi-source search, YouTube RSS, Meeting Mode, and persistent SQLite memory, calendar, and tasks.

- **Ollama Model:** https://ollama.com/snehmoradia123/ultron

---

## Project Structure

```text
ULTRON — Personal AI Assistant/
├── Modelfile            # Ollama model definition & ULTRON system prompt
├── ultron.py            # Main Python CLI launcher
├── ultron.bat           # Windows double-click / terminal shortcut
├── requirements.txt     # Python dependencies (requests, colorama)
├── .gitignore
├── ultron_cli/
│   ├── app.py           # REPL & slash-command handler
│   ├── client.py        # Streaming Ollama /api/chat client
│   ├── config.py        # JSON config loader/saver (data/config.json)
│   ├── live_data.py     # News, weather, markets, search & YouTube RSS fetchers
│   ├── router.py        # English/Hinglish intent detection & context injection
│   └── storage.py       # SQLite store for memories, events & tasks (data/ultron.db)
└── tests/
    └── test_ultron.py   # Unit tests
```

---

## Prerequisites & Setup

1. **Install [Ollama](https://ollama.com/)** and ensure the Ollama service is running (`http://localhost:11434`).
2. **Get the `ultron` model** (pick either option):
   - **Pull from Ollama registry:**
     ```powershell
     ollama pull snehmoradia123/ultron
     ollama cp snehmoradia123/ultron ultron
     ```
   - **Or build locally from `Modelfile`:**
     ```powershell
     ollama pull gemma3:4b
     ollama create ultron -f .\Modelfile
     ```
3. **Install Python dependencies** (Python 3.10+):
   ```powershell
   pip install -r requirements.txt
   ```

---

## Quick Start (CLI)

Launch interactive chat:
```powershell
python ultron.py
# or on Windows:
.\ultron.bat
```

Single-shot commands:
```powershell
python ultron.py --brief
python ultron.py --news tech
python ultron.py "Aaj ki taaza khabar batao"
```

---

## How to Use ULTRON in Your Own Project

You can integrate ULTRON into another app, script, bot, or backend in three ways:

### Option 1: Call the Ollama HTTP API (Python)
Works with any project as long as Ollama is running locally:

```python
import requests

resp = requests.post(
    "http://localhost:11434/api/chat",
    json={
        "model": "ultron",  # or "snehmoradia123/ultron"
        "messages": [
            {"role": "user", "content": "Status check, Ultron."}
        ],
        "stream": False,
    },
    timeout=120,
)
resp.raise_for_status()
print(resp.json()["message"]["content"])
```

### Option 2: Use Ollama's OpenAI-Compatible Endpoint (Python / JS / Any SDK)
Ollama exposes an OpenAI-compatible Chat Completions endpoint at `http://localhost:11434/v1`:

```python
import requests

resp = requests.post(
    "http://localhost:11434/v1/chat/completions",
    json={
        "model": "ultron",
        "messages": [
            {"role": "user", "content": "Kal shaam 4 baje client call set karo"}
        ],
    },
    timeout=120,
)
print(resp.json()["choices"][0]["message"]["content"])
```

### Option 3: Import `ultron_cli` Directly in Python (With Live News, Weather, Markets & Memory)
Use `ultron_cli` modules inside your own Python project (for example, a Telegram/Discord bot, FastAPI backend, or desktop widget) to get live data enrichment and SQLite persistence:

```python
from ultron_cli.config import BASE_DIR, load_config
from ultron_cli.storage import UltronStore
from ultron_cli.router import enrich_user_prompt
from ultron_cli.client import stream_chat

cfg = load_config()
store = UltronStore()

# Automatically enriches with live news/weather/markets/search & saves memories/events
enriched_prompt, badges = enrich_user_prompt(
    "Aaj ki taaza tech news aur weather batao",
    cfg,
    store,
    BASE_DIR,
)

reply = stream_chat(
    host=cfg["ollama_host"],
    model=cfg["model"],
    messages=[{"role": "user", "content": enriched_prompt}],
)
print("Context used:", badges)
print(reply)
```

You can also call the live fetchers standalone without the LLM:

```python
from ultron_cli.live_data import (
    fetch_news,
    fetch_weather,
    fetch_markets,
    fetch_search,
    format_news,
    format_weather,
    format_markets,
)

print(format_news(fetch_news(topic="tech", limit=5)))
print(format_weather(fetch_weather("Mumbai")))
print(format_markets(fetch_markets(symbols=["^NSEI", "AAPL"], crypto_ids=["bitcoin"])))
```

*(Note: If importing `ultron_cli` from outside this directory, add the `ULTRON — Personal AI Assistant` folder to `PYTHONPATH` or `sys.path`.)*

---

## Features & Slash Commands

- **Current News:** `/news [topic|query]` or `/news raw [topic]` (topics: `world`, `india`, `tech`, `business`, `science`, `sports`, `entertainment`, `health`)
- **Weather:** `/weather [city]` or `/weather raw [city]`
- **Markets & Crypto:** `/market [symbols...]` or `/market raw`
- **Web & Tech Search:** `/search <query>` (Google News + Wikipedia + Hacker News)
- **Morning Brief:** `/brief` (fetches live Weather, Schedule/Tasks, YouTube RSS, News, and Markets in parallel)
- **Calendar & Tasks:** `/cal [list | add <details> | del <id>]` and `/todo [list | add <task> | done <id> | del <id>]`
- **Persistent Memory:** `/memory [list | add <fact> | del <id>]`
- **YouTube Assistant:** `/yt <stats, topic, or comments>` (configure channel RSS with `/config yt <UC...>`)
- **Meeting Mode:** `/meeting <file_path or pasted notes>`
- **Code / Writing / File Review:** `/read <file_path> [instruction]` or mention `@filepath` in any message
- **Config:** `/config [show | city <name> | yt <channel_id> | model <name> | region <hl> <gl> <ceid>]`

## Natural Language (English & Hinglish)

You don't have to memorize commands—ULTRON automatically detects intent and attaches live context:
- `"Aaj ki taaza tech news batao"`
- `"Weather in Mumbai?"`
- `"Nifty aur Bitcoin ka rate kya hai?"`
- `"Kal shaam 4 baje client call set karo"`
- `"Remember that my YouTube niche is AI automation"`
- `"Morning brief"`

---

## Running Tests

```powershell
python -m unittest discover -s tests -v
```

---

## Publishing Model Updates to Ollama (`ollama.com`)

```powershell
ollama signin
ollama cp ultron <your-username>/ultron
ollama push <your-username>/ultron
```

*(Note: `ollama push` uploads the `Modelfile` model itself; live internet tools and local SQLite persistence run through `ultron.py` / `ultron_cli`.)*
