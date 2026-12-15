"""Use personal escape spells and observe their effects and combat state."""

import math
import time

from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


SPELLS = {
    66: ("Invisibility", (32612,)),
    5384: ("Feign Death", (5384,)),
    58984: ("Shadowmeld", (58984,)),
    110959: ("Greater Invisibility", (110960,)),
}
DEFAULT_TIMEOUT = 8.0
USAGE = "usage: combat-escape [SPELL_ID [preview=1] [timeout=SECONDS]]"


def _spell(spell):
    name, auras = SPELLS[spell]
    return {"spell_id": spell, "name": name, "effect_aura_ids": auras,
            "fade_aura_id": 66 if spell == 66 else None}


def _auras(play, guid, effect_ids):
    return {a["spell_id"]: a for a in play.combat.snapshot(guid)["auras"]
            if a["spell_id"] in effect_ids and a["caster_guid"] == str(guid) and a["remaining_ms"] != 0}


def _run(world, spell, preview, timeout):
    play, guid, map_id = world.play, world.char_guid, world.map_id
    result = {"preview": preview, "request_sent": False, "spellbook_seen": play.spellbook_seen,
              "spells": [_spell(s) for s in SPELLS if s in play.known_spells]}
    if play.me() is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    before = play.in_combat()
    result["in_combat_before"] = before
    if spell is None:
        return dict(result, status="observed")
    if spell not in play.known_spells:
        status = "spell_not_learned" if play.spellbook_seen else "spellbook_unavailable"
        return dict(result, status=status)
    override = spell_override(world, spell)
    effective = override["spell_id"] if override else spell
    if effective not in SPELLS:
        return dict(result, status="replacement_unsupported", replacement=override)
    selected = _spell(effective)
    result.update(selected_spell=selected, requested_spell_id=spell)
    if play.is_dead() or play.on_taxi() or world._mguid() != guid:
        return dict(result, status="unavailable")

    effect_ids = set(selected["effect_aura_ids"])
    fade = selected["fade_aura_id"]
    observed_ids = effect_ids | ({fade} if fade else set())
    current = _auras(play, guid, observed_ids)
    if current:
        return dict(result, status="already_active", auras=list(current.values()))
    cooldown = play.combat.blocking_cooldown(guid, spell_id=effective, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")

    def same_session():
        return (world.play is play and world.char_guid == guid and world.map_id == map_id
                and play.pending_worldport is None and play.me() is not None)

    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] in {"rejected", "cooldown"}:
        return dict(result, status=cast["status"])

    seen = {}

    def finished():
        if not same_session() or play.is_dead():
            return True
        active = _auras(play, guid, observed_ids)
        seen.update(active)
        if effect_ids.intersection(active):
            return not before or not play.in_combat()
        # The initial Invisibility aura can disappear just before the full aura arrives.
        return bool(effect_ids.intersection(seen))

    play._wait(finished, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    active = _auras(play, guid, observed_ids)
    seen.update(active)
    after = play.in_combat()
    if play.is_dead():
        status = "character_died"
    elif effect_ids.intersection(active):
        if before:
            status = "combat_continues" if after else "escaped"
        else:
            status = "effect_active"
    elif effect_ids.intersection(seen):
        status = "effect_ended"
    elif fade in active:
        status = "fading"
    elif fade in seen:
        status = "fade_ended_unconfirmed"
    else:
        status = "effect_unconfirmed" if cast["status"] == "executed" else cast["status"]
    return dict(result, status=status, in_combat_after=after, active_auras=list(active.values()),
                observed_aura_ids=sorted(seen))


def execute(world, args, positional, options):
    if (len(positional) > 1 or (args and not positional) or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    spell = int(positional[0]) if positional and positional[0].isdecimal() else None
    if positional and spell not in SPELLS:
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("combat-escape timeout must be finite and positive")
    emit_data(world, "combat_escape", _run(world, spell, "preview" in options, timeout))
