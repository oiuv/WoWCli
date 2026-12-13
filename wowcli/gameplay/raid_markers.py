"""Ground markers placed by parties and raids on build 18414."""

import math
import time

from wowcli.gameplay.casting import ground_destination
from wowcli.gameplay.party_packets import EVERYONE_IS_ASSISTANT
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


UPDATE, CLEAR = 0x008A, 0x1443
COLORS = ("blue", "green", "purple", "red", "yellow")
FIRST_SPELL = 84996


def decode(reader):
    reader.read_u8()  # Group::SendRaidMarkersUpdate always writes zero.
    mask = reader.read_u32()
    count = reader.read_bits(3)
    colors = [color for i, color in enumerate(COLORS) if mask & (1 << i)]
    if count != len(colors) or mask >> len(COLORS):
        raise ValueError("invalid raid marker mask")
    guids = [PacketGuid() for _ in colors]
    for guid in guids:
        guid.masks(reader, (6, 2, 7, 1, 4, 3, 5, 0))
    markers = {}
    for color, guid in zip(colors, guids):
        guid.seqs(reader, (6,))
        y = reader.read_f32()
        guid.seqs(reader, (2,))
        x = reader.read_f32()
        guid.seqs(reader, (7, 5, 0, 4))
        z = reader.read_f32()
        guid.seqs(reader, (3, 1))
        if not guid.value() or not all(map(math.isfinite, (x, y, z))):
            raise ValueError("invalid raid marker")
        markers[color] = {"color": color, "guid": str(guid.value()), "position": [x, y, z],
                          "map_id": reader.read_u32()}
    if reader.remaining():
        raise ValueError("unexpected raid marker trailer")
    return markers


def snapshot(world):
    group = world.party.group
    if not group:
        return {"status": "not_grouped", "markers": []}
    record = world.party.markers.get(group["guid"])
    if record is None:
        return {"status": "unobserved", "group_guid": group["guid"], "markers": []}
    when, markers = record
    rows = []
    for marker in markers.values():
        distance = None
        if marker["map_id"] == world.map_id and world.pos:
            distance = round(math.dist(world.pos, marker["position"]), 2)
        rows.append(dict(marker, distance=distance))
    return {"status": "observed", "group_guid": group["guid"], "markers": rows,
            "age_ms": max(0, int((time.monotonic() - when) * 1000))}


def receive(world, reader):
    markers = decode(reader)
    group = world.party.group
    if group:
        world.party.markers[group["guid"]] = time.monotonic(), markers
        emit_data(world, "raid_markers_changed", snapshot(world))


def _action(world, group, color, clear, destination):
    actor = next((m for m in group["members"] if m["guid"] == str(world.char_guid)), None)
    if group["raid"] and group["leader_guid"] != str(world.char_guid) and not (
            group["group_type"] & EVERYONE_IS_ASSISTANT or (actor and actor["assistant"])):
        return {"status": "not_leader_or_assistant"}

    if not clear and not destination:
        return {"status": "position_unavailable"}
    previous = world.party.markers.get(group["guid"])
    map_id = world.map_id
    result = {}
    if clear:
        world.send_packet(CLEAR, bytes([255 if color == "all" else COLORS.index(color)]))
    else:
        spell = FIRST_SPELL + COLORS.index(color)
        cast = world.casts.run(world, spell, None, 3.0, destination=destination)
        result.update(spell_id=spell, cast_status=cast["status"])
        if cast["status"] == "rejected":
            return dict(result, status="cast_rejected", reason=cast.get("reason"))

    def outcome():
        current = world.party.group
        if not current or current["guid"] != group["guid"]:
            return "group_changed"
        record = world.party.markers.get(group["guid"])
        if record is None or record is previous:
            return None
        markers = record[1]
        if clear:
            gone = not markers if color == "all" else color not in markers
            return "cleared" if gone else None
        marker = markers.get(color)
        if marker and marker["map_id"] == map_id and math.dist(marker["position"], destination) < 0.1:
            old = previous[1].get(color) if previous else None
            if not old or old["guid"] != marker["guid"]:
                return "placed"
        return None

    world.play._wait(outcome, 3.0)
    return dict(result, status=outcome() or "unconfirmed")


def execute(world, args):
    if not args:
        emit_data(world, "raid_markers", snapshot(world))
        return
    clear = args[0].lower() == "clear"
    if clear and len(args) == 2 and args[1].lower() in (*COLORS, "all"):
        color = args[1].lower()
        destination = None
    elif args[0].lower() in COLORS and (len(args) == 1 or (len(args) == 2 and args[1].startswith("at="))):
        color = args[0].lower()
        destination = ground_destination(args[1][3:]) if len(args) == 2 else tuple(world.pos or ())
    else:
        raise ValueError("usage: raid-marker [COLOR [at=X,Y,Z] | clear COLOR|all], colors: " + ", ".join(COLORS))
    group = world.party.group
    result = _action(world, group, color, clear, destination) if group else {"status": "not_grouped"}
    emit_data(world, "raid_marker_result", dict(result, action="clear" if clear else "place",
                                               color=color, observed=snapshot(world)))
