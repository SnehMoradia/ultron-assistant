# ULTRON — Personal AI Assistant

Local AI assistant powered by Ollama (`ultron`, built on `gemma3:4b`) with live current news, weather, markets, multi-source search, YouTube RSS, Meeting Mode, and persistent SQLite memory/calendar/tasks.

## Quick Start

1. **(Optional) Rebuild the Ollama model** if you edit `Modelfile`:
   ```powershell
   ollama create ultron -f .\Modelfile
   ```
2. **Launch ULTRON CLI**:
   ```powershell
   python ultron.py
   ```
   Or on Windows:
   ```powershell
   .\ultron.bat
   ```
3. **Single-shot shortcuts**:
   ```powershell
   python ultron.py --brief
   python ultron.py --news tech
   python ultron.py "Aaj ki taaza khabar batao"
   ```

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

## Natural Language (English & Hinglish)

You don't have to memorize commands—ULTRON automatically detects intent and attaches live context:
- `"Aaj ki taaza tech news batao"`
- `"Weather in Mumbai?"`
- `"Nifty aur Bitcoin ka rate kya hai?"`
- `"Kal shaam 4 baje client call set karo"`
- `"Remember that my YouTube niche is AI automation"`
- `"Morning brief"`

## Uploading `ultron` to Ollama (`ollama.com`)

```powershell
ollama signin
ollama cp ultron <your-username>/ultron
ollama push <your-username>/ultron
```

*(Note: Pushing uploads the `Modelfile` model itself; live internet tools and local SQLite persistence run through `ultron.py`.)*
