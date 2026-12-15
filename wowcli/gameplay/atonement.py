"""Cast a Discipline damage spell and observe its Atonement healing."""

import math
import struct

from wowcli.gameplay import combat_log, specializations, spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


DISCIPLINE = 256
SMITE, HOLY_FIRE, PENANCE, SOLACE = 585, 14914, 47540, 129250
SPELLS = {
    SMITE: ("Smite", SMITE, 30.0, 0.75),
    HOLY_FIRE: ("Holy Fire", HOLY_FIRE, 30.0, 1.5),
    PENANCE: ("Penance", 47666, 40.0, 3.25),
    SOLACE: ("Power Word: Solace", SOLACE, 30.0, 1.5),
}
PERIODIC_SPELLS = {HOLY_FIRE, SOLACE}
ATONEMENT_HEALS = {81751, 94472}
SOLACE_HEALS = {140815, 140816}
SOLACE_MANA = 129253
DAMAGE_IDS = {profile[1] for profile in SPELLS.values()}
HEAL_LAG_MS = 500
DEFAULT_TIMEOUT = 8.0
USAGE = "usage: atonement [SPELL_ID TARGET [preview=1] [timeout=SECONDS] [wait=SECONDS]]"


def _event(row, caster):
    return (row["source_guid"] == caster
            and ((row["type"] == "damage" and row["spell_id"] in DAMAGE_IDS
                  and row["method"] in ("spell", "periodic"))
                 or (row["type"] == "heal" and row["spell_id"] in ATONEMENT_HEALS | SOLACE_HEALS)
                 or (row["type"] == "energize" and row["spell_id"] == SOLACE_MANA
                     and row["target_guid"] == caster and row["power_type"] == 0)))


def _match(events, checkpoint, spell, target):
    damage_id = SPELLS[spell][1]
    damage, heals, links, unmatched, energizes = [], [], [], [], []
    pending = []
    selected = set()
    for row in events:
        if row["type"] == "energize":
            if spell == SOLACE and row["sequence"] > checkpoint:
                energizes.append(row)
            continue
        pending = [hit for hit in pending if row["time_ms"] - hit["time_ms"] <= HEAL_LAG_MS]
        if row["type"] == "damage":
            pending.append(row)
            if (row["sequence"] > checkpoint and row["spell_id"] == damage_id and row["target_guid"] == target
                    and (row["method"] == "spell" or (spell in PERIODIC_SPELLS and damage))):
                selected.add(row["sequence"])
                damage.append(row)
            continue
        # Solace heals have separate spell IDs even when Holy Fire ticks are still arriving.
        solace_heal = row["spell_id"] in SOLACE_HEALS
        candidates = [hit for hit in pending if (hit["spell_id"] == SOLACE) == solace_heal]
        if len(candidates) == 1:
            source = candidates[0]
            if source["sequence"] in selected:
                heals.append(row)
                links.append({"damage_sequence": source["sequence"], "heal_sequence": row["sequence"]})
        elif row["sequence"] > checkpoint and (spell == SOLACE) == solace_heal:
            unmatched.append(row)
        # A heal packet cannot distinguish multiple pending hits in its own family.
        pending = [hit for hit in pending if (hit["spell_id"] == SOLACE) != solace_heal]
    report = {"damage": damage, "heals": heals, "links": links, "unmatched_heals": unmatched,
              "healing": combat_log.healing_totals(heals)}
    if spell == SOLACE:
        report.update(energizes=energizes, mana_restored=sum(row["amount"] for row in energizes))
    return report


