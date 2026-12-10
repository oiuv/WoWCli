"""Export raid bonus-roll offers from a build 18414 realm snapshot."""

from collections import defaultdict
import json

from wowcli.world_dump import iter_insert_rows, read_world_dump


BUILD = 18414
FILENAME = "bonus-rolls.json"
SOURCE_KINDS = {"LOOT_SOURCE_CREATURE": "unit", "LOOT_SOURCE_GO": "go"}


def _validate(row):
    if not isinstance(row, (list, tuple)) or len(row) != 5:
        raise ValueError("Invalid bonus-roll template row.")
    entry, aura, currency, kind, name = row
    if (any(type(value) is not int or value <= 0 for value in (entry, aura, currency))
            or kind not in ("unit", "go") or not isinstance(name, str)):
        raise ValueError("Invalid bonus-roll template fields.")
    return entry, aura, currency, kind, name


def export_templates(lines):
    templates = set()
    for _, fields in iter_insert_rows(lines, {b"bonus_loot_template"}):
        if len(fields) != 7 or fields[5] not in SOURCE_KINDS:
            raise ValueError("Invalid bonus_loot_template row in the world dump.")
        entry, aura, currency, _, _, source, name = fields
        templates.add(_validate((int(entry), int(aura), int(currency), SOURCE_KINDS[source], name)))
    if not templates:
        raise ValueError("No bonus-roll templates found in the world dump.")
    return {"build": BUILD, "templates": sorted(templates)}


def read_dump(path):
    return read_world_dump(path, export_templates)


def load_templates(directory):
    try:
        raw = json.loads((directory / FILENAME).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if not isinstance(raw, dict) or raw.get("build") != BUILD or not isinstance(raw.get("templates"), list):
        raise ValueError(f"Expected build {BUILD} bonus-roll templates in {FILENAME}.")
    by_aura = defaultdict(list)
    for row in raw["templates"]:
        entry, aura, currency, kind, name = _validate(row)
        by_aura[aura].append({"source_entry": entry, "currency_id": currency, "source_kind": kind, "name": name})
    return dict(by_aura)
