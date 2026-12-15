"""Place a stationary Smoke Bomb and verify allied reduction auras."""

import math
import time

from wowcli.gameplay import dynamic_objects, group_healing
from wowcli.session import emit_data


SMOKE_BOMB = 76577
SMOKE_AURA = 88611
REDUCTION_MASK = 1 << 1
RADIUS = 8.0
DEFAULT_TIMEOUT = 4.0
USAGE = "usage: smoke-bomb [cast [preview=1] [timeout=SECONDS]]"


def _clouds(play, members):
    for obj in play.objs.values():
        if obj.kind != "dynobj" or obj.u32(dynamic_objects.SPELL) != SMOKE_BOMB:
            continue
        owner = obj.u64(dynamic_objects.CASTER)
        position = obj.position()
        if owner in members and position is not None and all(math.isfinite(v) for v in position):
            yield obj.guid, owner, position


def _candidates(world, members, center):
    rows = group_healing.preview_candidates(world, members, center, RADIUS)
    return [{"guid": row["guid"], "name": row["name"], "distance_yards": row["distance_from_anchor"]}
            for row in rows]


def _protections(play, members, owner):
    combat = play.combat
    for guid, member in members.items():
        unit = play.objs.get(guid)
        if not member["online"] or unit is None or unit.kind != "player" or not unit.alive():
            continue
        for aura in combat.snapshot(guid)["auras"]:
            if (aura["spell_id"] == SMOKE_AURA and aura["caster_guid"] == str(owner)
                    and aura["remaining_ms"] != 0 and aura["effect_mask"] & REDUCTION_MASK):
                observed_at, _ = combat.auras[guid][aura["slot"]]
                yield guid, observed_at, {"guid": str(guid), "name": member["name"], "aura": aura}


def _view(cloud):
    guid, owner, position = cloud
    return {"guid": str(guid), "owner_guid": str(owner), "position": position}


def _state(play, members):
    return [dict(_view(cloud), protected=[row for _, _, row in _protections(play, members, cloud[1])])
            for cloud in _clouds(play, members)]


def _run(world, action, preview, timeout):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"action": action, "preview": preview, "request_sent": False, "spell_id": SMOKE_BOMB,
              "radius_yards": RADIUS, "base_damage_reduction_pct": 20}
    if play.me() is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")

    members = group_healing.group_members(world)
    learned = SMOKE_BOMB in play.known_spells
    result.update(map_id=map_id, learned=learned, spellbook_seen=play.spellbook_seen)
    if action == "state":
        return dict(result, status="observed", clouds=_state(play, members))
    if not learned:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if world.pos is None or play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")
    cooldown = play.combat.blocking_cooldown(caster, spell_id=SMOKE_BOMB, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    if preview:
        result.update(position=world.pos, candidates=_candidates(world, members, world.pos))
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    before = {guid for guid, owner, _ in _clouds(play, members) if owner == caster}
    previous = {(guid, stamp) for guid, stamp, _ in _protections(play, members, caster)}
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SMOKE_BOMB, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    cloud = None
    protected = {}
    candidates = []

    def finished():
        nonlocal cloud, candidates
        if not same_session():
            return True
        owned = {row[0]: row for row in _clouds(play, members) if row[1] == caster and row[0] not in before}
        if cloud is None:
            cloud = next(iter(owned.values()), None)
            if cloud is None:
                return False
            candidates = _candidates(world, members, cloud[2])
        if cloud[0] not in owned:
            return True
        for guid, stamp, row in _protections(play, members, caster):
            if (guid, stamp) not in previous:
                protected[row["guid"]] = row
        return bool(protected) and all(row["guid"] in protected for row in candidates)

    play._wait(finished, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if cloud is None:
        return dict(result, status="cloud_unconfirmed")
    missing = [row["guid"] for row in candidates if row["guid"] not in protected]
    status = "placed" if not protected else "partially_confirmed" if missing else "protection_observed"
    return dict(result, status=status, cloud=_view(cloud), candidates=candidates,
                protected=list(protected.values()), unconfirmed_guids=missing)


def execute(world, args, positional, options):
    if (positional not in ([], ["cast"]) or (not positional and options)
            or len(args) != len(positional) + len(options) or set(options) - {"preview", "timeout"}
            or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("smoke-bomb timeout must be finite and positive")
    emit_data(world, "smoke_bomb", _run(world, positional[0] if positional else "state", "preview" in options, timeout))
