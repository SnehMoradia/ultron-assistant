"""SQLite persistence for ULTRON's memories, calendar events, and tasks."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator

from .config import DB_PATH


class UltronStore:
    """Local SQLite storage for persistent memories, events, and tasks."""

    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'general',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    event_date TEXT NOT NULL,
                    event_time TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    due_date TEXT NOT NULL DEFAULT '',
                    priority TEXT NOT NULL DEFAULT 'normal',
                    done INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                """
            )

    @staticmethod
    def _now_iso() -> str:
        return datetime.now().isoformat(timespec="seconds")

    # --- Memories ---

    def add_memory(self, content: str, category: str = "general") -> int:
        """Save a persistent fact, preference, goal, or note."""
        cleaned = content.strip()
        if not cleaned:
            raise ValueError("Memory content cannot be empty.")
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO memories (content, category, created_at) VALUES (?, ?, ?)",
                (cleaned, category.strip() or "general", self._now_iso()),
            )
            return int(cur.lastrowid)

    def list_memories(self, limit: int = 30) -> list[dict[str, Any]]:
        """Return saved memories ordered newest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, content, category, created_at FROM memories ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def delete_memory(self, memory_id: int) -> bool:
        """Delete a memory entry by ID."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            return cur.rowcount > 0

    # --- Calendar Events ---

    def add_event(
        self, title: str, event_date: str, event_time: str = "", notes: str = ""
    ) -> int:
        """Save a calendar event."""
        cleaned_title = title.strip()
        if not cleaned_title:
            raise ValueError("Event title cannot be empty.")
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO events (title, event_date, event_time, notes, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    cleaned_title,
                    event_date.strip() or date.today().isoformat(),
                    event_time.strip(),
                    notes.strip(),
                    self._now_iso(),
                ),
            )
            return int(cur.lastrowid)

    def list_events(
        self, target_date: str | None = None, include_past: bool = False, limit: int = 30
    ) -> list[dict[str, Any]]:
        """Return calendar events filtered optionally by exact date or >= today."""
        with self._connect() as conn:
            if target_date:
                rows = conn.execute(
                    """
                    SELECT id, title, event_date, event_time, notes, created_at
                    FROM events
                    WHERE event_date = ?
                    ORDER BY event_date ASC, event_time ASC, id ASC
                    LIMIT ?
                    """,
                    (target_date, limit),
                ).fetchall()
            elif include_past:
                rows = conn.execute(
                    """
                    SELECT id, title, event_date, event_time, notes, created_at
                    FROM events
                    ORDER BY event_date ASC, event_time ASC, id ASC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            else:
                today_iso = date.today().isoformat()
                rows = conn.execute(
                    """
                    SELECT id, title, event_date, event_time, notes, created_at
                    FROM events
                    WHERE event_date >= ? OR event_date NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
                    ORDER BY event_date ASC, event_time ASC, id ASC
                    LIMIT ?
                    """,
                    (today_iso, limit),
                ).fetchall()
        return [dict(r) for r in rows]

    def delete_event(self, event_id: int) -> bool:
        """Delete a calendar event by ID."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
            return cur.rowcount > 0

    # --- Tasks / To-Dos ---

    def add_task(
        self, title: str, due_date: str = "", priority: str = "normal"
    ) -> int:
        """Create a new task item."""
        cleaned = title.strip()
        if not cleaned:
            raise ValueError("Task title cannot be empty.")
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO tasks (title, due_date, priority, done, created_at)
                VALUES (?, ?, ?, 0, ?)
                """,
                (cleaned, due_date.strip(), priority.strip() or "normal", self._now_iso()),
            )
            return int(cur.lastrowid)

    def list_tasks(
        self, include_done: bool = False, limit: int = 30
    ) -> list[dict[str, Any]]:
        """Return tasks ordered by completion and creation ID."""
        with self._connect() as conn:
            if include_done:
                rows = conn.execute(
                    """
                    SELECT id, title, due_date, priority, done, created_at
                    FROM tasks
                    ORDER BY done ASC, id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, title, due_date, priority, done, created_at
                    FROM tasks
                    WHERE done = 0
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def complete_task(self, task_id: int) -> bool:
        """Mark a task as completed."""
        with self._connect() as conn:
            cur = conn.execute("UPDATE tasks SET done = 1 WHERE id = ?", (task_id,))
            return cur.rowcount > 0

    def delete_task(self, task_id: int) -> bool:
        """Delete a task by ID."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            return cur.rowcount > 0

    # --- Prompt Context Formatting ---

    def format_schedule_context(self, target_date: str | None = None) -> str:
        """Format today's/upcoming calendar events and open tasks for prompt injection."""
        today_iso = target_date or date.today().isoformat()
        events = self.list_events(include_past=False, limit=15)
        tasks = self.list_tasks(include_done=False, limit=15)

        lines: list[str] = []
        today_events = [e for e in events if e["event_date"] == today_iso]
        upcoming_events = [e for e in events if e["event_date"] != today_iso]

        if today_events:
            lines.append(f"Today's Calendar ({today_iso}):")
            for ev in today_events:
                time_part = f" at {ev['event_time']}" if ev["event_time"] else ""
                lines.append(f"- [#{ev['id']}] {ev['title']}{time_part}")
        else:
            lines.append(f"Today's Calendar ({today_iso}): No saved events for today.")

        if upcoming_events:
            lines.append("Upcoming Calendar:")
            for ev in upcoming_events[:8]:
                time_part = f" {ev['event_time']}" if ev["event_time"] else ""
                lines.append(f"- [#{ev['id']}] {ev['event_date']}{time_part}: {ev['title']}")

        if tasks:
            lines.append("Open Tasks:")
            for t in tasks:
                due_part = f" (due {t['due_date']})" if t["due_date"] else ""
                prio_part = f" [{t['priority']}]" if t["priority"] != "normal" else ""
                lines.append(f"- [#{t['id']}] {t['title']}{due_part}{prio_part}")
        else:
            lines.append("Open Tasks: None saved.")

        return "\n".join(lines)

    def format_memory_context(self, limit: int = 15) -> str:
        """Format remembered user facts/preferences for prompt injection."""
        memories = self.list_memories(limit=limit)
        if not memories:
            return ""
        lines = ["Remembered Profile & Facts (from Boss's local memory):"]
        for m in reversed(memories):
            lines.append(f"- ({m['category']}) {m['content']}")
        return "\n".join(lines)
