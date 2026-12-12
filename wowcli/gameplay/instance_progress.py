"""Dungeon and raid progress from encounter observations and native lockouts."""

import sqlite3
import struct
from uuid import uuid4

from wowcli.session import emit_data


RAID_DIFFICULTY = 0x0591  # CMSG and SMSG use the same opcode in build 18414.
_INSTANCE_TYPES = {1: "dungeon", 2: "raid"}
_RAID_MODES = {"10-normal": 3, "25-normal": 4, "10-heroic": 5, "25-heroic": 6}
_RAID_MODE_NAMES = {value: name for name, value in _RAID_MODES.items()}
_INSTANCE_MAP_TYPES = {1, 2, 5}


def _lookup(catalog, kind, entry):
    if entry is None:
        return {}
    try:
        return catalog.lookup(kind, entry) or {}
    except (OSError, ValueError, struct.error):
        return {}


def execute_raid_difficulty(world, args):
    if len(args) > 1 or (args and args[0] not in _RAID_MODES):
        raise ValueError("usage: raid-difficulty [10-normal|25-normal|10-heroic|25-heroic]")

    group = world.party.group or {}

    def observed_mode():
        # Leaving a raid can display 10-normal even when the group's setting is still 0.
        roster = world.party.group
        return roster.get("raid_difficulty") if roster else world.raid_difficulty

    previous = observed_mode()
    result = {}
    if not args:
        status = "observed" if previous is not None else "unknown"
    else:
        requested = _RAID_MODES[args[0]]
        result.update(requested_difficulty_id=requested, previous_difficulty_id=previous)
        if requested == previous:
            status = "already_set"
        elif world.play.pending_worldport is not None:
            status = "loading"
        elif group and group.get("leader_guid") != str(world.char_guid):
            status = "not_leader"
        elif _lookup(world.client_catalog, "map", world.map_id).get("instance_type") in _INSTANCE_MAP_TYPES:
            status = "inside_instance"
        else:
            world.send_packet(RAID_DIFFICULTY, struct.pack("<I", requested))

            def acknowledged():
                roster = world.party.group or {}
                return (bool(roster) == bool(group) and roster.get("guid") == group.get("guid")
                        and observed_mode() == requested)

            confirmed = world.play._wait(acknowledged, 5.0)
            status = "changed" if confirmed else "unconfirmed"
    current = observed_mode()
    if world.party.group:
        result["display_difficulty_id"] = world.raid_difficulty
    emit_data(world, "raid_difficulty_result", dict(result, status=status, difficulty_id=current,
                                                    mode=_RAID_MODE_NAMES.get(current)))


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


def _matched_encounters(world, context, credits):
    for encounter_id, credit_difficulty, final_for in credits:
        if credit_difficulty not in (0, context["difficulty_id"]):
            continue
        encounter = _lookup(world.client_catalog, "dungeon-encounter", encounter_id)
        if encounter.get("map_id") == context["map_id"]:
            yield encounter_id, encounter, final_for or None


class InstanceProgress:
    def __init__(self):
        self.reset()

    def reset(self):
        self.defeats = {}
        self.spell_watch = (None, False)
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
        credit_index = _credit_index(world.client_catalog)
        credits = credit_index.kills.get(kill["target_entry"]) if credit_index else None
        if not credits:
            return
        context = _context(world)
        if not context["instance_type"]:
            return
        for match in _matched_encounters(world, context, credits):
            self._record_defeat(
                world, context, match, source="party_kill_log", target_entry=kill["target_entry"],
                target_guid=kill["target_guid"], killer_guid=kill["source_guid"], combat_log_sequence=kill["sequence"],
            )

    def watches_spells(self, world):
        if world.play.pending_worldport is not None:
            return False
        map_id, watching = self.spell_watch
        if map_id != world.map_id:
            catalog = world.client_catalog
            credits = _credit_index(catalog)
            watching = bool(credits and any(
                _lookup(catalog, "dungeon-encounter", encounter_id).get("map_id") == world.map_id
                for rows in credits.spells.values() for encounter_id, _, _ in rows
            ))
            self.spell_watch = (world.map_id, watching)
        return watching

    def observe_spell_credit(self, world, cast):
        if not self.watches_spells(world) or not cast["hits"]:
            return
        credits = _credit_index(world.client_catalog).spells.get(cast["spell_id"])
        if not credits:
            return
        caster = world.play.objs.get(int(cast["caster_guid"]))
        if caster is None or caster.kind != "unit" or not caster.entry:
            return
        context = _context(world)
        if not context["instance_type"]:
            return
        for match in _matched_encounters(world, context, credits):
            self._record_defeat(
                world, context, match, source="encounter_credit_spell", credit_spell_id=cast["spell_id"],
                credit_caster_guid=cast["caster_guid"], credit_caster_entry=caster.entry,
            )

    def _record_defeat(self, world, context, match, *, source, target_guid=None, target_entry=None, **details):
        encounter_id, encounter, final_for = match
        index = encounter["index"]
        if index in self.defeats:
            return
        record = dict(
            context, index=index, encounter_id=encounter_id, name=encounter["name"],
            target_guid=target_guid, target_entry=target_entry, final_for_dungeon_id=final_for,
            source=source, **details,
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
        bosses = {row["target_guid"]: row["encounter_id"] for row in self.defeats.values() if row["target_guid"]}
        records = [
            dict(row, encounter_id=bosses.get(row.get("source_guid")))
            if kind == "items" or row.get("source") == "bonus_roll" else row
            for row in records
        ]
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
        credit_index = _credit_index(world.client_catalog)
        if credit_index and dungeon.get("difficulty_id") == context["difficulty_id"]:
            scripted = credit_index.scripted_finals.get(completion["dungeon_id"], ())
            matches = {match[0]: match for match in _matched_encounters(world, context, scripted)}
            if len(matches) == 1:
                self._record_defeat(world, context, next(iter(matches.values())), source="dungeon_finder_settlement")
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
        visit = self.visit_token
        realm_progress = world.instance_lockouts.current_progress(world, context["difficulty_id"])
        if world.play.pending_worldport is not None:
            emit_data(world, "instance_progress", dict(_context(world), status="loading"))
            return
        current = _context(world)
        if visit is not self.visit_token or current != context:
            emit_data(world, "instance_progress", dict(current, status="context_changed"))
            return

        catalog = world.client_catalog
        try:
            roster = catalog.dungeon_encounter_names(context["map_id"], context["difficulty_id"])
        except (OSError, ValueError, struct.error):
            roster = {}
        saved = {row["index"] for row in realm_progress.get("completed_encounters", ())}
        rows = []
        for index, (entry, name) in sorted(roster.items()):
            status = "unobserved"
            if index in self.defeats:
                status = "defeat_observed"
            elif index in saved:
                status = "lockout_completed"
            rows.append({"index": index, "encounter_id": entry, "name": name, "status": status})
        self.flush_history(world)
        history = dict(loot=self.loot, **self._history_link()) if getattr(world, "instance_journal", None) else {}
        emit_data(world, "instance_progress", dict(
            context, status="observed", encounter_credit_data=_credit_index(catalog) is not None,
            encounters=rows, defeats=list(self.defeats.values()), settlement=self.settlement,
            realm_progress=realm_progress, **history,
        ))
