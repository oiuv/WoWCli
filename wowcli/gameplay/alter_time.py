"""Cast Alter Time and confirm the Mage's rewind from realm observations."""

import math
import time
from dataclasses import dataclass, field

from wowcli.gameplay import auras
from wowcli.session import emit_data


SPELL = 108978
ARMED = 110909
RETURN = 127140
DEFAULT_TIMEOUT = 4.0
SETTLE_SECONDS = 0.3
PACKET_WINDOW = 0.8
POSITION_TOLERANCE = 2.0
USAGE = ("usage: alter-time [preview=1] [timeout=SECONDS] | "
         "alter-time return [preview=1] [timeout=SECONDS] | alter-time status [wait=SECONDS]")


def _visible_auras(slots):
    rows = {}
    for slot, (stamp, aura) in slots.items():
        if aura["spell_id"] != ARMED and aura["max_duration_ms"] is not None:
            row = auras.reported_aura((slot, stamp, aura))
            if row["remaining_ms"] != 0:
                key = (row["spell_id"], row["caster_guid"])
                rows[key] = {name: row[name] for name in ("spell_id", "caster_guid", "remaining_ms", "stacks_or_charges")}
    return rows


def _raw_aura(world):
    return auras.observed_aura(world.play.combat.auras.get(world.char_guid, {}), ARMED, world.char_guid)


def _can_cast(world):
    play = world.play
    return (play.me() is not None and world.map_id is not None and world.pos is not None
            and play.pending_worldport is None and not play.is_dead() and not play.on_taxi()
            and world._mguid() == world.char_guid)


@dataclass
class Window:
    map_id: int
    before: dict
    before_auras: dict
    last_auras: dict
    aura_confirmed: bool = False
    ended_at: float | None = None
    near_arrival: tuple | None = None
    seen_missing: set = field(default_factory=set)
    seen_added: set = field(default_factory=set)


