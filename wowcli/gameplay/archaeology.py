"""Survey, collect archaeology fragments, and complete active research projects."""

import math
import struct

from wowcli import archaeology_data
from wowcli.gameplay import inventory, loot, loot_packets
from wowcli.session import emit_data


COMMANDS = {"archaeology-state", "archaeology-survey", "archaeology-loot",
            "archaeology-solve", "archaeology-history"}
SURVEY_RESULT, RESEARCH_COMPLETE, HISTORY = 0x1160, 0x0C0E, 0x08AB
REQUEST_HISTORY = 0x15E2
REPLIES = {SURVEY_RESULT, RESEARCH_COMPLETE, HISTORY}
SURVEY_SPELL = 80451
RESEARCHING_WORDS = 8
SITES_TAB, PROGRESS_TAB = 2, 3
SURVEY_TOOLS = {204272: ("green", 5, 40), 206589: ("yellow", 40, 80), 206590: ("red", 80, None)}
DATA_ERRORS = (OSError, ValueError, struct.error)


def active_projects(player, researching_field):
    projects = []
    for offset in range(RESEARCHING_WORDS):
        word = player.u32(researching_field + offset)
        projects.extend(project for project in (word >> 16, word & 0xFFFF) if project)
    return projects


def balance(world, currency):
    amount, _ = world.currency_wallet.observation(currency)
    return 0 if amount is None and world.currency_wallet.received else amount


