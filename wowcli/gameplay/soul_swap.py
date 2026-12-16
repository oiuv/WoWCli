"""Copy an Affliction Warlock's damage-over-time effects with Soul Swap."""

from dataclasses import dataclass
import math
import time

from wowcli.gameplay import auras, reactions, spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


SPELL, HELD, EXHALE = 86121, 86211, 86213
SOULBURN, EMPOWERED_AURA, EMPOWERED_CAST = 74434, 104251, 119678
EMPOWERED_DOTS = {980, 146739, 30108}
# The normal marker also matches the Warlock's Seed of Corruption and Doom.
COPYABLE = EMPOWERED_DOTS | {172, 603, 27243, 114790}
SHARD_SLOT, SHARD_COST = 1, 100
DEFAULT_TIMEOUT = 8.0
USAGE = ("usage: soul-swap status | soul-swap inhale|exhale|soulburn TARGET [preview=1] [timeout=SECONDS] | "
         "soul-swap copy SOURCE TARGET [preview=1] [timeout=SECONDS]")


@dataclass
class HeldEffects:
    aura_key: tuple
    source_guid: int
    dots: dict


def _dot_slots(world, guid):
    slots = world.play.combat.auras.get(guid, {})
    return {spell: effect for spell in COPYABLE
            if (effect := auras.observed_aura(slots, spell, world.char_guid)) is not None
            and auras.reported_aura(effect)["remaining_ms"] != 0}


def _dot_view(effects):
    return [auras.reported_aura(effects[spell]) for spell in sorted(effects)]


def _changed(previous, current):
    if previous is None or previous[0] != current[0]:
        return True
    if previous[1] == current[1]:
        return False
    old, new = previous[2]["remaining_ms"], current[2]["remaining_ms"]
    if old is None or new is None:
        return old != new
    # Copying onto an existing effect can shorten it as well as extend it.
    return abs(current[1] - previous[1] + (new - old) / 1000) > 0.1


def _target(world, token, relations):
    guid = targeting.resolve(world, token)
    unit = world.play.objs.get(guid)
    if unit is None:
        return None, {"status": "target_not_visible"}
    view = {"guid": str(guid), "entry": unit.entry}
    if unit.kind != "unit" or not unit.alive() or not unit.attackable():
        return unit, dict(view, status="invalid_target")
    if relations.describe(unit)["from_you"]["reaction"] == "friendly":
        return unit, dict(view, status="friendly_target")
    position = unit.position()
    if position is None or world.pos is None:
        return unit, dict(view, status="position_unavailable")
    distance = math.dist(world.pos, position)
    reach = world.play.me().combat_reach + unit.combat_reach
    bounds = spell_info.range_bounds(distance, reach, 0, {"min": 0.0, "max": 40.0}, unit.entry)
    return unit, dict(view, status=bounds["status"], range=bounds, distance_yards=round(distance, 2))


