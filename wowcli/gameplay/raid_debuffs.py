"""Inspect common PvE target debuffs and confirm a chosen application."""

import math
import struct
import time

from wowcli.gameplay import auras, spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


ARMOR = "weakened_armor"
BLOWS = "weakened_blows"
PHYSICAL = "physical_vulnerability"
MAGIC = "magic_vulnerability"
WOUNDS = "mortal_wounds"
RANGED = "ranged_vulnerability"
HUNTERS_MARK = 1130
AURAS = {
    113746: ("Weakened Armor", ARMOR),
    115798: ("Weakened Blows", BLOWS),
    81326: ("Physical Vulnerability", PHYSICAL),
    1490: ("Curse of the Elements", MAGIC),
    24844: ("Lightning Breath", MAGIC),
    34889: ("Fire Breath", MAGIC),
    93068: ("Master Poisoner", MAGIC),
    115804: ("Mortal Wounds", WOUNDS),
    82654: ("Widow Venom", WOUNDS),
    HUNTERS_MARK: ("Hunter's Mark", RANGED),
}
SPELLS = {
    770: ("Faerie Fire", 113746),
    1490: ("Curse of the Elements", 1490),
    6343: ("Thunder Clap", 115798),
    7386: ("Sunder Armor", 113746),
    8647: ("Expose Armor", 113746),
    12294: ("Mortal Strike", 115804),
    82654: ("Widow Venom", 82654),
    86346: ("Colossus Smash", 81326),
    102355: ("Faerie Swarm", 113746),
    HUNTERS_MARK: (AURAS[HUNTERS_MARK][0], HUNTERS_MARK),
}
AREA_CASTS = {6343}
CATEGORIES = (ARMOR, BLOWS, PHYSICAL, MAGIC, WOUNDS, RANGED)
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: raid-debuff [TARGET] [spell=SPELL_ID [preview=1] [timeout=SECONDS]]"


def _profile(spell):
    name, aura = SPELLS[spell]
    return {"spell_id": spell, "name": name, "aura_spell_id": aura, "category": AURAS[aura][1],
            "scope": "around_caster" if spell in AREA_CASTS else "target"}


def _coverage(play, guid):
    snapshot = play.combat.snapshot(guid)
    baseline = snapshot["aura_baseline_received"]
    grouped = {category: [] for category in CATEGORIES}
    for row in snapshot["auras"]:
        if row["spell_id"] not in AURAS or row["remaining_ms"] == 0:
            continue
        name, category = AURAS[row["spell_id"]]
        grouped[category].append(dict(row, name=name))
    missing = "missing" if baseline else "unknown"
    coverage = {category: {"status": "present" if rows else missing, "auras": rows}
                for category, rows in grouped.items()}
    armor = grouped[ARMOR]
    stacks = max((max(1, row["stacks_or_charges"]) for row in armor), default=0) if armor or baseline else None
    coverage[ARMOR].update(stacks=stacks, max_stacks=3)
    return coverage, baseline


def _own_aura(play, guid, aura, caster):
    observed = auras.observed_aura(play.combat.auras.get(guid, {}), aura, caster)
    return observed if observed is not None and auras.reported_aura(observed)["remaining_ms"] != 0 else None


def _range(world, spell, unit):
    try:
        details = world.client_catalog.spell_details(spell)
    except (OSError, ValueError, struct.error):
        details = None
    return spell_info.target_range(world, spell, unit, details.get("range") if details else None)


def _run(world, token, spell, preview, timeout, target_field):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"preview": preview, "request_sent": False, "spellbook_seen": play.spellbook_seen,
              "spells": [_profile(i) for i in SPELLS if i in play.known_spells]}
    me = play.me()
    if me is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    guid = targeting.resolve(world, token) if token is not None else me.u64(target_field)
    if not guid:
        return dict(result, status="no_target")
    unit = play.objs.get(guid)
    if unit is None:
        return dict(result, status="not_visible", target_guid=str(guid))
    result.update(target_guid=str(guid), target_entry=unit.entry)
    if unit.kind != "unit" or not unit.attackable():
        return dict(result, status="invalid_target")
    if not unit.alive():
        return dict(result, status="target_dead")
    coverage, baseline = _coverage(play, guid)
    result.update(coverage=coverage, aura_baseline_received=baseline)
    if spell is None:
        return dict(result, status="observed")
    if spell not in play.known_spells:
        status = "spell_not_learned" if play.spellbook_seen else "spellbook_unavailable"
        return dict(result, status=status)
    if play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")
    override = spell_override(world, spell)
    effective = override["spell_id"] if override else spell
    if effective not in SPELLS:
        return dict(result, status="replacement_unsupported", replacement=override)
    profile = _profile(effective)
    result.update(selected_spell=profile, requested_spell_id=spell)
    if effective not in AREA_CASTS:
        reach = _range(world, effective, unit)
        result["range"] = reach
        if reach.get("hostile", {}).get("status") in {"too_far", "too_close"}:
            return dict(result, status="out_of_range")
    cooldown = play.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    spell_aura = profile["aura_spell_id"]
    before = _own_aura(play, guid, spell_aura, caster)
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, None if effective in AREA_CASTS else guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def target_present():
        return play.objs.get(guid) is unit and unit.alive()

    def finished():
        return (not same_session() or not target_present()
                or auras.observed_change(before, _own_aura(play, guid, spell_aura, caster)) is not None)

    miss = next((row for row in cast.get("misses", ()) if row["guid"] == str(guid)), None)
    if miss is None:
        play._wait(finished, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if not target_present():
        return dict(result, status="target_died" if play.objs.get(guid) is unit else "target_left_view")
    after, baseline = _coverage(play, guid)
    result.update(coverage=after, aura_baseline_received=baseline)
    if miss is not None:
        return dict(result, status="target_not_hit", target_miss=miss)
    observed = _own_aura(play, guid, spell_aura, caster)
    change = auras.observed_change(before, observed)
    if change:
        return dict(result, status=change, applied_aura=auras.reported_aura(observed))
    if after[profile["category"]]["status"] == "present":
        return dict(result, status="coverage_unchanged")
    return dict(result, status="aura_unconfirmed" if str(guid) in cast.get("hits", ()) else "target_not_hit")


def execute(world, args, positional, options, target_field):
    value = options.get("spell")
    if (len(positional) > 1 or len(args) != len(positional) + len(options)
            or set(options) - {"spell", "preview", "timeout"} or options.get("preview", "1") != "1"
            or (value is None and options) or (value is not None and not value.isdecimal())):
        raise ValueError(USAGE)
    spell = int(value) if value is not None else None
    if spell is not None and spell not in SPELLS:
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("raid-debuff timeout must be finite and positive")
    emit_data(world, "raid_debuff", _run(world, positional[0] if positional else None,
                                         spell, "preview" in options, timeout, target_field))
