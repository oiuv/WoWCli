"""Export build 18414 encounter credit definitions from an offline world dump."""

from collections import defaultdict
from dataclasses import dataclass
import json

from wowcli.world_dump import iter_insert_rows, read_world_dump


BUILD = 18414
FILENAME = "instance-encounters.json"
KILL_CREATURE, CAST_SPELL = 0, 1


@dataclass(frozen=True)
class EncounterCredits:
    kills: dict
    spells: dict
    scripted_finals: dict


DIFFICULTIES = {
    name: value for value, name in enumerate((
        "", "DUNGEON_NORMAL", "DUNGEON_HEROIC", "RAID_10MAN_NORMAL", "RAID_25MAN_NORMAL",
        "RAID_10MAN_HEROIC", "RAID_25MAN_HEROIC", "RAID_25MAN_LFR", "DUNGEON_CHALLENGE",
        "RAID_40MAN", "UNUSED", "SCENARIO_HEROIC", "SCENARIO_NORMAL", "UNUSED2", "RAID_1025MAN_FLEX",
    ))
}


def _difficulty(field):
    field = field.strip().upper()
    if field.isdecimal() and int(field) in DIFFICULTIES.values():
        return int(field)
    if field in DIFFICULTIES:
        return DIFFICULTIES[field]
    raise ValueError(f"Unknown 18414 encounter difficulty {field!r}.")


def _row(data):
    if (
        not isinstance(data, (list, tuple)) or len(data) != 5
        or any(type(value) is not int for value in data)
    ):
        raise ValueError("Invalid instance encounter credit row.")
    encounter_id, difficulty_id, credit_type, credit_id, final_for = data
    if (
        encounter_id <= 0 or difficulty_id not in DIFFICULTIES.values()
        or credit_type not in (KILL_CREATURE, CAST_SPELL) or credit_id <= 0 or final_for < 0
    ):
        raise ValueError("Invalid instance encounter credit fields.")
    return tuple(data)


def export_credits(lines):
    credits = set()
    for _, fields in iter_insert_rows(lines, {b"instance_encounters"}):
        if len(fields) != 6:
            raise ValueError("Expected six-column instance_encounters rows.")
        encounter, mode, credit_type, credit_id, final_for, _ = fields
        credits.add(_row((int(encounter), _difficulty(mode), int(credit_type), int(credit_id), int(final_for))))
    if not credits:
        raise ValueError("No instance encounter credit definitions found in the world dump.")
    return {"build": BUILD, "credits": sorted(credits)}


def read_dump(path):
    return read_world_dump(path, export_credits)


def load_credit_index(directory):
    path = directory / FILENAME
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if not isinstance(data, dict) or data.get("build") != BUILD or not isinstance(data.get("credits"), list):
        raise ValueError(f"Expected build {BUILD} encounter credit data in {FILENAME}.")
    kills, spells, scripted_finals = defaultdict(list), defaultdict(list), defaultdict(list)
    for row in data["credits"]:
        encounter_id, difficulty, credit_type, credit_id, final_for = _row(row)
        credit = (encounter_id, difficulty, final_for)
        if credit_type == KILL_CREATURE:
            kills[credit_id].append(credit)
        else:
            spells[credit_id].append(credit)
            if final_for:
                scripted_finals[final_for].append(credit)
    return EncounterCredits(dict(kills), dict(spells), dict(scripted_finals))
