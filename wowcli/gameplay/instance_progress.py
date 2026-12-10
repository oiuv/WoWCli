"""Current dungeon and raid progress from native combat and Finder results."""

import sqlite3
import struct
from uuid import uuid4

from wowcli.session import emit_data


RAID_DIFFICULTY = 0x0591
_INSTANCE_TYPES = {1: "dungeon", 2: "raid"}


def _lookup(catalog, kind, entry):
    if entry is None:
        return {}
    try:
        return catalog.lookup(kind, entry) or {}
    except (OSError, ValueError, struct.error):
        return {}


def _difficulty(world, map_id, instance_type):
    group = world.party.group or {}
    catalog = world.client_catalog
    finder = _lookup(catalog, "lfg-dungeon", group.get("lfg_dungeon_id"))
    if group.get("lfg") and finder.get("map_id") == map_id:
        return finder.get("difficulty_id"), "finder_entry"

    field = "raid_difficulty" if instance_type == "raid" else "dungeon_difficulty"
    selected = group.get(field, getattr(world, field, None))
    try:
        supported = catalog.map_difficulties.get(map_id, set())
    except (OSError, ValueError, struct.error):
        supported = set()
    if selected in supported:
        return selected, "selected_difficulty"
    if len(supported) == 1:
        return next(iter(supported)), "map_difficulty"
    return None, None


def _context(world):
    catalog, map_id = world.client_catalog, world.map_id
    map_data = _lookup(catalog, "map", map_id)
    instance_type = _INSTANCE_TYPES.get(map_data.get("instance_type"))
    difficulty, source = _difficulty(world, map_id, instance_type) if instance_type else (None, None)
    return {
        "map_id": map_id, "map_name": map_data.get("name"), "instance_type": instance_type,
        "difficulty_id": difficulty, "difficulty_source": source,
        "difficulty_name": _lookup(catalog, "difficulty", difficulty).get("name"),
    }


def _credit_index(catalog):
    try:
        return catalog.encounter_credit_index
    except (OSError, ValueError, struct.error):
        return None


class InstanceProgress:
    def __init__(self):
        self.reset()

    def reset(self):
        self.defeats = {}
        self.settlement = None
        self.loot = {"items": [], "money": []}
        self.visit_token = object()
        self.history_visit_id = None
        self.pending_history = None
        self.history_saved = False

    def _record_history(self, world, context):
        if getattr(world, "instance_journal", None) is None:
            return {}
        if self.history_visit_id is None:
            self.history_visit_id = uuid4().hex
        self.pending_history = dict(
            context, defeats=list(self.defeats.values()), settlement=self.settlement,
            loot={kind: list(rows) for kind, rows in self.loot.items()},
        )
        self.flush_history(world)
        return self._history_link()

    def flush_history(self, world):
        if self.pending_history is None:
            return
        try:
            world.instance_journal.save(world.char_guid, self.history_visit_id, self.pending_history)
        except (sqlite3.Error, ValueError) as exc:
            emit_data(world, "instance_history_error", {
                "status": "write_failed", "visit_id": self.history_visit_id, "message": str(exc),
            })
        else:
            self.pending_history = None
            self.history_saved = True

    def _history_link(self):
        return {"history_visit_id": self.history_visit_id} if self.history_saved else {}

    def observe_kill(self, world, kill):
        if not kill or not kill["target_entry"] or world.play.pending_worldport is not None:
            return
        source = kill["source_guid"]
        if source != str(world.char_guid) and (source is None or int(source) not in world.play.objs):
            return
        catalog = world.client_catalog
        map_id = world.map_id
        credits = (_credit_index(catalog) or {}).get(kill["target_entry"])
        if not credits:
            return
        context = _context(world)
        difficulty = context["difficulty_id"]
        if not context["instance_type"]:
            return
        for encounter_id, credit_difficulty, final_for in credits:
            if credit_difficulty not in (0, difficulty):
                continue
            encounter = _lookup(catalog, "dungeon-encounter", encounter_id)
            if encounter.get("map_id") != map_id:
                continue
            index = encounter["index"]
            if index in self.defeats:
                continue
            record = dict(
                context, index=index, encounter_id=encounter_id, name=encounter["name"],
                target_entry=kill["target_entry"], target_guid=kill["target_guid"],
                killer_guid=kill["source_guid"], final_for_dungeon_id=final_for or None,
                combat_log_sequence=kill["sequence"], source="party_kill_log",
            )
            self.defeats[index] = record
            world.events.append(("instance_boss_defeated", encounter_id))
            emit_data(world, "instance_boss_defeated", dict(record, **self._record_history(world, context)))

    def observe_loot(self, world, visit_token, kind, records):
        if not records or visit_token is not self.visit_token or world.play.pending_worldport is not None:
            return
        context = _context(world)
        if not context["instance_type"]:
            return
        if kind == "items":
            bosses = {row["target_guid"]: row["encounter_id"] for row in self.defeats.values()}
            records = [dict(row, encounter_id=bosses.get(row["source_guid"])) for row in records]
        self.loot[kind].extend(records)
        emit_data(world, "instance_loot_received", dict(
            context, kind=kind, records=records, **self._record_history(world, context),
        ))

    def observe_settlement(self, world, completion):
        context = _context(world)
        if not context["instance_type"] or world.play.pending_worldport is not None:
            return
        dungeon = _lookup(world.client_catalog, "lfg-dungeon", completion["dungeon_id"])
        if dungeon.get("map_id") != context["map_id"]:
            return
        settlement = dict(completion, source="dungeon_finder")
        if settlement == self.settlement:
            self.flush_history(world)
            return
        self.settlement = settlement
        emit_data(world, "instance_run_settled", dict(
            context, settlement=self.settlement, **self._record_history(world, context),
        ))

    def execute(self, world, args):
        if args:
            raise ValueError("Usage: instance-progress")
        context = _context(world)
        if world.play.pending_worldport is not None:
            emit_data(world, "instance_progress", dict(context, status="loading"))
            return
        if not context["instance_type"]:
            status = "outside_instance" if context["map_name"] else "map_data_unavailable"
            emit_data(world, "instance_progress", dict(context, status=status))
            return
        catalog = world.client_catalog
        try:
            roster = catalog.dungeon_encounter_names(context["map_id"], context["difficulty_id"])
        except (OSError, ValueError, struct.error):
            roster = {}
        rows = [
            {"index": index, "encounter_id": entry, "name": name,
             "status": "defeat_observed" if index in self.defeats else "unobserved"}
            for index, (entry, name) in sorted(roster.items())
        ]
        self.flush_history(world)
        history = dict(loot=self.loot, **self._history_link()) if getattr(world, "instance_journal", None) else {}
        emit_data(world, "instance_progress", dict(
            context, status="observed", encounter_credit_data=_credit_index(catalog) is not None,
            encounters=rows, defeats=list(self.defeats.values()), settlement=self.settlement, **history,
        ))