class AlterTime:
    def __init__(self, mana_field):
        self.mana_field = mana_field
        self.window = None
        self.last = None

    def _snapshot(self, world):
        unit = world.play.me()
        return {"position": world.pos, "facing": world.orientation,
                "health": unit.health, "mana": unit.fields.get(self.mana_field)}

    def observe_auras(self, world, slots):
        window = self.window
        if window is None:
            return
        if auras.observed_aura(slots, ARMED, world.char_guid) is not None:
            window.aura_confirmed = True
            window.last_auras = _visible_auras(slots)
            window.seen_missing.update(window.before_auras.keys() - window.last_auras.keys())
            window.seen_added.update(window.last_auras.keys() - window.before_auras.keys())
        elif window.aura_confirmed and window.ended_at is None:
            window.ended_at = time.monotonic()

    def observe_teleport(self, world, arrival):
        window = self.window
        if (window is not None and window.aura_confirmed
                and arrival["map_id"] == window.map_id and arrival["kind"] == "same_map"
                and math.dist(arrival["position"], window.before["position"]) <= POSITION_TOLERANCE):
            window.near_arrival = (time.monotonic(), {**arrival, "facing": world.orientation})

    def tick(self, world):
        window = self.window
        if window is None:
            return
        if world.map_id != window.map_id or world.play.pending_worldport is not None or world.play.me() is None:
            self.last = {"status": "context_changed", "before": window.before, "map_id": window.map_id}
        elif window.ended_at is None:
            return
        else:
            now = time.monotonic()
            arrival_stamp, arrival = window.near_arrival or (0.0, None)
            matches = arrival is not None and abs(window.ended_at - arrival_stamp) <= PACKET_WINDOW
            if now < (max(window.ended_at, arrival_stamp) + SETTLE_SECONDS
                      if matches else window.ended_at + PACKET_WINDOW):
                return
            after_auras = _visible_auras(world.play.combat.auras.get(world.char_guid, {}))
            saved, during = window.before_auras, window.last_auras
            self.last = {
                "status": "rewind_confirmed" if matches else "ended_unconfirmed",
                "map_id": window.map_id, "before": window.before, "after": self._snapshot(world),
                "arrival": arrival if matches else None,
                "auras": {
                    "before": list(saved.values()), "before_end": list(during.values()),
                    "after": list(after_auras.values()),
                    "restored": [row for key, row in after_auras.items() if key in window.seen_missing] if matches else [],
                    "removed": [during[key] for key in during if key in window.seen_added and key not in after_auras] if matches else [],
                },
            }
        self.window = None

    def _status(self, world):
        self.tick(world)
        active = _raw_aura(world)
        if active is not None:
            return {"status": "armed", "aura": auras.reported_aura(active),
                    "before": self.window.before if self.window else None}
        if self.window is not None:
            return {"status": "awaiting_rewind", "before": self.window.before}
        return self.last or {"status": "inactive", "learned": SPELL in world.play.known_spells}

    def _cast(self, world, returning, preview, timeout):
        play = world.play
        deadline = time.monotonic() + timeout
        if not _can_cast(world):
            return {"status": "unavailable"}
        self.tick(world)
        raw = _raw_aura(world)
        active = auras.active_self_aura(world, ARMED)
        if returning and active is None:
            return {"status": "not_armed"}
        if not returning and raw is not None:
            return {"status": "already_armed", "aura": auras.reported_aura(raw)}
        if self.window is not None and self.window.ended_at is not None:
            return {"status": "awaiting_rewind"}
        if not returning and SPELL not in play.known_spells:
            return {"status": "spell_not_learned" if play.spellbook_seen else "spellbook_unavailable"}

        effective = RETURN if returning else SPELL
        cooldown = play.combat.blocking_cooldown(world.char_guid, spell_id=effective, catalog=world.client_catalog,
                                                  include_spell_estimates=True)
        if cooldown:
            return {"status": "cooldown", "cooldown": cooldown}
        if preview:
            return {"status": "ready", "effective_spell_id": effective}

        if not returning:
            saved = _visible_auras(play.combat.auras.get(world.char_guid, {}))
            self.window = Window(world.map_id, self._snapshot(world), saved, saved)

        window = self.window
        fallback = {"spell_id": RETURN, "override_aura_id": ARMED} if returning else None
        cast = world.casts.run(world, SPELL, world.char_guid, timeout, fallback_override=fallback)
        label = {"cast": cast, "request_sent": True}
        if cast["status"] != "executed":
            if not returning and self.window is window and not window.aura_confirmed:
                self.window = None
            return dict(label, status=cast["status"])
        if returning and cast["spell_id"] != RETURN:
            return dict(label, status="unexpected_spell")
        if returning and window is None:
            return dict(label, status="cast_executed_untracked")

        if returning:
            play._wait(lambda: self.window is not window, max(0.0, deadline - time.monotonic()), step=0.05)
            return dict(label, **self._status(world))
        play._wait(lambda: window.aura_confirmed or self.window is not window,
                   max(0.0, deadline - time.monotonic()), step=0.05)
        if not window.aura_confirmed and self.window is window:
            self.window = None
            return dict(label, status="aura_unconfirmed")
        return dict(label, **self._status(world))

    def execute(self, world, args, positional, options):
        if positional not in ([], ["return"], ["status"]) or len(args) != len(positional) + len(options):
            raise ValueError(USAGE)
        status = positional == ["status"]
        returning = positional == ["return"]
        allowed = {"wait"} if status else {"preview", "timeout"}
        if options.keys() - allowed or options.get("preview", "1") != "1":
            raise ValueError(USAGE)
        delay = float(options.get("wait", 0) if status else options.get("timeout", DEFAULT_TIMEOUT))
        if not math.isfinite(delay) or delay < 0 or (not status and delay == 0):
            raise ValueError(USAGE)
        preview = "preview" in options
        result = {"spell_id": SPELL, "operation": "status" if status else "return" if returning else "arm",
                  "preview": preview, "request_sent": False}
        if status:
            if delay and self.window is not None:
                world.play._wait(lambda: self.window is None, delay, step=0.05)
            result.update(self._status(world))
        else:
            result.update(self._cast(world, returning, preview, delay))
        emit_data(world, "alter_time", result)
