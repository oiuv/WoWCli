"""Share a small SQLite storage format for named local gameplay presets."""

import json
from pathlib import Path
import sqlite3


def open_file(path, application_id, table):
    db = sqlite3.connect(Path(path).expanduser(), timeout=1.0)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            app_id = db.execute("PRAGMA application_id").fetchone()[0]
            if app_id != application_id:
                existing = db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone()
                if app_id or existing:
                    raise ValueError("expected the matching WoWCli presets database or an empty file")
                db.execute(f"""CREATE TABLE {table} (
                    character TEXT NOT NULL, key TEXT NOT NULL, name TEXT NOT NULL, slots TEXT NOT NULL,
                    PRIMARY KEY (character, key)
                )""")
                db.execute(f"PRAGMA application_id = {application_id}")
    except (sqlite3.Error, ValueError):
        db.close()
        raise
    return db


def access(db, table, character, action, name, slots=None, replace=False):
    if action == "list":
        return {"status": "ok", "profiles": [
            {"name": name, "slots": json.loads(slots)} for name, slots in db.execute(
                f"SELECT name, slots FROM {table} WHERE character=? ORDER BY key", (character,))
        ]}
    key = name.casefold()
    with db:
        if action == "save":
            query = f"INSERT INTO {table} VALUES (?, ?, ?, ?)"
            query += (" ON CONFLICT(character, key) DO UPDATE SET name=excluded.name, slots=excluded.slots"
                      if replace else " ON CONFLICT DO NOTHING")
            saved = db.execute(query, (character, key, name, json.dumps(slots))).rowcount
            return {"status": "saved" if saved else "already_exists", "name": name, "slots": slots}
        if action == "delete":
            deleted = db.execute(f"DELETE FROM {table} WHERE character=? AND key=?",
                                 (character, key)).rowcount
            return {"status": "deleted" if deleted else "not_found", "name": name}
        row = db.execute(f"SELECT name, slots FROM {table} WHERE character=? AND key=?",
                         (character, key)).fetchone()
    return {"status": "ok", "name": row[0], "slots": json.loads(row[1])} if row else {
        "status": "not_found", "name": name}
