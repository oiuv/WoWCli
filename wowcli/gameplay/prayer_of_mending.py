"""Cast Prayer of Mending and follow its observed carriers and heals."""

import math
import time
from collections import deque

from wowcli.gameplay import auras, combat_log, spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


SPELL = 33076
INSIGHT_SPELL = 123259
INSIGHT_PROC = 123267
HEAL = 33110
CASTS = {SPELL: (41635, "on_damage"), INSIGHT_SPELL: (123262, "instant")}
CARRIER_AURAS = {aura for aura, _ in CASTS.values()}
DEFAULT_TIMEOUT = 5.0
FRIENDLY_RANGE = {"min": 0., "max": 40.}
USAGE = ("usage: prayer-of-mending [TARGET [preview=1] [timeout=SECONDS] | "
         "status [since=SEQUENCE] [wait=SECONDS]]")


def _own_auras(slots, caster):
    owner = str(caster)
    return {aura["spell_id"]: (slot, stamp, aura) for slot, (stamp, aura) in slots.items()
            if aura["spell_id"] in CARRIER_AURAS and aura["caster_guid"] == owner}


class PrayerOfMending:
    def __init__(self):
        self.sequence = 0
        self.events = deque(maxlen=128)

    def _record(self, row):
        self.sequence += 1
        self.events.append(dict(row, sequence=self.sequence))

    def observe_auras(self, caster, target, previous, updated):
        before = _own_auras(previous, caster)
        after = _own_auras(updated, caster)
        for spell in sorted(before.keys() | after.keys()):
            old, new = before.get(spell), after.get(spell)
            previous_charges = old[2]["stacks_or_charges"] if old else None
            charges = new[2]["stacks_or_charges"] if new else None
            if new is None:
                change = "removed"
            elif old is not None and charges != previous_charges:
                change = "charges_changed"
            else:
                change = auras.observed_change(old, new)
            if change:
                self._record({"type": "aura", "action": change, "spell_id": spell, "target_guid": str(target),
                              "source_guid": str(caster), "charges": charges, "previous_charges": previous_charges})

    def observe_heal(self, caster, row):
        if row["spell_id"] == HEAL and row["source_guid"] == str(caster):
            self._record(dict(row, combat_sequence=row["sequence"]))

    def _snapshot(self, world, since):
        earliest = self.events[0]["sequence"] - 1 if self.events else self.sequence
        since = earliest if since is None else since
        events = [row for row in self.events if row["sequence"] > since]
        carriers = []
        for guid, slots in world.play.combat.auras.items():
            if guid not in world.play.objs:
                continue
            for observed in _own_auras(slots, world.char_guid).values():
                aura = auras.reported_aura(observed)
                if aura["remaining_ms"] != 0:
                    carriers.append({"target_guid": str(guid), "charges": aura["stacks_or_charges"], "aura": aura})
        return {"carriers": carriers, "events": events, "since_sequence": since, "last_sequence": self.sequence,
                "history_complete": since >= earliest,
                "healing": combat_log.healing_totals(row for row in events if row["type"] == "heal")}

    def _status(self, world, result, since, wait, same_session):
        if since is not None and since > self.sequence:
            raise ValueError("since must be a Prayer of Mending sequence from this session")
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
        if SPELL not in play.known_spells:
            return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

        observed = auras.observed_aura(play.combat.auras.get(caster, {}), INSIGHT_PROC, caster)
        fallback = None
        if observed and auras.reported_aura(observed)["remaining_ms"] != 0:
            fallback = {"spell_id": INSIGHT_SPELL, "override_aura_id": INSIGHT_PROC}
        override = spell_override(world, SPELL) or fallback
        expected = override["spell_id"] if override else SPELL
        if expected not in CASTS:
            return dict(result, status="unsupported_spell", spell_id=expected)
        result.update(spell_id=expected, mode=CASTS[expected][1])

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
                                         0, FRIENDLY_RANGE, target.entry)
        result["range"] = bounds
        if bounds["status"] != "in_range":
            return dict(result, status="out_of_range")
        if preview:
            cooldown = play.combat.blocking_cooldown(caster, spell_id=expected, catalog=world.client_catalog,
                                                     include_spell_estimates=True)
            return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

        checkpoint = self.sequence
        deadline = time.monotonic() + timeout
        cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True, fallback_override=fallback)
        result.update(cast=cast, request_sent=cast["status"] != "cooldown", history_checkpoint=checkpoint)
        if not same_session():
            return dict(result, status="session_changed")
        if cast["status"] != "executed":
            return dict(result, status=cast["status"])
        actual = cast["spell_id"]
        if actual not in CASTS:
            return dict(result, status="unexpected_spell")
        result.update(spell_id=actual, mode=CASTS[actual][1])
        if str(guid) not in cast["hits"]:
            return dict(result, status="target_not_hit")

        applied = healed = False

        def seen():
            nonlocal applied, healed
            if not same_session():
                return True
            for row in reversed(self.events):
                if row["sequence"] <= checkpoint:
                    break
                if row["target_guid"] != str(guid):
                    continue
                if row["type"] == "aura" and row["spell_id"] == CASTS[actual][0] and row["action"] != "removed":
                    applied = True
                elif row["type"] == "heal":
                    healed = True
            return healed if actual == INSIGHT_SPELL else applied

        play._wait(seen, max(0., deadline - time.monotonic()), step=0.05)
        if not same_session():
            return dict(result, status="session_changed")
        status = "healing_observed" if actual == INSIGHT_SPELL and healed else "applied" if applied else "aura_unconfirmed"
        return dict(result, status=status, **self._snapshot(world, checkpoint))

    def execute(self, world, args, positional, options):
        status = positional in ([], ["status"])
        allowed = {"since", "wait"} if status else {"preview", "timeout"}
        if (len(positional) > 1 or (not positional and options) or len(args) != len(positional) + len(options)
                or options.keys() - allowed or options.get("preview", "1") != "1"):
            raise ValueError(USAGE)
        since = options.get("since")
        if since is not None and not since.isdecimal():
            raise ValueError(USAGE)
        wait = float(options.get("wait", 0))
        timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
        if not math.isfinite(wait) or wait < 0 or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("prayer-of-mending requires a finite positive timeout and a finite nonnegative wait")

        play, caster, map_id = world.play, world.char_guid, world.map_id
        preview = "preview" in options
        result = {"action": "status" if status else "cast", "preview": preview, "request_sent": False, "spell_id": SPELL}

        def same_session():
            return (world.play is play and world.char_guid == caster and world.map_id == map_id
                    and play.pending_worldport is None)

        if play.me() is None or map_id is None or not same_session():
            result["status"] = "unavailable"
        elif status:
            result = self._status(world, result, int(since) if since is not None else None, wait, same_session)
        else:
            result = self._cast(world, result, positional[0], preview, timeout, same_session)
        emit_data(world, "prayer_of_mending", result)
