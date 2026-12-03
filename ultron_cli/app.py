"""Interactive CLI and single-shot runner for ULTRON."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from colorama import Fore, Style, init as colorama_init

from .client import check_ollama_ready, stream_chat
from .config import BASE_DIR, load_config, save_config
from .live_data import (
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
from .router import clean_schedule_title, enrich_user_prompt, parse_relative_date, parse_time_expression
from .storage import UltronStore

HELP_TEXT = """
ULTRON Commands:
  /brief                  Fetch live weather, news, markets, schedule & deliver Morning Brief
  /news [topic|query]     Live headlines (topics: world, india, tech, business, science, sports)
  /news raw [topic|query] Print raw live headlines instantly without calling the LLM
  /weather [city]         Live weather + ULTRON summary (or `/weather raw [city]`)
  /market [symbols...]    Live indices/stocks/crypto + ULTRON summary (`/market raw` for instant)
  /search <query>         Live multi-source lookup (News + Wikipedia + Hacker News)
  /cal                    List saved calendar events
  /cal add <details>      Add calendar event (supports English & Hinglish, e.g. kal 4pm call)
  /cal del <id>           Delete calendar event by ID
  /todo                   List open tasks
  /todo add <task>        Add a task
  /todo done <id>         Mark task complete
  /todo del <id>          Delete task by ID
  /memory                 List saved memories
  /memory add <fact>      Save persistent memory
  /memory del <id>        Delete memory by ID
  /meeting <file|notes>   Summarize meeting notes/transcript file with Owners & Deadlines
  /yt <prompt>            YouTube Assistant mode (auto-includes channel RSS if configured)
  /read <file> [prompt]   Analyze code/text file (or reference @file inside any message)
  /config                 Show current settings
  /config city <name>     Set default weather city
  /config yt <channel_id> Set YouTube channel ID (UC...)
  /config region <hl> <gl> <ceid>  Set Google News region (default: en-IN IN IN:en)
  /clear                  Clear conversation turns (keeps persistent DB)
  /exit                   Quit ULTRON

Natural language works automatically too! Try:
  - "Aaj ki taaza tech news batao"
  - "Weather in Mumbai?"
  - "Nifty aur Bitcoin ka rate kya hai?"
  - "Kal shaam 4 baje client call set karo"
  - "Remember that my YouTube niche is AI automation"
""".strip()


def _configure_stdio() -> None:
    """Ensure UTF-8 output on Windows consoles when supported."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except OSError:
                pass


def _print_banner(cfg: dict[str, Any], store: UltronStore) -> None:
    mem_count = len(store.list_memories(limit=200))
    ev_count = len(store.list_events(limit=200))
    task_count = len(store.list_tasks(include_done=False, limit=200))
    city = cfg.get("city") or "Auto-detect"
    print(f"{Fore.RED}{Style.BRIGHT}=== ULTRON — Personal AI Assistant ==={Style.RESET_ALL}")
    print(
        f"{Fore.CYAN}Model:{Style.RESET_ALL} {cfg['model']}  |  "
        f"{Fore.CYAN}City:{Style.RESET_ALL} {city}  |  "
        f"{Fore.CYAN}Memories:{Style.RESET_ALL} {mem_count}  |  "
        f"{Fore.CYAN}Events:{Style.RESET_ALL} {ev_count}  |  "
        f"{Fore.CYAN}Open Tasks:{Style.RESET_ALL} {task_count}"
    )
    print(f"{Fore.YELLOW}Type `/help` for commands, or speak normally in English/Hinglish.{Style.RESET_ALL}\n")


def _resolve_input_file(raw_path: str) -> Path:
    """Resolve a user-supplied file path from CWD first, then BASE_DIR."""
    cleaned = raw_path.strip("\"'")
    candidate = Path(cleaned)
    if candidate.is_absolute():
        return candidate
    cwd_path = (Path.cwd() / candidate).resolve()
    if cwd_path.is_file():
        return cwd_path
    return (BASE_DIR / candidate).resolve()


def _trim_history(history: list[dict[str, str]], max_turns: int) -> list[dict[str, str]]:
    max_msgs = max(2, max_turns * 2)
    return history[-max_msgs:] if len(history) > max_msgs else history


