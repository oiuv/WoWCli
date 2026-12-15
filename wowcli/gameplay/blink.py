"""Cast Blink and confirm the realm's same-map displacement."""

import math
import time

from wowcli.gameplay import auras
from wowcli.session import emit_data


SPELL = 1953
MOMENTUM = 56384
RAPID_DISPLACEMENT = 146659
DEFAULT_TIMEOUT = 4.0
USAGE = "usage: blink [preview=1] [timeout=SECONDS]"


def _charge_timer(world):
    rows = world.spell_charges.snapshot(spell=SPELL)["charges"]
    return rows[0] if rows else {"source": "unknown", "consumed": None}


def _charges(charge, glyph):
    if glyph is None:
        return None
    row = auras.reported_aura(glyph)
    amounts = row["effect_amounts"]
    maximum = int(amounts[0]) if row["effect_mask"] & 1 and amounts and amounts[0] > 0 else None
    used = charge["consumed"]
    return dict(charge, max_charges=maximum,
                available=max(0, maximum - used) if maximum is not None and used is not None else None)


def _run(world, preview, timeout):
    play, guid, map_id = world.play, world.char_guid, world.map_id
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
    if (play.me() is None or map_id is None or world.pos is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != guid):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    glyph = auras.active_self_aura(world, RAPID_DISPLACEMENT)
    charge = _charge_timer(world)
    charges = _charges(charge, glyph)
    origin = {"map_id": map_id, "position": world.pos, "facing": world.orientation}
    momentum = auras.active_self_aura(world, MOMENTUM) is not None
    result.update(origin=origin, direction="movement" if momentum else "facing",
                  rapid_displacement=glyph is not None, charges_before=charges)

    if charges is not None and charges["available"] == 0:
        return dict(result, status="charges_depleted")
    cooldown = play.combat.blocking_cooldown(guid, spell_id=SPELL, catalog=world.client_catalog,
                                            include_spell_estimates=True)
    # Without the glyph, the realm starts a category cooldown with the same interval as Blink's charge timer.
    if glyph is None and (cooldown is None or cooldown.get("global_cooldown")):
        remaining = charge.get("next_charge_remaining_ms")
        if remaining:
            cooldown = {"spell_id": SPELL, "remaining_ms": remaining,
                        "estimated": charge["source"] != "realm", "source": charge["source"]}
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="readiness_unconfirmed" if charges is not None and charges["available"] is None else "ready")

    previous_arrival = play.teleport_arrival
    deadline = time.monotonic() + timeout

    def same_context():
        return (world.play is play and world.char_guid == guid and world.map_id == map_id
                and play.pending_worldport is None)

    def landing():
        arrival = play.teleport_arrival
        if (arrival is not None and arrival is not previous_arrival
                and arrival["kind"] == "same_map" and arrival["map_id"] == map_id):
            return arrival
        return None

    cast = world.casts.run(world, SPELL, guid, timeout)
    result.update(cast=cast, request_sent=True)
    if not same_context():
        return dict(result, status="context_changed")
    result["charges_after"] = _charges(_charge_timer(world), auras.active_self_aura(world, RAPID_DISPLACEMENT))
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    play._wait(lambda: not same_context() or landing() is not None,
               max(0., deadline - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="context_changed")
    arrival = landing()
    if arrival is None:
        return dict(result, status="arrival_unconfirmed")
    distance = math.dist(origin["position"], arrival["position"])
    return dict(result, status="arrived" if distance > 0.1 else "no_displacement",
                arrival=arrival, distance_yards=round(distance, 2))


def execute(world, args, positional, options):
    if (positional or len(args) != len(options) or options.keys() - {"preview", "timeout"}
            or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(USAGE)
    emit_data(world, "blink_result", _run(world, "preview" in options, timeout))
