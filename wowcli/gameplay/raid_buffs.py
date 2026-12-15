"""Inspect and apply ordinary party and raid preparation buffs."""

import math
import time

from wowcli.gameplay.group_healing import group_members
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


SPELLS = {
    469: ("Commanding Shout", ("stamina",)),
    1126: ("Mark of the Wild", ("primary_stats",)),
    1459: ("Arcane Brilliance", ("spell_power", "critical_strike")),
    6673: ("Battle Shout", ("attack_power",)),
    19740: ("Blessing of Might", ("mastery",)),
    20217: ("Blessing of Kings", ("primary_stats",)),
    21562: ("Power Word: Fortitude", ("stamina",)),
    57330: ("Horn of Winter", ("attack_power",)),
    61316: ("Dalaran Brilliance", ("spell_power", "critical_strike")),
    109773: ("Dark Intent", ("spell_power", "stamina")),
    115921: ("Legacy of the Emperor", ("primary_stats",)),
    116781: ("Legacy of the White Tiger", ("critical_strike",)),
}
UNTARGETED = {469, 6673, 57330}
BLESSINGS = {19740, 20217}
# The Emperor spell is a wrapper. The realm applies one of these two auras.
# Some realms also send the standard Brilliance aura for the Dalaran variant.
CAST_AURAS = {115921: (117666, 117667), 61316: (61316, 1459)}
AURAS = {spell: profile for spell, profile in SPELLS.items() if spell != 115921}
AURAS.update({
    117666: SPELLS[115921],
    117667: SPELLS[115921],
    19506: ("Trueshot Aura", ("attack_power",)),
    24907: ("Moonkin Aura", ("spell_haste",)),
    24932: ("Leader of the Pack", ("critical_strike",)),
    30809: ("Unleashed Rage", ("attack_speed",)),
    49868: ("Mind Quickening", ("spell_haste",)),
    51470: ("Elemental Oath", ("spell_haste",)),
    55610: ("Unholy Aura", ("attack_speed",)),
    90309: ("Terrifying Roar", ("critical_strike",)),
    90364: ("Qiraji Fortitude", ("stamina",)),
    93435: ("Roar of Courage", ("mastery",)),
    97229: ("Bellowing Roar", ("critical_strike",)),
    113742: ("Swiftblade's Cunning", ("attack_speed",)),
    116956: ("Grace of Air", ("mastery",)),
    126373: ("Fearless Roar", ("critical_strike",)),
    127830: ("Spirit Beast Blessing", ("mastery",)),
    128432: ("Cackling Howl", ("attack_speed",)),
    128433: ("Serpent's Swiftness", ("attack_speed",)),
})
CATEGORIES = sorted({category for _, categories in AURAS.values() for category in categories})
RADIUS = 100.0
DEFAULT_TIMEOUT = 6.0
USAGE = "usage: raid-buff [SPELL_ID [preview=1] [timeout=SECONDS]]"


def _profile(spell):
    name, categories = SPELLS[spell]
    return {"spell_id": spell, "name": name, "categories": categories,
            "aura_spell_ids": CAST_AURAS.get(spell, (spell,))}


def _member(world, guid, member, profile):
    play = world.play
    unit = play.objs.get(guid)
    visible = unit is not None and unit.kind == "player"
    position = world.pos if guid == world.char_guid else unit.position() if visible else None
    distance = math.dist(world.pos, position) if position is not None and world.pos is not None else None
    snapshot = play.combat.snapshot(guid) if visible else {"aura_baseline_received": False, "auras": []}
    baseline = snapshot["aura_baseline_received"]
    auras = [dict(aura, name=AURAS[aura["spell_id"]][0], categories=AURAS[aura["spell_id"]][1])
             for aura in snapshot["auras"]
             if aura["spell_id"] in AURAS and aura["remaining_ms"] != 0]
    observed = {category for aura in auras for category in aura["categories"]}
    if not member["online"]:
        eligibility = "offline"
    elif not visible:
        eligibility = "not_visible"
    elif (guid == world.char_guid and play.is_dead()) or (unit.max_health and not unit.alive()):
        eligibility = "dead"
    elif distance is None or not unit.max_health:
        eligibility = "unknown"
    elif distance >= RADIUS + unit.combat_reach:
        eligibility = "outside_radius"
    else:
        eligibility = "eligible"
    needed = profile["categories"] if profile else CATEGORIES
    row = {"guid": str(guid), "name": member["name"], "eligibility": eligibility,
           "distance_yards": round(distance, 2) if distance is not None else None,
           "aura_baseline_received": baseline, "auras": auras, "covered": sorted(observed),
           "missing": sorted(set(needed) - observed) if baseline else None}
    if profile and profile["spell_id"] in BLESSINGS:
        row["other_blessing_from_caster"] = next(
            (aura for aura in auras if aura["spell_id"] in BLESSINGS - {profile["spell_id"]}
             and aura["caster_guid"] == str(world.char_guid)), None)
    return row


