"""Resolve the possible recipients of one or more quests on build 18414."""

from collections import defaultdict
import math
import struct


QUERY, REPLY = 0x1DAE, 0x036D
GO_MASK = 0x80000000
LIMIT = 50


def request(ids):
    # The handler reads all 50 slots before the actual number of quests.
    if not 1 <= len(ids) <= LIMIT:
        raise ValueError("expected 1 to 50 quest IDs")
    return struct.pack("<51I", *ids, *([0] * (LIMIT - len(ids))), len(ids))


def decode(reader):
    # With no rows this realm sends two zero bytes. The last five bits
    # of the 21-bit count are only flushed when a row follows.
    if reader.remaining() < 3:
        if reader.remaining() == 2 and reader.read_u16() == 0:
            return {}
        raise ValueError("incomplete quest turn-in header")
    count = reader.read_bits(21)
    if count > LIMIT:
        raise ValueError("too many quest turn-in rows")
    lengths = [reader.read_bits(22) for _ in range(count)]
    if reader.remaining() != (count + sum(lengths)) * 4:
        raise ValueError("invalid quest turn-in reply size")
    result = {}
    for size in lengths:
        quest = reader.read_u32()
        if not quest or quest in result:
            raise ValueError("invalid quest turn-in row")
        entries = []
        for _ in range(size):
            raw = reader.read_u32()
            entry = raw & ~GO_MASK
            if not entry:
                raise ValueError("missing turn-in entry")
            entries.append(("go" if raw & GO_MASK else "unit", entry))
        result[quest] = entries
    return result


def _visible(world, candidates):
    result = defaultdict(list)
    for obj in world.play.objs.values():
        key = (obj.kind, obj.entry)
        if key not in candidates:
            continue
        point = obj.position()
        if point is None:
            continue
        distance = round(math.dist(world.pos, point), 2) if world.pos is not None else None
        result[key].append({"guid": str(obj.guid), "position": point, "distance_yards": distance})
    for objects in result.values():
        objects.sort(key=lambda row: (row["distance_yards"], row["guid"]))
    return result


def query(world, discovery, args):
    if len(args) > LIMIT or any(not arg.isdecimal() or not 0 < int(arg) <= 0xFFFFFFFF for arg in args):
        raise ValueError("usage: quest-turnins [QUEST_ID ...] (up to 50)")
    ids = list(dict.fromkeys(map(int, args))) if args else sorted(world.play.quest_log())
    if not ids:
        return {"quests": []}
    requested = set(ids)
    discovery.turnins = None
    world.send_packet(QUERY, request(ids))
    if not world.play._wait(lambda: discovery.turnins is not None and discovery.turnins.keys() <= requested, 5.0):
        raise ValueError("quest turn-in reply not received")
    entries = discovery.turnins
    candidates = {key for row in entries.values() for key in row}
    discovery.prime_quests(world, requested.intersection(entries.keys() | world.play.quest_log().keys()))
    discovery.prime_givers(world, candidates)
    visible = _visible(world, candidates)
    rows = []
    for quest in ids:
        targets = []
        for kind, entry in entries.get(quest, ()):
            templates = discovery.creatures if kind == "unit" else discovery.game_objects
            targets.append({"kind": kind, "entry": entry, "name": templates.get(entry, {}).get("name"),
                            "visible": visible.get((kind, entry), [])})
        rows.append({"quest": quest, "title": discovery.quests.get(quest, {}).get("title"),
                     "status": world.play.quest_status(quest), "targets": targets})
    return {"quests": rows}
