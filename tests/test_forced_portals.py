from dataclasses import replace
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameobject_portals import export_objects
from wowcli.gameplay import travel
from wowcli.gossip_portals import load_gossip_portals
from wowcli.portal_data import FILENAME


def sql(table, fields):
    return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()


def objects(entry, source, cast, teleport, target, *, party=0, script="", kind=22):
    template, spawn = [0] * 50, [0] * 22
    template[0], template[1], template[3], template[48] = entry, kind, "Portal", script
    template[14 if kind == 22 else 24], template[16] = cast, party
    spawn[:3], spawn[9:12], spawn[20] = [92, entry, source], (10, 0, 0), ""
    return export_objects([sql("gameobject_template", template), sql("gameobject", spawn),
                           sql("spell_target_position", [teleport, 0, target, 500, 50, 5, 0])])


def load(rows, cast, teleport, *, difficulty=0, unit=25, effect=140, landing_effect=5, index=0):
    first, second = [0] * 30, [0] * 30
    first[:3] = 1, difficulty, effect
    first[23], first[25], first[27], first[28] = teleport, unit, cast, index
    second[:3] = 2, 0, landing_effect
    second[25:28] = 1, 17, teleport
    table = ClientTable(struct.pack("<4s4I60I", b"WDBC", 2, 30, 120, 0, *first, *second))
    with TemporaryDirectory() as root:
        data = {"build": 18414, "portals": [], "gameobjects": rows}
        (Path(root) / FILENAME).write_text(json.dumps(data), encoding="utf-8")
        catalog = ClientCatalog(root)
        catalog.tables["spell-effects"] = table, "SpellEffect.dbc"
        return catalog.travel_portals


