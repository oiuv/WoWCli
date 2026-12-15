"""Cast and inspect Camouflage and Shroud of Concealment from realm auras."""

import math
import time

from wowcli.gameplay import auras, spell_requirements
from wowcli.gameplay.group_healing import group_members
from wowcli.session import emit_data


CAMOUFLAGE = 51753
CAMOUFLAGED = 51755
HIDDEN = (80325, 119450)
SHROUD = 114018
SHROUDED = 115834
SHROUD_RADIUS = 20.0
SPELLS = {"camouflage": CAMOUFLAGE, "shroud": SHROUD}
DEFAULT_TIMEOUT = 5.0


def _observed(play, guid, spell_ids, *, caster=None):
    return [row for row in play.combat.snapshot(guid)["auras"]
            if row["spell_id"] in spell_ids and row["remaining_ms"] != 0
            and (caster is None or row["caster_guid"] == str(caster))]


def _camouflage_subject(play, guid):
    if guid is None:
        return None
    active = _observed(play, guid, (CAMOUFLAGED, *HIDDEN), caster=guid)
    visible = guid in play.objs
    return {"guid": str(guid), "visible": visible,
            "camouflaged": any(row["spell_id"] == CAMOUFLAGED for row in active),
            "hidden": any(row["spell_id"] in HIDDEN for row in active),
            "auras": active}


def _shroud_member(world, guid, member, combat_flag):
    play = world.play
    obj = play.objs.get(guid)
    visible = obj is not None and obj.kind == "player"
    position = world.pos if guid == world.char_guid else obj.position() if visible else None
    distance = math.dist(world.pos, position) if position is not None else None
    if not member["online"]:
        eligibility = "offline"
    elif not visible:
        eligibility = "not_visible"
    elif not obj.alive():
        eligibility = "dead" if obj.max_health else "unknown"
    elif obj.unit_flags & combat_flag:
        eligibility = "in_combat"
    elif distance is None:
        eligibility = "unknown"
    elif distance >= SHROUD_RADIUS + obj.combat_reach:
        eligibility = "outside_radius"
    else:
        eligibility = "candidate"
    return {"guid": str(guid), "name": member["name"], "eligibility": eligibility,
            "distance_yards": round(distance, 2) if distance is not None else None,
            "auras": _observed(play, guid, (SHROUDED,)) if visible else []}


def _run(world, verb, action, preview, timeout, combat_flag):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    spell = SPELLS[verb]
    result = {"spell_id": spell, "action": action, "preview": preview, "request_sent": False}
    if play.me() is None or world.pos is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")

    members = group_members(world) if spell == SHROUD else {}
    pet = (play.controlled_guid() or None) if spell == CAMOUFLAGE else None

    def observe():
        if spell == CAMOUFLAGE:
            return {"hunter": _camouflage_subject(play, caster), "pet": _camouflage_subject(play, pet),
                    "in_combat": play.in_combat()}
        return {"radius_yards": SHROUD_RADIUS, "shroud_aura": _observed(play, caster, (SHROUD,), caster=caster),
                "members": [_shroud_member(world, guid, member, combat_flag) for guid, member in members.items()]}

    result.update(observe())
    if action == "state":
        return dict(result, status="observed")
    if spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")
    if result.get("shroud_aura") or (spell == CAMOUFLAGE and result["hunter"]["camouflaged"]):
        return dict(result, status="already_active")
    form = spell_requirements.form_requirements(world, spell)
    result["form"] = form
    if form["status"] == "unmet":
        return dict(result, status="stealth_required" if spell == SHROUD else "form_unmet")
    if cooldown := play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                                  include_spell_estimates=preview):
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    candidates = {row["guid"] for row in result.get("members", ())
                  if row["guid"] != str(caster) and row["eligibility"] == "candidate"}
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def covered(snapshot):
        return {row["guid"] for row in snapshot["members"]
                if any(aura["caster_guid"] == str(caster) for aura in row["auras"])}

    def confirmed():
        if not same_session():
            return True
        snapshot = observe()
        if spell == CAMOUFLAGE:
            pet_state = snapshot["pet"]
            return snapshot["hunter"]["camouflaged"] and (
                pet_state is None or not pet_state["visible"] or pet_state["camouflaged"])
        applied = covered(snapshot)
        return bool(snapshot["shroud_aura"] and candidates <= applied)

    play._wait(confirmed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    result.update(observe())
    if spell == CAMOUFLAGE:
        return dict(result, status="active" if result["hunter"]["camouflaged"] else "aura_unconfirmed")
    applied = covered(result)
    waiting = sorted(candidates - applied)
    if result["shroud_aura"]:
        status = "partially_confirmed" if waiting else "applied"
    else:
        status = "partially_confirmed" if applied else "aura_unconfirmed"
    return dict(result, status=status, covered_guids=sorted(applied), unconfirmed_guids=waiting)


def execute(world, verb, args, positional, options, combat_flag):
    if (positional not in ([], ["cast"]) or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout"} or options.get("preview", "1") != "1"
            or (not positional and options)):
        raise ValueError(f"usage: {verb} [cast [preview=1] [timeout=SECONDS]]")
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(f"{verb} timeout must be finite and positive")
    action = "cast" if positional else "state"
    emit_data(world, f"{verb}_result", _run(world, verb, action, "preview" in options, timeout, combat_flag))
