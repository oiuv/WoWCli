"""Cast healing auras and track their changes and triggered heals."""

import math
import time
from collections import deque
from dataclasses import dataclass

from wowcli.gameplay import auras, combat_log, spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


@dataclass(frozen=True)
class HealingAuraProfile:
    spell: int
    heal: int
    auras: dict[int, int]
    instant_spell: int | None = None
    instant_proc: int | None = None
    steady_mode: str = "on_damage"
    required_aura: int | None = None
    range_yards: float = 40.0
    tracks_charges: bool = True
    replaces_other_targets: bool = False

    def mode(self, spell):
        return "instant" if spell == self.instant_spell else self.steady_mode


SPELLS = {
    "prayer-of-mending": HealingAuraProfile(33076, 33110, {33076: 41635, 123259: 123262}, 123259, 123267),
    "earth-shield": HealingAuraProfile(974, 379, {974: 974}),
    "renewing-mist": HealingAuraProfile(115151, 119611, {115151: 119611}, steady_mode="periodic", required_aura=115070),
    "beacon-of-light": HealingAuraProfile(53563, 53652, {53563: 53563}, steady_mode="transfer",
                                         range_yards=60.0, tracks_charges=False, replaces_other_targets=True),
}
DEFAULT_TIMEOUT = 5.0
USAGE = ("usage: {} [TARGET [preview=1] [timeout=SECONDS] | "
         "status [since=SEQUENCE] [wait=SECONDS]]")


