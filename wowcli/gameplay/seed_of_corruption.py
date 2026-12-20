"""Plant Seed of Corruption and observe detonations and Soulburn spread."""

from collections import deque
from dataclasses import dataclass
import math
import time

from wowcli.gameplay import auras, reactions, spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


SPELL, EMPOWERED = 27243, 114790
DETONATIONS = {27285: SPELL, 87385: EMPOWERED}
SOULBURN, SOULBURN_PASSIVE, SOULBURN_OVERRIDE = 74434, 86664, 93313
CORRUPTION = 146739
SHARD_SLOT, SHARD_COST = 1, 100
RANGE = {"min": 0.0, "max": 40.0}
BASE_RADIUS = 10.0
DEFAULT_TIMEOUT = 8.0
DEFAULT_WATCH = 4.0
HISTORY_SECONDS = 30
REMOVAL_WINDOW = 0.6
CENTER_TOLERANCE = 3.0
USAGE = ("usage: seed-of-corruption [soulburn] TARGET [preview=1] [timeout=SECONDS] | "
         "seed-of-corruption status TARGET | seed-of-corruption watch TARGET [wait=SECONDS]")


def _seed(world, guid, spell):
    effect = auras.observed_aura(world.play.combat.auras.get(guid, {}), spell, world.char_guid)
    return effect if effect is not None and auras.reported_aura(effect)["remaining_ms"] != 0 else None


def _seed_view(effect):
    report = auras.reported_aura(effect)
    amounts = report["effect_amounts"]
    report["damage_to_detonate"] = amounts[2] if report["effect_mask"] & 4 and len(amounts) > 2 else None
    return report


def _shards(player, unit_start):
    if player.fields.get(unit_start + 0x020 + SHARD_SLOT):
        return player.fields.get(unit_start + 0x01A + SHARD_SLOT, 0)
    return None


def _override(world):
    replacement = spell_override(world, SPELL)
    if replacement is None and auras.active_self_aura(world, SOULBURN_OVERRIDE) is not None:
        replacement = {"spell_id": EMPOWERED, "override_aura_id": SOULBURN_OVERRIDE}
    return replacement


@dataclass
class Detonation:
    cast: dict
    seen: float
    checkpoint: int
    anchor: str | None
    anchor_source: str | None


@dataclass
class SeedRemoval:
    guid: str
    spell: int
    seen: float
    position: tuple | None


