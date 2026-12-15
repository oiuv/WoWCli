"""Start a healing channel and follow its recipients while play continues."""

import math
import time
from dataclasses import dataclass, field
from typing import Optional

from wowcli.gameplay import combat_log, group_healing
from wowcli.gameplay.cast_control import SpellActivity
from wowcli.session import emit_data


SPELLS = {740: ("Tranquility", 44203), 64843: ("Divine Hymn", 64844)}
RADIUS = 40.0
DEFAULT_TIMEOUT = 5.0
WAIT_TIMEOUT = 10.0
USAGE = "usage: channel-heal [740|64843 [preview=1] [timeout=SECONDS] | wait [timeout=SECONDS]]"


@dataclass
class Channel:
    spell_id: int
    caster_guid: str
    map_id: int
    activity: Optional[SpellActivity] = None
    cast_sequence: Optional[int] = None
    heals: list = field(default_factory=list)

    def matches(self, world):
        return str(world.char_guid) == self.caster_guid and world.map_id == self.map_id

    def snapshot(self):
        status = (self.activity.outcome or "channeling") if self.activity is not None else "start_unconfirmed"
        return {"status": status, "spell_id": self.spell_id, "spell_name": SPELLS[self.spell_id][0],
                "heal_spell_id": SPELLS[self.spell_id][1], "map_id": self.map_id,
                "activity": self.activity.fields() if self.activity is not None else None,
                "heals": list(self.heals), **combat_log.healing_totals(self.heals)}


class ChannelHealing:
    def __init__(self):
        self.pending = None
        self.last = None

    def observe_activity(self, active):
        pending = self.pending
        if (pending is not None and pending.activity is None and active is not None
                and active.kind == "channel" and active.spell_id == pending.spell_id):
            pending.activity = active
            if pending.cast_sequence is not None:
                active.sequence = pending.cast_sequence

    def observe_heal(self, world, row):
        channel = self.pending or self.last
        if (channel is not None and channel.activity is not None and not channel.activity.outcome
                and channel.matches(world) and row["type"] == "heal" and row["source_guid"] == channel.caster_guid
                and row["spell_id"] == SPELLS[channel.spell_id][1]):
            channel.heals.append(row)

    def _start(self, world, spell, preview, timeout):
        play, caster, map_id = world.play, world.char_guid, world.map_id
        result = {"preview": preview, "request_sent": False, "spell_id": spell,
                  "spell_name": SPELLS[spell][0], "radius_yards": RADIUS}
        if (play.me() is None or map_id is None or world.pos is None or play.pending_worldport is not None
                or play.is_dead() or play.on_taxi() or world._mguid() != caster):
            return dict(result, status="unavailable")
        if spell not in play.known_spells:
            return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
        active = play.cast_control.active
        if active is not None:
            return dict(result, status="busy_casting", activity=active.fields())
        if preview:
            result["candidates"] = group_healing.preview_candidates(
                world, group_healing.group_members(world), world.pos, RADIUS)
            cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                                     include_spell_estimates=True)
            return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

        channel = Channel(spell, str(caster), map_id)
        deadline = time.monotonic() + timeout
        self.pending = channel
        try:
            cast = world.casts.run(world, spell, None, timeout, check_cooldown=True)
            result.update(cast=cast, request_sent=cast["status"] != "cooldown")
            if world.play is not play or not channel.matches(world):
                return dict(result, status="context_changed")
            if cast["status"] != "executed":
                return dict(result, status=cast["status"])
            self.last = channel
            channel.cast_sequence = cast["cast_sequence"]
            play._wait(lambda: channel.activity is not None or world.play is not play or not channel.matches(world),
                       max(0.0, deadline - time.monotonic()), step=0.05)
            if world.play is not play or not channel.matches(world):
                return dict(result, status="context_changed")
            return dict(result, **channel.snapshot())
        finally:
            self.pending = None

    def _state(self, world, wait=None):
        play = world.play
        spells = [{"spell_id": spell, "name": name, "heal_spell_id": effect}
                  for spell, (name, effect) in SPELLS.items() if spell in play.known_spells]
        result = {"spells": spells, "spellbook_seen": play.spellbook_seen, "request_sent": False}
        channel = self.last
        if channel is None:
            return dict(result, status="no_channel")
        timed_out = False
        if wait is not None and channel.activity is not None:
            ready = play._wait(lambda: channel.activity.outcome is not None or world.play is not play
                               or not channel.matches(world), wait, step=0.05)
            timed_out = not ready
        snapshot = channel.snapshot()
        if world.play is not play or not channel.matches(world):
            snapshot["status"] = "context_changed"
        return dict(result, wait_timed_out=timed_out, **snapshot)

    def execute(self, world, args, positional, options):
        if (len(positional) > 1 or (not positional and options) or len(args) != len(positional) + len(options)
                or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"
                or (positional == ["wait"] and "preview" in options)):
            raise ValueError(USAGE)
        if not positional:
            result = self._state(world)
        else:
            wait = positional == ["wait"]
            timeout = float(options.get("timeout", WAIT_TIMEOUT if wait else DEFAULT_TIMEOUT))
            if not math.isfinite(timeout) or timeout <= 0:
                raise ValueError("channel-heal timeout must be finite and positive")
            if wait:
                result = self._state(world, wait=timeout)
            else:
                if positional[0] not in {"740", "64843"}:
                    raise ValueError(USAGE)
                result = self._start(world, int(positional[0]), "preview" in options, timeout)
        emit_data(world, "channel_heal", result)