def _matching(combat, guid, caster, effects):
    slots = combat.auras.get(guid, {})
    return {(aura["spell_id"], aura["slot"]): (slots[aura["slot"]][0], aura)
            for aura in combat.snapshot(guid)["auras"]
            if aura["spell_id"] in effects and aura["caster_guid"] == caster and aura["remaining_ms"] != 0}


def _run(world, spell, preview, timeout):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"preview": preview, "request_sent": False, "radius_yards": RADIUS, "spellbook_seen": play.spellbook_seen}
    if play.me() is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    known = [_profile(key) for key in SPELLS if key in play.known_spells]
    override = spell_override(world, spell) if spell is not None else None
    effective = override["spell_id"] if override else spell
    profile = _profile(effective) if effective in SPELLS else None
    members = group_members(world)
    states = {guid: _member(world, guid, member, profile) for guid, member in members.items()}
    result.update(spells=known, members=list(states.values()), selected_spell=profile)
    if spell is None:
        return dict(result, status="observed")
    if spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if profile is None:
        return dict(result, status="replacement_unsupported")
    if play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")

    cooldown = play.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    effects = set(profile["aura_spell_ids"])
    source = str(caster)
    before = {guid: _matching(play.combat, guid, source, effects) for guid in members}
    observed = {}
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, None if effective in UNTARGETED else caster, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")

    def same_session():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    expected = {guid for guid, row in states.items() if row["eligibility"] == "eligible"}
    hits = set(cast.get("hits", ()))
    expected.update(guid for guid in members if str(guid) in hits and guid in play.objs)

    def confirm():
        if not same_session():
            return True
        for guid in members:
            unit = play.objs.get(guid)
            if unit is None or unit.kind != "player":
                continue
            for key, (stamp, aura) in _matching(play.combat, guid, source, effects).items():
                if key not in before[guid] or stamp != before[guid][key][0]:
                    observed[guid] = aura
        return bool(expected) and expected <= observed.keys()

    play._wait(confirm, min(2.5, max(0.0, deadline - time.monotonic())), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    remaining = [guid for guid in expected if guid not in observed]
    categories = set(profile["categories"])
    covered = [guid for guid in remaining
               if categories.issubset(_member(world, guid, members[guid], profile)["covered"])]
    unconfirmed = sorted(str(guid) for guid in remaining if guid not in covered)
    recipients = [{"guid": str(guid), "name": members[guid]["name"], "aura": aura} for guid, aura in observed.items()]
    if recipients:
        status = "partially_confirmed" if unconfirmed else "applied"
    else:
        status = "already_covered" if covered and not unconfirmed else "auras_unconfirmed"
    return dict(result, status=status, recipients=recipients, still_covered_guids=sorted(map(str, covered)),
                unconfirmed_guids=unconfirmed)


def execute(world, args, positional, options):
    if (len(positional) > 1 or (args and not positional) or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    spell = int(positional[0]) if positional and positional[0].isdecimal() else None
    if positional and spell not in SPELLS:
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("raid-buff timeout must be finite and positive")
    emit_data(world, "raid_buff", _run(world, spell, "preview" in options, timeout))
