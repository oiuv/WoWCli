"""Mark an enemy with Havoc and confirm a copied spell on both targets."""

import math
import time

from wowcli.gameplay import auras, brimstone, reactions, spell_info, targeting
from wowcli.session import emit_data


SPELL, GLYPH_AURA, GLYPH_ID = 80240, 146962, 1071
CHAOS_BOLT = 116858
COPY_SPELLS = {
    348: "Immolate", 1490: "Curse of the Elements", 6789: "Mortal Coil",
    17877: "Shadowburn", 17962: "Conflagrate", 29722: "Incinerate", 77799: "Fel Flame",
    109466: "Curse of Enfeeblement", CHAOS_BOLT: "Chaos Bolt", 132409: "Spell Lock",
}
DIRECT_DAMAGE = {348, 17877, 17962, 29722, 77799, CHAOS_BOLT}
DEFAULT_TIMEOUT = 8.0
USAGE = ("usage: havoc status | havoc mark TARGET [preview=1] [timeout=SECONDS] | "
         "havoc strike SPELL_ID TARGET [preview=1] [timeout=SECONDS]")


def _aura(world, guid):
    slots = world.play.combat.auras.get(guid, {})
    effect = auras.observed_aura(slots, SPELL, world.char_guid)
    if effect is not None:
        row = auras.reported_aura(effect)
        if row["remaining_ms"] != 0:
            return row
    return None


def _state(world):
    play, caster = world.play, world.char_guid
    own = _aura(world, caster)
    charges = own["stacks_or_charges"] if own is not None else None
    targets = [{"guid": str(guid), "entry": target.entry, "aura": mark}
               for guid in play.combat.auras
               if guid != caster and (target := play.objs.get(guid)) is not None and target.kind == "unit"
               and target.alive() and (mark := _aura(world, guid)) is not None]
    return {"charges": charges, "caster_aura": own, "marked_targets": targets}


def _target(world, relations, guid, maximum):
    view = {"guid": str(guid) if guid else None}
    target = world.play.objs.get(guid)
    if target is None:
        return dict(view, status="target_not_visible")
    view["entry"] = target.entry
    if target.kind != "unit" or not target.attackable():
        return dict(view, status="invalid_target")
    if not target.alive():
        return dict(view, status="target_dead")
    if relations.describe(target)["from_you"]["reaction"] == "friendly":
        return dict(view, status="friendly_target")
    position = target.position()
    if position is None or world.pos is None:
        return dict(view, status="position_unavailable")
    distance = math.dist(world.pos, position)
    reach = world.play.me().combat_reach + target.combat_reach
    bounds = spell_info.range_bounds(distance, reach, 0, {"min": 0.0, "max": maximum}, target.entry)
    return dict(view, distance_yards=round(distance, 2), range=bounds, status=bounds["status"])


def _glyph(world):
    if auras.active_self_aura(world, GLYPH_AURA) is not None:
        return True
    layout = world.play.talent_layout
    if layout is not None and layout.active_group is not None:
        return GLYPH_ID in layout.groups[layout.active_group].glyph_ids
    return None


def _run(world, action, spell, token, preview, timeout, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"action": action, "spell_id": spell, "preview": preview, "request_sent": False}
    if (me is None or map_id is None or play.pending_worldport is not None or play.is_dead()
            or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells or spell not in play.known_spells:
        missing = SPELL if SPELL not in play.known_spells else spell
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable",
                    missing_spell_id=missing)

    before = _state(world)
    glyphed = _glyph(world)
    result.update(before=before, glyph_of_havoc=glyphed)
    if action == "status":
        return dict(result, status="active" if before["caster_aura"] is not None else "no_active_havoc")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())

    marking = action == "mark"
    guid = targeting.resolve(world, token)
    maximum = 30.0 if spell == 6789 else 40.0
    relations = reactions.Reactions(world, reaction_fields)
    primary = _target(world, relations, guid, maximum)
    result["target"] = primary
    if primary["status"] != "in_range":
        return dict(result, status=primary["status"])

    marked = None
    if not marking:
        if spell in brimstone.VARIANTS and auras.active_self_aura(world, brimstone.SPELL) is not None:
            return dict(result, status="fire_and_brimstone_active")
        cost = 3 if spell == CHAOS_BOLT else 1
        result.update(spell_name=COPY_SPELLS[spell], expected_charge_cost=cost)
        if before["charges"] is None:
            return dict(result, status="no_active_havoc")
        if before["charges"] < cost:
            return dict(result, status="insufficient_charges")
        if not before["marked_targets"]:
            return dict(result, status="mark_not_visible")
        if len(before["marked_targets"]) != 1:
            return dict(result, status="mark_ambiguous")
        marked = before["marked_targets"][0]["guid"]
        if marked == str(guid):
            return dict(result, status="target_is_already_marked")
        copy_target = _target(world, relations, int(marked), maximum)
        result["copy_target"] = copy_target
        if copy_target["status"] != "in_range":
            return dict(result, status="copy_target_unavailable")

    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    log = world.combat_log
    checkpoint = log.sequence
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    hits = set(cast["hits"])
    if marking:
        if str(guid) not in hits:
            return dict(result, status="target_not_hit")
        play._wait(lambda: not same_context() or (_aura(world, guid) is not None
                                                  and _aura(world, caster) is not None),
                   max(0.0, deadline - time.monotonic()), step=0.05)
        if not same_context():
            return dict(result, status="session_changed")
        after = _state(world)
        confirmed = (after["charges"] is not None
                     and any(row["guid"] == str(guid) for row in after["marked_targets"]))
        return dict(result, status="marked" if confirmed else "mark_unconfirmed", after=after)

    targets = {str(guid), marked}
    damage = {}

    def received():
        if not same_context():
            return True
        for event in log.events:
            if (event["sequence"] > checkpoint and event["type"] == "damage" and event["method"] == "spell"
                    and event["spell_id"] == spell and event["source_guid"] == str(caster)
                    and event["target_guid"] in targets):
                damage.setdefault(event["target_guid"], event)
        own = _aura(world, caster)
        charges_changed = own is None or own["stacks_or_charges"] != before["charges"]
        return charges_changed and (spell not in DIRECT_DAMAGE or hits.intersection(targets) <= damage.keys())

    if marked in hits or any(miss["guid"] == marked for miss in cast["misses"]):
        play._wait(received, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    status = "copied" if marked in hits else "copy_missed" if any(
        miss["guid"] == marked for miss in cast["misses"]) else "copy_unconfirmed"
    return dict(result, status=status, after=_state(world), damage=list(damage.values()))


def execute(world, args, positional, options, reaction_fields):
    if (not positional or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    action, *values = positional
    spell, token = SPELL, None
    if action == "mark" and len(values) == 1:
        token = values[0]
    elif action == "strike" and len(values) == 2 and values[0].isdecimal() and int(values[0]) in COPY_SPELLS:
        spell, token = int(values[0]), values[1]
    elif action != "status" or values or options:
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("havoc timeout must be finite and positive")
    emit_data(world, "havoc", _run(world, action, spell, token, "preview" in options, timeout, reaction_fields))