class SeedOfCorruption:
    def __init__(self):
        self.detonations = deque(maxlen=32)
        self.removals = deque(maxlen=32)

    def reset(self):
        self.detonations.clear()
        self.removals.clear()

    def _link(self, detonation):
        center = detonation.cast.get("destination", {}).get("xyz")
        spell = DETONATIONS[detonation.cast["spell_id"]]
        matches = [removal for removal in self.removals
                   if removal.spell == spell and abs(removal.seen - detonation.seen) <= REMOVAL_WINDOW
                   and (center is None or removal.position is None
                        or math.dist(center, removal.position) <= CENTER_TOLERANCE)]
        if len(matches) == 1:
            detonation.anchor = matches[0].guid
            detonation.anchor_source = "seed_removal"
            self.removals.remove(matches[0])

    def observe_auras(self, world, guid, before, current):
        target = world.play.objs.get(guid)
        now = time.monotonic()
        removed = {spell for spell in DETONATIONS.values()
                   if auras.observed_aura(before, spell, world.char_guid) is not None
                   and auras.observed_aura(current, spell, world.char_guid) is None}
        if not removed:
            return
        for spell in removed:
            self.removals.append(SeedRemoval(str(guid), spell, now, target.position() if target else None))
        for detonation in reversed(self.detonations):
            if now - detonation.seen > REMOVAL_WINDOW:
                break
            if detonation.anchor is None:
                self._link(detonation)

    def observe_cast(self, world, cast):
        if cast["spell_id"] not in DETONATIONS or cast["caster_guid"] != str(world.char_guid):
            return
        anchor = cast["target_guid"] if cast["target_guid"] != "0" else None
        detonation = Detonation(cast, time.monotonic(), world.combat_log.sequence, anchor,
                                "spell_target" if anchor else None)
        if anchor is None:
            self._link(detonation)
        self.detonations.append(detonation)

    def _latest(self, guid, *, since):
        cutoff = max(since, time.monotonic() - HISTORY_SECONDS)
        return next((entry for entry in reversed(self.detonations)
                     if entry.seen >= cutoff and entry.anchor == str(guid)), None)

    def _report_detonation(self, world, detonation):
        cast, previous = detonation.cast, detonation.checkpoint
        hits = set(cast["hits"]) - {str(world.char_guid)}
        damage = world.combat_log.spell_damage_since(world.char_guid, cast["spell_id"], previous,
                                                     targets=hits, method="spell")
        # Receipt order still distinguishes explosions stamped in the same clock tick.
        later = None
        for entry in reversed(self.detonations):
            if entry is detonation:
                break
            if entry.cast["spell_id"] == cast["spell_id"]:
                later = entry.checkpoint
        else:
            later = None
        if later is not None:
            damage = [row for row in damage if row["sequence"] <= later]
        corruption = []
        if cast["spell_id"] == 87385:
            for guid in sorted(hits):
                slots = world.play.combat.auras.get(int(guid), {})
                effect = auras.observed_aura(slots, CORRUPTION, world.char_guid)
                if effect is not None and effect[1] >= detonation.seen:
                    aura = auras.reported_aura(effect)
                    if aura["remaining_ms"] != 0:
                        corruption.append({"target_guid": guid, "aura": aura})
        return {"spell_id": cast["spell_id"], "source_target_guid": detonation.anchor,
                "anchor_source": detonation.anchor_source, "center": cast.get("destination", {}).get("xyz"),
                "hit_guids": sorted(hits), "misses": cast["misses"], "damage": damage,
                "corruption_observed": corruption, "age_ms": round((time.monotonic() - detonation.seen) * 1000)}

    def _watch(self, world, guid, active, wait, same_session):
        cutoff = max((effect[1] for effect in active), default=0)
        found = self._latest(guid, since=cutoff)
        if found is None and not active:
            return dict(status="seed_not_observed")
        if wait:
            def collected():
                current = self._latest(guid, since=cutoff)
                return (not same_session() or
                        (current is not None and time.monotonic() - current.seen >= 0.3))
            world.play._wait(collected, wait, step=0.05)
        if not same_session():
            return dict(status="session_changed")
        found = self._latest(guid, since=cutoff)
        if found is not None:
            return dict(status="detonated", detonation=self._report_detonation(world, found))
        remaining = any(_seed(world, guid, spell) is not None for spell in DETONATIONS.values())
        return dict(status="seed_active" if remaining else "detonation_not_observed")

    def run(self, world, action, token, preview, timeout, wait, unit_start, reaction_fields):
        play, caster, map_id = world.play, world.char_guid, world.map_id
        player = play.me()
        result = {"action": action, "preview": preview, "request_sent": False}
        if player is None or map_id is None or play.pending_worldport is not None:
            return dict(result, status="unavailable")

        def same_session():
            return (world.play is play and world.char_guid == caster and world.map_id == map_id
                    and play.pending_worldport is None and play.me() is player)

        guid = targeting.resolve(world, token)
        target = play.objs.get(guid)
        if target is None and action != "watch":
            return dict(result, status="target_not_visible")
        if not guid:
            return dict(result, status="target_not_visible")
        effects = {spell: effect for spell in DETONATIONS.values()
                   if (effect := _seed(world, guid, spell)) is not None}
        before = _shards(player, unit_start)
        result.update(target_guid=str(guid), seeds=[_seed_view(effect) for effect in effects.values()],
                      aura_baseline_received=guid in play.combat.complete_auras, shard_units_before=before)
        if action == "status":
            return dict(result, status="observed")
        if action == "watch":
            observed = self._watch(world, guid, effects.values(), wait, same_session)
            return dict(result, shard_units_observed=_shards(player, unit_start), **observed)

        if world.pos is None or play.is_dead() or play.on_taxi() or world._mguid() != caster:
            return dict(result, status="unavailable")
        if SPELL not in play.known_spells:
            return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
        if play.cast_control.active is not None:
            return dict(result, status="busy_casting", activity=play.cast_control.active.fields())
        if target.kind != "unit" or not target.alive() or not target.attackable():
            return dict(result, status="invalid_target")
        if reactions.Reactions(world, reaction_fields).describe(target)["from_you"]["reaction"] == "friendly":
            return dict(result, status="friendly_target")
        position = target.position()
        if position is None:
            return dict(result, status="position_unavailable")
        distance = math.dist(world.pos, position)
        bounds = spell_info.range_bounds(distance, player.combat_reach + target.combat_reach, 0, RANGE, target.entry)
        result.update(range=bounds, distance_yards=round(distance, 2), base_blast_radius_yards=BASE_RADIUS)
        if bounds["status"] != "in_range":
            return dict(result, status="out_of_range")

        override = _override(world)
        prepare = action == "soulburn" and override is None
        if prepare:
            if SOULBURN_PASSIVE not in play.known_spells or SOULBURN not in play.known_spells:
                return dict(result, status="soulburn_not_learned")
            if before is not None and before < SHARD_COST:
                return dict(result, status="insufficient_soul_shards")
            override = {"spell_id": EMPOWERED, "override_aura_id": SOULBURN_OVERRIDE}
        spell = override["spell_id"] if override else SPELL
        if spell not in DETONATIONS.values() or action == "soulburn" and spell != EMPOWERED:
            return dict(result, status="unexpected_variant", spell_id=spell, override=override)
        cost = play.combat.spell_costs.estimate_action(world, SPELL, unit_start, override)
        result.update(spell_id=spell, mode="soulburn" if spell == EMPOWERED else "normal", cost=cost,
                      will_activate_soulburn=prepare)
        if cost.get("status") == "estimated" and cost.get("sufficient") is False:
            return dict(result, status="insufficient_power")
        cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        if cooldown:
            return dict(result, status="cooldown", cooldown=cooldown)
        if preview:
            return dict(result, status="ready")

        deadline = time.monotonic() + timeout
        if prepare:
            burning = world.casts.run(world, SOULBURN, None, timeout, check_cooldown=True)
            result.update(soulburn_cast=burning, request_sent=burning["status"] != "cooldown")
            if not same_session():
                return dict(result, status="session_changed")
            if burning["status"] != "executed":
                return dict(result, status=burning["status"])
            play._wait(lambda: not same_session() or auras.active_self_aura(world, SOULBURN_OVERRIDE) is not None,
                       max(0.0, deadline - time.monotonic()), step=0.05)
            if not same_session():
                return dict(result, status="session_changed")
            if auras.active_self_aura(world, SOULBURN_OVERRIDE) is None:
                return dict(result, status="soulburn_unconfirmed", shard_units_observed=_shards(player, unit_start))

        if time.monotonic() >= deadline:
            return dict(result, status="timed_out")
        if play.objs.get(guid) is not target or not target.alive():
            return dict(result, status="target_unavailable")
        started = time.monotonic()
        cast = world.casts.run(world, SPELL, guid, max(0.0, deadline - started), check_cooldown=True,
                               fallback_override=override)
        result.update(cast=cast, request_sent=result["request_sent"] or cast["status"] != "cooldown")
        if not same_session():
            return dict(result, status="session_changed")
        if cast["status"] != "executed":
            return dict(result, status=cast["status"])
        if cast["spell_id"] != spell:
            return dict(result, status="unexpected_variant")
        if str(guid) not in cast["hits"]:
            return dict(result, status="target_not_hit")

        def applied():
            return (not same_session() or self._latest(guid, since=started) is not None
                    or auras.observed_change(effects.get(spell), _seed(world, guid, spell)) is not None)

        play._wait(applied, max(0.0, deadline - time.monotonic()), step=0.05)
        if not same_session():
            return dict(result, status="session_changed")
        current = _seed(world, guid, spell)
        found = self._latest(guid, since=started)
        result["shard_units_observed"] = _shards(player, unit_start)
        if found is not None:
            return dict(result, status="detonated", detonation=self._report_detonation(world, found))
        change = auras.observed_change(effects.get(spell), current)
        return dict(result, status=change or "aura_unconfirmed", seed_after=_seed_view(current) if current else None)

    def execute(self, world, args, positional, options, unit_start, reaction_fields):
        named = {"soulburn", "status", "watch"}
        action = positional[0] if positional and positional[0] in named else "cast"
        allowed = {"watch": {"wait"}, "status": set()}.get(action, {"preview", "timeout"})
        if (len(positional) != (1 if action == "cast" else 2)
                or len(args) != len(positional) + len(options) or options.keys() - allowed
                or options.get("preview", "1") != "1"):
            raise ValueError(USAGE)
        timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
        wait = float(options.get("wait", DEFAULT_WATCH if action == "watch" else 0))
        if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(wait) or wait < 0:
            raise ValueError("seed-of-corruption timeout must be positive and wait must be nonnegative and finite")
        result = self.run(world, action, positional[-1], "preview" in options, timeout, wait, unit_start, reaction_fields)
        emit_data(world, "seed_of_corruption", result)