class HealingAuras:
    def __init__(self, verb):
        self.verb = verb
        self.profile = SPELLS[verb]
        self.carrier_auras = frozenset(self.profile.auras.values())
        self.sequence = 0
        self.events = deque(maxlen=128)

    def _own_auras(self, slots, caster):
        owner = str(caster)
        return {aura["spell_id"]: (slot, stamp, aura) for slot, (stamp, aura) in slots.items()
                if aura["spell_id"] in self.carrier_auras and aura["caster_guid"] == owner}

    def _record(self, row):
        self.sequence += 1
        self.events.append(dict(row, sequence=self.sequence))

    def observe_auras(self, caster, target, previous, updated):
        before = self._own_auras(previous, caster)
        after = self._own_auras(updated, caster)
        for spell in sorted(before.keys() | after.keys()):
            old, new = before.get(spell), after.get(spell)
            previous_charges = old[2]["stacks_or_charges"] if old else None
            charges = new[2]["stacks_or_charges"] if new else None
            if new is None:
                change = "removed"
            elif self.profile.tracks_charges and old is not None and charges != previous_charges:
                change = "charges_changed"
            else:
                change = auras.observed_change(old, new)
            if change:
                row = {"type": "aura", "action": change, "spell_id": spell, "target_guid": str(target),
                       "source_guid": str(caster)}
                if self.profile.tracks_charges:
                    row.update(charges=charges, previous_charges=previous_charges)
                self._record(row)

    def observe_heal(self, caster, row):
        if row["spell_id"] == self.profile.heal and row["source_guid"] == str(caster):
            self._record(dict(row, combat_sequence=row["sequence"]))

    def carriers(self, world):
        carriers = []
        for guid, slots in world.play.combat.auras.items():
            if guid not in world.play.objs:
                continue
            for observed in self._own_auras(slots, world.char_guid).values():
                aura = auras.reported_aura(observed)
                if aura["remaining_ms"] != 0:
                    row = {"target_guid": str(guid), "aura": aura}
                    if self.profile.tracks_charges:
                        row["charges"] = aura["stacks_or_charges"]
                    carriers.append(row)
        return carriers

    def _snapshot(self, world, since):
        earliest = self.events[0]["sequence"] - 1 if self.events else self.sequence
        since = earliest if since is None else since
        events = [row for row in self.events if row["sequence"] > since]
        return {"carriers": self.carriers(world), "events": events, "since_sequence": since, "last_sequence": self.sequence,
                "history_complete": since >= earliest,
                "healing": combat_log.healing_totals(row for row in events if row["type"] == "heal")}

    def _status(self, world, result, since, wait, same_session):
        if since is not None and since > self.sequence:
            raise ValueError(f"since must be a {self.verb} sequence from this session")
        if since is None:
            since = self.events[0]["sequence"] - 1 if self.events else self.sequence
        if wait:
            world.play._wait(lambda: not same_session(), wait, step=0.1)
        if not same_session():
            return dict(result, status="session_changed")
        return dict(result, status="observed", **self._snapshot(world, since))

    def _cast(self, world, result, token, preview, timeout, same_session):
        play, caster = world.play, world.char_guid
        if (world.pos is None or play.is_dead() or play.on_taxi() or world._mguid() != caster):
            return dict(result, status="unavailable")
        profile = self.profile
        if profile.spell not in play.known_spells:
            return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

        if profile.required_aura is not None and not auras.active_self_aura(world, profile.required_aura):
            return dict(result, status="stance_required", required_aura_id=profile.required_aura)
        fallback = None
        if profile.instant_proc is not None and auras.active_self_aura(world, profile.instant_proc):
            fallback = {"spell_id": profile.instant_spell, "override_aura_id": profile.instant_proc}
        override = spell_override(world, profile.spell) or fallback
        expected = override["spell_id"] if override else profile.spell
        if expected not in profile.auras:
            return dict(result, status="unsupported_spell", spell_id=expected)
        result.update(spell_id=expected, mode=profile.mode(expected))

        guid = targeting.resolve(world, token)
        target = play.objs.get(guid)
        if target is None or target.kind not in ("player", "unit"):
            return dict(result, status="target_not_visible")
        result["target_guid"] = str(guid)
        if not target.alive():
            return dict(result, status="target_dead")
        pos = world.pos if guid == caster else target.position()
        if pos is None:
            return dict(result, status="position_unavailable")
        bounds = spell_info.range_bounds(math.dist(world.pos, pos), play.me().combat_reach + target.combat_reach,
                                         0, {"min": 0., "max": profile.range_yards}, target.entry)
        result["range"] = bounds
        if bounds["status"] != "in_range":
            return dict(result, status="out_of_range")
        if preview:
            cooldown = play.combat.blocking_cooldown(caster, spell_id=expected, catalog=world.client_catalog,
                                                     include_spell_estimates=True)
            return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

        previous = set()
        if profile.replaces_other_targets:
            previous = {row["target_guid"] for row in self.carriers(world) if row["target_guid"] != str(guid)}
        checkpoint = self.sequence
        deadline = time.monotonic() + timeout
        cast = world.casts.run(world, profile.spell, guid, timeout, check_cooldown=True, fallback_override=fallback)
        result.update(cast=cast, request_sent=cast["status"] != "cooldown", history_checkpoint=checkpoint)
        if not same_session():
            return dict(result, status="session_changed")
        if cast["status"] != "executed":
            return dict(result, status=cast["status"])
        actual = cast["spell_id"]
        if actual not in profile.auras:
            return dict(result, status="unexpected_spell")
        result.update(spell_id=actual, mode=profile.mode(actual))
        if str(guid) not in cast["hits"]:
            return dict(result, status="target_not_hit")

        applied = healed = False
        removed = set()

        def seen():
            nonlocal applied, healed
            if not same_session():
                return True
            for row in reversed(self.events):
                if row["sequence"] <= checkpoint:
                    break
                if row["target_guid"] != str(guid):
                    if row["target_guid"] in previous and row["type"] == "aura" and row["action"] == "removed":
                        removed.add(row["target_guid"])
                    continue
                if row["type"] == "aura" and row["spell_id"] == profile.auras[actual] and row["action"] != "removed":
                    applied = True
                elif row["type"] == "heal":
                    healed = True
            return healed if actual == profile.instant_spell else applied and previous <= removed

        play._wait(seen, max(0., deadline - time.monotonic()), step=0.05)
        if not same_session():
            return dict(result, status="session_changed")
        status = "healing_observed" if actual == profile.instant_spell and healed else "applied" if applied else "aura_unconfirmed"
        if profile.replaces_other_targets:
            result.update(replaced_guids=sorted(removed), unconfirmed_previous_guids=sorted(previous - removed))
        return dict(result, status=status, **self._snapshot(world, checkpoint))

    def execute(self, world, args, positional, options):
        status = positional in ([], ["status"])
        allowed = {"since", "wait"} if status else {"preview", "timeout"}
        if (len(positional) > 1 or (not positional and options) or len(args) != len(positional) + len(options)
                or options.keys() - allowed or options.get("preview", "1") != "1"):
            raise ValueError(USAGE.format(self.verb))
        since = options.get("since")
        if since is not None and not since.isdecimal():
            raise ValueError(USAGE.format(self.verb))
        wait = float(options.get("wait", 0))
        timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
        if not math.isfinite(wait) or wait < 0 or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError(f"{self.verb} requires a finite positive timeout and a finite nonnegative wait")

        play, caster, map_id = world.play, world.char_guid, world.map_id
        preview = "preview" in options
        result = {"action": "status" if status else "cast", "preview": preview, "request_sent": False, "spell_id": self.profile.spell}

        def same_session():
            return (world.play is play and world.char_guid == caster and world.map_id == map_id
                    and play.pending_worldport is None)

        if play.me() is None or map_id is None or not same_session():
            result["status"] = "unavailable"
        elif status:
            result = self._status(world, result, int(since) if since is not None else None, wait, same_session)
        else:
            result = self._cast(world, result, positional[0], preview, timeout, same_session)
        emit_data(world, self.verb.replace("-", "_"), result)
