"""Character selection, name suggestions and in-session roster changes."""

import struct

from wowcli import character_appearance
from wowcli.session import emit_data, logout_result


COMMANDS = {"characters", "character-switch", "create"}
CMSG_CHAR_CREATE = 0x0F1D
SMSG_CHAR_CREATE = 0x1CAA
CMSG_RANDOMIZE_CHAR_NAME = 0x0B1C
SMSG_RANDOMIZE_CHAR_NAME = 0x169F
# Build 18414 NameGen.dbc has rows for neutral Pandaren, not faction variants.
CREATION_RACES = (*range(1, 12), 22, 24)
COUNTER_MASK = 0xFFFFFFFFFFFF
# Player::BuildEnumData exposes separate character and customization flags.
ENTRY_FLAGS = {0x00000004: "transfer", 0x00004000: "rename_required", 0x01000000: "locked"}
CUSTOMIZATION_FLAGS = {0x01: "customization_required", 0x10000: "faction_change_required",
                       0x100000: "race_change_required"}


# SharedDefines.h ResponseCodes (the SMSG_CHAR_CREATE result byte)
CHAR_CREATE_CODES = {
    46: "CHAR_CREATE_IN_PROGRESS", 47: "CHAR_CREATE_SUCCESS", 48: "CHAR_CREATE_ERROR", 49: "CHAR_CREATE_FAILED",
    50: "CHAR_CREATE_NAME_IN_USE", 51: "CHAR_CREATE_DISABLED", 52: "CHAR_CREATE_PVP_TEAMS_VIOLATION",
    53: "CHAR_CREATE_SERVER_LIMIT", 54: "CHAR_CREATE_ACCOUNT_LIMIT", 55: "CHAR_CREATE_SERVER_QUEUE",
    56: "CHAR_CREATE_ONLY_EXISTING", 57: "CHAR_CREATE_EXPANSION", 58: "CHAR_CREATE_EXPANSION_CLASS",
    59: "CHAR_CREATE_LEVEL_REQUIREMENT", 60: "CHAR_CREATE_UNIQUE_CLASS_LIMIT", 61: "CHAR_CREATE_CHARACTER_IN_GUILD",
    62: "CHAR_CREATE_RESTRICTED_RACECLASS", 63: "CHAR_CREATE_CHARACTER_CHOOSE_RACE",
    64: "CHAR_CREATE_CHARACTER_ARENA_LEADER", 65: "CHAR_CREATE_CHARACTER_DELETE_MAIL",
    66: "CHAR_CREATE_CHARACTER_SWAP_FACTION", 67: "CHAR_CREATE_CHARACTER_RACE_ONLY",
    68: "CHAR_CREATE_CHARACTER_GOLD_LIMIT", 69: "CHAR_CREATE_FORCE_LOGIN", 70: "CHAR_CREATE_TRIAL",
    92: "CHAR_NAME_SUCCESS", 93: "CHAR_NAME_FAILURE", 94: "CHAR_NAME_NO_NAME", 95: "CHAR_NAME_TOO_SHORT",
    96: "CHAR_NAME_TOO_LONG", 97: "CHAR_NAME_INVALID_CHARACTER", 98: "CHAR_NAME_MIXED_LANGUAGES",
    99: "CHAR_NAME_PROFANE", 100: "CHAR_NAME_RESERVED", 101: "CHAR_NAME_INVALID_APOSTROPHE",
    102: "CHAR_NAME_MULTIPLE_APOSTROPHES", 103: "CHAR_NAME_THREE_CONSECUTIVE", 104: "CHAR_NAME_INVALID_SPACE",
    105: "CHAR_NAME_CONSECUTIVE_SPACES", 106: "CHAR_NAME_RUSSIAN_CONSECUTIVE_SILENT_CHARACTERS",
    107: "CHAR_NAME_RUSSIAN_SILENT_CHARACTER_AT_BEGINNING_OR_END", 108: "CHAR_NAME_DECLENSION_DOESNT_MATCH_BASE_NAME",
}


