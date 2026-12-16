"""Join the realm's advertised race and class lists with local build 18414 creation data."""

import struct

from wowcli import character_appearance
from wowcli.characters import CREATION_RACES
from wowcli.factions import FACTION_BY_RACE
from wowcli.packet import ByteReader
from wowcli.session import emit_data


def parse_auth(body):
    """Read the optional lists from SendAuthResponse without changing the login decision."""
    try:
        reader = ByteReader(body)
        if not reader.read_bit():
            return None
        count = reader.read_bits(21)
        if count > 1:  # This realm sends at most the local realm.
            return None
        names = []
        for _ in range(count):
            names.append(reader.read_bits(8) + reader.read_bits(8))
            reader.read_bit()
        classes = reader.read_bits(23)
        if reader.read_bits(21) or reader.read_bits(4):
            return None
        races = reader.read_bits(23)
        if reader.read_bit() or not 0 < classes <= 255 or not 0 < races <= 255:
            return None
        if reader.read_bit():
            reader.read_bit()
            reader.skip(4)
        for length in names:
            reader.skip(4 + length)

        def requirements(total):
            entries = {}
            for _ in range(total):
                expansion = reader.read_u8()
                identifier = reader.read_u8()
                if not identifier or identifier in entries:
                    raise ValueError("invalid advertised ID")
                entries[identifier] = expansion
            return entries

        race_levels = requirements(races)
        class_levels = requirements(classes)
        reader.skip(4)
        expansion = reader.read_u8()
        reader.skip(8)
        server_expansion = reader.read_u8()
        reader.skip(12)
        if reader.read_u8() != 12 or reader.remaining():  # AUTH_OK
            return None
        return {"races": race_levels, "classes": class_levels,
                "active_expansion": expansion, "server_expansion": server_expansion}
    except (IndexError, ValueError):
        return None


def validate(race, klass, gender=None):
    if race and race not in CREATION_RACES:
        raise ValueError("creation race must be 1-11, 22 or 24 (neutral Pandaren)")
    if klass and not 1 <= klass <= 11:
        raise ValueError("class ID must be in 1-11")
    if gender is not None and (not race or gender not in (0, 1)):
        raise ValueError("appearance options need a race and gender 0 (male) or 1 (female)")


def describe(world, race=0, klass=0, gender=None):
    validate(race, klass, gender)
    advertised = world.character_availability
    if advertised is None:
        return {"status": "unavailable", "reason": "missing_realm_list", "build": 18414}

    missing, sources = [], {}

    def local(key, filename):
        try:
            records, sources[key] = world.client_catalog.character_data(key)
            return records
        except (OSError, ValueError, struct.error):
            missing.append(filename)
            return None

    race_names = local("races", "ChrRaces.dbc") or {}
    class_names = local("classes", "ChrClasses.dbc") or {}
    pairs = local("pairs", "CharBaseInfo.dbc")
    race_ids = sorted(r for r in advertised["races"] if r in CREATION_RACES and (not race or r == race))
    class_ids = sorted(c for c in advertised["classes"] if 1 <= c <= 11 and (not klass or c == klass))
    if pairs is not None:
        pairs = {(r, c) for r, c in pairs if r in race_ids and c in class_ids}
        race_ids = sorted({r for r, _ in pairs})
        class_ids = sorted({c for _, c in pairs})

    def entry(kind, identifier, names):
        required = advertised[kind][identifier]
        return {"id": identifier, "name": names.get(identifier), "required_expansion": required,
                "meets_expansion": required <= advertised["active_expansion"]}

    races = []
    for identifier in race_ids:
        row = entry("races", identifier, race_names)
        row["faction"] = FACTION_BY_RACE.get(identifier, "neutral")
        row["class_ids"] = sorted(c for r, c in pairs if r == identifier) if pairs is not None else None
        races.append(row)
    classes = [entry("classes", identifier, class_names) for identifier in class_ids]
    result = {"status": "partial" if missing else "ok", "build": 18414, "source": "SMSG_AUTH_RESPONSE",
              "active_expansion": advertised["active_expansion"], "server_expansion": advertised["server_expansion"],
              "client_sources": sources, "missing_tables": missing, "races": races, "classes": classes,
              "combination_count": len(pairs) if pairs is not None else None}
    if gender is not None:
        appearance = {"race": race, "gender": gender, "class": klass or None}
        try:
            appearance.update(character_appearance.options(world.client_catalog, race, gender, klass), status="ok")
        except character_appearance.AppearanceDataUnavailable as exc:
            appearance.update(status="unavailable", error=str(exc))
            result["status"] = "partial"
        result["appearance"] = appearance
    return result


def run(world, race=0, klass=0, gender=None):
    result = describe(world, race, klass, gender)
    emit_data(world, "character_options", result)
    return int(result["status"] == "unavailable")


def execute(world, args):
    filters = {}
    for token in args:
        key, _, value = token.partition("=")
        if (key not in ("race", "class", "gender") or key in filters or not value.isdecimal()
                or len(value) > 3 or (key != "gender" and not int(value))):
            raise ValueError("usage: character-options [race=ID] [class=ID] [gender=0|1]")
        filters[key] = int(value)
    run(world, filters.get("race", 0), filters.get("class", 0), filters.get("gender"))
