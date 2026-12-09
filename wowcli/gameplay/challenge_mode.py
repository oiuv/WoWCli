"""Challenge mode observations and personal records for build 18414."""

import struct
from time import monotonic

from wowcli.session import emit_data


COMMANDS = {"challenge-status", "challenge-records"}
DIFFICULTY = 8
TIMER_TYPE = 1
COUNTDOWN, START, STOP = 0x0E3F, 0x0E1A, 0x101E
REQUEST_RECORDS, RECORDS, RECORD_UPDATE = 0x1C5A, 0x11C2, 0x083E
COMPLETE, NEW_BEST = 0x14E0, 0x10C3
REPLIES = {COUNTDOWN, START, STOP, RECORDS, RECORD_UPDATE, COMPLETE, NEW_BEST}
MEDALS = {0: "none", 1: "bronze", 2: "silver", 3: "gold"}

# The realm reports one aggregate enemy criterion per challenge, using the
# ID of a client-side subcriterion. The server scripts define its total.
CHALLENGE_OBJECTIVES = {
    959: ((19239, 19244, 19240, 20672), 19994, 32),
    960: ((19231, 19230, 19235, 19234), 19591, 45),
    961: ((19236, 19237, 19108), 19615, 25),
    962: ((19245, 19246, 19247, 19248), 20017, 25),
    994: ((20674, 20887, 19257), 20009, 20),
    1001: ((19266, 19268, 19269), 20048, 50),
    1004: ((19270, 19271, 533), 20044, 40),
    1007: ((19259, 19260, 19261, 19262, 19263), 20030, 35),
    1011: ((19249, 19250, 19251, 19252), 20023, 65),
}


def decode_timer(opcode, reader):
    if opcode == COUNTDOWN:
        total, remaining, kind = (reader.read_u32() for _ in range(3))
        timer = {"phase": "countdown", "duration_ms": total * 1000, "remaining_ms": remaining * 1000}
    elif opcode == START:
        elapsed, kind = reader.read_u32(), reader.read_u32()
        # The realm sends GetChallengeTime() / 100 when a player re-enters an active run.
        timer = {"phase": "running", "elapsed_ms": elapsed * 100}
    else:
        keep = bool(reader.read_bit())
        kind = reader.read_u32()
        timer = {"phase": "stopped", "keep_displayed": keep}
    if reader.remaining():
        raise ValueError("unexpected instance timer trailer")
    return timer if kind == TIMER_TYPE else None


def _record(map_id, best, latest, medal_id, date, specs):
    return {"map_id": map_id, "best_time_ms": best, "last_time_ms": latest,
            "best_medal_id": medal_id, "best_medal": MEDALS.get(medal_id), "best_medal_date_packed": date,
            "specialization_ids": specs}


def _specs(reader, count):
    if count > reader.remaining() // 2:
        raise ValueError("invalid challenge record specialization count")
    return [reader.read_u16() for _ in range(count)]


def decode_records(opcode, reader):
    if opcode == RECORD_UPDATE:
        specs = _specs(reader, reader.read_bits(23))
        latest, date, map_id, best, medal = (reader.read_u32() for _ in range(5))
        rows = [_record(map_id, best, latest, medal, date, specs)]
    else:
        count = reader.read_bits(19)
        if count > reader.remaining() // 20:
            raise ValueError("invalid challenge record count")
        sizes = [reader.read_bits(23) for _ in range(count)]
        rows = []
        for size in sizes:
            date, medal, map_id, latest = (reader.read_u32() for _ in range(4))
            specs = _specs(reader, size)
            rows.append(_record(map_id, reader.read_u32(), latest, medal, date, specs))
    if reader.remaining():
        raise ValueError("unexpected challenge record trailer")
    return rows


def decode_result(opcode, reader):
    money = reader.read_u32() if opcode == COMPLETE else None
    map_id, medal, elapsed = (reader.read_u32() for _ in range(3))
    result = {"map_id": map_id, "medal_id": medal, "medal": MEDALS.get(medal), "elapsed_ms": elapsed}
    if money is not None:
        currencies, items = reader.read_bits(21), reader.read_bits(20)
        if currencies * 8 + items * 12 != reader.remaining():
            raise ValueError("invalid challenge reward counts")
        result.update(
            money_copper=money,
            currencies=[{"id": reader.read_u32(), "amount": reader.read_u32()} for _ in range(currencies)],
            items=[{"entry": reader.read_u32(), "random_seed": reader.read_i32(),
                    "random_property": reader.read_i32()} for _ in range(items)],
        )
    if reader.remaining():
        raise ValueError("unexpected challenge result trailer")
    return result


def _map_name(world, map_id):
    if map_id is None:
        return None
    try:
        row = world.client_catalog.lookup("map", map_id)
        return row["name"] if row else None
    except (OSError, ValueError, struct.error):
        return None