def validate_name(name):
    if not name or not name.isprintable() or any(ch.isspace() for ch in name):
        raise ValueError("supply a character name without spaces or control characters")
    if len(name.encode("utf-8")) > 63:
        raise ValueError("character names cannot exceed 63 UTF-8 bytes on the wire")


def validate_creation(name, race, klass, gender):
    validate_name(name)
    if race not in CREATION_RACES:
        raise ValueError("creation race must be 1-11, 22 or 24 (neutral Pandaren)")
    if not 1 <= klass <= 11:
        raise ValueError("class ID must be in 1-11")
    if gender not in (0, 1):
        raise ValueError("gender must be 0 (male) or 1 (female)")


def receive_creation(world, body):
    code = body[0] if len(body) == 1 else 0xFF
    world.char_create_result = code
    world.emit("char_create", result=code, name=CHAR_CREATE_CODES.get(code, "unknown"))


def _request_creation(world, result):
    world.char_create_result = None
    world.char_create(result["name"], result["race"], result["class"], result["gender"],
                      **result["appearance_requested"])
    result["status"] = "unconfirmed"
    world.pump(30, stop_on=(SMSG_CHAR_CREATE,))
    code = world.char_create_result
    result["code"] = code
    result["reason"] = CHAR_CREATE_CODES.get(code, "NO_REPLY" if code is None else "unknown")
    if code == 47:
        result["status"] = "created"
        try:
            roster = world.char_enum(timeout=8)
        except (TimeoutError, ValueError):
            result["roster"] = "unconfirmed"
        else:
            chosen = select(roster, result["name"])
            result["roster"] = "listed" if chosen else "not_listed"
            if chosen:
                result["character"] = describe(chosen, None)
                if chosen.get("appearance") is not None:
                    result["appearance_confirmed"] = chosen["appearance"] == result["appearance_requested"]
    elif code in CHAR_CREATE_CODES and code != 46:
        result["status"] = "rejected"


def create(world, name, race, klass, gender=0, *, appearance=None):
    """Create only at character selection. Restore the previous character after a definitive reply."""
    validate_creation(name, race, klass, gender)
    previous = world.char_guid
    result = {"name": name, "race": race, "class": klass, "gender": gender, "status": "not_sent",
              "code": None, "reason": None, "character": None, "appearance_confirmed": None}
    try:
        result["appearance_requested"] = (character_appearance.resolve(world.client_catalog, race, gender, klass,
                                                                       appearance)
                                          if appearance else character_appearance.DEFAULT.copy())
    except ValueError as exc:
        reason = ("appearance_data_unavailable" if isinstance(exc, character_appearance.AppearanceDataUnavailable)
                  else "invalid_appearance")
        result.update(reason=reason, appearance_requested=appearance, error=str(exc))
        emit_data(world, "character_create_result", result)
        return result
    if previous is not None:
        result["previous_guid"] = str(previous)
        leave = logout_result(world)
        if not leave["confirmed"] or world.char_guid is not None:
            result.update(reason="logout_" + leave["status"] if not leave["confirmed"] else "still_in_world",
                          logout=leave)
            emit_data(world, "character_create_result", result)
            return result

    try:
        roster = world.char_enum()
        if previous is not None:
            original = select(roster, str(previous))
            if original is None or not can_enter(original):
                raise ConnectionError("the previous character is unavailable")
        _request_creation(world, result)
        if previous is not None:
            if result["status"] == "unconfirmed":
                raise ConnectionError("creation not confirmed. Check the roster before retrying")
            _enter(world, original)
            result["previous_restored"] = True
    except (OSError, ValueError, RuntimeError, struct.error) as exc:
        if previous is not None:
            result["previous_restored"] = False
        emit_data(world, "character_create_result", dict(result, error=str(exc)))
        world.s.close()
        raise ConnectionError(str(exc)) from exc
    emit_data(world, "character_create_result", result)
    return result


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