def _send_to_ultron(
    prompt_for_llm: str,
    display_user_text: str,
    history: list[dict[str, str]],
    cfg: dict[str, Any],
    badges: list[str] | None = None,
) -> None:
    if badges:
        print(f"{Fore.MAGENTA}[Context: {', '.join(badges)}]{Style.RESET_ALL}")

    messages = _trim_history(history, int(cfg.get("history_turns", 12))) + [
        {"role": "user", "content": prompt_for_llm}
    ]

    print(f"{Fore.YELLOW}ULTRON is thinking...{Style.RESET_ALL}", end="", flush=True)
    cleared = False

    def clear_waiting() -> None:
        nonlocal cleared
        if not cleared:
            print(f"\r{' ' * 24}\r{Fore.RED}{Style.BRIGHT}ULTRON:{Style.RESET_ALL} ", end="", flush=True)
            cleared = True

    def on_tok(tok: str) -> None:
        print(tok, end="", flush=True)

    try:
        reply = stream_chat(
            host=cfg["ollama_host"],
            model=cfg["model"],
            messages=messages,
            on_token=on_tok,
            on_first_token=clear_waiting,
        )
        if not cleared:
            clear_waiting()
        print("\n")
        if reply:
            # Store clean user query + reply in rolling conversation memory
            history.append({"role": "user", "content": display_user_text})
            history.append({"role": "assistant", "content": reply})
    except KeyboardInterrupt:
        print(f"\n{Fore.YELLOW}[Generation interrupted]{Style.RESET_ALL}\n")
    except Exception as exc:
        print(f"\n{Fore.RED}[Error communicating with Ollama: {exc}]{Style.RESET_ALL}\n")


