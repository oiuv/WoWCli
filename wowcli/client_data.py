"""Read selected static tables from the extracted 5.4.8 client data."""

import argparse
import json
import os
from pathlib import Path
import struct


PROJECT_ROOT = Path(__file__).resolve().parents[1]
TABLES = {
    "spell": "Spell.dbc",
    "item": "Item-sparse.db2",
    "pet": "BattlePetSpecies.db2",
    "taxi-node": "TaxiNodes.dbc",
}
SPELL_TIMING_TABLES = {
    "spell-categories": "SpellCategories.dbc",
    "spell-cooldowns": "SpellCooldowns.dbc",
}


def default_data_dir():
    return Path(os.environ.get("WOWCLI_DATA") or os.environ.get("MOP_NAV_DATA") or PROJECT_ROOT / "data")


class ClientTable:
    def __init__(self, data):
        magic, self.count, self.fields, self.record_size, strings_size = struct.unpack_from("<4s4I", data)
        self.data = data
        self.records_begin = 20
        if self.fields == 0 or self.record_size != self.fields * 4:
            raise ValueError("expected a fixed-width 32-bit client data table")
        if magic == b"WDB2":
            _, build, _, first_id, last_id, _, copy_size = struct.unpack_from("<7I", data, 20)
            if build < 12880:
                raise ValueError("unsupported WDB2 header format")
            self.records_begin = 48
            if last_id:
                if last_id < first_id:
                    raise ValueError("invalid WDB2 index range")
                self.records_begin += 6 * (last_id - first_id + 1)
        elif magic == b"WDBC":
            copy_size = 0
        else:
            raise ValueError("expected WDBC or WDB2 header")
        self.strings_begin = self.records_begin + self.count * self.record_size
        self.strings_end = self.strings_begin + strings_size
        if self.strings_end + copy_size != len(data) or copy_size % 8:
            raise ValueError("inconsistent client table size")
        self.records = {
            struct.unpack_from("<I", data, offset)[0]: offset
            for offset in range(self.records_begin, self.strings_begin, self.record_size)
        }
        for offset in range(self.strings_end, len(data), 8):
            clone, source = struct.unpack_from("<2I", data, offset)
            if source in self.records:
                self.records[clone] = self.records[source]

    def number(self, row, column):
        return struct.unpack_from("<I", self.data, row + column * 4)[0]

    def float(self, row, column):
        return struct.unpack_from("<f", self.data, row + column * 4)[0]

    def text(self, row, column):
        start = self.strings_begin + self.number(row, column)
        if start >= self.strings_end:
            raise ValueError("string offset is outside the client table")
        end = self.data.index(b"\x00", start, self.strings_end)
        return self.data[start:end].decode("utf-8", errors="replace")


class ClientCatalog:
    def __init__(self, directory=None, locale=None):
        self.directory = Path(directory) if directory is not None else default_data_dir()
        self.locale = locale
        self.tables = {}

    def _table(self, kind):
        if kind not in self.tables:
            name = TABLES.get(kind) or SPELL_TIMING_TABLES[kind]
            base = self.directory / "dbc"
            candidates = [base / self.locale / name] if self.locale else []
            candidates.extend((base / name, base / "enUS" / name))
            path = next((path for path in candidates if path.is_file()), None)
            if path is None:
                raise FileNotFoundError(f"{name} not found under {base}")
            self.tables[kind] = (ClientTable(path.read_bytes()), path.relative_to(self.directory).as_posix())
        return self.tables[kind]

    def spell_global_recovery(self, spell_id):
        spell, _ = self._table("spell")
        row = spell.records.get(spell_id)
        if row is None:
            return None
        cooldowns_id = spell.number(row, 15)
        if not cooldowns_id:
            return None
        cooldowns, _ = self._table("spell-cooldowns")
        cooldown_row = cooldowns.records.get(cooldowns_id)
        if cooldown_row is None:
            return None
        duration = cooldowns.number(cooldown_row, 5)
        if not duration:
            return None
        categories_id = spell.number(row, 13)
        if not categories_id:
            return 0, duration
        categories, _ = self._table("spell-categories")
        category_row = categories.records.get(categories_id)
        if category_row is None:
            return None
        return categories.number(category_row, 8), duration

    def lookup(self, kind, record_id):
        table, source = self._table(kind)
        row = table.records.get(record_id)
        if row is None:
            return None
        result = {"kind": kind, "id": record_id, "source": source}
        if kind == "spell":
            result.update(name=table.text(row, 1), description=table.text(row, 3))
        elif kind == "item":
            result.update(name=table.text(row, 100), quality=table.number(row, 1),
                          item_level=table.number(row, 13), required_level=table.number(row, 14))
        elif kind == "taxi-node":
            result.update(name=table.text(row, 5), map=table.number(row, 1),
                          position=[table.float(row, column) for column in (2, 3, 4)])
        else:
            result.update(creature_entry=table.number(row, 1), summon_spell=table.number(row, 3),
                          family=table.number(row, 4), description=table.text(row, 7),
                          flavor=table.text(row, 8))
            if result["summon_spell"]:
                try:
                    spell = self.lookup("spell", result["summon_spell"])
                except FileNotFoundError:
                    spell = None
                if spell:
                    result["summon_spell_name"] = spell["name"]
        return result


def run_data(args):
    parser = argparse.ArgumentParser(prog="python -m wowcli data", description="Inspect extracted client tables")
    commands = parser.add_subparsers(dest="operation", required=True)
    lookup = commands.add_parser("lookup", help="look up a static record by ID")
    lookup.add_argument("kind", choices=TABLES)
    lookup.add_argument("id", type=int)
    lookup.add_argument("--data", type=Path, help="data directory containing dbc/")
    lookup.add_argument("--locale", help="prefer an available locale subdirectory")
    options = parser.parse_args(args)
    try:
        result = ClientCatalog(options.data, options.locale).lookup(options.kind, options.id)
    except (OSError, ValueError, struct.error) as exc:
        parser.exit(1, f"{exc}\n")
    if result is None:
        parser.exit(1, f"{options.kind} {options.id} not found\n")
    print(json.dumps(result, ensure_ascii=True))
    return 0