def entry_restrictions(row):
    reasons = [reason for mask, reason in ENTRY_FLAGS.items() if row["flags"] & mask]
    custom = row["customization_flags"]
    for mask, reason in CUSTOMIZATION_FLAGS.items():
        if custom & mask:
            reasons.append(reason)
            custom &= ~mask
    if custom:
        reasons.append("unknown_customization")
    return reasons


def can_enter(row):
    return not entry_restrictions(row)


def select(roster, query):
    if query.isdecimal():
        digits = query.lstrip("0") or "0"
        if len(digits) > 20:
            return None
        identifier = int(digits)
        return next((row for row in roster
                     if identifier in (row["guid"], row["guid"] & COUNTER_MASK)), None)
    return next((row for row in roster if row["name"].casefold() == query.casefold()), None)


def describe(row, active):
    guid = row["guid"]
    restrictions = entry_restrictions(row)
    return {"guid": str(guid), "counter": guid & COUNTER_MASK, "name": row["name"],
            "level": row["level"], "race": row["race"], "class": row["class"],
            "gender": row.get("gender"), "map": row["map"],
            "zone": row["zone"], "slot": row["slot"], "active": guid == active,
            "can_enter": not restrictions, "entry_restrictions": restrictions, "appearance": row.get("appearance")}


def choose_login(world, roster, query):
    """Resolve against the current realm roster before sending any player login."""
    if query in ("auto", "0"):
        selected = roster[0] if roster else None
    elif query == "first-ready":
        selected = next((row for row in roster if can_enter(row)), None)
    else:
        selected = select(roster, query)
    if not roster:
        status = "empty"
    elif selected is None:
        status = "unavailable" if query == "first-ready" else "not_found"
    else:
        status = "selected" if can_enter(selected) else "unavailable"
    result = {"status": status, "query": query, "character": describe(selected, None) if selected else None}
    emit_data(world, "character_selection", result)
    if status == "empty":
        raise ValueError("the roster is empty. Use --cmd create to create a character")
    if status == "not_found":
        raise ValueError("character not found on this account. Use --cmd characters to list the roster")
    if status == "unavailable":
        reasons = ", ".join(entry_restrictions(selected)) if selected else "no eligible character"
        raise ValueError(f"character unavailable ({reasons}). Check --cmd characters")
    return selected


def _enter(world, target):
    world.bind_character(target)
    if not world.player_login(target["guid"]):
        raise ConnectionError("the realm did not confirm entry for the selected character")
    if not world.play._wait(lambda: world.play.me() is not None and world.play.me().kind == "player", 12):
        raise ConnectionError("the selected character's world state did not arrive")


def switch(world, chosen, *, refresh=False):
    previous = world.char_guid
    requested = chosen["guid"]
    result = {"requested_guid": str(requested), "previous_guid": str(previous) if previous else None}
    if requested == previous and not refresh:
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
        _enter(world, target)
    except (OSError, ValueError, RuntimeError, struct.error) as exc:
        emit_data(world, "character_switch_result", dict(result, status="unconfirmed", error=str(exc)))
        world.s.close()
        raise ConnectionError(str(exc)) from exc
    return dict(result, status=status, character=describe(target, world.char_guid))


def execute(world, verb, args):
    if verb == "create":
        if len(args) < 3:
            raise ValueError("usage: create NAME RACE CLASS [GENDER] [FIELD=ID ...]")
        end = 4 if len(args) > 3 and "=" not in args[3] else 3
        appearance = character_appearance.parse(args[end:])
        create(world, args[0], *map(int, args[1:end]), appearance=appearance)
        return
    if verb == "characters":
        if args == ["refresh"]:
            current = select(world.characters, str(world.char_guid))
            if current is None:
                raise ValueError("no active character to restore after refresh")
            refreshed = switch(world, current, refresh=True)
            if refreshed["status"] != "switched":
                raise ValueError("could not refresh the roster: " + refreshed["status"])
        elif args:
            raise ValueError("usage: characters [refresh]")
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
