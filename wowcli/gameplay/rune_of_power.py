"""Place a Mage's Rune of Power and confirm its area, aura, and despawns."""

import math
import time

from wowcli.gameplay import auras, casting, spell_areas, targeting
from wowcli.session import emit_data


SPELL = 116011
AURA = 116014
ENTRY = 304
CAST_RANGE = 30.
RADIUS = 5.
CAPACITY = 2
DEFAULT_TIMEOUT = 5.
DEFAULT_WAIT = 1.
USAGE = "usage: rune-of-power [place [at=X,Y,Z|on=TARGET] [preview=1] [timeout=SECONDS] [wait=SECONDS]]"


def _runes(world):
    result = {}
    for unit in world.play.objs.values():
        if (unit.kind != "area-trigger" or unit.entry != ENTRY or unit.u32(spell_areas.SPELL_ID) != SPELL
                or unit.u64(spell_areas.CASTER) != world.char_guid):
            continue
        point = unit.position()
        if point is None:
            continue
        distance = round(math.dist(world.pos[:2], point[:2]), 2) if world.pos is not None else None
        result[unit.guid] = dict(spell_areas.describe(unit), guid=str(unit.guid), position=point,
                                 horizontal_distance_yards=distance)
    return result


def _aura(world):
    active = auras.active_self_aura(world, AURA)
    if active is None:
        have_baseline = world.char_guid in world.play.combat.complete_auras
        return {"aura_status": "absent" if have_baseline else "unconfirmed", "aura": None, "effects_pct": None}

    aura = auras.reported_aura(active)

    def effect(index):
        amounts = aura["effect_amounts"]
        return amounts[index] if index < len(amounts) and aura["effect_mask"] & (1 << index) else None

    return {"aura_status": "active", "aura": aura,
            "effects_pct": {"mana_regeneration": effect(0), "spell_damage": effect(1),
                            "health_per_tick": effect(2)}}


class RuneOfPower:
    def __init__(self):
        self.pending_despawns = None

    def receive_despawn(self, reader):
        if self.pending_despawns:
            guid = spell_areas.decode_despawn(reader)
            if guid in self.pending_despawns:
                self.pending_despawns[guid] = True

    def _run(self, world, place, coordinates, anchor, preview, timeout, wait):
        play, caster, map_id = world.play, world.char_guid, world.map_id
        result = {"action": "place" if place else "state", "spell_id": SPELL, "preview": preview,
                  "request_sent": False, "map_id": map_id, "cast_range_yards": CAST_RANGE,
                  "radius_yards": RADIUS, "capacity": CAPACITY}
        if play.me() is None or map_id is None or play.pending_worldport is not None:
            return dict(result, status="unavailable")
        previous = _runes(world)
        result.update(learned=SPELL in play.known_spells, runes=list(previous.values()), **_aura(world))
        if not place:
            return dict(result, status="observed")
        if not result["learned"]:
            return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
        if world.pos is None or play.is_dead() or play.on_taxi() or world._mguid() != caster:
            return dict(result, status="unavailable")

        point = coordinates if coordinates is not None else world.pos
        if anchor is not None:
            guid = targeting.resolve(world, anchor)
            unit = play.objs.get(guid)
            if unit is None or unit.kind not in ("player", "unit"):
                return dict(result, status="anchor_not_visible")
            point = world.pos if guid == caster else unit.position()
            if point is None:
                return dict(result, status="position_unavailable")
            result["anchor_guid"] = str(guid)
        distance = math.dist(world.pos, point)
        result.update(center=point, distance_yards=round(distance, 2), visible_capacity_reached=len(previous) >= CAPACITY)
        if distance > CAST_RANGE:
            return dict(result, status="out_of_range")
        cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                                 include_spell_estimates=preview)
        if cooldown:
            return dict(result, status="cooldown", cooldown=cooldown)
        if preview:
            return dict(result, status="ready")

        def same_session():
            return (world.play is play and world.char_guid == caster and world.map_id == map_id
                    and play.pending_worldport is None)

        placement = None

        def placed():
            nonlocal placement
            if not same_session():
                return True
            placement = next((row for guid, row in _runes(world).items() if guid not in previous), None)
            return placement is not None

        deadline = time.monotonic() + timeout
        log = world.combat_log
        checkpoint = log.sequence
        self.pending_despawns = dict.fromkeys(previous, False)
        try:
            cast = world.casts.run(world, SPELL, None, timeout, destination=point, check_cooldown=True)
            result.update(cast=cast, request_sent=cast["status"] != "cooldown")
            if not same_session():
                return dict(result, status="session_changed")
            if cast["status"] != "executed":
                return dict(result, status=cast["status"])
            play._wait(placed, max(0., deadline - time.monotonic()), step=0.05)
            if not same_session():
                return dict(result, status="session_changed")
            if placement is None:
                return dict(result, status="rune_unconfirmed", rune=None)
            if wait:
                play._wait(lambda: not same_session() or int(placement["guid"]) not in play.objs, wait, step=0.05)
            if not same_session():
                return dict(result, status="session_changed")

            heals = [event for event in log.events
                     if event["sequence"] > checkpoint and event["type"] == "heal" and event["spell_id"] == AURA
                     and event["source_guid"] == event["target_guid"] == str(caster)]
            result.update(_aura(world))
            result.update(status="placed", rune=placement, runes=list(_runes(world).values()),
                          despawned_guids=[str(guid) for guid, seen in self.pending_despawns.items() if seen],
                          heals=heals, effective_healing=sum(event["effective_amount"] for event in heals))
            return result
        finally:
            self.pending_despawns = None

    def execute(self, world, args, positional, options):
        if (positional not in ([], ["place"]) or (not positional and options)
                or len(args) != len(positional) + len(options)
                or set(options) - {"at", "on", "preview", "timeout", "wait"}
                or {"at", "on"} <= options.keys() or options.get("preview", "1") != "1"):
            raise ValueError(USAGE)
        timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
        wait = float(options.get("wait", DEFAULT_WAIT))
        if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(wait) or wait < 0:
            raise ValueError("rune-of-power requires a finite positive timeout and a finite nonnegative wait")
        point = casting.ground_destination(options["at"]) if "at" in options else None
        result = self._run(world, bool(positional), point, options.get("on"), "preview" in options, timeout, wait)
        emit_data(world, "rune_of_power", result)
