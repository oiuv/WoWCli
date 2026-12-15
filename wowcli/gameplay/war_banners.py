"""Place warrior banners and confirm observed targets and auras."""

import math
import time
from typing import NamedTuple

from wowcli.gameplay import casting, group_healing, targeting
from wowcli.session import emit_data


class Banner(NamedTuple):
    spell: int
    entry: int
    name: str
    aura: int
    radius: float


BANNERS = {
    "mocking": Banner(114192, 59390, "Mocking Banner", 114198, 15.0),
    "demoralizing": Banner(114203, 59398, "Demoralizing Banner", 114205, 30.0),
    "skull": Banner(114207, 59399, "Skull Banner", 114206, 40.0),
}
BY_ENTRY = {banner.entry: (mode, banner) for mode, banner in BANNERS.items()}
PLACEMENT_RANGE = 30.0
DEFAULT_TIMEOUT = 6.0
USAGE = ("usage: war-banner | war-banner mocking|demoralizing [at=X,Y,Z|NAME_OR_GUID|@target] "
         "[preview=1] [timeout=SECONDS] | war-banner skull [preview=1] [timeout=SECONDS]")


class Fields(NamedTuple):
    summoner: int
    creator: int
    victim: int


def _owner(world, unit, fields, spell):
    owner = unit.u64(fields.summoner) or unit.u64(fields.creator)
    if owner:
        return owner
    caster, summoned_by = world.combat_log.summons.get(unit.guid, (0, 0))
    return caster if summoned_by == spell else 0


def _visible(world, fields):
    for unit in world.play.objs.values():
        if unit.kind == "unit" and unit.entry in BY_ENTRY and unit.position() is not None and unit.alive():
            mode, profile = BY_ENTRY[unit.entry]
            yield unit, mode, profile, _owner(world, unit, fields, profile.spell)


def _view(unit, mode, profile, owner):
    return {"guid": str(unit.guid), "entry": unit.entry, "owner_guid": str(owner) if owner else None,
            "name": profile.name, "mode": mode, "spell_id": profile.spell, "position": unit.position(),
            "radius_yards": profile.radius}


def _candidates(world, mode, center, radius):
    members = group_healing.group_members(world)
    for unit in world.play.objs.values():
        if mode == "skull":
            if unit.kind != "player" or unit.guid not in members:
                continue
        elif unit.kind != "unit" or unit.entry in BY_ENTRY or not unit.attackable():
            continue
        position = world.pos if unit.guid == world.char_guid else unit.position()
        if unit.alive() and position is not None:
            distance = math.dist(center, position)
            if distance < radius + unit.combat_reach:
                yield unit, round(distance, 2)


def _affected(world, mode, profile, unit, owner, fields, previous):
    rows = []
    sources = {str(owner), str(unit.guid)}
    for target, distance in _candidates(world, mode, unit.position(), profile.radius):
        view = world.play.combat.snapshot(target.guid)
        aura = next((row for row in view["auras"] if row["spell_id"] == profile.aura
                     and row["caster_guid"] in sources and row["remaining_ms"] != 0), None)
        if aura is None:
            continue
        row = {"guid": str(target.guid), "entry": target.entry, "distance_yards": distance, "aura": aura}
        if mode == "mocking":
            victim = target.u64(fields.victim)
            before = previous.get(target.guid)
            row.update(victim_guid=str(victim) if victim else None, previous_victim_guid=str(before) if before else None,
                       targeting_owner=victim == owner, switched=target.guid in previous and before != owner and victim == owner)
        rows.append(row)
    return rows


def _state(world, fields):
    members = group_healing.group_members(world)
    accepted = []
    for obj, mode, profile, owner in _visible(world, fields):
        if owner in members:
            accepted.append(dict(_view(obj, mode, profile, owner),
                                 affected=_affected(world, mode, profile, obj, owner, fields, {})))
    return {"status": "observed", "banners": accepted,
            "learned": [{"mode": mode, "spell_id": profile.spell, "name": profile.name}
                        for mode, profile in BANNERS.items() if profile.spell in world.play.known_spells]}


def _place(world, mode, target, center, preview, timeout, fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    profile = BANNERS[mode]
    result = {"mode": mode, "spell_id": profile.spell, "name": profile.name,
              "radius_yards": profile.radius, "request_sent": False, "preview": preview}
    if (play.me() is None or world.pos is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if profile.spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if target is not None:
        guid = targeting.resolve(world, target)
        anchor = play.objs.get(guid)
        if anchor is None or anchor.kind not in ("unit", "player"):
            return dict(result, status="anchor_not_visible")
        center = world.pos if guid == caster else anchor.position()
        if center is None:
            return dict(result, status="position_unavailable")
        result["anchor_guid"] = str(guid)
    center = center or world.pos
    distance = math.dist(world.pos, center)
    result.update(center=center, distance_yards=round(distance, 2), map_id=map_id)
    if distance >= PLACEMENT_RANGE:
        return dict(result, status="out_of_range")

    candidates = list(_candidates(world, mode, center, profile.radius))
    previous = ({unit.guid: unit.u64(fields.victim) for unit, _ in candidates} if mode == "mocking" else {})
    if preview:
        result["candidates"] = [{"guid": str(unit.guid), "entry": unit.entry, "distance_yards": distance}
                                for unit, distance in candidates]
    cooldown = play.combat.blocking_cooldown(caster, spell_id=profile.spell, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    before = {unit.guid for unit, _, _, _ in _visible(world, fields)}
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, profile.spell, None, timeout, destination=None if mode == "skull" else center,
                           check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")

    def same_session():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    banner = None

    def placed():
        nonlocal banner
        if not same_session():
            return True
        banner = next((unit for unit, _, other, owner in _visible(world, fields)
                       if other == profile and owner == caster and unit.guid not in before), None)
        return banner is not None

    play._wait(placed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if banner is None:
        return dict(result, status="summon_unconfirmed")
    result["banner"] = _view(banner, mode, profile, caster)

    affected = {}
    expected = {str(unit.guid) for unit, _ in candidates}

    def confirmed():
        if not same_session() or play.objs.get(banner.guid) is not banner:
            return True
        for row in _affected(world, mode, profile, banner, caster, fields, previous):
            affected[row["guid"]] = row
        return expected and all(guid in affected and (mode != "mocking" or affected[guid]["targeting_owner"])
                                for guid in expected)

    observation = min(2.5, max(0.0, deadline - time.monotonic()))
    play._wait(confirmed, observation, step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    status = "effects_observed" if affected else "placed"
    return dict(result, status=status, affected=list(affected.values()))


def execute(world, args, positional, options, fields):
    if not args:
        emit_data(world, "war_banners", _state(world, fields))
        return
    if (not positional or len(positional) + ("at" in options) > 2 or len(args) != len(positional) + len(options)
            or positional[0] not in BANNERS or set(options) - {"at", "timeout", "preview"}
            or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    mode = positional[0]
    if mode == "skull" and (len(positional) != 1 or "at" in options):
        raise ValueError("Skull Banner is placed at your feet")
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("war-banner timeout must be finite and positive")
    target = positional[1] if len(positional) == 2 else None
    center = casting.ground_destination(options["at"]) if "at" in options else None
    emit_data(world, "war_banner_result", _place(world, mode, target, center, "preview" in options, timeout, fields))
