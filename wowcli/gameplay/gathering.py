"""Gather herbs, ore, and skins through the normal loot session."""

import math
from typing import NamedTuple

from wowcli.gameplay import loot, professions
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
PROFESSIONS = {profile[0] for profile in (*SKILLS.values(), SKINNING)}
APPROACH_TIMEOUT = 90.0
CAST_TIMEOUT = 12.0
WINDOW_TIMEOUT = 5.0
# One template query, followed by movement, cast, loot window, and loot confirmation.
DEFAULT_BUDGET = 4 + APPROACH_TIMEOUT + CAST_TIMEOUT + WINDOW_TIMEOUT + 15


class Fields(NamedTuple):
    object_bytes: int
    object_flags: int
    money: int
    skills: int
    level: int


def is_skinnable(obj):
    return (obj is not None and obj.kind == "unit" and not obj.alive()
            and obj.unit_flags & UNIT_FLAG_SKINNABLE)


def is_available(obj, fields):
    if obj is None or obj.position() is None:
        return False
    if obj.kind == "unit":
        return is_skinnable(obj) and not obj.dynflags & loot.LOOTABLE
    return (obj.kind == "go" and (obj.u32(fields.object_bytes) >> 8) & 0xFF == CHEST_TYPE
            and not obj.u32(fields.object_flags) & UNAVAILABLE_FLAGS)


def skinning_requirement(level):
    """Mirror the open-world skill check used by build 18414 Spell::CheckCast."""
    if level <= 0:
        return None
    if level < 10:
        return 0
    if level < 20:
        return (level - 10) * 10
    if level < 74:
        return level * 5
    if level < 80:
        return (level * 2 - 73) * 5
    if level < 85:
        return level * 5 + 35
    if level < 88:
        return level * 5 + 35 + (level - 84) * 10
    return level * 5 + 35 + (level - 85) * 15


def _ranks(player, field):
    if player is None:
        return {}
    effective = {row["skill_id"]: row["rank"]
                 for row in professions.skill_ranks(player, field, effective=True)}
    return {row["skill_id"]: {"rank": row["rank"], "max_rank": row["max_rank"],
                             "effective_rank": effective.get(row["skill_id"])}
            for row in professions.skill_ranks(player, field)}


def _eligibility(play, spell, skill, required):
    if not play.spellbook_seen:
        return "spellbook_unavailable"
    if spell is None:
        return "profession_required"
    if skill is None or skill["effective_rank"] is None or required is None:
        return "skill_unconfirmed"
    return "skill_too_low" if skill["effective_rank"] < required else "ready"


def identify(world, obj, fields, ranks):
    discovery = world.quest_discovery
    if obj.kind == "unit":
        info = discovery.creatures.get(obj.entry) or {}
        if not info.get("found") or info["flags"] & OTHER_CORPSE_SKILL_FLAGS:
            return None
        profile, rank, source = SKINNING, skinning_requirement(obj.u32(fields.level)), "creature_level"
    else:
        info = discovery.game_objects.get(obj.entry) or {}
        if not info.get("lock_id"):
            return None
        try:
            requirements = world.client_catalog.lock_skills(info["lock_id"])
        except OSError as exc:
            raise ValueError("gathering requires Lock.dbc in the extracted 18414 client data") from exc
        profile, rank = next(((SKILLS[skill], rank) for skill, rank in requirements if skill in SKILLS), (None, None))
        if profile is None:
            return None
        source = "client_lock"

    kind, skill_id, spells = profile
    learned = next((spell for spell in spells if spell in world.play.known_spells), None)
    skill = ranks.get(skill_id)
    effective = skill["effective_rank"] if skill is not None else None
    return {"guid": str(obj.guid), "entry": obj.entry, "name": info["name"], "position": obj.position(),
            "profession": kind, "skill_id": skill_id, "required_rank": rank, "required_rank_source": source,
            "skill": skill, "rank_deficit": max(0, rank - effective) if rank is not None and effective is not None else None,
            "spell_id": learned, "eligibility": _eligibility(world.play, learned, skill, rank)}


def nearby(world, fields, radius, profession=None, usable=False):
    play, map_id, origin = world.play, world.map_id, world.pos
    result = {"map": map_id, "nodes": []}
    if origin is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    candidates = []
    for obj in play.objs.values():
        if is_available(obj, fields):
            distance = math.dist(origin, obj.position())
            if distance <= radius and (profession is None or (obj.kind == "unit") == (profession == "skinning")):
                candidates.append((distance, obj.guid, obj))
    keys = dict.fromkeys((obj.kind, obj.entry) for _, _, obj in candidates)
    world.quest_discovery.prime_givers(world, keys)
    if world.play is not play or world.map_id != map_id or play.pending_worldport is not None:
        return dict(result, status="session_changed")
    ranks = _ranks(play.me(), fields.skills)
    for distance, guid, obj in sorted(candidates):
        if play.objs.get(guid) is not obj or not is_available(obj, fields):
            continue
        node = identify(world, obj, fields, ranks)
        if node and (profession is None or node["profession"] == profession) and (not usable or node["eligibility"] == "ready"):
            result["nodes"].append(dict(node, distance=round(distance, 2)))
    return dict(result, status="observed")


