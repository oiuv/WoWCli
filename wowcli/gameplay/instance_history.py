"""Local history of observed instance visits, scoped to one realm and character."""

from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3

from wowcli.session import emit_data


COMMANDS = {"instance-history", "instance-visit"}
APPLICATION_ID = 0x57434948
SCHEMA_VERSION = 1
SUMMARY_FIELDS = (
    "visit_id", "map_id", "map_name", "instance_type", "difficulty_id", "difficulty_name",
    "first_recorded_at", "last_recorded_at",
)


class InstanceJournal:
    def __init__(self, path, host, auth_port, world_port, realm_id):
        self.realm = json.dumps((host.casefold(), auth_port, world_port, realm_id), separators=(",", ":"))
        self.db = sqlite3.connect(Path(path).expanduser(), timeout=0.5)
        self.db.row_factory = sqlite3.Row
        try:
            self._initialize()
        except (sqlite3.Error, ValueError):
            self.close()
            raise

    def _initialize(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            app_id = self.db.execute("PRAGMA application_id").fetchone()[0]
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if app_id == APPLICATION_ID and version == SCHEMA_VERSION:
                return
            existing = self.db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone()
            if app_id or version or existing:
                raise ValueError("Expected an empty file or a supported WoWCli instance history database.")
            self.db.execute("""
                CREATE TABLE instance_visits (
                    visit_id TEXT PRIMARY KEY,
                    realm TEXT NOT NULL,
                    character_guid TEXT NOT NULL,
                    map_id INTEGER NOT NULL,
                    first_recorded_at TEXT NOT NULL,
                    last_recorded_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
            """)
            self.db.execute("""
                CREATE INDEX instance_visits_by_character
                ON instance_visits(realm, character_guid, last_recorded_at DESC)
            """)
            self.db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
            self.db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def close(self):
        self.db.close()

    def save(self, character_guid, visit_id, record):
        now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        payload = json.dumps(record, ensure_ascii=True, separators=(",", ":"))
        with self.db:
            changed = self.db.execute("""
                INSERT INTO instance_visits (
                    visit_id, realm, character_guid, map_id, first_recorded_at, last_recorded_at, payload
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(visit_id) DO UPDATE SET
                    last_recorded_at = excluded.last_recorded_at,
                    payload = excluded.payload
                WHERE instance_visits.realm = excluded.realm
                  AND instance_visits.character_guid = excluded.character_guid
                  AND instance_visits.map_id = excluded.map_id
            """, (visit_id, self.realm, str(character_guid), record["map_id"], now, now, payload))
            if changed.rowcount != 1:
                raise ValueError("Instance visit belongs to a different map, realm, or character.")

    @staticmethod
    def _decode(row):
        record = json.loads(row["payload"])
        record.setdefault("loot", {"items": [], "money": []}).setdefault("currencies", [])
        return dict(
            record, visit_id=row["visit_id"], map_id=row["map_id"],
            first_recorded_at=row["first_recorded_at"], last_recorded_at=row["last_recorded_at"],
        )

    def recent(self, character_guid, map_id, limit):
        query = "SELECT * FROM instance_visits WHERE realm = ? AND character_guid = ?"
        params = [self.realm, str(character_guid)]
        if map_id is not None:
            query += " AND map_id = ?"
            params.append(map_id)
        rows = self.db.execute(
            query + " ORDER BY last_recorded_at DESC, rowid DESC LIMIT ?", (*params, limit),
        )
        visits = []
        for row in rows:
            visit = self._decode(row)
            currency_totals = Counter()
            for credit in visit["loot"]["currencies"]:
                currency_totals[credit["currency_id"]] += credit["received_count"]
            visits.append(dict(
                {field: visit[field] for field in SUMMARY_FIELDS},
                defeat_count=len(visit["defeats"]), settled=visit["settlement"] is not None,
                looted_item_stacks=len(visit["loot"]["items"]),
                looted_copper=sum(row["received_copper"] for row in visit["loot"]["money"]),
                looted_currencies=[{"currency_id": currency, "received_count": total}
                                   for currency, total in sorted(currency_totals.items())],
            ))
        return visits

    def visit(self, character_guid, visit_id):
        row = self.db.execute("""
            SELECT * FROM instance_visits WHERE realm = ? AND character_guid = ? AND visit_id = ?
        """, (self.realm, str(character_guid), visit_id)).fetchone()
        return self._decode(row) if row is not None else None


def _list_options(args):
    map_id = None
    limit = None
    for arg in args:
        if arg.startswith("limit=") and limit is None and re.fullmatch(r"[0-9]{1,3}", arg[6:]):
            limit = int(arg[6:])
        elif map_id is None and re.fullmatch(r"[0-9]{1,10}", arg):
            map_id = int(arg)
        else:
            raise ValueError("Usage: instance-history [MAP_ID] [limit=N]")
    if (limit is not None and not 1 <= limit <= 100) or (map_id is not None and map_id > 0xFFFFFFFF):
        raise ValueError("Use a valid map ID and a history limit from 1 to 100.")
    return map_id, limit if limit is not None else 20


def execute(world, verb, args):
    list_view = verb == "instance-history"
    if list_view:
        map_id, limit = _list_options(args)
    elif len(args) != 1 or not re.fullmatch(r"[a-fA-F0-9]{32}", args[0]):
        raise ValueError("Use instance-visit VISIT_ID with an ID from instance-history.")

    event = verb.replace("-", "_")
    journal = world.instance_journal
    if journal is None:
        emit_data(world, event, {"status": "disabled"})
        return

    world.instance_progress.flush_history(world)
    try:
        if list_view:
            result = {"status": "ok", "visits": journal.recent(world.char_guid, map_id, limit)}
        else:
            visit = journal.visit(world.char_guid, args[0].lower())
            result = {"status": "ok" if visit is not None else "visit_not_found", "visit": visit}
    except (sqlite3.Error, ValueError, KeyError, TypeError) as exc:
        result = {"status": "history_unavailable", "message": str(exc)}
    emit_data(world, event, result)
