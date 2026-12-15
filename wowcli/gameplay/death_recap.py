"""Summarize combat observations around the player's most recent death."""

from collections import deque
import time

from wowcli.session import emit_data


MAX_WINDOW = 30
DEFAULT_WINDOW = 15
DEFAULT_LIMIT = 20
MAX_EVENTS = 256
LATE_DAMAGE_SECONDS = 1.0
USAGE = "usage: death-recap [seconds=1..30] [limit=0..100]"


class DeathRecap:
    def __init__(self):
        self.character = self.map_id = None
        self.alive = False
        self.recent = deque(maxlen=MAX_EVENTS)
        self.evicted_at = None
        self.last = None

    def _clear_recent(self, map_id):
        self.map_id = map_id
        self.recent.clear()
        self.evicted_at = None

    def observe_player(self, world, *, alive, died, last_health):
        caster, map_id = world.char_guid, world.map_id
        if caster != self.character:
            self.character = caster
            self.last = None
            self.alive = False
            self._clear_recent(map_id)
        if self.map_id != map_id or (alive and not self.alive):
            self._clear_recent(map_id)
        self.alive = alive
        if died:
            now = time.monotonic()
            self.last = {"time": now, "map_id": map_id, "position": world.pos,
                         "last_observed_health": last_health, "evicted_at": self.evicted_at,
                         "events": [(stamp, row) for stamp, row in self.recent if now - stamp <= MAX_WINDOW]}
            self._clear_recent(map_id)

    def observe_event(self, world, row, received):
        if (self.character is None or self.character != world.char_guid
                or row["target_guid"] != str(self.character) or row["type"] not in ("damage", "heal", "instakill")):
            return
        entry = row.copy()
        source = row.get("source_guid")
        if source:
            if row.get("source_entry"):
                creature = world.quest_discovery.creatures.get(row["source_entry"], {})
                entry["source_name"] = creature.get("name")
            else:
                entry["source_name"] = world.social.names.get(int(source))
        if self.alive:
            if self.map_id != world.map_id:
                self._clear_recent(world.map_id)
            if len(self.recent) == MAX_EVENTS:
                self.evicted_at = self.recent[0][0]
            self.recent.append((received, entry))
        elif (self.last is not None and world.map_id == self.last["map_id"]
              and 0 <= received - self.last["time"] <= LATE_DAMAGE_SECONDS
              and row["type"] in ("damage", "instakill")):
            self.last["events"].append((received, entry))

    def snapshot(self, world, seconds, limit):
        if self.last is None or world.char_guid != self.character:
            return {"status": "no_death_observed"}
        death = self.last
        at = death["time"]
        events = [dict(row, offset_ms=round((stamp - at) * 1000))
                  for stamp, row in death["events"] if stamp >= at - seconds]
        damage = [row for row in events if row["type"] == "damage"]
        heals = [row for row in events if row["type"] == "heal"]
        hits = [row for row in events if row["type"] == "instakill"
                or (row["type"] == "damage" and row["amount"] > 0)]
        fatal = next((row for row in reversed(hits)
                      if abs(row["offset_ms"]) <= LATE_DAMAGE_SECONDS * 1000
                      and (row["type"] == "instakill" or (row.get("overkill") or 0) > 0)), None)
        effective = [row["effective_amount"] for row in damage]
        totals = {
            "reported_damage": sum(row["amount"] for row in damage),
            "effective_damage": None if None in effective else sum(effective),
            "absorbed_damage": sum(row.get("absorbed") or 0 for row in damage),
            "effective_healing": sum(row["effective_amount"] for row in heals),
        }
        return {"status": "observed", "map_id": death["map_id"], "position": death["position"],
                "age_ms": round((time.monotonic() - at) * 1000), "last_observed_health": death["last_observed_health"],
                "window_seconds": seconds, "event_count": len(events),
                "history_truncated": death["evicted_at"] is not None and death["evicted_at"] >= at - seconds,
                "totals": totals, "fatal_event": fatal, "last_damage_event": hits[-1] if hits else None,
                "events": events[-limit:] if limit else []}

    def execute(self, world, args, options):
        seconds, limit = options.get("seconds", str(DEFAULT_WINDOW)), options.get("limit", str(DEFAULT_LIMIT))
        if (args or options.keys() - {"seconds", "limit"}
                or not seconds.isdecimal() or not limit.isdecimal()
                or not 1 <= int(seconds) <= MAX_WINDOW or not 0 <= int(limit) <= 100):
            raise ValueError(USAGE)
        emit_data(world, "death_recap", self.snapshot(world, int(seconds), int(limit)))
