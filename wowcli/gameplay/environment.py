"""Realm updates for weather, travel hazards, breath and fatigue."""

from collections import deque
import time

from wowcli.packet import PacketGuid
from wowcli.session import emit_data, recent_events


WEATHER = 0x06AB
WEATHER_STATES = {
    0: "fine", 1: "fog", 3: "light_rain", 4: "medium_rain", 5: "heavy_rain",
    6: "light_snow", 7: "medium_snow", 8: "heavy_snow", 22: "light_sandstorm",
    41: "medium_sandstorm", 42: "heavy_sandstorm", 86: "thunder", 87: "drizzle",
    90: "black_rain", 106: "black_snow",
}
DAMAGE = 0x0DF1
CAUSES = {0: "fatigue", 1: "drowning", 2: "fall", 3: "lava", 4: "slime", 5: "fire"}
START, STOP = 0x0E12, 0x1026
NAMES = {0: "fatigue", 1: "breath", 2: "fire"}


def decode_damage(reader):
    # Player::EnvironmentalDamage sends this to nearby players as well as the victim.
    target = PacketGuid()
    target.masks(reader, (5, 7, 1, 4, 2, 0))
    if reader.read_bit():
        raise ValueError("unexpected power data in environmental damage")
    target.masks(reader, (6, 3))
    absorbed = reader.read_u32()
    target.seqs(reader, (0, 7))
    code = reader.read_u8()
    target.seqs(reader, (6, 3, 5))
    resisted = reader.read_u32()
    target.seqs(reader, (1, 2, 4))
    amount = reader.read_u32()
    if reader.remaining() or not target.value():
        raise ValueError("invalid environmental damage")
    # This message precedes DealDamage and carries no overkill or final health loss.
    return target.value(), {
        "type": "damage", "method": "environment", "cause_id": code, "cause": CAUSES.get(code, "unknown"),
        "amount": amount, "absorbed": absorbed, "resisted": resisted, "overkill": None, "effective_amount": None,
    }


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
        self.damage = deque(maxlen=50)
        self.weather = None
        self.weather_history = deque(maxlen=50)

    def leave_map(self):
        self.timers.clear()
        self.weather = None

    def receive_weather(self, world, reader):
        state, intensity, abrupt = reader.read_u32(), reader.read_f32(), reader.read_u8()
        if reader.remaining() or abrupt > 1 or not 0 <= intensity <= 1:
            raise ValueError("invalid weather update")
        report = {"map_id": world.map_id, "state_id": state, "state": WEATHER_STATES.get(state, "unknown"),
                  "intensity": intensity, "abrupt": bool(abrupt)}
        if report != self.weather:
            self.weather = report
            self.weather_history.append(report)
            emit_data(world, "weather_changed", report)

    def receive_damage(self, world, reader):
        target, detail = decode_damage(reader)
        detail["map_id"] = world.map_id
        row = world.combat_log.record(world, None, target, detail)
        if target == world.char_guid:
            self.damage.append(row)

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
        return {"timers": timers, "recent": recent, "recent_damage": recent_events(self.damage, "environment", args),
                "weather": self.weather, "recent_weather": recent_events(self.weather_history, "environment", args)}
