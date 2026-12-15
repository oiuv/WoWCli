"""Place ground healing spells and observe their triggered healing logs."""

import math

from wowcli.gameplay import casting, group_healing, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


# Build 18414 SpellEffect/SpellRadius entries for the triggered heals.
SPELLS = {
    73920: ("Healing Rain", 73921, 12.0),
    88685: ("Holy Word: Sanctuary", 88686, 8.0),
}
HOLY_WORD = 88625
SANCTUARY_CHAKRA = 81206
SPELLBOOK_IDS = {*SPELLS, HOLY_WORD}
CAST_RANGE = 40.0
DEFAULT_TIMEOUT = 8.0
DEFAULT_WAIT = 5.0
USAGE = ("usage: ground-heal SPELL_ID at=X,Y,Z|NAME_OR_GUID|@party1|self "
         "[preview=1] [timeout=SECONDS] [wait=SECONDS]")


def _observe(world, same_session, caster, tick, previous, wait):
    log = world.combat_log
    heals = []

    def collect():
        nonlocal previous
        if not same_session():
            return True
        batch = []
        for row in reversed(log.events):
            if row["sequence"] <= previous:
                break
            if row["type"] == "heal" and row["spell_id"] == tick and row["source_guid"] == caster:
                batch.append(row)
        heals.extend(reversed(batch))
        previous = log.sequence
        return False

    world.play._wait(collect, wait, step=0.1)
    return heals


def _summarize(heals):
    amounts = ("effective_amount", "overheal", "absorbed")
    totals = dict.fromkeys(amounts, 0)
    recipients = {}
    for event in heals:
        guid = event["target_guid"]
        row = recipients.setdefault(guid, {"guid": guid, "tick_count": 0, **dict.fromkeys(amounts, 0)})
        row["tick_count"] += 1
        for key in amounts:
            row[key] += event[key]
            totals[key] += event[key]
    status = next((status for key, status in zip(amounts, ("healed", "overhealed", "absorbed"))
                   if totals[key]), "zero_healing" if heals else "heal_unconfirmed")
    return dict(totals, status=status, heals=heals, recipients=list(recipients.values()))


def _run(world, spell, token, coordinates, preview, timeout, wait):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"requested_spell_id": spell, "preview": preview, "request_sent": False}
    if (play.me() is None or map_id is None or world.pos is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    override = spell_override(world, spell)
    effective = override["spell_id"] if override else spell
    if effective not in SPELLS:
        if spell == HOLY_WORD:
            return dict(result, status="chakra_required", required_aura_spell_id=SANCTUARY_CHAKRA)
        return dict(result, status="not_ground_heal")
    name, tick, radius = SPELLS[effective]

    anchor = None
    if token is not None:
        guid = targeting.resolve(world, token)
        anchor = play.objs.get(guid)
        if anchor is None or anchor.kind not in ("unit", "player"):
            return dict(result, status="anchor_not_visible")
        coordinates = world.pos if guid == caster else anchor.position()
        if coordinates is None:
            return dict(result, status="position_unavailable")
        result["anchor_guid"] = str(guid)
    distance = math.dist(world.pos, coordinates)
    result.update(spell_id=effective, spell_name=name, tick_spell_id=tick, radius_yards=radius,
                  map_id=map_id, center=coordinates, distance_yards=round(distance, 2),
                  cast_range_yards=CAST_RANGE)
    if distance >= CAST_RANGE:
        return dict(result, status="out_of_range")
    if preview:
        result["candidates"] = group_healing.preview_candidates(
            world, group_healing.group_members(world), coordinates, radius, anchor=anchor)
        cooldown = play.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def same_session():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    cast = world.casts.run(world, spell, None, timeout, destination=coordinates, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    heals = _observe(world, same_session, str(caster), tick, cast["combat_log_sequence"], wait)
    if not same_session():
        return dict(result, status="session_changed")
    return dict(result, observation_seconds=wait, **_summarize(heals))


def execute(world, args, positional, options):
    if (len(positional) + ("at" in options) != 2 or len(args) != len(positional) + len(options)
            or set(options) - {"at", "preview", "timeout", "wait"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    spell = positional[0]
    if not spell.isdecimal() or not 0 < int(spell) <= 0xFFFFFFFF:
        raise ValueError("expected a valid healing spell ID")
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", DEFAULT_WAIT))
    if not all(math.isfinite(value) and value > 0 for value in (timeout, wait)):
        raise ValueError("ground-heal timeout and wait must be finite and positive")
    center = casting.ground_destination(options["at"]) if "at" in options else None
    token = positional[1] if center is None else None
    emit_data(world, "ground_heal_result", _run(world, int(spell), token, center, "preview" in options, timeout, wait))
