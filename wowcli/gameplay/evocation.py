"""Start Evocation and observe resource changes through the end of the channel."""

import math
import time
from dataclasses import dataclass, field
from typing import Optional

from wowcli.gameplay import auras, rune_of_power
from wowcli.gameplay.cast_control import SpellActivity
from wowcli.session import emit_data


SPELL = 12051
INVOCATION_TALENT = 16031
INVOCATION_AURA = 114003
INVOKERS_ENERGY = 116257
GLYPH_ID = 315
GLYPH_AURA = 56380
ARCANE_CHARGE = 36032
DEFAULT_TIMEOUT = 5.0
SETTLE_SECONDS = 0.4
USAGE = "usage: evocation [preview=1] [timeout=SECONDS] | evocation status [wait=SECONDS]"


def _mode(world):
    layout = world.play.talent_layout
    group = layout.groups[layout.active_group] if layout is not None and layout.active_group is not None else None
    invocation = True if auras.active_self_aura(world, INVOCATION_AURA) else (
        None if group is None else INVOCATION_TALENT in group.talent_ids)
    glyph = True if auras.active_self_aura(world, GLYPH_AURA) else (
        None if group is None else GLYPH_ID in group.glyph_ids)
    return {"invocation": invocation, "glyph_active": glyph}


@dataclass
class Channel:
    guid: int
    map_id: int
    expires_at: float
    mode: dict
    before: dict
    buff_before: Optional[tuple]
    arcane_before: bool
    activity: Optional[SpellActivity] = None
    cast_sequence: Optional[int] = None
    ended_at: Optional[float] = None
    after: dict = field(default_factory=dict)
    buff: Optional[dict] = None
    arcane_removed: bool = False
    mana_events: list = field(default_factory=list)
    heals: list = field(default_factory=list)

    def matches(self, world):
        return world.char_guid == self.guid and world.map_id == self.map_id and world.play.pending_worldport is None

    def snapshot(self):
        activity = self.activity
        status = (activity.outcome or "channeling") if activity is not None else "start_unconfirmed"
        mana_before, mana_after = self.before["mana"], self.after.get("mana")
        return dict(self.mode, status=status, activity=activity.fields() if activity else None,
                    resources_before=self.before, resources_observed=self.after,
                    mana_change=mana_after - mana_before if mana_before is not None and mana_after is not None else None,
                    mana_reported=sum(row["amount"] for row in self.mana_events) if self.mana_events else None,
                    mana_events=list(self.mana_events), heals=list(self.heals),
                    effective_healing=sum(row["effective_amount"] for row in self.heals),
                    invokers_energy_gained=self.buff,
                    arcane_charge_removed=self.arcane_removed if self.arcane_before else None)