def _run(world, spell, token, preview, timeout, wait, faction_field):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"action": "list" if spell is None else "cast", "preview": preview, "request_sent": False}
    me = play.me()
    if me is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    spec = specializations.active_specialization(play.talent_layout)
    result["specialization_id"] = spec or None
    if spec and spec != DISCIPLINE:
        return dict(result, status="specialization_required", required_specialization_id=DISCIPLINE)
    if not play.spellbook_seen:
        return dict(result, status="spellbook_unavailable")
    holy_fire_override = spell_override(world, HOLY_FIRE)
    solace_replaces_holy_fire = bool(holy_fire_override and holy_fire_override["spell_id"] == SOLACE)
    if spell is None:
        spells = dict.fromkeys(key for key in SPELLS if key in play.known_spells)
        if HOLY_FIRE in spells and solace_replaces_holy_fire:
            del spells[HOLY_FIRE]
            spells[SOLACE] = None
        return dict(result, status="observed", spells=[{"spell_id": key, "name": SPELLS[key][0]} for key in spells])
    cast_spell = HOLY_FIRE if spell == SOLACE and solace_replaces_holy_fire else spell
    if cast_spell not in play.known_spells:
        return dict(result, status="spell_not_learned", requested_spell_id=spell)
    if world.pos is None or play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")
    override = holy_fire_override if cast_spell == HOLY_FIRE else spell_override(world, cast_spell)
    effective = override["spell_id"] if override else cast_spell
    result.update(requested_spell_id=spell, spell_id=effective)
    if effective not in SPELLS:
        return dict(result, status="unsupported_spell")
    name, _, nominal_range, default_wait = SPELLS[effective]
    result["spell_name"] = name

    guid = targeting.resolve(world, token)
    unit = play.objs.get(guid)
    if unit is None:
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(guid), target_entry=unit.entry)
    if unit.kind != "unit" or not unit.attackable():
        return dict(result, status="invalid_target")
    if not unit.alive():
        return dict(result, status="target_dead")
    if targeting.known_friendly(world, me.u32(faction_field), unit.u32(faction_field)):
        return dict(result, status="invalid_target")
    position = unit.position()
    if position is None:
        return dict(result, status="position_unavailable")
    try:
        details = world.client_catalog.spell_details(effective) or {}
    except (AttributeError, OSError, ValueError, struct.error):
        details = {}
    limits = details.get("range") or {"type": 0, "hostile": {"min": 0.0, "max": nominal_range}}
    bounds = spell_info.range_bounds(math.dist(world.pos, position), me.combat_reach + unit.combat_reach,
                                     limits["type"], limits["hostile"], unit.entry)
    result["range"] = bounds
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    cooldown = play.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                             include_spell_estimates=preview)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_session():
        return world.play is play and world.map_id == map_id and world.char_guid == caster

    play.face(position)
    log = world.combat_log
    checkpoint = sequence = log.sequence
    events = [row for row in log.events if _event(row, str(caster))]
    cast = world.casts.run(world, cast_spell, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if cast["spell_id"] != effective:
        return dict(result, status="unexpected_spell")

    def collect():
        nonlocal sequence
        if not same_session():
            return True
        events.extend(row for row in log.events if row["sequence"] > sequence and _event(row, str(caster)))
        sequence = log.sequence
        return False

    collect()
    play._wait(collect, default_wait if wait is None else wait, step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    report = _match(events, checkpoint, effective, str(guid))
    if report["heals"]:
        status = "healed" if report["healing"]["effective_amount"] else "healing_observed"
    elif report["damage"]:
        status = "healing_unconfirmed"
    elif any(miss["guid"] == str(guid) for miss in cast.get("misses", ())):
        status = "missed"
    else:
        status = "damage_unconfirmed"
    return dict(result, status=status, **report)


def execute(world, args, positional, options, faction_field):
    if (len(positional) not in (0, 2) or (not positional and options)
            or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout", "wait"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    spell = None
    if positional:
        if not positional[0].isdecimal() or int(positional[0]) not in SPELLS:
            raise ValueError("atonement expects Smite 585, Holy Fire 14914, Penance 47540, or Power Word: Solace 129250")
        spell = int(positional[0])
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options["wait"]) if "wait" in options else None
    if not math.isfinite(timeout) or timeout <= 0 or (wait is not None and (not math.isfinite(wait) or wait < 0)):
        raise ValueError("atonement requires a finite positive timeout and a finite nonnegative wait")
    result = _run(world, spell, positional[1] if positional else None, "preview" in options, timeout, wait, faction_field)
    emit_data(world, "atonement", result)
