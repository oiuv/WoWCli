"""Character selection, name suggestions and in-session roster changes."""

import struct

from wowcli.session import emit_data


COMMANDS = {"characters", "character-switch"}
CMSG_RANDOMIZE_CHAR_NAME = 0x0B1C
SMSG_RANDOMIZE_CHAR_NAME = 0x169F
# Build 18414 NameGen.dbc has rows for neutral Pandaren, not faction variants.
CREATION_RACES = (*range(1, 12), 22, 24)
COUNTER_MASK = 0xFFFFFFFFFFFF
LOGIN_RESTRICTED = 0x00000004 | 0x00004000 | 0x01000000  # Transfer, pending rename, billing lock.


def validate_name_request(race, gender):
    if race not in CREATION_RACES:
        raise ValueError("--cmd character-name needs --create-race 1-11, 22 or 24 (neutral Pandaren)")
    if gender not in (0, 1):
        raise ValueError("--create-gender must be 0 (male) or 1 (female)")


def _name_result(body):
    if body is None:
        return "unconfirmed", None
    # HandleRandomizeCharNameOpcode writes success, a 6-bit UTF-8 byte count, then padding.
    if not body or len(body) != 1 + ((body[0] >> 1) & 0x3F):
        return "invalid_reply", None
    if not body[0] & 0x80 or len(body) == 1:
        return "unavailable", None
    try:
        return "suggested", body[1:].decode("utf-8")
    except UnicodeDecodeError:
        return "invalid_reply", None


def suggest_name(world, race, gender):
    validate_name_request(race, gender)
    world.send_packet(CMSG_RANDOMIZE_CHAR_NAME, bytes((gender, race)))
    status, name = _name_result(world.character_reply(SMSG_RANDOMIZE_CHAR_NAME, 10))
    emit_data(world, "character_name", {"status": status, "race": race, "gender": gender, "name": name})
    return {"suggested": 0, "unavailable": 1}.get(status, 2)


def can_enter(row):
    return not bool(row["flags"] & LOGIN_RESTRICTED or row["customization_flags"])


def select(roster, query):
    if query.isdecimal():
        identifier = int(query)
        return next((row for row in roster
                     if identifier in (row["guid"], row["guid"] & COUNTER_MASK)), None)
    return next((row for row in roster if row["name"].casefold() == query.casefold()), None)


def describe(row, active):
    guid = row["guid"]
    return {"guid": str(guid), "counter": guid & COUNTER_MASK, "name": row["name"],
            "level": row["level"], "race": row["race"], "class": row["class"], "map": row["map"],
            "zone": row["zone"], "slot": row["slot"], "active": guid == active,
            "can_enter": can_enter(row)}


def switch(world, chosen):
    previous = world.char_guid
    requested = chosen["guid"]
    result = {"requested_guid": str(requested), "previous_guid": str(previous) if previous else None}
    if requested == previous:
        return dict(result, status="already_active", character=describe(chosen, previous))
    if previous is not None and not world.logout():
        return dict(result, status="logout_unconfirmed")

    try:
        fresh = world.char_enum()
        target = select(fresh, str(requested))
        status = "switched"
        if target is None or not can_enter(target):
            target = select(fresh, str(previous)) if previous is not None else None
            status = "previous_restored"
        if target is None or not can_enter(target):
            return dict(result, status="character_unavailable")
        world.bind_character(target)
        if not world.player_login(target["guid"]):
            raise ConnectionError("the realm did not confirm entry for the selected character")
        if not world.play._wait(lambda: world.play.me() is not None and world.play.me().kind == "player", 12):
            raise ConnectionError("the selected character's world state did not arrive")
    except (OSError, ValueError, RuntimeError, struct.error) as exc:
        emit_data(world, "character_switch_result", dict(result, status="unconfirmed", error=str(exc)))
        world.s.close()
        raise ConnectionError(str(exc)) from exc
    return dict(result, status=status, character=describe(target, world.char_guid))


def execute(world, verb, args):
    if verb == "characters":
        if args:
            raise ValueError("characters does not take arguments")
        active = world.char_guid
        emit_data(world, "characters", {"characters": [describe(row, active) for row in world.characters]})
        return
    if len(args) != 1:
        raise ValueError("usage: character-switch NAME_OR_GUID")
    chosen = select(world.characters, args[0])
    if chosen is None:
        raise ValueError("character not found on this account; use characters to list the roster")
    if not can_enter(chosen):
        raise ValueError("the realm lists this character as requiring attention before login")
    emit_data(world, "character_switch_result", switch(world, chosen))
