"""Preview targeted group heals and confirm each recipient from realm logs."""

import math
import time

from wowcli.gameplay import spell_info, spirit_shell, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


# Targeted direct group heals in build 18414. Circle and Radiance select
# recipients around the selected unit. Chain Heal chooses successive bounces.
SPELLS = {
    596: ("Prayer of Healing", "subgroup", 30.0),
    1064: ("Chain Heal", "chain", 12.5),
    34861: ("Circle of Healing", "area", 30.0),
    82327: ("Holy Radiance", "area", 10.0),
}
FRIENDLY_RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 8.0
USAGE = "usage: group-heal SPELL_ID NAME_OR_GUID|@party1|self [preview=1] [timeout=SECONDS]"


def group_members(world):
    group = world.party.group
    members = {int(row["guid"]): row for row in group["members"]} if group else {}
    members.setdefault(world.char_guid, {"name": world.char_name, "online": True})
    return members


def preview_candidates(world, members, center, radius, *, anchor=None, shape=None):
    play, caster = world.play, world.char_guid
    if center is None:
        return []
    anchor_guid = anchor.guid if anchor is not None else None
    subgroup = members[anchor_guid].get("subgroup_number") if shape == "subgroup" else None
    reach = anchor.combat_reach if shape == "chain" else 0
    rows = []
    for guid, member in members.items():
        if not member["online"] or (shape == "subgroup" and member.get("subgroup_number") != subgroup):
            continue
        unit = play.objs.get(guid)
        if unit is None or unit.kind != "player" or not unit.alive():
            continue
        position = world.pos if guid == caster else unit.position()
        if position is None:
            continue
        distance = math.dist(center, position)
        if distance >= radius + unit.combat_reach + reach:
            continue
        rows.append({"guid": str(guid), "name": member["name"], "anchor": guid == anchor_guid,
                     "subgroup_number": member.get("subgroup_number"), "distance_from_anchor": round(distance, 2),
                     "health": unit.health, "max_health": unit.max_health,
                     "missing_health": max(0, unit.max_health - unit.health)})
    return sorted(rows, key=lambda row: (not row["anchor"], row["distance_from_anchor"], row["guid"]))


def _run(world, spell, token, preview, timeout):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"requested_spell_id": spell, "preview": preview, "request_sent": False}
    me = play.me()
    if (me is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    override = spell_override(world, spell)
    effective = override["spell_id"] if override else spell
    if effective not in SPELLS:
        return dict(result, status="not_group_heal")
    name, shape, radius = SPELLS[effective]
    result.update(spell_id=effective, spell_name=name, targeting=shape, radius_yards=radius)
    guid = targeting.resolve(world, token)
    unit = play.objs.get(guid)
    if unit is None or unit.kind != "player":
        return dict(result, status="target_not_visible")
    result["anchor_guid"] = str(guid)
    members = group_members(world)
    if guid not in members:
        return dict(result, status="outside_group")
    result["anchor_name"] = members[guid]["name"]
    if not unit.alive():
        return dict(result, status="target_dead")
    if guid != caster:
        position = unit.position()
        if position is None or world.pos is None:
            return dict(result, status="position_unavailable")
        distance = math.dist(world.pos, position)
        bounds = spell_info.range_bounds(distance, me.combat_reach + unit.combat_reach, 0,
                                         FRIENDLY_RANGE, unit.entry)
        result.update(distance_yards=round(distance, 2), range=bounds)
        if bounds["status"] != "in_range":
            return dict(result, status="out_of_range")
    convertible = effective in spirit_shell.HEALS
    expected_shell = convertible and spirit_shell.active(play, caster)
    if preview:
        if convertible:
            result["spirit_shell_active"] = expected_shell
        center = world.pos if guid == caster else unit.position()
        result["candidates"] = preview_candidates(world, members, center, radius, anchor=unit, shape=shape)
        cooldown = play.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return (dict(result, status="cooldown", cooldown=cooldown) if cooldown
                else dict(result, status="ready"))

    log = world.combat_log
    previous = log.sequence
    visible = {guid: play.objs.get(guid) for guid in members} if convertible else {}
    previous_shields = {guid: spirit_shell.current_shield(play, caster, guid)
                        for guid, member in visible.items() if member is not None}
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")

    def same_session():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    effect = cast["spell_id"]
    hits = set(cast["hits"])
    heals = []
    shields = {}
    confirmed_heals = set()

    def observed():
        if not same_session():
            return True
        heals.clear()
        for row in reversed(log.events):
            if row["sequence"] <= previous:
                break
            if (row["type"] == "heal" and row["method"] == "spell" and row["spell_id"] == effect
                    and row["source_guid"] == str(caster)):
                heals.append(row)
        heals.reverse()
        confirmed_heals.clear()
        confirmed_heals.update(row["target_guid"] for row in heals
                               if not expected_shell or row["amount"] > 0 or row["absorbed"] > 0)
        if convertible and effect in spirit_shell.HEALS:
            for guid, before in previous_shields.items():
                if str(guid) in hits and play.objs.get(guid) is visible[guid]:
                    shield = spirit_shell.confirmed_shield(play, caster, guid, before)
                    if shield is not None:
                        shields[str(guid)] = shield
        return bool(hits) and hits <= (confirmed_heals | shields.keys())

    play._wait(observed, max(0.0, min(1.0, deadline - time.monotonic())), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    recovered = sum(row["effective_amount"] for row in heals)
    overheal = sum(row["overheal"] for row in heals)
    absorbed = sum(row["absorbed"] for row in heals)
    unconfirmed = sorted(hits - confirmed_heals - shields.keys())
    result.update(heals=heals, effective_amount=recovered, overheal=overheal, absorbed=absorbed,
                  unconfirmed_guids=unconfirmed)
    if shields or expected_shell:
        result["shields"] = [shields[guid] for guid in sorted(shields)]
    if not confirmed_heals and not shields:
        status = "shield_unconfirmed" if expected_shell else "heal_unconfirmed"
    elif unconfirmed:
        status = "partially_confirmed"
    elif shields:
        status = "healed_and_shielded" if confirmed_heals - shields.keys() else "shielded"
    elif recovered:
        status = "healed"
    elif overheal:
        status = "overhealed"
    elif absorbed:
        status = "absorbed"
    else:
        status = "zero_healing"
    return dict(result, status=status)


def execute(world, args, positional, options):
    if (len(positional) != 2 or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    spell, token = positional
    if not spell.isdecimal() or not 0 < int(spell) <= 0xFFFFFFFF:
        raise ValueError("expected a valid healing spell ID")
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("group-heal timeout must be finite and positive")
    emit_data(world, "group_heal_result", _run(world, int(spell), token, "preview" in options, timeout))