class ForcedPortalTests(unittest.TestCase):
    def test_shanze_dao_joins_both_effects_and_reports_each_spell(self):
        for entry, cast, teleport in ((212558, 122716, 122717), (212634, 122727, 122726)):
            rows = objects(entry, 870, cast, teleport, 870)
            portal, = load(rows, cast, teleport)
            leg = travel.describe_leg(portal)
            self.assertEqual((leg["spell_id"], leg["teleport_spell_id"]), (cast, teleport))
            self.assertEqual(portal.destination, (500, 50, 5))
            self.assertEqual(travel.plan_route([portal], 870, (0, 0, 0), 870, portal.destination), [portal])

    def test_capital_routes_filter_by_faction_even_at_a_shared_destination(self):
        cast, teleport = 53141, 121847
        rows = objects(215112, 870, cast, teleport, 571)
        rows += objects(215121, 870, cast, teleport, 571)
        catalog = SimpleNamespace(travel_portals=load(rows, cast, teleport), transport_routes=[])
        for race, entry, faction in ((1, 215121, "alliance"), (2, 215112, "horde")):
            gate, = travel.available_edges(catalog, race)
            self.assertEqual(gate.entry, entry)
            self.assertEqual(travel.describe_leg(gate)["required_faction"], faction)
        self.assertEqual(travel.available_edges(catalog, 24), [])

    def test_pawdon_phase_explains_blocked_trip_before_walking(self):
        gate, = load(objects(215457, 0, 130703, 130702, 870), 130703, 130702)
        play = SimpleNamespace(quest_status=Mock(), walk_to=Mock(), nearest=Mock(return_value=None))
        world = SimpleNamespace(map_id=0, pos=(0, 0, 0), play=play, quest_progress=SimpleNamespace(completed=Mock()))
        world.quest_progress.completed.return_value = False
        for state in ("none", "incomplete"):
            play.quest_status.return_value = state
            for goal in (gate.destination, None, (580, 50, 5)):
                result = travel.follow_route(world, [gate], 870, goal, travel.TravelDeadline(5))
                self.assertEqual((result["status"], result["quest_status"]), ("quest_required", state))
                self.assertEqual(result["blocked_leg"]["required_quest_id"], 29547)
                self.assertEqual(result["blocked_leg"]["allowed_quest_states"], ("complete", "rewarded"))
        play.walk_to.assert_not_called()
        other = replace(gate, spawn_id=93, entrance=(800, 0, 0), required_quest=None, quest_states=())
        self.assertEqual(travel.plan_ground_route(world, [gate, other], 870, None), [other])
        self.assertIsNone(travel.plan_ground_route(world, [gate], 870, None, {gate.key}))
        for state, bit in (("none", None), ("complete", False), ("rewarded", True)):
            play.quest_status.return_value = state
            world.quest_progress.completed.return_value = bit
            self.assertEqual(travel._route_failure(world, [gate], 870, gate.destination), {})

    def test_map_only_trips_cannot_bypass_the_phase_via_rogers(self):
        gate, = load(objects(215457, 0, 130703, 130702, 870), 130703, 130702)
        choices = [[(14971, 0)], [(14971, 1), (15111, 0)]]
        rows = [dict(source_kind="unit", spawn_id=4000005, entry=66292, map_id=0, name="Rogers",
                     entrance=(800, 0, 0), choices=path,
                     targets=[dict(target_map=870, destination=(900, 0, 0), spell_effect=None)]) for path in choices]
        options = list(load_gossip_portals(rows, ()))
        catalog = SimpleNamespace(travel_portals=[gate, *options], transport_routes=[])
        self.assertFalse(travel.available_edges(catalog, 2))
        edges = travel.available_edges(catalog, 1)
        self.assertEqual(len(edges), 3)
        states = {29547: "incomplete", 29548: "none"}
        play = SimpleNamespace(quest_status=states.get, nearest=Mock(return_value=None))
        world = SimpleNamespace(pos=gate.entrance, map_id=0, play=play,
                                quest_progress=SimpleNamespace(completed=lambda _: False))
        result = travel.follow_route(world, edges, 870, None, travel.TravelDeadline(5))
        self.assertEqual(result["blocked_leg"]["entry"], gate.entry)
        for quest in ("none", "incomplete", "complete", "rewarded"):
            states.update({29547: "rewarded", 29548: quest})
            for option in options:
                self.assertEqual(travel._missing_quests(world, option), quest != "incomplete")
                self.assertEqual(travel.describe_leg(option)["quest_options"][0][-1]["quest_id"], 29548)
            world.pos = options[0].entrance
            self.assertEqual(travel.plan_ground_route(world, edges, 870, None),
                             [options[0]] if quest == "incomplete" else [gate])

    def test_capital_crossing_checks_the_actual_arrival_within_the_continent(self):
        gate, = load(objects(215457, 0, 130703, 130702, 870), 130703, 130702)
        arrival = {"kind": "cross_map", "map_id": 870, "position": (800, 40, 50)}
        world = SimpleNamespace(map_id=870, play=SimpleNamespace(cross_map_arrival=arrival, transfer_aborts={}))
        previous = None, None, None
        self.assertEqual(travel._wait_arrival(world, gate, previous, lambda: 1)["status"], "unexpected_arrival")
        arrival["position"] = gate.destination
        self.assertEqual(travel._wait_arrival(world, gate, previous, lambda: 1)["status"], "arrived")

    def test_unrelated_or_incomplete_spell_sequences_are_not_routes(self):
        params = 212558, 870, 122716, 122717, 870
        rows = objects(*params)
        for options in (dict(unit=1), dict(difficulty=2), dict(effect=77), dict(landing_effect=77), dict(index=1)):
            self.assertEqual(load(rows, 122716, 122717, **options), [])
        self.assertEqual(load(rows, 122716, 999), [])
        self.assertEqual(load([dict(rows[0], teleport_spell_id=999)], 122716, 999), [])
        self.assertEqual(load([dict(rows[0], entry=99)], 122716, 122717), [])
        for options in (dict(kind=10), dict(party=1), dict(script="other")):
            self.assertEqual(objects(*params, **options), [])
        self.assertEqual(objects(212558, 870, 122716, 122717, 1), [])
        self.assertEqual(objects(212558, 870, 122727, 122717, 870), [])
