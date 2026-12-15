"""Summon and observe the Mage's own Mirror Images."""

import math
import time
from collections import deque

from wowcli.gameplay import auras, combat_log
from wowcli.session import emit_data


SPELL = 55342
GLYPH = 63093
GLYPH_ID = 699
SUMMON_SPELLS = (58832, 88091, 88092)
# Creature entries and casts used by npc_mage_mirror_image.
IMAGES = {31216: ("frost", 59638), 47243: ("arcane", 88084), 47244: ("fire", 88082)}
ATTACK_SPELLS = frozenset(spell for _, spell in IMAGES.values())
EXPECTED_IMAGES = 3
DEFAULT_TIMEOUT = 5.0
USAGE = ("usage: mirror-image [preview=1] [timeout=SECONDS] | "
         "mirror-image status [wait=SECONDS|wait-gone=SECONDS]")


def _visible_images(world, owner_fields):
    for unit in world.play.objs.values():
        if _owns_image(world, unit, owner_fields) and unit.alive():
            yield unit


def _owns_image(world, unit, owner_fields):
    return (unit.kind == "unit" and unit.entry in IMAGES
            and combat_log.summon_owner(world.combat_log, unit, owner_fields, SUMMON_SPELLS) == world.char_guid)


class MirrorImageCasts:
    def __init__(self):
        self.sequence = 0
        self.events = deque(maxlen=30)

    def observe(self, world, cast, owner_fields):
        unit = world.play.objs.get(int(cast["caster_guid"]))
        if unit is None or not _owns_image(world, unit, owner_fields) or IMAGES[unit.entry][1] != cast["spell_id"]:
            return
        self.sequence += 1
        event = {key: cast[key] for key in ("caster_guid", "spell_id", "target_guid", "server_time_ms", "hits", "misses")}
        self.events.append(dict(event, sequence=self.sequence, map_id=world.map_id))

    def recent(self, map_id, since=0):
        return [event for event in self.events if event["map_id"] == map_id and event["sequence"] > since][-10:]


def _glyph_equipped(world):
    layout = world.play.talent_layout
    if layout is not None and layout.active_group is not None:
        return GLYPH_ID in layout.groups[layout.active_group].glyph_ids
    return True if auras.active_self_aura(world, GLYPH) is not None else None


def _aura(world):
    effect = auras.active_self_aura(world, SPELL)
    return auras.reported_aura(effect) if effect is not None else None


def _details(world, images):
    return {"aura": _aura(world), "images": [
        {"guid": str(unit.guid), "entry": unit.entry, "school": IMAGES[unit.entry][0],
         "attack_spell_id": IMAGES[unit.entry][1], "position": unit.position()}
        for unit in images
    ]}


def _context(world, play, guid, map_id):
    return (world.play is play and world.char_guid == guid and world.map_id == map_id
            and map_id is not None and play.pending_worldport is None and play.me() is not None)


def _watch(world, owner_fields, wait, gone):
    play, guid, map_id = world.play, world.char_guid, world.map_id
    casts = play.mirror_image_casts
    start = casts.sequence

    def observe():
        if not _context(world, play, guid, map_id):
            return True
        if gone:
            return _aura(world) is None and next(_visible_images(world, owner_fields), None) is None
        return bool(casts.recent(map_id, since=start))

    status = "observed"
    if wait:
        complete = play._wait(observe, wait, step=0.15)
        if not _context(world, play, guid, map_id):
            return {"status": "context_changed"}
        status = ("cleared" if gone else "attack_observed") if complete else "wait_elapsed"
    images = _visible_images(world, owner_fields)
    return dict(_details(world, images), status=status, recent_attacks=casts.recent(map_id, since=start if wait else 0))


def _cast(world, owner_fields, preview, timeout):
    play, guid, map_id = world.play, world.char_guid, world.map_id
    if play.is_dead() or play.on_taxi() or world._mguid() != guid:
        return {"status": "unavailable"}
    if SPELL not in play.known_spells:
        return {"status": "spell_not_learned" if play.spellbook_seen else "spellbook_unavailable"}
    images = list(_visible_images(world, owner_fields))
    result = _details(world, images)
    cooldown = play.combat.blocking_cooldown(guid, spell_id=SPELL, catalog=world.client_catalog,
                                            include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    before = {unit.guid for unit in images}
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True)
    result.update(request_sent=cast["status"] != "cooldown", cast=cast)
    if not _context(world, play, guid, map_id):
        return dict(result, status="context_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    summoned = []

    def observe():
        nonlocal summoned
        if not _context(world, play, guid, map_id):
            return True
        summoned = [unit for unit in _visible_images(world, owner_fields) if unit.guid not in before]
        return len(summoned) >= EXPECTED_IMAGES

    play._wait(observe, max(0.0, deadline - time.monotonic()), step=0.05)
    if not _context(world, play, guid, map_id):
        return dict(result, status="context_changed")
    result.update(_details(world, summoned))
    return dict(result, status="summoned" if len(summoned) >= EXPECTED_IMAGES else "summons_unconfirmed")


def execute(world, args, positional, options, owner_fields):
    if positional not in ([], ["status"]) or len(args) != len(positional) + len(options):
        raise ValueError(USAGE)
    status = positional == ["status"]
    allowed = {"wait", "wait-gone"} if status else {"preview", "timeout"}
    if options.keys() - allowed or options.get("preview", "1") != "1" or {"wait", "wait-gone"} <= options.keys():
        raise ValueError(USAGE)
    gone = "wait-gone" in options
    delay = float(options.get("wait-gone" if gone else "wait", 0) if status else options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(delay) or delay < 0 or (options and delay == 0):
        raise ValueError(USAGE)

    play, guid, map_id = world.play, world.char_guid, world.map_id
    preview = "preview" in options
    result = {"spell_id": SPELL, "operation": "status" if status else "summon", "preview": preview,
              "request_sent": False, "expected_images": EXPECTED_IMAGES, "learned": SPELL in play.known_spells}
    if not _context(world, play, guid, map_id):
        result["status"] = "unavailable"
    else:
        result["glyph_equipped"] = _glyph_equipped(world)
        result.update(_watch(world, owner_fields, delay, gone) if status else _cast(world, owner_fields, preview, delay))
    emit_data(world, "mirror_image", result)
