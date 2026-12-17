"""Summarize observed boss engagements as a timeline for each pull."""

from collections import deque
from dataclasses import dataclass, field
from time import monotonic

from wowcli.session import emit_data


COMMAND = "encounter-attempts"
USAGE = "usage: encounter-attempts [ATTEMPT_ID]"
RETAINED = 20
EVENT_LIMIT = 100
LATE_CREDIT_SECONDS = 5.0


@dataclass
class Attempt:
    id: int
    map_id: int
    guid: str
    entry: int | None
    started: float
    ended: float | None = None
    outcome: str = "active"
    defeat_source: str | None = None
    deaths: set = field(default_factory=set)
    events: deque = field(default_factory=lambda: deque(maxlen=EVENT_LIMIT))
    event_count: int = 0

    def add(self, now, kind, **details):
        self.event_count += 1
        self.events.append({"type": kind, "elapsed_ms": int((now - self.started) * 1000), **details})

    def describe(self, names, now, *, timeline=False):
        row = {"id": self.id, "map_id": self.map_id, "boss_guid": self.guid,
               "boss_entry": self.entry, "boss_name": names.get(self.entry, {}).get("name"),
               "outcome": self.outcome, "defeat_source": self.defeat_source,
               "duration_ms": int(((self.ended if self.ended is not None else now) - self.started) * 1000),
               "party_deaths": len(self.deaths), "event_count": self.event_count}
        if timeline:
            row.update(events=list(self.events), omitted_events=self.event_count - len(self.events))
        return row


class InstanceAttempts:
    def __init__(self):
        self.active = {}
        self.closed = deque(maxlen=RETAINED)
        self.awaiting_credit = {}
        self.sequence = 0

    def _emit_closed(self, world, attempt, now):
        discovery = getattr(world, "quest_discovery", None)
        names = discovery.creatures if discovery is not None else {}
        emit_data(world, "encounter_attempt_closed", attempt.describe(names, now, timeline=True))

    def _close(self, world, attempt, now, reason):
        attempt.ended = now
        attempt.outcome = "defeated" if attempt.defeat_source else reason
        attempt.add(now, reason)
        self.closed.append(attempt)
        self._emit_closed(world, attempt, now)

    def observe_frame(self, world, event):
        guid = event.get("unit_guid")
        if guid is None:
            return
        now = monotonic()
        if event["event"] == "engaged" and guid not in self.active:
            self.awaiting_credit.pop(guid, None)
            self.sequence += 1
            attempt = Attempt(self.sequence, world.map_id, guid, event["unit_entry"], now)
            attempt.add(now, "engaged")
            self.active[guid] = attempt
        elif event["event"] == "disengaged":
            attempt = self.active.pop(guid, None)
            if attempt is not None:
                self._close(world, attempt, now, "disengaged")
                if attempt.defeat_source is None:
                    self.awaiting_credit = {key: row for key, row in self.awaiting_credit.items()
                                            if now - row.ended <= LATE_CREDIT_SECONDS}
                    self.awaiting_credit[guid] = attempt

    def leave_map(self, world):
        now = monotonic()
        for attempt in self.active.values():
            self._close(world, attempt, now, "left_instance")
        self.active.clear()
        self.awaiting_credit.clear()

    def observe_cast(self, cast):
        attempt = self.active.get(cast["caster_guid"])
        if attempt is not None:
            attempt.add(monotonic(), "boss_cast_started", spell_id=cast["spell_id"],
                        target_guid=cast["target_guid"], cast_time_ms=cast["cast_time_ms"])

    def observe_interrupt(self, reply):
        attempt = self.active.get(reply["target_guid"])
        if attempt is not None:
            attempt.add(monotonic(), "boss_cast_interrupted", **reply)

    def observe_death(self, world, guid):
        if not self.active:
            return
        group = world.party.group
        key = str(guid)
        member = next((row for row in group["members"] if row["guid"] == key), None) if group else None
        if guid != world.char_guid and member is None:
            return
        for attempt in self.active.values():
            if key not in attempt.deaths:
                attempt.deaths.add(key)
                attempt.add(monotonic(), "party_member_down", member_guid=key,
                            name=member["name"] if member else world.char_name)

    def observe_defeat(self, world, guid, source):
        now = monotonic()
        attempt = self.active.get(guid)
        if attempt is None:
            attempt = self.awaiting_credit.pop(guid, None)
            if attempt is None or now - attempt.ended > LATE_CREDIT_SECONDS:
                return
        if attempt.defeat_source is not None:
            return
        attempt.defeat_source = source
        attempt.add(now, "boss_defeat_confirmed", source=source)
        if attempt.ended is None:
            self.active.pop(guid, None)
            self._close(world, attempt, now, "defeat_observed")
        else:
            attempt.outcome = "defeated"
            self._emit_closed(world, attempt, now)

    def execute(self, world, args):
        if len(args) > 1 or args and (not args[0].isdecimal() or int(args[0]) <= 0):
            raise ValueError(USAGE)
        attempts = sorted((*self.active.values(), *self.closed), key=lambda row: row.id, reverse=True)
        lookup = int(args[0]) if args else None
        if lookup is not None:
            attempts = [row for row in attempts if row.id == lookup]
        entries = {row.entry for row in attempts if row.entry is not None}
        discovery = world.quest_discovery
        discovery.prime_givers(world, [("unit", entry) for entry in sorted(entries)])
        now = monotonic()
        rows = [row.describe(discovery.creatures, now, timeline=lookup is not None) for row in attempts]
        if lookup is None:
            result = {"status": "observed" if rows else "unobserved", "attempts": rows}
        else:
            result = {"status": "observed" if rows else "attempt_not_found", "attempt": rows[0] if rows else None}
        emit_data(world, "encounter_attempts", result)
