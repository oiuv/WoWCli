"""Scenario stage, objective and reward observations for client build 18414."""

import struct

from wowcli.gameplay import proving_grounds, scenario_poi
from wowcli.packet import PacketGuid
from wowcli.session import emit_data

STATE, PROGRESS = 0x088F, 0x02BA
REPLIES = {STATE, PROGRESS, scenario_poi.REPLY}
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
        self.bonus_progress = {}
        self.poi_pending = None
        self.poi_reply = None
        self.completion = None

    def _sections(self):
        for stage, info in self.details.get("stages", {}).items():
            yield False, stage, info
        for bonus_id, info in self.details.get("bonus_steps", {}).items():
            yield True, bonus_id, info

    def _scope_for(self, objective):
        current = (False, self.state["stage"])
        trees, criteria = [], []
        for bonus, number, info in self._sections():
            objectives = info["objectives"]
            scope = (bonus, number)
            if objective in info.get("tree_ids", ()) or any(row["tree_id"] == objective for row in objectives):
                trees.append(scope)
            elif any(row["criterion_id"] == objective for row in objectives):
                criteria.append(scope)
        matches = trees or criteria
        return matches[0] if len(matches) == 1 else current

    def _apply_progress(self, record):
        objective = record["objective_id"]
        bonus, number = self._scope_for(objective)
        progress = self.bonus_progress if bonus else self.progress
        by_id = progress.setdefault(number, {})
        if record["flags"] & REMOVED:
            by_id.pop(objective, None)
        else:
            by_id[objective] = record
        return {"stage": None, "bonus_step_id": number} if bonus else {"stage": number}

    @staticmethod
    def _section_details(data, records):
        objectives = []
        for objective in data.get("objectives", ()):
            record = records.get(objective["tree_id"]) or records.get(objective["criterion_id"])
            quantity = record["quantity"] if record is not None else None
            objectives.append(dict(
                objective, quantity=quantity,
                complete=quantity >= objective["required_count"] if quantity is not None else None,
            ))
        return {"name": data.get("name"), "description": data.get("description"), "tree_id": data.get("tree_id"),
                "objectives": objectives, "progress": list(records.values())}

    def _stage_details(self, stage):
        row = self.details.get("stages", {}).get(stage, {})
        return dict(self._section_details(row, self.progress.get(stage, {})), stage=stage)

    def _bonus_details(self):
        rows = self.details.get("bonus_steps", {})
        return [dict(self._section_details(data, self.bonus_progress.get(step, {})), step_id=step,
                     order=data["order"]) for step, data in sorted(rows.items(), key=lambda pair: (pair[1]["order"], pair[0]))]

    def snapshot(self, world):
        if self.state is None:
            return {"status": "unobserved", "map_id": world.map_id, "last_completion": self.last_completion}
        stage = self.state["stage"]
        status = "completed" if self.completion else "active" if stage >= 0 else "waiting"
        result = {
            **self.state, "status": status, "map_id": self.map_id, "name": self.details.get("name"),
            "stage_details": self._stage_details(stage) if stage >= 0 else None,
            "previous_stages": [self._stage_details(number) for number in sorted(self.progress)
                                if 0 <= number < stage],
            "bonus_steps": self._bonus_details(), "completion": self.completion,
        }
        if self.map_id == proving_grounds.MAP_ID:
            result["proving_grounds"] = world.proving_grounds.snapshot(world)
        return result

    def receive(self, world, opcode, reader):
        if opcode == scenario_poi.REPLY:
            reply = scenario_poi.decode_reply(reader)
            if self.poi_pending is not None and reply.keys() <= self.poi_pending:
                self.poi_reply = reply
            return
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
                self._apply_progress(record)
            if world.map_id == proving_grounds.MAP_ID:
                world.proving_grounds.observe_state(world, state)
            emit_data(world, "scenario_update", self.snapshot(world))
            return

        record = decode_progress(reader)
        if self.state is None:
            emit_data(world, "scenario_progress", dict(record, map_id=world.map_id, scenario_id=None, stage=None))
            return
        scope = self._apply_progress(record)
        emit_data(world, "scenario_progress", dict(
            record, map_id=self.map_id, scenario_id=self.state["scenario_id"], **scope,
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

    def _poi_sections(self, all_stages):
        current = self.state["stage"]
        selected = {}
        for bonus, number, info in self._sections():
            if not bonus and not all_stages and number != current:
                continue
            section = {"bonus_step_id": number} if bonus else {"stage": number}
            section["name"] = info["name"]
            for tree_id in info.get("tree_ids", ()):
                selected.setdefault(tree_id, []).append(section)
        return selected

    def _pois(self, world, writer, all_stages):
        if self.state is None:
            return {"status": "unobserved", "map_id": world.map_id, "markers": []}

        details = self.details
        selected = self._poi_sections(all_stages)
        ids = list(selected)
        result = {"map_id": self.map_id, "scenario_id": self.state["scenario_id"], "stage": self.state["stage"],
                  "scope": "all" if all_stages else "current", "criteria_tree_ids": ids,
                  "confirmed_tree_ids": [], "markers": []}
        if not ids:
            return dict(result, status="objectives_unavailable")
        observed = {}
        status = "confirmed"
        for start in range(0, len(ids), scenario_poi.BATCH_SIZE):
            batch = ids[start:start + scenario_poi.BATCH_SIZE]
            self.poi_pending = set(batch)
            self.poi_reply = None
            try:
                world.send_packet(scenario_poi.REQUEST, scenario_poi.encode_query(writer, batch))
                world.play._wait(lambda: self.poi_reply is not None or self.details is not details, 5)
                if self.details is not details:
                    return dict(result, status="scenario_changed", markers=[], confirmed_tree_ids=[])
                reply = self.poi_reply
            finally:
                self.poi_pending = None
            if reply is None:
                status = "unconfirmed"
                break
            result["confirmed_tree_ids"].extend(batch)
            observed.update(reply)

        try:
            local = world.client_catalog.scenario_markers if any(not observed.get(key) for key in ids) else {}
        except (OSError, ValueError):
            local = {}
        for tree_id in ids:
            native = observed.get(tree_id)
            markers = native or local.get(tree_id)
            if markers:
                result["markers"].append({"criteria_tree_id": tree_id, "sections": selected[tree_id],
                                          "source": "realm" if native else "local_world_data", "markers": markers})
        return dict(result, status=status)

    def execute_pois(self, world, writer, args):
        if args not in ([], ["all"]):
            raise ValueError("usage: scenario-pois [all]")
        emit_data(world, "scenario_pois", self._pois(world, writer, bool(args)))
