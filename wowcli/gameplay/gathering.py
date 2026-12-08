"""Gather herbs, ore, and skins through the normal loot session."""

import math

from wowcli.gameplay import loot
from wowcli.session import emit_data


COMMANDS = {"gather-nearby", "gather"}
CHEST_TYPE = 3
UNAVAILABLE_FLAGS = 0x01 | 0x10  # In use or not selectable.
UNIT_FLAG_SKINNABLE = 0x04000000
OTHER_CORPSE_SKILL_FLAGS = 0x00000100 | 0x00000200 | 0x00008000
SKINNING = ("skinning", 393, (102216, 74522, 50305, 32678, 10768, 8618, 8617, 8613))
SKILLS = {
    2: ("herbalism", 182, (110413, 74519, 50300, 28695, 11993, 3570, 2368, 2366)),
    3: ("mining", 186, (102161, 74517, 50310, 29354, 10248, 3564, 2576, 2575)),
}


def is_skinnable(obj):
    return (obj is not None and obj.kind == "unit" and not obj.alive()
            and obj.unit_flags & UNIT_FLAG_SKINNABLE)


def is_available(obj, bytes_field, flags_field):
    if obj is None or obj.position() is None:
        return False
    if obj.kind == "unit":
        return is_skinnable(obj) and not obj.dynflags & loot.LOOTABLE
    return (obj.kind == "go" and (obj.u32(bytes_field) >> 8) & 0xFF == CHEST_TYPE
            and not obj.u32(flags_field) & UNAVAILABLE_FLAGS)


def identify(world, obj):
    if obj.kind == "unit":
        info = world.quest_discovery.creature(world, obj.entry) or {}
        if not info.get("found") or info["flags"] & OTHER_CORPSE_SKILL_FLAGS:
            return None
        profile, rank = SKINNING, None
    else:
        info = world.quest_discovery.game_object(world, obj.entry) or {}
        if not info.get("lock_id"):
            return None
        try:
            requirements = world.client_catalog.lock_skills(info["lock_id"])
        except OSError as exc:
            raise ValueError("gathering requires Lock.dbc in the extracted 18414 client data") from exc
        profile, rank = next(((SKILLS[skill], rank) for skill, rank in requirements if skill in SKILLS), (None, None))
        if profile is None:
            return None

    profession, skill_id, spells = profile
    learned = next((spell for spell in spells if spell in world.play.known_spells), None)
    return {"guid": str(obj.guid), "entry": obj.entry, "name": info["name"], "position": obj.position(),
            "profession": profession, "skill_id": skill_id, "required_rank": rank, "spell_id": learned}


def nearby(world, bytes_field, flags_field, radius):
    candidates = []
    for obj in world.play.objs.values():
        if is_available(obj, bytes_field, flags_field):
            distance = math.dist(world.pos, obj.position())
            if distance <= radius:
                candidates.append((distance, obj.guid))
    nodes = []
    for distance, guid in sorted(candidates):
        obj = world.play.objs.get(guid)
        if is_available(obj, bytes_field, flags_field):
            node = identify(world, obj)
            if node is not None and world.play.objs.get(guid) is obj and is_available(obj, bytes_field, flags_field):
                nodes.append(dict(node, distance=round(distance, 2)))
    return {"map": world.map_id, "nodes": nodes}


def gather(world, writer, bytes_field, flags_field, money_field, guid):
    play = world.play
    if play.me() is None or play.is_dead():
        raise ValueError("the player must be alive and in the world")
    windows = world.loot_state
    if windows.windows:
        raise ValueError("finish the current loot window before gathering")
    obj = play.objs.get(guid)
    if is_skinnable(obj) and obj.dynflags & loot.LOOTABLE:
        return {"guid": str(guid), "status": "loot_required"}
    if not is_available(obj, bytes_field, flags_field):
        return {"guid": str(guid), "status": "unavailable"}
    node = identify(world, obj)
    if node is None:
        raise ValueError("target is not a supported gathering node or corpse")
    if node["spell_id"] is None:
        return dict(node, status="profession_required")

    def position():
        current = play.objs.get(guid)
        return current.position() if is_available(current, bytes_field, flags_field) else None

    travel = play.walk_to(position, 3.0, "gather", [str(guid)], timeout=90.0, stuck_s=15.0, fail="return")
    if position() is None:
        return dict(node, status="unavailable")
    if travel != "ok":
        return dict(node, status="approach_failed")

    windows.request(guid)
    try:
        cast = world.casts.run(world, node["spell_id"], guid, 12.0)
        if cast["status"] == "rejected":
            return dict(node, status="cast_rejected", reason=cast["reason"])

        def ready():
            return (not windows.pending_windows
                    and any(window["source_guid"] == guid for window in windows.windows.values()))

        if not play._wait(lambda: ready() or windows.response == "rejected", 5.0) or not ready():
            status = "loot_rejected" if windows.response == "rejected" else "loot_unconfirmed"
            return dict(node, status=status)
        if any(window["source_guid"] != guid for window in windows.windows.values()):
            return dict(node, status="loot_pending")
        result = loot.collect_all(world, writer, 0.0, money_field, keep_incomplete=True)
        count = sum(row["count"] for row in result["items"] if row["status"] == "taken")
        if result["close_status"] == "open":
            status = "loot_pending"
        else:
            status = "gathered" if count else "empty"
        return dict(node, status=status, items_gathered=count, loot=result)
    finally:
        if not windows.windows and windows.requested == guid:
            windows.clear_windows()


def execute(world, writer, bytes_field, flags_field, money_field, command, args):
    if command == "gather-nearby":
        if len(args) > 1:
            raise ValueError("usage: gather-nearby [RADIUS]")
        radius = float(args[0]) if args else 100.0
        if not math.isfinite(radius) or radius <= 0:
            raise ValueError("radius must be positive")
        emit_data(world, "gather_nearby", nearby(world, bytes_field, flags_field, radius))
        return
    if len(args) != 1:
        raise ValueError("usage: gather TARGET_GUID")
    guid = int(args[0])
    if not 0 < guid <= 0xFFFFFFFFFFFFFFFF:
        raise ValueError("node GUID must be a positive 64-bit integer")
    emit_data(world, "gather_result", gather(world, writer, bytes_field, flags_field, money_field, guid))