def _handle_slash_command(
    raw: str,
    cfg: dict[str, Any],
    store: UltronStore,
    history: list[dict[str, str]],
) -> bool:
    """Process a slash command. Returns False if CLI should exit."""
    parts = raw.strip().split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in {"/exit", "/quit"}:
        print(f"{Fore.RED}ULTRON:{Style.RESET_ALL} Standing down, Boss.")
        return False

    if cmd == "/help":
        print(HELP_TEXT + "\n")
        return True

    if cmd == "/clear":
        history.clear()
        print(f"{Fore.GREEN}Conversation turns cleared (persistent memories, calendar & tasks kept).{Style.RESET_ALL}\n")
        return True

    if cmd == "/brief":
        print(f"{Fore.CYAN}Syncing live weather, schedule, news & markets...{Style.RESET_ALL}")
        brief_ctx = fetch_morning_brief_context(cfg, store.format_schedule_context())
        mem_ctx = store.format_memory_context()
        full_ctx = f"{mem_ctx}\n\n{brief_ctx}".strip()
        prompt = f"[LIVE CONTEXT]\n{full_ctx}\n[/LIVE CONTEXT]\n\nBoss: Give me my morning brief."
        _send_to_ultron(prompt, "Give me my morning brief.", history, cfg, badges=["Live Morning Brief"])
        return True

    if cmd == "/news":
        is_raw = False
        sub = arg
        if sub.lower() == "raw" or sub.lower().startswith("raw "):
            is_raw = True
            sub = sub[3:].strip()
        topic = sub.lower() if sub.lower() in {"world", "india", "nation", "business", "finance", "tech", "technology", "science", "sports", "entertainment", "health"} else None
        query = None if topic else (sub or None)
        res = fetch_news(
            query=query,
            topic=topic,
            limit=8,
            hl=cfg.get("news_hl", "en-IN"),
            gl=cfg.get("news_gl", "IN"),
            ceid=cfg.get("news_ceid", "IN:en"),
        )
        formatted = format_news(res)
        if is_raw:
            print(formatted + "\n")
            return True
        prompt = f"[LIVE CONTEXT]\n{formatted}\n[/LIVE CONTEXT]\n\nBoss: Summarize today's key news{f' on {sub}' if sub else ''}."
        _send_to_ultron(prompt, f"News: {sub or 'top'}", history, cfg, badges=["Live News"])
        return True

    if cmd == "/weather":
        is_raw = False
        sub = arg
        if sub.lower() == "raw" or sub.lower().startswith("raw "):
            is_raw = True
            sub = sub[3:].strip()
        city = sub or cfg.get("city")
        formatted = format_weather(fetch_weather(city))
        if is_raw:
            print(formatted + "\n")
            return True
        prompt = f"[LIVE CONTEXT]\n{formatted}\n[/LIVE CONTEXT]\n\nBoss: Give me the weather report and any quick advice."
        _send_to_ultron(prompt, f"Weather: {city or 'local'}", history, cfg, badges=["Live Weather"])
        return True

    if cmd == "/market":
        is_raw = False
        sub = arg
        if sub.lower() == "raw" or sub.lower().startswith("raw "):
            is_raw = True
            sub = sub[3:].strip()
        symbols = sub.split() if sub else cfg.get("market_symbols")
        cryptos = [] if sub else cfg.get("crypto_ids")
        formatted = format_markets(fetch_markets(symbols=symbols, crypto_ids=cryptos))
        if is_raw:
            print(formatted + "\n")
            return True
        prompt = f"[LIVE CONTEXT]\n{formatted}\n[/LIVE CONTEXT]\n\nBoss: Brief me on these market numbers."
        _send_to_ultron(prompt, f"Market check: {sub or 'watchlist'}", history, cfg, badges=["Live Markets"])
        return True

    if cmd == "/search":
        if not arg:
            print(f"{Fore.YELLOW}Usage: /search <query>{Style.RESET_ALL}\n")
            return True
        res = fetch_search(
            arg,
            hl=cfg.get("news_hl", "en-IN"),
            gl=cfg.get("news_gl", "IN"),
            ceid=cfg.get("news_ceid", "IN:en"),
        )
        formatted = format_search(res)
        prompt = f"[LIVE CONTEXT]\n{formatted}\n[/LIVE CONTEXT]\n\nBoss: Answer my search query cleanly: {arg}"
        _send_to_ultron(prompt, f"Search: {arg}", history, cfg, badges=["Live Search"])
        return True

    if cmd == "/cal":
        if not arg or arg.lower() == "list":
            print(store.format_schedule_context() + "\n")
            return True
        if arg.lower().startswith("add "):
            details = arg[4:].strip()
            iso_date, _ = parse_relative_date(details)
            ev_time = parse_time_expression(details)
            title = clean_schedule_title(details)
            ev_id = store.add_event(title=title, event_date=iso_date, event_time=ev_time)
            print(f"{Fore.GREEN}Saved event #{ev_id}: {title} | {iso_date} {ev_time}{Style.RESET_ALL}\n")
            return True
        if arg.lower().startswith("del "):
            try:
                ev_id = int(arg[4:].strip())
                ok = store.delete_event(ev_id)
                print(f"{Fore.GREEN if ok else Fore.YELLOW}{'Deleted' if ok else 'Not found'}: event #{ev_id}{Style.RESET_ALL}\n")
            except ValueError:
                print(f"{Fore.YELLOW}Usage: /cal del <numeric_id>{Style.RESET_ALL}\n")
            return True
        print(f"{Fore.YELLOW}Usage: /cal [list | add <text> | del <id>]{Style.RESET_ALL}\n")
        return True

    if cmd == "/todo":
        if not arg or arg.lower() == "list":
            tasks = store.list_tasks(include_done=False)
            if not tasks:
                print("No open tasks.\n")
            else:
                for t in tasks:
                    due = f" (due {t['due_date']})" if t["due_date"] else ""
                    print(f"  [#{t['id']}] {t['title']}{due}")
                print()
            return True
        if arg.lower().startswith("add "):
            title = arg[4:].strip()
            if title:
                tid = store.add_task(title)
                print(f"{Fore.GREEN}Added task #{tid}: {title}{Style.RESET_ALL}\n")
            return True
        if arg.lower().startswith("done "):
            try:
                tid = int(arg[5:].strip())
                ok = store.complete_task(tid)
                print(f"{Fore.GREEN if ok else Fore.YELLOW}{'Completed' if ok else 'Not found'}: task #{tid}{Style.RESET_ALL}\n")
            except ValueError:
                print(f"{Fore.YELLOW}Usage: /todo done <numeric_id>{Style.RESET_ALL}\n")
            return True
        if arg.lower().startswith("del "):
            try:
                tid = int(arg[4:].strip())
                ok = store.delete_task(tid)
                print(f"{Fore.GREEN if ok else Fore.YELLOW}{'Deleted' if ok else 'Not found'}: task #{tid}{Style.RESET_ALL}\n")
            except ValueError:
                print(f"{Fore.YELLOW}Usage: /todo del <numeric_id>{Style.RESET_ALL}\n")
            return True
        print(f"{Fore.YELLOW}Usage: /todo [list | add <title> | done <id> | del <id>]{Style.RESET_ALL}\n")
        return True

    if cmd == "/memory":
        if not arg or arg.lower() == "list":
            mems = store.list_memories()
            if not mems:
                print("No saved memories yet.\n")
            else:
                for m in mems:
                    print(f"  [#{m['id']}] ({m['category']}) {m['content']}")
                print()
            return True
        if arg.lower().startswith("add "):
            fact = arg[4:].strip()
            if fact:
                mid = store.add_memory(fact)
                print(f"{Fore.GREEN}Saved memory #{mid}.{Style.RESET_ALL}\n")
            return True
        if arg.lower().startswith("del "):
            try:
                mid = int(arg[4:].strip())
                ok = store.delete_memory(mid)
                print(f"{Fore.GREEN if ok else Fore.YELLOW}{'Deleted' if ok else 'Not found'}: memory #{mid}{Style.RESET_ALL}\n")
            except ValueError:
                print(f"{Fore.YELLOW}Usage: /memory del <numeric_id>{Style.RESET_ALL}\n")
            return True
        print(f"{Fore.YELLOW}Usage: /memory [list | add <fact> | del <id>]{Style.RESET_ALL}\n")
        return True

    if cmd == "/meeting":
        if not arg:
            print(f"{Fore.YELLOW}Usage: /meeting <path-to-notes-file OR pasted notes>{Style.RESET_ALL}\n")
            return True
        candidate = _resolve_input_file(arg)
        if candidate.is_file():
            content = candidate.read_text(encoding="utf-8", errors="replace")[:16_384]
            user_msg = f"Summarize these meeting notes from {candidate.name} in Meeting Mode:\n\n{content}"
        else:
            user_msg = f"Summarize these meeting notes in Meeting Mode:\n\n{arg}"
        _send_to_ultron(user_msg, "Meeting summary request", history, cfg, badges=["Meeting Mode"])
        return True

    if cmd == "/yt":
        if not arg:
            print(f"{Fore.YELLOW}Usage: /yt <channel stats, video topic, or comments>{Style.RESET_ALL}\n")
            return True
        ctx_parts: list[str] = []
        if cfg.get("youtube_channel_id"):
            ctx_parts.append(fetch_youtube_channel_feed(cfg["youtube_channel_id"]))
        mem_ctx = store.format_memory_context()
        if mem_ctx:
            ctx_parts.append(mem_ctx)
        if ctx_parts:
            prompt = f"[LIVE CONTEXT]\n{chr(10).join(ctx_parts)}\n[/LIVE CONTEXT]\n\nBoss (YouTube Mode): {arg}"
        else:
            prompt = f"Boss (YouTube Mode): {arg}"
        _send_to_ultron(prompt, f"YouTube: {arg}", history, cfg, badges=["YouTube Assistant"])
        return True

    if cmd == "/read":
        if not arg:
            print(f"{Fore.YELLOW}Usage: /read <file_path> [instruction]{Style.RESET_ALL}\n")
            return True
        read_parts = arg.split(maxsplit=1)
        instruction = read_parts[1].strip() if len(read_parts) > 1 else "Analyze this file concisely."
        target = _resolve_input_file(read_parts[0])
        if not target.is_file():
            print(f"{Fore.YELLOW}File not found: {target}{Style.RESET_ALL}\n")
            return True
        content = target.read_text(encoding="utf-8", errors="replace")[:16_384]
        prompt = f"[LIVE CONTEXT]\nFile ({target.name}):\n```\n{content}\n```\n[/LIVE CONTEXT]\n\nBoss: {instruction}"
        _send_to_ultron(prompt, f"Read {target.name}: {instruction}", history, cfg, badges=[target.name])
        return True

    if cmd == "/config":
        if not arg or arg.lower() == "show":
            for k, v in cfg.items():
                print(f"  {k}: {v}")
            print()
            return True
        sub_parts = arg.split()
        key = sub_parts[0].lower()
        if key == "city" and len(sub_parts) >= 2:
            cfg["city"] = " ".join(sub_parts[1:])
            save_config(cfg)
            print(f"{Fore.GREEN}Default city updated to: {cfg['city']}{Style.RESET_ALL}\n")
            return True
        if key in {"yt", "youtube_channel_id"} and len(sub_parts) >= 2:
            cfg["youtube_channel_id"] = sub_parts[1]
            save_config(cfg)
            print(f"{Fore.GREEN}YouTube channel ID updated to: {cfg['youtube_channel_id']}{Style.RESET_ALL}\n")
            return True
        if key == "model" and len(sub_parts) >= 2:
            cfg["model"] = sub_parts[1]
            save_config(cfg)
            print(f"{Fore.GREEN}Model updated to: {cfg['model']}{Style.RESET_ALL}\n")
            return True
        if key == "region" and len(sub_parts) == 4:
            cfg["news_hl"], cfg["news_gl"], cfg["news_ceid"] = sub_parts[1], sub_parts[2], sub_parts[3]
            save_config(cfg)
            print(f"{Fore.GREEN}News region updated: {sub_parts[1]} / {sub_parts[2]} / {sub_parts[3]}{Style.RESET_ALL}\n")
            return True
        print(f"{Fore.YELLOW}Usage: /config [show | city <name> | yt <channel_id> | model <name> | region <hl> <gl> <ceid>]{Style.RESET_ALL}\n")
        return True

    print(f"{Fore.YELLOW}Unknown command '{cmd}'. Type /help for available commands.{Style.RESET_ALL}\n")
    return True


