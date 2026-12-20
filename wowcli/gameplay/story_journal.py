"""Save observed dialogue, quest windows, and reading for later sessions."""

from datetime import datetime, timezone
import json
from pathlib import Path
import shlex
import sqlite3

from wowcli.session import emit_data


COMMAND = "story-journal"
USAGE = "usage: story-journal [kind=dialogue|quest|reading] [quest=ID] [text=TEXT] [before=ID] [limit=N]"
STORY_EVENTS = {"npc_speech": "dialogue", "gossip_open": "dialogue", "gossip_choose": "dialogue",
                "quest_details": "quest", "quest_offer": "quest",
                "quest_claim": "quest", "object_read": "reading", "item_read": "reading"}
APPLICATION_ID = 0x5743534A
VERSION = 1


class StoryJournal:
    def __init__(self, path, host, auth_port, world_port, realm):
        self.realm = json.dumps((host.casefold(), auth_port, world_port, realm), separators=(",", ":"))
        self.db = sqlite3.connect(Path(path).expanduser(), timeout=0.5)
        self.db.row_factory = sqlite3.Row
        self.last_error = None
        try:
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                app_id = self.db.execute("PRAGMA application_id").fetchone()[0]
                version = self.db.execute("PRAGMA user_version").fetchone()[0]
                if (app_id, version) == (APPLICATION_ID, VERSION):
                    return
                if app_id or version or self.db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
                    raise ValueError("expected an empty file or a supported WoWCli story journal")
                self.db.execute("""CREATE TABLE story_entries (
                    id INTEGER PRIMARY KEY, realm TEXT NOT NULL, character TEXT NOT NULL,
                    observed_at TEXT NOT NULL, map_id INTEGER, zone_id INTEGER, kind TEXT NOT NULL,
                    quest_id INTEGER, event TEXT NOT NULL, payload TEXT NOT NULL, search_text TEXT NOT NULL
                )""")
                self.db.execute("CREATE INDEX story_character_recent ON story_entries(realm, character, id DESC)")
                self.db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
                self.db.execute(f"PRAGMA user_version = {VERSION}")
        except (sqlite3.Error, ValueError):
            self.close()
            raise

    def close(self):
        self.db.close()

    def observe(self, world, event, data):
        char = world.char_guid
        if not char:
            return
        kind = STORY_EVENTS[event]
        if kind == "reading" and not data.get("pages") or event == "npc_speech" and not data.get("text"):
            return
        if event in {"gossip_open", "gossip_choose"}:
            greeting = (data.get("menu") or {}).get("greeting") or ()
            if not any(line.get("variants") for line in greeting):
                return
        quest = data.get("quest")
        if kind == "quest" and not isinstance(quest, int):
            return
        if event == "quest_claim" and data.get("status") != "rewarded":
            return
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        try:
            with self.db:
                self.db.execute("""
                    INSERT INTO story_entries(realm, character, observed_at, map_id, zone_id,
                                              kind, quest_id, event, payload, search_text)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (self.realm, str(char), datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                      world.map_id, world.zone_id, kind, quest, event, payload, payload.casefold()))
            self.last_error = None
        except sqlite3.Error as exc:
            if str(exc) != self.last_error:
                self.last_error = str(exc)
                world.emit("story_journal_error", reason=json.dumps(str(exc), ensure_ascii=True))

    def recent(self, character, filters):
        query = """SELECT id, observed_at, map_id, zone_id, kind, quest_id, event, payload
                   FROM story_entries WHERE realm=? AND character=?"""
        params = [self.realm, str(character)]
        filters_sql = {"kind": "kind=?", "quest": "quest_id=?", "text": "instr(search_text, ?) > 0", "before": "id<?"}
        for key, clause in filters_sql.items():
            if key in filters:
                query += " AND " + clause
                params.append(filters[key])
        limit = filters.get("limit", 20)
        rows = self.db.execute(query + " ORDER BY id DESC LIMIT ?", (*params, limit + 1)).fetchall()
        entries = []
        for row in rows[:limit]:
            entry = dict(row)
            entry["data"] = json.loads(entry.pop("payload"))
            entries.append(entry)
        return {"entries": entries, "next_before": entries[-1]["id"] if len(rows) > limit else None}


def emit_story(world, event, data):
    emit_data(world, event, data)
    journal = getattr(world, "story_journal", None)
    if isinstance(journal, StoryJournal):
        journal.observe(world, event, data)


def _filters(line):
    options = {}
    for token in shlex.split(line)[1:]:
        key, equal, value = token.partition("=")
        if not equal or not value or key in options or key not in {"kind", "quest", "text", "before", "limit"}:
            raise ValueError(USAGE)
        if key == "kind":
            if value not in STORY_EVENTS.values():
                raise ValueError(USAGE)
        elif key == "text":
            value = value.casefold()
        else:
            if not value.isdecimal() or not 0 < int(value) <= (100 if key == "limit" else (1 << 63) - 1):
                raise ValueError(USAGE)
            value = int(value)
        options[key] = value
    return options


def execute(world, line):
    filters = _filters(line)
    journal = getattr(world, "story_journal", None)
    if journal is None:
        raise ValueError("start play with --story-journal FILE")
    try:
        result = journal.recent(world.char_guid, filters)
    except sqlite3.Error as exc:
        raise ValueError(f"could not read story journal: {exc}") from None
    emit_data(world, "story_journal", result)
