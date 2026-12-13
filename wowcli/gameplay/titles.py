"""Character title ownership, selection and earned/lost notices."""

from collections import deque
import struct

from wowcli.session import emit_data, recent_events


SET, EARNED, LOST = 0x03C7, 0x068E, 0x12BF
# The update field has ten words, but Player saves four uint64s and
# HandleSetTitleOpcode treats every index outside 1..255 as a clear.
WORDS, MAX_INDEX = 10, 256
USAGE = "usage: title-set TITLE_ID|NAME|index=N|none"


def _catalog(world):
    try:
        return world.client_catalog.titles_by_index
    except (OSError, ValueError, struct.error, IndexError):
        return {}


def _row(world, index, record, female):
    pattern = None
    if record:
        pattern = (record["female"] if female else record["male"]) or record["male"] or record["female"]
    return {"index": index, "id": record["id"] if record else None,
            "name": pattern.replace("%s", "").strip(" ,") if pattern else None,
            "display": pattern.replace("%s", world.char_name) if pattern and world.char_name else None}


def _state(world, fields):
    player = world.play.me()
    if player is None:
        raise ValueError("player state has not arrived yet")
    selected, first, unit_bytes = fields
    catalog = _catalog(world)
    female = (player.u32(unit_bytes) >> 24) == 1

    def row(index):
        return _row(world, index, catalog.get(index), female)

    known = []
    for offset in range(WORDS):
        mask = player.u32(first + offset)
        while mask:
            bit = mask & -mask
            index = offset * 32 + bit.bit_length() - 1
            if index:
                known.append(row(index))
            mask ^= bit
    current = player.u32(selected)
    return {"current": row(current) if current else None, "known": known, "data_available": bool(catalog)}


def _choose(state, query):
    if not query:
        raise ValueError(USAGE)
    if query.casefold() == "none":
        return 0, None
    if query.startswith("index="):
        number = query[6:]
        if not number.isdecimal() or not 0 < int(number) < MAX_INDEX:
            raise ValueError("title index must be between 1 and 255")
        key, value = "index", int(number)
    elif not state["data_available"]:
        return None, "data_unavailable"
    elif query.isdecimal():
        key, value = "id", int(query)
    else:
        key, value = "name", query.casefold()

    def selected(row):
        if key == "name":
            return (row["name"] or "").casefold() == value
        return row[key] == value

    matches = [row["index"] for row in state["known"] if selected(row)]
    if len(matches) != 1:
        return None, "ambiguous" if matches else "not_owned"
    if not 0 < matches[0] < MAX_INDEX:
        return None, "unsupported_index"
    return matches[0], None


def _set(world, fields, args):
    state = _state(world, fields)
    query = " ".join(args).strip('"')
    index, reason = _choose(state, query)
    result = {"query": query, "requested_index": index, "current": state["current"], "request_sent": False}
    if reason:
        return dict(result, status=reason)
    player = world.play.me()
    if player.u32(fields[0]) == index:
        return dict(result, status="already_selected")

    world.send_packet(SET, struct.pack("<i", index or -1))
    result["request_sent"] = True
    world.play._wait(lambda: world.play.me() is not player or player.u32(fields[0]) == index, 3., step=.05)
    if world.play.me() is not player:
        return dict(result, status="unconfirmed", current=None)
    current = _state(world, fields)["current"]
    return dict(result, current=current, status="changed" if player.u32(fields[0]) == index else "unconfirmed")


class Titles:
    def __init__(self):
        self.history = deque(maxlen=50)

    def receive(self, world, opcode, index):
        if 0 < index < WORDS * 32:
            record = _catalog(world).get(index)
            event = {"index": index, "id": record["id"] if record else None,
                     "change": "earned" if opcode == EARNED else "lost"}
            self.history.append(event)
            emit_data(world, "title_change", event)

    def execute(self, world, fields, verb, args):
        if verb == "titles":
            recent = recent_events(self.history, verb, args)
            emit_data(world, "titles", dict(_state(world, fields), recent=recent))
        else:
            emit_data(world, "title_result", _set(world, fields, args))