class Archaeology:
    def __init__(self):
        self.survey = None
        self.find = None
        self.completion = None
        self.history = None

    def leave_map(self):
        self.find = None
        self.survey = None

    def receive(self, world, opcode, reader):
        if opcode == SURVEY_RESULT:
            total, found, branch = (reader.read_u32() for _ in range(3))
            success = bool(reader.read_bit())
            if reader.remaining() or found > total:
                raise ValueError("invalid archaeology survey reply")
            self.survey = {"finds_total": total, "finds_completed": found, "branch_id": branch, "find_dug": success}
        elif opcode == RESEARCH_COMPLETE:
            timestamp, project, count = (reader.read_u32() for _ in range(3))
            if reader.remaining():
                raise ValueError("invalid research completion reply")
            self.completion = {"project_id": project, "completed_count": count, "first_completed_at": timestamp}
            emit_data(world, "archaeology_research_complete", self.completion)
        else:
            count = reader.read_bits(20)
            if reader.remaining() != count * 12:
                raise ValueError("invalid archaeology history size")
            self.history = [{"project_id": reader.read_u32(), "completed_count": reader.read_u32(),
                             "first_completed_at": reader.read_u32()} for _ in range(count)]

    def state(self, world, player, researching):
        tabs = player.dynamic_fields
        site_ids = tabs.get(SITES_TAB, ())
        progress = tabs.get(PROGRESS_TAB, ())
        try:
            sites = world.client_catalog.archaeology_sites
        except DATA_ERRORS:
            sites = {}
        try:
            projects = world.client_catalog.archaeology_projects
        except DATA_ERRORS:
            projects = {}
        active_sites = []
        for index, site_id in enumerate(site_ids):
            if not site_id:
                continue
            info = sites.get(site_id, {"id": site_id})
            contains = (world.pos and info.get("map_id") == world.map_id
                        and archaeology_data.inside(info["boundary"], world.pos))
            count = progress[index] if len(progress) == len(site_ids) else None
            active_sites.append(dict(info, current=bool(contains), finds_completed=count))
        active = []
        for project_id in active_projects(player, researching):
            project = projects.get(project_id)
            if project:
                active.append(dict(project, fragment_balance=balance(world, project["currency_id"])))
            else:
                active.append({"id": project_id})
        return {"digsites": active_sites, "projects": active, "survey_learned": SURVEY_SPELL in world.play.known_spells,
                "site_data_available": bool(sites), "project_data_available": bool(projects),
                "pending_find_guid": str(self.find) if self.find in world.play.objs else None}

    @staticmethod
    def _nearby_owned_objects(world, owner_field):
        return {guid: obj for guid, obj in world.play.objs.items()
                if obj.kind == "go" and obj.u64(owner_field) == world.char_guid and obj.position()
                and math.dist(obj.position(), world.pos) <= 12}

    def survey_at_position(self, world, owner_field):
        if SURVEY_SPELL not in world.play.known_spells:
            return {"status": "profession_required"}
        if world.play.is_dead() or world.pos is None or world.play.pending_worldport is not None:
            return {"status": "character_unavailable"}
        if self.find in world.play.objs:
            return {"status": "uncollected_find", "guid": str(self.find)}
        before = self._nearby_owned_objects(world, owner_field)
        self.survey = None
        cast = world.casts.run(world, SURVEY_SPELL, None, 8.0)
        if cast["status"] == "rejected":
            return {"status": "rejected", "reason": cast["reason"]}

        def spawned():
            if self.survey is None:
                return None
            return next((obj for guid, obj in self._nearby_owned_objects(world, owner_field).items()
                         if guid not in before and (obj.entry not in SURVEY_TOOLS) == self.survey["find_dug"]), None)

        world.play._wait(lambda: spawned() is not None, 3.0)
        obj = spawned()
        if obj is None:
            return dict(self.survey or {}, status="unconfirmed")
        result = dict(self.survey, guid=str(obj.guid), entry=obj.entry, position=obj.position(), map_id=world.map_id)
        if self.survey["find_dug"]:
            self.find = obj.guid
            return dict(result, status="find")
        color, near, far = SURVEY_TOOLS[obj.entry]
        return dict(result, status="indicator", color=color, bearing_radians=obj.o % math.tau,
                    distance_hint_yards={"beyond": near, "up_to": far})

    def collect(self, world, writer, money_field):
        guid = self.find
        play = world.play
        if guid not in play.objs or not self.survey or not self.survey["find_dug"]:
            return {"status": "find_unavailable"}
        if play.is_dead():
            return {"status": "character_unavailable"}
        result = {"find_guid": str(guid), "branch_id": self.survey["branch_id"]}
        state = world.loot_state
        if any(window["source_guid"] != guid for window in state.windows.values()):
            return dict(result, status="other_loot_open")
        if not state.windows:
            world.loot_open(guid)
            play._wait(lambda: state.response is not None and not state.pending_windows, 5.0)
        window = next((row for row in state.windows.values() if row["source_guid"] == guid), None)
        if window is None:
            return dict(result, status="loot_rejected" if state.response == "rejected" else "loot_unconfirmed")
        receipts = []
        for row in tuple(window["currencies"]):
            if row["slot_type"] not in loot_packets.AVAILABLE:
                continue
            currency, slot = row["currency_id"], row["slot"]
            before = balance(world, currency)
            world.send_packet(loot_packets.STORE, loot_packets.take_packet(writer, [(window["loot_guid"], slot)]))
            play._wait(lambda: slot in window["removed"], 5.0)
            after = balance(world, currency)
            received = after - before if before is not None and after is not None and slot in window["removed"] else None
            receipts.append({"currency_id": currency, "offered": row["count"], "received": received})
        if window["currencies"] or any(row["received"] is None for row in receipts):
            return dict(result, status="unconfirmed", fragments=receipts)
        collected = loot.collect_all(world, writer, 0.0, money_field, keep_incomplete=True)
        if collected["close_status"] not in ("closed", "already_closed"):
            return dict(result, status="loot_pending", fragments=receipts, loot=collected)
        self.find = None
        return dict(result, status="collected", fragments=receipts, loot=collected)

    def solve(self, world, player, researching, project_id, keystones):
        if project_id not in active_projects(player, researching):
            raise ValueError("project must be active on the character")
        try:
            project = world.client_catalog.archaeology_projects.get(project_id)
        except DATA_ERRORS as exc:
            raise ValueError("solving requires extracted ResearchProject, ResearchBranch and SpellEffect data") from exc
        if project is None:
            raise ValueError("active project is missing from the extracted client data")
        key_id = project["keystone_item_id"]
        if not 0 <= keystones <= project["keystone_slots"] or keystones and not key_id:
            raise ValueError("invalid keystone count for this project")
        currency = project["currency_id"]
        fragments = project["required_fragments"] - keystones * (20 if project["branch_id"] >= 29 else 12)
        if fragments <= 0:
            raise ValueError("keystone count leaves no valid fragment cost")
        before = balance(world, currency)
        carried = inventory.carried_counts(world.play)
        result = dict(project, fragment_cost=fragments, keystones=keystones)
        if before is None:
            return dict(result, status="currency_unobserved")
        if before < fragments or keystones and carried[key_id] < keystones:
            return dict(result, status="missing_materials", fragment_balance=before, keystones_in_bags=carried[key_id])
        if world.play.is_dead():
            return dict(result, status="character_unavailable")
        research = [(2, fragments, currency)]
        if keystones:
            research.append((1, keystones, key_id))
        self.completion = None

        def observed():
            if not self.completion or self.completion["project_id"] != project_id:
                return False
            if balance(world, currency) != before - fragments:
                return False
            after = inventory.carried_counts(world.play)
            return ((not keystones or after[key_id] == carried[key_id] - keystones)
                    and (not project["product_item_ids"]
                         or any(after[item] > carried[item] for item in project["product_item_ids"])))

        with world.casts.expect(spell=project["spell_id"]) as sequence:
            world.cast(project["spell_id"], sequence=sequence, research=research)
            world.play._wait(lambda: observed() or (world.casts.result or {}).get("status") == "rejected", 18.0)
            cast = world.casts.result
        if cast and cast["status"] == "rejected":
            return dict(result, status="rejected", reason=cast["reason"])
        return dict(result, status="solved" if observed() else "unconfirmed",
                    completion=self.completion, fragment_balance=balance(world, currency))

    def execute(self, world, writer, owner_field, researching, money_field, verb, args):
        player = world.play.me()
        if player is None:
            raise ValueError("character state has not arrived yet")
        if verb == "archaeology-solve":
            if not 1 <= len(args) <= 2 or (len(args) == 2 and not args[1].startswith("keystones=")):
                raise ValueError("usage: archaeology-solve PROJECT_ID [keystones=N]")
            result = self.solve(world, player, researching, int(args[0]), int(args[1][10:]) if len(args) == 2 else 0)
        elif args:
            raise ValueError(f"{verb} does not take arguments")
        elif verb == "archaeology-state":
            result = self.state(world, player, researching)
        elif verb == "archaeology-survey":
            result = self.survey_at_position(world, owner_field)
        elif verb == "archaeology-loot":
            result = self.collect(world, writer, money_field)
        else:
            self.history = None
            world.send_packet(REQUEST_HISTORY)
            world.play._wait(lambda: self.history is not None, 5.0)
            result = {"status": "observed" if self.history is not None else "unconfirmed", "projects": self.history or []}
        emit_data(world, verb.replace("-", "_"), result)
