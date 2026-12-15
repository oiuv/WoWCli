"""Preview and verify nearby allies' raid defensive cooldowns."""

import math
import time

from wowcli.gameplay.group_healing import group_members
from wowcli.session import emit_data


RALLYING_CRY = 97462
DEVOTION_AURA = 31821
DEVOTION_GLYPH = 146955
DEVOTION_GLYPH_ID = 184
SPELLS = {
    RALLYING_CRY: ("Rallying Cry", 30.0, (97463,)),
    DEVOTION_AURA: ("Devotion Aura", 40.0, (31821, 64364)),
}
AURA_IDS = {aura for _, _, effects in SPELLS.values() for aura in effects}
DEFAULT_TIMEOUT = 6.0
USAGE = "usage: raid-defense [31821|97462 [preview=1] [timeout=SECONDS]]"


def _profile(world, spell):
    name, radius, effects = SPELLS[spell]
    profile = {"spell_id": spell, "name": name, "radius_yards": radius, "aura_spell_ids": effects}
    if spell == RALLYING_CRY:
        return dict(profile, scope="group", base_health_increase_pct=20)
    play = world.play
    state = play.combat.snapshot(world.char_guid)
    layout = play.talent_layout
    if any(row["spell_id"] == DEVOTION_GLYPH for row in state["auras"]):
        scope = "self"
    elif layout is not None and layout.active_group is not None:
        group = layout.groups[layout.active_group]
        scope = "self" if DEVOTION_GLYPH_ID in group.glyph_ids else "group"
    else:
        scope = "group" if state["aura_baseline_received"] else "unknown"
    return dict(profile, scope=scope, base_magic_reduction_pct=20)


def _member(world, guid, info, profile):
    play = world.play
    unit = play.objs.get(guid)
    visible = unit is not None and unit.kind == "player"
    own = guid == world.char_guid
    position = world.pos if own else unit.position() if visible else None
    distance = math.dist(world.pos, position) if world.pos is not None and position is not None else None
    state = play.combat.snapshot(guid) if visible else {"aura_baseline_received": False, "auras": []}
    row = {"guid": str(guid), "name": info["name"], "distance_yards": round(distance, 2) if distance is not None else None,
           "max_health": (unit.max_health or None) if visible else None,
           "aura_baseline_received": state["aura_baseline_received"],
           "auras": [aura for aura in state["auras"]
                     if aura["spell_id"] in AURA_IDS and aura["remaining_ms"] != 0]}
    if not info["online"]:
        eligibility = "offline"
    elif not visible:
        eligibility = "not_visible"
    elif (own and play.is_dead()) or (unit.max_health and not unit.alive()):
        eligibility = "dead"
    elif profile and profile["scope"] == "self" and not own:
        eligibility = "self_only"
    elif profile and distance is not None and distance >= profile["radius_yards"] + unit.combat_reach:
        eligibility = "out_of_range"
    elif distance is None or not row["max_health"] or (profile and profile["scope"] == "unknown" and not own):
        eligibility = "unknown"
    else:
        eligibility = "eligible"
    return dict(row, eligibility=eligibility)


def _auras(combat, guid, caster, spells):
    slots = combat.auras.get(guid, {})
    return {aura["spell_id"]: (slots[aura["slot"]][0], aura) for aura in combat.snapshot(guid)["auras"]
            if aura["spell_id"] in spells and aura["caster_guid"] == caster and aura["remaining_ms"] != 0}


def _confirmed(guid, name, spell, auras, before, unit):
    row = {"guid": guid, "name": name, "auras": list(auras.values())}
    primary = SPELLS[spell][2][0]
    main = auras.get(primary)
    amounts = main["effect_amounts"] if main is not None else []
    if spell == RALLYING_CRY:
        after = (unit.max_health or None) if unit is not None else None
        row.update(bonus_health=int(amounts[0]) if amounts else None, max_health_before=before,
                   max_health_observed=after,
                   max_health_increase=after - before if before is not None and after is not None else None)
    else:
        row["observed_magic_reduction_pct"] = -amounts[0] if amounts else None
    return row


def _run(world, spell, preview, timeout):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"preview": preview, "request_sent": False, "selected_spell": None, "spells": [], "members": []}
    if play.me() is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    profiles = {key: _profile(world, key) for key in SPELLS if key in play.known_spells}
    profile = profiles.get(spell)
    members = group_members(world)
    person = {guid: _member(world, guid, member, profile) for guid, member in members.items()}
    result.update(spells=list(profiles.values()), selected_spell=profile, members=list(person.values()),
                  spellbook_seen=play.spellbook_seen)
    if spell is None:
        return dict(result, status="observed")
    if profile is None:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")
    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    effects = set(profile["aura_spell_ids"])
    prior = {guid: _auras(play.combat, guid, str(caster), effects) for guid in members}
    observed = {}
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")

    def same_session():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    hits = set(cast["hits"])
    expected = {guid for guid in members if str(guid) in hits}

    def complete():
        if not same_session():
            return True
        for guid in members:
            unit = play.objs.get(guid)
            if unit is None or unit.kind != "player":
                continue
            for effect, (stamp, aura) in _auras(play.combat, guid, str(caster), effects).items():
                if effect not in prior[guid] or prior[guid][effect][0] != stamp:
                    observed.setdefault(guid, {})[effect] = aura
        if not expected or not all(effects <= observed.get(guid, {}).keys() for guid in expected):
            return False
        if spell == RALLYING_CRY:
            for guid in expected:
                unit = play.objs.get(guid)
                maximum = person[guid]["max_health"]
                if unit is not None and maximum is not None and unit.max_health <= maximum:
                    return False
        return True

    play._wait(complete, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    recipients = [_confirmed(str(guid), members[guid]["name"], spell, auras,
                             person[guid]["max_health"], play.objs.get(guid))
                  for guid, auras in observed.items() if auras]
    unconfirmed = [str(guid) for guid in members if (guid in expected or guid in observed)
                   and effects != observed.get(guid, {}).keys()]
    full = any(effects == observed[guid].keys() for guid in observed)
    status = ("auras_unconfirmed" if not recipients else "applied" if full and not unconfirmed
              else "partially_confirmed")
    return dict(result, status=status, recipients=recipients, unconfirmed_guids=unconfirmed)


def execute(world, args, positional, options):
    if (len(positional) > 1 or (not positional and options) or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    spell = int(positional[0]) if positional else None
    if spell is not None and spell not in SPELLS:
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("raid-defense timeout must be finite and positive")
    emit_data(world, "raid_defense", _run(world, spell, "preview" in options, timeout))
