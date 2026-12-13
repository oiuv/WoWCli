"""Realm updates for breath and fatigue during travel."""

from collections import deque
import time

from wowcli.session import emit_data, recent_events


START, STOP = 0x0E12, 0x1026
NAMES = {0: "fatigue", 1: "breath", 2: "fire"}


def decode_timer(op, reader):
    if op == START:
        maximum = reader.read_u32()
        spell = reader.read_u32()
        timer = reader.read_u32()
        scale = reader.read_i32()
        value = reader.read_u32()
        paused = reader.read_u8()
        if paused > 1:
            raise ValueError("invalid mirror timer pause flag")
        status = "paused" if paused or not scale else "draining" if scale < 0 else "refilling"
        row = {"status": status, "value_ms": value, "maximum_ms": maximum,
               "scale": scale, "paused": bool(paused), "spell_id": spell}
    else:
        timer = reader.read_u32()
        row = {"status": "stopped"}
    if reader.remaining():
        raise ValueError("unexpected mirror timer data")
    return dict(row, timer_id=timer, timer=NAMES.get(timer, "unknown"))


def estimate(row, elapsed):
    rate = 0 if row["paused"] else row["scale"]
    current = row["value_ms"] + int(elapsed * 1000) * rate
    current = max(0, min(row["maximum_ms"], current))
    seconds = None
    if rate:
        delta = current if rate < 0 else row["maximum_ms"] - current
        seconds = round(delta / abs(rate) / 1000, 3)
    return dict(row, estimated_ms=current, seconds_to_limit=seconds)


class Environment:
    def __init__(self):
        self.timers = {}
        self.history = deque(maxlen=50)

    def receive(self, world, op, reader):
        row = decode_timer(op, reader)
        row["map_id"] = world.map_id
        timer = row["timer_id"]
        if op == START:
            self.timers[timer] = row, time.monotonic()
        elif self.timers.pop(timer, None) is None:
            # The realm also clears all bars when there was no active countdown.
            return
        self.history.append(row)
        emit_data(world, "environment_timer", row)

    def query(self, args):
        recent = recent_events(self.history, "environment", args)
        now = time.monotonic()
        timers = [estimate(row, now - start) for row, start in self.timers.values()]
        return {"timers": timers, "recent": recent}