def _medal_limits(world):
    try:
        return world.client_catalog.challenge_medal_times.get(world.map_id)
    except (OSError, ValueError, struct.error):
        return None


def _objectives(scenario, map_id):
    if scenario["status"] == "unobserved" or scenario["map_id"] != map_id:
        return None
    stage = scenario.get("stage_details") or {}
    names = {row["criterion_id"]: row.get("name") or None for row in stage.get("objectives", ())}
    progress = {row["objective_id"]: row["quantity"] for row in stage.get("progress", ())}
    bosses, enemy_id, total = CHALLENGE_OBJECTIVES.get(map_id, ((), None, None))

    def objective(criterion, required):
        quantity = progress.get(criterion)
        return {"criterion_id": criterion, "name": names.get(criterion), "quantity": quantity,
                "required_count": required, "complete": quantity >= required if quantity is not None else None}

    return {"scenario_id": scenario["scenario_id"], "bosses": [objective(boss, 1) for boss in bosses],
            "enemy_forces": objective(enemy_id, total) if enemy_id is not None else None,
            "progress": list(stage.get("progress", ()))}


class ChallengeMode:
    def __init__(self):
        self.records_reply = None
        self.last_completion = None
        self.reset()

    def reset(self):
        self.timer = None
        self.timer_observed_at = None
        self.completion = None

    def _estimated_timer(self):
        if self.timer is None:
            return None
        timer = dict(self.timer)
        phase = timer["phase"]
        if phase == "stopped":
            return timer
        elapsed = max(0, int((monotonic() - self.timer_observed_at) * 1000))
        if phase == "countdown":
            timer["remaining_ms"] = max(0, timer["remaining_ms"] - elapsed)
        else:
            timer["elapsed_ms"] += elapsed
        return timer

    def snapshot(self, world):
        limits = _medal_limits(world)
        on_challenge_map = limits is not None and world.dungeon_difficulty == DIFFICULTY
        observed = self.timer is not None or self.completion is not None
        objectives = _objectives(world.scenario.snapshot(world), world.map_id) if observed or on_challenge_map else None
        timer = self._estimated_timer()
        status = timer["phase"] if timer else ("ready" if objectives else "unobserved")
        if self.completion:
            status = "completed"
        return {"status": status, "map_id": world.map_id, "map_name": _map_name(world, world.map_id),
                "medal_limits_ms": limits, "timer": timer, "objectives": objectives,
                "completion": self.completion, "last_completion": self.last_completion}

    def receive(self, world, opcode, reader):
        if opcode in {COUNTDOWN, START, STOP}:
            timer = decode_timer(opcode, reader)
            # Scripted scenarios can also stop this timer when they finish.
            if timer is None or (opcode == STOP and self.timer is None):
                return
            if opcode == STOP:
                timer["elapsed_ms"] = self._estimated_timer().get("elapsed_ms")
            self.timer, self.timer_observed_at = timer, monotonic()
            emit_data(world, "challenge_timer", dict(timer, map_id=world.map_id))
        elif opcode in {RECORDS, RECORD_UPDATE}:
            rows = decode_records(opcode, reader)
            if opcode == RECORDS:
                self.records_reply = rows
            else:
                row, = rows
                emit_data(world, "challenge_record_update", dict(row, map_name=_map_name(world, row["map_id"])))
        else:
            result = decode_result(opcode, reader)
            result["map_name"] = _map_name(world, result["map_id"])
            if opcode == NEW_BEST:
                emit_data(world, "challenge_personal_best", result)
            else:
                if world.map_id == result["map_id"]:
                    self.completion = result
                    self.timer = {"phase": "stopped", "elapsed_ms": result["elapsed_ms"]}
                self.last_completion = result
                emit_data(world, "challenge_completion", result)

    def execute(self, world, verb, args):
        if verb == "challenge-status":
            if args:
                raise ValueError("usage: challenge-status")
            emit_data(world, "challenge_status", self.snapshot(world))
            return
        if len(args) > 1 or (args and (not args[0].isdecimal() or int(args[0]) <= 0)):
            raise ValueError("usage: challenge-records [MAP_ID]")
        map_id = int(args[0]) if args else None
        self.records_reply = None
        world.send_packet(REQUEST_RECORDS, b"")
        confirmed = world.play._wait(lambda: self.records_reply is not None, 5.0)
        records = None
        if confirmed:
            records = [dict(row, map_name=_map_name(world, row["map_id"]))
                       for row in self.records_reply if map_id is None or map_id == row["map_id"]]
        emit_data(world, "challenge_records", {"status": "confirmed" if confirmed else "unconfirmed",
                                               "map_id": map_id, "records": records})
