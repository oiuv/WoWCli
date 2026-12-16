"""Delete a character from the current account's 18414 selection screen."""

from wowcli import characters
from wowcli.packet import packed_guid
from wowcli.session import emit_data, logout_result


CMSG_CHAR_DELETE = 0x04E2
SMSG_CHAR_DELETE = 0x0C9F
REPLY_TIMEOUT = 15
ROSTER_TIMEOUT = 8
BATCH_TIMEOUT = 130
USAGE = "usage: character-delete NAME_OR_GUID [confirm=EXACT_NAME]"
CODES = {
    71: "CHAR_DELETE_IN_PROGRESS",
    72: "CHAR_DELETE_SUCCESS",
    73: "CHAR_DELETE_FAILED",
    74: "CHAR_DELETE_FAILED_LOCKED_FOR_TRANSFER",
    75: "CHAR_DELETE_FAILED_GUILD_LEADER",
    76: "CHAR_DELETE_FAILED_ARENA_CAPTAIN",
    77: "CHAR_DELETE_FAILED_HAS_HEIRLOOM_OR_MAIL",
}


def validate(query, confirm):
    if not query or query.casefold() in ("auto", "first-ready") or query.strip("0") == "":
        raise ValueError("character-delete requires an explicit character name or GUID")
    if confirm is not None:
        characters.validate_name(confirm)


def _request(world, target, result):
    guid = target["guid"]
    body = packed_guid(guid, (1, 3, 2, 7, 4, 6, 0, 5), (7, 1, 6, 0, 3, 4, 2, 5))
    result.update(status="unconfirmed", reason="no_reply", request_sent=None)
    world.send_packet(CMSG_CHAR_DELETE, body)
    result["request_sent"] = True
    reply = world.character_reply(SMSG_CHAR_DELETE, REPLY_TIMEOUT)
    if reply is not None:
        if len(reply) == 1:
            code = reply[0]
            result.update(code=code, reason=CODES.get(code, "unknown_reply"))
            if code in CODES and code >= 73:
                result["status"] = "rejected"
                return
        else:
            result["reason"] = "invalid_reply"

    try:
        roster = world.char_enum(timeout=ROSTER_TIMEOUT)
    except (TimeoutError, ValueError):
        return
    if characters.select(roster, str(guid)) is None:
        result.update(status="deleted", roster="absent")
    else:
        result["roster"] = "listed"


def _delete(world, query, confirm, result):
    previous = world.char_guid
    roster = world.characters if previous is not None else world.char_enum(timeout=ROSTER_TIMEOUT)
    target = characters.select(roster, query)
    if target is None:
        result["reason"] = "not_found"
        return
    result["character"] = characters.describe(target, previous)
    if confirm is None:
        result.update(status="preview", reason="confirmation_required")
        return
    if confirm != target["name"]:
        result["reason"] = "name_mismatch"
        return
    if previous is None:
        _request(world, target, result)
        return
    if target["guid"] == previous:
        result["reason"] = "active_character"
        return

    leave = logout_result(world)
    if not leave["confirmed"] or world.char_guid is not None:
        result.update(reason="logout_" + leave["status"] if not leave["confirmed"] else "still_in_world",
                      logout=leave)
        return

    result["previous_restored"] = False
    fresh = world.char_enum(timeout=ROSTER_TIMEOUT)
    original = characters.select(fresh, str(previous))
    if original is None or not characters.can_enter(original):
        raise ConnectionError("the previous character is unavailable")
    current = characters.select(fresh, str(target["guid"]))
    if current is None or current["name"] != confirm:
        result["reason"] = "target_changed"
    else:
        _request(world, current, result)
    characters.enter(world, original)
    result["previous_restored"] = True


def run(world, query, confirm=None):
    validate(query, confirm)
    result = {"status": "not_sent", "character": None, "request_sent": False, "code": None,
              "roster": "unconfirmed"}
    previous = world.char_guid
    try:
        _delete(world, query, confirm, result)
    except (OSError, ValueError, RuntimeError) as exc:
        result.update(error=str(exc), reason=result.get("reason", "selection_unconfirmed"))
        if previous is not None and result.get("previous_restored") is False:
            emit_data(world, "character_delete_result", result)
            world.s.close()
            raise ConnectionError(str(exc)) from exc
    emit_data(world, "character_delete_result", result)
    return {"preview": 0, "deleted": 0, "not_sent": 1, "rejected": 1, "unconfirmed": 2}[result["status"]]


def execute(world, args):
    if len(args) not in (1, 2) or (len(args) == 2 and not args[1].startswith("confirm=")):
        raise ValueError(USAGE)
    run(world, args[0], args[1].split("=", 1)[1] if len(args) == 2 else None)