class SoulSwap:
    def __init__(self):
        self.held = None

    def _state(self, world):
        held = auras.active_self_aura(world, HELD)
        if self.held is not None and (held is None or self.held.aura_key != held[:2]):
            self.held = None
        return held, auras.active_self_aura(world, EMPOWERED_AURA)

    def _inhale(self, world, unit, source_dots, deadline, same_session):
        play = world.play
        cast = world.casts.run(world, SPELL, unit.guid, max(0.0, deadline - time.monotonic()),
                               check_cooldown=True)
        result = {"inhale_cast": cast, "request_sent": cast["status"] != "cooldown"}
        if not same_session():
            return dict(result, status="session_changed")
        if cast["status"] != "executed":
            return dict(result, status=cast["status"])
        if cast["spell_id"] != SPELL or str(unit.guid) not in cast["hits"]:
            return dict(result, status="inhale_unconfirmed")
        play._wait(lambda: not same_session() or auras.active_self_aura(world, HELD) is not None,
                   max(0.0, deadline - time.monotonic()), step=0.04)
        if not same_session():
            return dict(result, status="session_changed")
        held = auras.active_self_aura(world, HELD)
        if held is None:
            return dict(result, status="hold_unconfirmed")
        self.held = HeldEffects(held[:2], unit.guid, source_dots)
        return dict(result, status="inhaled", held=auras.reported_aura(held), captured=_dot_view(source_dots))

    def _apply(self, world, unit, spell, effect, expected, deadline, same_session):
        play = world.play
        before = _dot_slots(world, unit.guid)
        cast = world.casts.run(world, SPELL, unit.guid, max(0.0, deadline - time.monotonic()),
                               check_cooldown=True, fallback_override={"spell_id": spell, "override_aura_id": effect})
        result = {"cast": cast, "request_sent": cast["status"] != "cooldown"}
        if not same_session():
            return dict(result, status="session_changed")
        if cast["status"] != "executed":
            return dict(result, status=cast["status"])
        if cast["spell_id"] != spell or str(unit.guid) not in cast["hits"]:
            return dict(result, status="target_not_hit" if cast["spell_id"] == spell else "replacement_unconfirmed")

        observed = {}

        def sample():
            if not same_session() or play.objs.get(unit.guid) is not unit:
                return True
            for dot, current in _dot_slots(world, unit.guid).items():
                if dot not in observed and _changed(before.get(dot), current):
                    observed[dot] = current
            consumed = auras.active_self_aura(world, effect) is None
            return bool(observed) and (expected is None or expected <= observed.keys()) and consumed

        play._wait(sample, max(0.0, deadline - time.monotonic()), step=0.04)
        if not same_session():
            return dict(result, status="session_changed")
        held = self.held
        self._state(world)
        consumed = auras.active_self_aura(world, effect) is None
        missing = sorted(expected - observed.keys()) if expected is not None else None
        status = ("copied" if spell == EXHALE else "applied") if observed and not missing and consumed else (
            "partially_observed" if observed else "effects_unconfirmed")
        result.update(status=status, effects=_dot_view(observed), missing_effect_ids=missing, consumed=consumed)
        if spell == EXHALE and held:
            result["source_guid"] = str(held.source_guid)
            result["source_effects_after"] = (_dot_view(_dot_slots(world, held.source_guid))
                                              if held.source_guid in play.objs else None)
        return result

    def run(self, world, action, tokens, preview, timeout, power_field, reaction_fields):
        play, caster, map_id = world.play, world.char_guid, world.map_id
        me = play.me()
        result = {"action": action, "spell_id": SPELL, "preview": preview, "request_sent": False}
        if (me is None or map_id is None or play.pending_worldport is not None or play.is_dead()
                or play.on_taxi() or world._mguid() != caster):
            return dict(result, status="unavailable")
        if SPELL not in play.known_spells:
            return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

        held, empowered = self._state(world)
        shards = me.fields.get(power_field + SHARD_SLOT)
        result.update(held=auras.reported_aura(held) if held is not None else None, soulburn=empowered is not None,
                      shard_units=shards, source_guid=str(self.held.source_guid) if self.held else None)
        if action == "status":
            return dict(result, status="holding" if held else "empowered" if empowered else "idle")
        if play.cast_control.active is not None:
            return dict(result, status="busy_casting", activity=play.cast_control.active.fields())
        if action == "exhale" and held is None:
            return dict(result, status="nothing_held")
        if action != "exhale" and held is not None:
            return dict(result, status="already_holding")
        if action != "soulburn" and empowered is not None:
            return dict(result, status="soulburn_active")
        if action == "soulburn" and empowered is None:
            if SOULBURN not in play.known_spells:
                return dict(result, status="soulburn_not_learned")
            if shards is not None and shards < SHARD_COST:
                return dict(result, status="insufficient_soul_shards")

        relations = reactions.Reactions(world, reaction_fields)
        targets = [_target(world, token, relations) for token in tokens]
        result["targets"] = [view for _, view in targets]
        for _, view in targets:
            if view["status"] != "in_range":
                return dict(result, status=view["status"])
        source, destination = targets[0][0], targets[-1][0]
        if (action == "copy" and source is destination
                or action == "exhale" and self.held and self.held.source_guid == destination.guid):
            return dict(result, status="same_target")
        source_dots = _dot_slots(world, source.guid) if action in ("inhale", "copy") else {}
        if action in ("inhale", "copy"):
            result["source_effects"] = _dot_view(source_dots)
            if not source_dots:
                return dict(result, status="no_copyable_effects_observed")

        effective = {"copy": SPELL, "inhale": SPELL, "exhale": EXHALE, "soulburn": EMPOWERED_CAST}[action]
        if preview:
            cooldown = play.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                                     include_spell_estimates=True)
            return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

        def same_session():
            return (world.play is play and world.char_guid == caster and world.map_id == map_id
                    and play.pending_worldport is None)

        deadline = time.monotonic() + timeout
        if action in ("inhale", "copy"):
            result.update(self._inhale(world, source, source_dots, deadline, same_session))
            if action == "inhale" or result["status"] != "inhaled":
                return result

        if action == "soulburn":
            if empowered is None:
                cast = world.casts.run(world, SOULBURN, None, max(0.0, deadline - time.monotonic()), check_cooldown=True)
                result.update(soulburn_cast=cast, request_sent=cast["status"] != "cooldown")
                if not same_session():
                    return dict(result, status="session_changed")
                if cast["status"] != "executed":
                    return dict(result, status=cast["status"])
                play._wait(lambda: not same_session() or auras.active_self_aura(world, EMPOWERED_AURA) is not None,
                           max(0.0, deadline - time.monotonic()), step=0.04)
                if not same_session():
                    return dict(result, status="session_changed")
                if auras.active_self_aura(world, EMPOWERED_AURA) is None:
                    return dict(result, status="soulburn_unconfirmed")
            expected, replacement, effect = EMPOWERED_DOTS, EMPOWERED_CAST, EMPOWERED_AURA
        else:
            expected = set(self.held.dots) if self.held else None
            replacement, effect = EXHALE, HELD
            marker = auras.active_self_aura(world, HELD)
            if marker is None:
                return dict(result, status="hold_expired")

            def ready():
                return (not same_session() or auras.active_self_aura(world, HELD) is None
                        or time.monotonic() >= marker[1] + 1.5)

            play._wait(ready, max(0.0, deadline - time.monotonic()), step=0.04)
            if not same_session():
                return dict(result, status="session_changed")
            if auras.active_self_aura(world, HELD) is None:
                return dict(result, status="hold_expired")

        if play.objs.get(destination.guid) is not destination or not destination.alive():
            return dict(result, status="target_unavailable")
        if time.monotonic() >= deadline:
            return dict(result, status="timed_out")
        override = spell_override(world, SPELL)
        if override is not None and override["spell_id"] != replacement:
            return dict(result, status="unexpected_override", override=override)
        applied = self._apply(world, destination, replacement, effect, expected, deadline, same_session)
        sent = result["request_sent"] or applied["request_sent"]
        result.update(applied, request_sent=sent)
        return result

    def execute(self, world, args, positional, options, power_field, reaction_fields):
        if (not positional or len(args) != len(positional) + len(options)
                or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
            raise ValueError(USAGE)
        action, *tokens = positional
        counts = {"status": 0, "inhale": 1, "exhale": 1, "copy": 2, "soulburn": 1}
        if counts.get(action) != len(tokens) or (action == "status" and options):
            raise ValueError(USAGE)
        timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("soul-swap timeout must be finite and positive")
        result = self.run(world, action, tokens, "preview" in options, timeout, power_field, reaction_fields)
        emit_data(world, "soul_swap", result)