class Evocation:
    def __init__(self, power_field, max_power_field):
        self.power_field = power_field
        self.max_power_field = max_power_field
        self.pending = None
        self.last = None

    def _resources(self, unit):
        return {"mana": unit.fields.get(self.power_field), "max_mana": unit.fields.get(self.max_power_field),
                "health": unit.health, "max_health": unit.max_health}

    def _observing(self, world):
        channel = self.pending or self.last
        if channel is None or not channel.matches(world):
            return None
        now = time.monotonic()
        if channel.ended_at is not None and now > channel.ended_at + SETTLE_SECONDS:
            return None
        if channel.activity is None and now > channel.expires_at:
            return None
        return channel

    def observe(self, world):
        channel = self._observing(world)
        unit = world.play.me()
        if channel is None or unit is None:
            return
        active = world.play.cast_control.active
        if (channel.activity is None and active is not None and active.kind == "channel" and active.spell_id == SPELL
                and (channel.cast_sequence is None or active.matches(SPELL, channel.cast_sequence))):
            channel.activity = active
            if channel.cast_sequence is not None:
                active.sequence = channel.cast_sequence
        if channel.activity is not None and channel.activity.outcome and channel.ended_at is None:
            channel.ended_at = time.monotonic()
        channel.after = self._resources(unit)
        buff = auras.active_self_aura(world, INVOKERS_ENERGY)
        if auras.observed_change(channel.buff_before, buff) is not None:
            channel.buff = auras.reported_aura(buff)
        if channel.arcane_before:
            slots = world.play.combat.auras.get(channel.guid, {})
            channel.arcane_removed |= auras.observed_aura(slots, ARCANE_CHARGE, channel.guid) is None

    def observe_effect(self, world, row):
        if (row.get("spell_id") != SPELL or row["source_guid"] != row["target_guid"]
                or row["target_guid"] != str(world.char_guid)):
            return
        channel = self._observing(world)
        if channel is None:
            return
        if row["type"] == "energize" and row["power_type"] in (0, None):
            channel.mana_events.append(row)
        elif row["type"] == "heal":
            channel.heals.append(row)
        self.observe(world)

    def _start(self, world, preview, timeout):
        play, guid, map_id = world.play, world.char_guid, world.map_id
        unit = play.me()
        result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
        if (unit is None or map_id is None or play.pending_worldport is not None or play.is_dead()
                or play.on_taxi() or world._mguid() != guid):
            return dict(result, status="unavailable")
        if rune_of_power.SPELL in play.known_spells:
            return dict(result, status="spell_replaced", replacement_spell_id=rune_of_power.SPELL,
                        replacement_command="rune-of-power")
        if SPELL not in play.known_spells:
            return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
        if play.cast_control.active is not None:
            return dict(result, status="busy_casting", activity=play.cast_control.active.fields())

        mode, resources = _mode(world), self._resources(unit)
        if preview:
            result.update(mode, resources_before=resources)
            cooldown = play.combat.blocking_cooldown(guid, spell_id=SPELL, catalog=world.client_catalog,
                                                     include_spell_estimates=True)
            return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

        deadline = time.monotonic() + timeout
        channel = Channel(guid, map_id, deadline, mode, resources, auras.active_self_aura(world, INVOKERS_ENERGY),
                          auras.active_self_aura(world, ARCANE_CHARGE) is not None)
        self.pending = channel
        try:
            cast = world.casts.run(world, SPELL, None, timeout, check_cooldown=True)
            result.update(cast=cast, request_sent=cast["status"] != "cooldown")
            if world.play is not play or not channel.matches(world):
                return dict(result, status="context_changed")
            if cast["status"] != "executed":
                return dict(result, status=cast["status"])
            self.last = channel
            channel.cast_sequence = cast["cast_sequence"]
            if channel.activity is not None and channel.activity.sequence is None:
                channel.activity.sequence = channel.cast_sequence
            self.observe(world)
            play._wait(lambda: channel.activity is not None or world.play is not play or not channel.matches(world),
                       max(0., deadline - time.monotonic()), step=0.05)
            if world.play is not play or not channel.matches(world):
                return dict(result, status="context_changed")
            return dict(result, **channel.snapshot())
        finally:
            self.pending = None

    def _status(self, world, wait):
        play, channel = world.play, self.last
        result = {"spell_id": SPELL, "request_sent": False}
        if channel is None:
            return dict(result, status="no_channel")

        def ready():
            if world.play is not play or not channel.matches(world):
                return True
            self.observe(world)
            return channel.ended_at is not None and time.monotonic() >= channel.ended_at + SETTLE_SECONDS

        if wait and channel.activity is not None:
            timed_out = not play._wait(ready, wait, step=0.05)
        else:
            ready()
            timed_out = False
        if world.play is not play or not channel.matches(world):
            return dict(result, status="context_changed")
        return dict(result, wait_timed_out=timed_out, **channel.snapshot())

    def execute(self, world, args, positional, options):
        status = positional == ["status"]
        allowed = {"wait"} if status else {"preview", "timeout"}
        if ((positional and not status) or len(args) != len(positional) + len(options)
                or options.keys() - allowed or options.get("preview", "1") != "1"):
            raise ValueError(USAGE)
        option, default = ("wait", 0.) if status else ("timeout", DEFAULT_TIMEOUT)
        seconds = float(options.get(option, default))
        if not math.isfinite(seconds) or seconds < 0 or (option in options and seconds == 0):
            raise ValueError(f"evocation {option} must be finite and positive")
        result = self._status(world, seconds) if status else self._start(world, "preview" in options, seconds)
        emit_data(world, "evocation", result)