def main(argv: list[str] | None = None) -> int:
    """Entry point for ULTRON CLI."""
    _configure_stdio()
    colorama_init(autoreset=True)

    parser = argparse.ArgumentParser(description="ULTRON Personal AI Assistant CLI")
    parser.add_argument("prompt", nargs="*", help="Optional single-shot prompt to run")
    parser.add_argument("--brief", action="store_true", help="Fetch live data and print Morning Brief")
    parser.add_argument("--news", nargs="?", const="", help="Fetch live news headlines (optional topic/query)")
    args = parser.parse_args(argv)

    cfg = load_config()
    store = UltronStore()
    history: list[dict[str, str]] = []

    ready, err = check_ollama_ready(cfg["ollama_host"], cfg["model"])
    if not ready:
        print(f"{Fore.RED}{err}{Style.RESET_ALL}", file=sys.stderr)
        return 1

    if args.brief:
        _handle_slash_command("/brief", cfg, store, history)
        return 0
    if args.news is not None:
        cmd = f"/news {args.news}".strip()
        _handle_slash_command(cmd, cfg, store, history)
        return 0
    if args.prompt:
        text = " ".join(args.prompt).strip()
        if text.startswith("/"):
            _handle_slash_command(text, cfg, store, history)
        else:
            enriched, badges = enrich_user_prompt(text, cfg, store, BASE_DIR)
            _send_to_ultron(enriched, text, history, cfg, badges=badges)
        return 0

    _print_banner(cfg, store)
    while True:
        try:
            user_input = input(f"{Fore.GREEN}{Style.BRIGHT}Boss>{Style.RESET_ALL} ").strip()
        except (EOFError, KeyboardInterrupt):
            print(f"\n{Fore.RED}ULTRON:{Style.RESET_ALL} Standing down, Boss.")
            break

        if not user_input:
            continue
        if user_input.startswith("/"):
            if not _handle_slash_command(user_input, cfg, store, history):
                break
            continue

        enriched, badges = enrich_user_prompt(user_input, cfg, store, BASE_DIR)
        _send_to_ultron(enriched, user_input, history, cfg, badges=badges)

    return 0