def gather(world, writer, fields, guid, *, preview=False):
    play, map_id, char_guid = world.play, world.map_id, world.char_guid
    result = {"guid": str(guid), "preview": preview, "request_sent": False}
    if play.me() is None or play.is_dead() or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    windows = world.loot_state
    obj = play.objs.get(guid)
    if is_skinnable(obj) and obj.dynflags & loot.LOOTABLE:
        return dict(result, status="loot_required")
    if not is_available(obj, fields):
        return dict(result, status="unavailable")
    kind, entry = obj.kind, obj.entry

    def same_session():
        return (world.play is play and world.map_id == map_id and world.char_guid == char_guid
                and play.pending_worldport is None)

    def position():
        current = play.objs.get(guid)
        if same_session() and is_available(current, fields) and current.kind == kind and current.entry == entry:
            return current.position()
        return None

    world.quest_discovery.prime_givers(world, [(kind, entry)])
    if not same_session():
        return dict(result, status="session_changed")
    if position() is None:
        return dict(result, status="unavailable")
    node = identify(world, obj, fields, _ranks(play.me(), fields.skills))
    if node is None:
        raise ValueError("target is not a supported gathering node or corpse")
    result.update(node)
    if node["eligibility"] not in {"ready", "skill_unconfirmed"}:
        return dict(result, status=node["eligibility"])
    if windows.windows or windows.pending_windows:
        return dict(result, status="loot_pending")
    if preview:
        return dict(result, status=node["eligibility"])

    travel = play.walk_to(position, 3.0, "gather", [str(guid)], timeout=APPROACH_TIMEOUT, stuck_s=15.0, fail="return")
    if not same_session():
        return dict(result, status="session_changed")
    if position() is None:
        return dict(result, status="unavailable")
    if travel != "ok":
        return dict(result, status="approach_failed")
    if play.is_dead() or play.me() is None:
        return dict(result, status="unavailable")
    if windows.windows or windows.pending_windows:
        return dict(result, status="loot_pending")
    node = identify(world, play.objs[guid], fields, _ranks(play.me(), fields.skills))
    if node is None:
        return dict(result, status="unavailable")
    result.update(node)
    if node["eligibility"] not in {"ready", "skill_unconfirmed"}:
        return dict(result, status=node["eligibility"])
    skill_id, before = node["skill_id"], node["skill"]

    windows.request(guid)
    try:
        cast = world.casts.run(world, node["spell_id"], guid, CAST_TIMEOUT)
        result.update(request_sent=True, cast=cast)
        if not same_session():
            return dict(result, status="session_changed")
        if cast["status"] == "rejected":
            return dict(result, status="cast_rejected", reason=cast["reason"],
                        retryable=cast.get("reason_name") == "TRY_AGAIN")

        def ready():
            return (not windows.pending_windows
                    and any(window["source_guid"] == guid for window in windows.windows.values()))

        play._wait(lambda: not same_session() or ready() or windows.response == "rejected", WINDOW_TIMEOUT)
        if not same_session():
            return dict(result, status="session_changed")
        if not ready():
            status = "loot_rejected" if windows.response == "rejected" else "loot_unconfirmed"
            return dict(result, status=status)
        if any(window["source_guid"] != guid for window in windows.windows.values()):
            return dict(result, status="loot_pending")
        collected = loot.collect_all(world, writer, 0.0, fields.money, keep_incomplete=True)
        count = sum(row["count"] for row in collected["items"] if row["status"] == "taken")
        if not same_session():
            return dict(result, status="session_changed", items_gathered=count, loot=collected)
        after = _ranks(play.me(), fields.skills).get(skill_id)
        gain = after["rank"] - before["rank"] if before is not None and after is not None else None
        pending = windows.windows or windows.pending_windows or collected["close_status"] in {"open", "unconfirmed"}
        status = "loot_pending" if pending else "gathered" if count else "empty"
        return dict(result, status=status, items_gathered=count, loot=collected,
                    skill_before=before, skill_after=after, skill_gain=gain)
    finally:
        if same_session() and not windows.windows and windows.requested == guid:
            windows.clear_windows()


def execute(world, writer, fields, command, args, positional, options):
    if len(args) != len(positional) + len(options):
        raise ValueError("duplicate gathering option")
    if command == "gather-nearby":
        if (len(positional) > 1 or options.keys() - {"profession", "usable"}
                or options.get("profession") not in {None, *PROFESSIONS}
                or options.get("usable", "1") != "1"):
            raise ValueError("usage: gather-nearby [RADIUS] [profession=herbalism|mining|skinning] [usable=1]")
        radius = float(positional[0]) if positional else 100.0
        if not math.isfinite(radius) or radius <= 0:
            raise ValueError("radius must be positive")
        emit_data(world, "gather_nearby",
                  nearby(world, fields, radius, options.get("profession"), "usable" in options))
        return
    if len(positional) != 1 or options.keys() - {"preview"} or options.get("preview", "1") != "1":
        raise ValueError("usage: gather TARGET_GUID [preview=1]")
    guid = int(positional[0])
    if not 0 < guid <= 0xFFFFFFFFFFFFFFFF:
        raise ValueError("node GUID must be a positive 64-bit integer")
    emit_data(world, "gather_result", gather(world, writer, fields, guid, preview="preview" in options))
