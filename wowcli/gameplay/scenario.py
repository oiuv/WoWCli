"""Scenario stage, objective and reward observations for client build 18414."""

import struct

from wowcli.packet import PacketGuid
from wowcli.session import emit_data

STATE, PROGRESS = 0x088F, 0x02BA
REPLIES = {STATE, PROGRESS}
REMOVED = 0x1


def _record(objective, actor, quantity, flags, date, from_start, from_create):
    return {
        "objective_id": objective, "actor_guid": str(actor.value()), "quantity": quantity.value(),
        "flags": flags, "packed_date": date, "elapsed_since_start": from_start,
        "elapsed_since_create": from_create,
    }


def _state_record(reader, actor, quantity, flags):
    quantity.seqs(reader, (3, 7, 5))
    from_start = reader.read_u32()
    quantity.seqs(reader, (2,))
    from_create = reader.read_u32()
    quantity.seqs(reader, (6, 4))
    date = reader.read_u32()
    quantity.seqs(reader, (1,))
    actor.seqs(reader, (3, 2, 1, 5, 4, 7))
    quantity.seqs(reader, (0,))
    actor.seqs(reader, (6, 0))
    objective = reader.read_u32()
    return _record(objective, actor, quantity, flags, date, from_start, from_create)


def decode_state(reader):
    state = {field: reader.read_u32() for field in
             ("max_wave", "timer", "medal", "scenario_id", "wave", "bonus_data_count")}
    state["stage"] = reader.read_i32()
    count = reader.read_bits(19)
    reader.read_bit()
    if count * 18 > reader.remaining():
        raise ValueError("scenario state progress count exceeds packet size")

    masks = []
    for _ in range(count):
        actor, quantity = PacketGuid(), PacketGuid()
        actor.masks(reader, (3, 5))
        quantity.masks(reader, (2,))
        actor.masks(reader, (6,))
        quantity.masks(reader, (7,))
        actor.masks(reader, (1, 7, 0))
        quantity.masks(reader, (3,))
        actor.masks(reader, (4,))
        quantity.masks(reader, (0, 5, 1, 4))
        actor.masks(reader, (2,))
        quantity.masks(reader, (6,))
        masks.append((actor, quantity, reader.read_bits(4)))
    reader.read_bit()

    progress = [_state_record(reader, *mask) for mask in masks]
    if reader.remaining():
        raise ValueError("unexpected scenario state trailer")
    return state, progress


def decode_progress(reader):
    actor, quantity = PacketGuid(), PacketGuid()
    actor.masks(reader, (6, 4, 5))
    quantity.masks(reader, (1, 5, 6, 7, 4))
    actor.masks(reader, (1,))
    quantity.masks(reader, (0,))
    actor.masks(reader, (2, 3))
    quantity.masks(reader, (2, 3))
    actor.masks(reader, (0,))
    flags = reader.read_bits(4)
    actor.masks(reader, (7,))

    quantity.seqs(reader, (5, 2))
    actor.seqs(reader, (7, 4))
    quantity.seqs(reader, (4, 0))
    actor.seqs(reader, (1, 2))
    from_start = reader.read_u32()
    quantity.seqs(reader, (3,))
    objective = reader.read_u32()
    quantity.seqs(reader, (1,))
    date = reader.read_u32()
    from_create = reader.read_u32()
    actor.seqs(reader, (0, 3, 6))
    quantity.seqs(reader, (7, 6))
    actor.seqs(reader, (5,))
    if reader.remaining():
        raise ValueError("unexpected scenario progress trailer")
    return _record(objective, actor, quantity, flags, date, from_start, from_create)


class Scenario:
    def __init__(self):
        self.reset()
        self.last_completion = None

    def reset(self):
        self.state = None
        self.map_id = None
        self.details = {}
        self.progress = {}
        self.completion = None

    def _stage_for(self, objective):
        current = self.state["stage"]
        stages = self.details.get("stages", {})
        matches = []
        for stage, entry in stages.items():
            if any(objective in (row["criterion_id"], row["tree_id"]) for row in entry["objectives"]):
                matches.append(stage)
        if current not in matches and len(matches) == 1:
            return matches[0]
        return current

    def _apply_progress(self, record, stage):
        by_id = self.progress.setdefault(stage, {})
        objective = record["objective_id"]
        if record["flags"] & REMOVED:
            by_id.pop(objective, None)
        else:
            by_id[objective] = record

    def _stage_details(self, stage):
        data = self.details.get("stages", {}).get(stage, {})
        records = self.progress.get(stage, {})
        objectives = []
        for objective in data.get("objectives", ()):
            record = records.get(objective["criterion_id"]) or records.get(objective["tree_id"])
            quantity = record["quantity"] if record is not None else None
            objectives.append(dict(
                objective, quantity=quantity,
                complete=quantity >= objective["required_count"] if quantity is not None else None,
            ))
        return {
            "stage": stage, "name": data.get("name"), "description": data.get("description"),
            "objectives": objectives, "progress": list(records.values()),
        }

    def snapshot(self, world):
        if self.state is None:
            return {"status": "unobserved", "map_id": world.map_id, "last_completion": self.last_completion}
        stage = self.state["stage"]
        status = "completed" if self.completion else "active" if stage >= 0 else "waiting"
        return {
            **self.state, "status": status, "map_id": self.map_id, "name": self.details.get("name"),
            "stage_details": self._stage_details(stage) if stage >= 0 else None,
            "previous_stages": [self._stage_details(number) for number in sorted(self.progress)
                                if 0 <= number < stage],
            "completion": self.completion,
        }

    def receive(self, world, opcode, reader):
        if opcode == STATE:
            state, records = decode_state(reader)
            if (self.state is None or self.state["scenario_id"] != state["scenario_id"]
                    or self.map_id != world.map_id):
                self.reset()
                self.map_id = world.map_id
                try:
                    self.details = world.client_catalog.scenario_details(state["scenario_id"])
                except (OSError, ValueError, struct.error):
                    pass
            self.state = state
            for record in records:
                self._apply_progress(record, self._stage_for(record["objective_id"]))
            emit_data(world, "scenario_update", self.snapshot(world))
            return

        record = decode_progress(reader)
        if self.state is None:
            emit_data(world, "scenario_progress", dict(record, map_id=world.map_id, scenario_id=None, stage=None))
            return
        stage = self._stage_for(record["objective_id"])
        self._apply_progress(record, stage)
        emit_data(world, "scenario_progress", dict(
            record, map_id=self.map_id, scenario_id=self.state["scenario_id"], stage=stage,
        ))

    def observe_completion(self, world, reward):
        if self.state is None or self.completion is not None:
            return
        try:
            dungeon = world.client_catalog.lookup("lfg-dungeon", reward["dungeon_id"]) or {}
        except (OSError, ValueError, struct.error):
            return
        if self.map_id is None or dungeon.get("map_id") != self.map_id or world.map_id != self.map_id:
            return
        self.completion = dict(reward, scenario_id=self.state["scenario_id"], map_id=self.map_id)
        self.last_completion = self.completion
        emit_data(world, "scenario_completion", self.completion)

    def execute(self, world, args):
        if args:
            raise ValueError("usage: scenario-state")
        emit_data(world, "scenario_state", self.snapshot(world))
