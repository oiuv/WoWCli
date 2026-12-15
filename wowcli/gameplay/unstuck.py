"""Request the realm's normal character-stuck recovery and confirm its landing."""

import math
from time import monotonic

from wowcli.gameplay import hearthstone
from wowcli.session import emit_data


SPELL = 7355
DEFAULT_TIMEOUT = 25.0
USAGE = "usage: unstuck [confirm=1] [timeout=SECONDS]"


def recover(world, confirm, timeout):
    play, character = world.play, world.char_guid
    result = {"spell_id": SPELL, "preview": not confirm, "request_sent": False,
              "from": {"map_id": world.map_id, "position": world.pos}}
    if play.me() is None or world.pos is None or world.map_id is None:
        return dict(result, status="unavailable")
    if play.is_dead():
        return dict(result, status="dead")
    if play.on_taxi():
        return dict(result, status="on_taxi")
    if world._mguid() != character or play.pending_worldport is not None:
        return dict(result, status="movement_unavailable")
    if play.in_combat():
        return dict(result, status="in_combat")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_known")

    def cooldown(spell):
        return play.combat.blocking_cooldown(character, spell_id=spell, catalog=world.client_catalog)

    result["hearthstone_cooldown_before"] = cooldown(hearthstone.SPELL_ID)
    if timer := cooldown(SPELL):
        return dict(result, status="cooldown", cooldown=timer)
    if not confirm:
        return dict(result, status="ready")

    previous = play.teleport_arrival
    deadline = monotonic() + timeout
    cast = world.casts.run(world, SPELL, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")

    def same_character():
        return world.play is play and world.char_guid == character

    if not same_character():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def landing():
        current = play.teleport_arrival
        if (same_character() and current is not None and current is not previous
                and play.pending_worldport is None and current["map_id"] == world.map_id):
            return current
        return None

    play._wait(lambda: landing() is not None or not same_character(), max(0., deadline - monotonic()))
    if not same_character():
        return dict(result, status="session_changed")
    arrive = landing()
    result["hearthstone_cooldown"] = cooldown(hearthstone.SPELL_ID)
    return dict(result, status="arrived" if arrive else "arrival_unconfirmed", arrival=arrive)


def execute(world, args, options):
    if (len(args) != len(options) or set(options) - {"confirm", "timeout"}
            or options.get("confirm", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("unstuck timeout must be finite and positive")
    emit_data(world, "unstuck_result", recover(world, "confirm" in options, timeout))
