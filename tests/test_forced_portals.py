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
from wowcli.gameplay import flight_journey, travel
from wowcli.gossip_portals import load_gossip_portals
from wowcli.portal_data import FILENAME


def sql(table, fields):
    return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()


def objects(entry, source, cast, teleport, target, *, party=0, script="", kind=22, phase=1):
    template, spawn = [0] * 50, [0] * 22
    template[0], template[1], template[3], template[48] = entry, kind, "Portal", script
    template[14 if kind == 22 else 24], template[16] = cast, party
    spawn[:3], spawn[9:12], spawn[20] = [92, entry, source], (10, 0, 0), ""
    spawn[6] = phase
    return export_objects([sql("gameobject_template", template), sql("gameobject", spawn),
                           sql("spell_target_position", [teleport, 0, target, 500, 50, 5, 0])])


def load(rows, cast, teleport, *, difficulty=0, unit=25, effect=140, landing_effect=5, index=0):
    first, second = [0] * 30, [0] * 30
    first[:3] = 1, difficulty, effect
    first[23], first[25], first[27], first[28] = teleport, unit, cast, index
    second[:3] = 2, 0, landing_effect
    second[25:28] = 1, 17, teleport
    return load_effects(rows, first, second)


def load_effects(rows, *records):
    header = struct.pack("<4s4I", b"WDBC", len(records), 30, 120, 0)
    table = ClientTable(header + b"".join(struct.pack("<30I", *row) for row in records))
    with TemporaryDirectory() as root:
        data = {"build": 18414, "portals": [], "gameobjects": rows}
        (Path(root) / FILENAME).write_text(json.dumps(data), encoding="utf-8")
        catalog = ClientCatalog(root)
        catalog.tables["spell-effects"] = table, "SpellEffect.dbc"
        return catalog.travel_portals


class AcherusPortalTests(unittest.TestCase):
    def load_delivery(self, entry, spell, quest, target, *, base=None, unit=25, effect=77, difficulty=0,
                      quest_index=1, landing_effect=5, landing_index=0, phase=256):
        rows = objects(entry, 0, spell, spell + 1, target, phase=phase)
        cast, check, landing = [0] * 30, [0] * 30, [0] * 30
        cast[:3], cast[6], cast[25:29] = (1, difficulty, effect), base or spell + 1, (unit, 0, spell, 0)
        check[:3], check[6], check[25:29] = (2, 0, 3), quest, (25, 0, spell, quest_index)
        landing[:3], landing[25:29] = (3, 0, landing_effect), (25, 17, spell + 1, landing_index)
        return load_effects(rows, cast, check, landing)

    def test_letter_must_be_complete_and_still_in_the_log(self):
        for entry, spell, quest, target, race, faction in (
                (193053, 58420, 13188, 0, 1, "alliance"), (193052, 58418, 13189, 1, 2, "horde")):
            gates = self.load_delivery(entry, spell, quest, target)
            catalog = SimpleNamespace(travel_portals=gates, transport_routes=[])
            gate, = travel.available_edges(catalog, race, include_same_map=True)
            self.assertEqual(travel.available_edges(catalog, 3 - race, include_same_map=True), [])
            leg = travel.describe_leg(gate)
            self.assertEqual((leg["spell_id"], leg["teleport_spell_id"]), (spell, spell + 1))
            self.assertEqual((leg["required_quest_id"], leg["required_faction"]), (quest, faction))
            self.assertEqual(leg["allowed_quest_states"], ("complete",))
            play = SimpleNamespace(quest_status=Mock(), nearest=Mock(return_value=None), walk_to=Mock(),
                                   nav_path=Mock(side_effect=lambda start, end, **kw: ([end], "ok")))
            world = SimpleNamespace(map_id=0, pos=(0, 0, 0), play=play)
            for state in ("none", "incomplete", "failed", "rewarded"):
                play.quest_status.return_value = state
                result = travel.follow_route(world, gates, target, gate.destination, travel.TravelDeadline(5))
                self.assertEqual((result["status"], result["quest_status"]), ("quest_required", state))
            play.walk_to.assert_not_called()
            play.quest_status.return_value = "complete"
            self.assertEqual(travel.plan_ground_route(world, gates, target, gate.destination), [gate])
            self.assertEqual(travel._route_failure(world, [gate], target, gate.destination), {})

    def test_unverified_scripts_and_other_phases_are_omitted(self):
        for options in (dict(base=58421), dict(unit=1), dict(effect=140), dict(difficulty=1),
                        dict(quest_index=0), dict(landing_effect=77), dict(landing_index=1), dict(phase=1)):
            with self.subTest(**options):
                self.assertEqual(self.load_delivery(193052, 58418, 13189, 1, **options), [])
        self.assertEqual(self.load_delivery(193052, 58418, 13188, 1), [])
        self.assertEqual(self.load_delivery(193052, 58418, 13189, 0), [])
        self.assertEqual(objects(193053, 0, 58420, 58421, 0, phase=256, party=1), [])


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
        previous = None, None, None, None
        self.assertEqual(travel._wait_arrival(world, gate, previous, lambda: 1)["status"], "unexpected_arrival")
        arrival["position"] = gate.destination
        self.assertEqual(travel._wait_arrival(world, gate, previous, lambda: 1)["status"], "arrived")

    def isle_rows(self, entry, cast, teleport, script="spell_gen_portal_to_isle_of_thunder", source=870):
        template, spawn = [0] * 50, [0] * 22
        template[0], template[1], template[3], template[14], template[48] = entry, 22, "Portal", cast, ""
        spawn[:3], spawn[9:12], spawn[20] = [92, entry, source], (10, 0, 0), ""
        return export_objects([sql("gameobject_template", template), sql("gameobject", spawn),
                               sql("spell_script_names", [teleport, script])])

    def test_thunder_isle_requires_the_registered_spell_and_garrison(self):
        args = 218463, 138024, 138023
        self.assertEqual(self.isle_rows(*args, source=1126), [])
        self.assertEqual(self.isle_rows(*args, script="unknown"), [])
        self.assertEqual(self.isle_rows(218463, 138022, 138021), [])
        self.assertEqual(self.isle_rows(218463, 138024, 138021), [])
        rows = self.isle_rows(*args)
        self.assertEqual(load(rows, 138024, 138023, effect=5), [])
        self.assertEqual(load(rows, 138024, 138023, landing_effect=77), [])

    def test_isle_landings_follow_each_player_and_both_travel_previews(self):
        for entry, cast, teleport, race, quest, assault, ship, base in (
            (218462, 138022, 138021, 2, 32680, 32212, (6707.11, 6487.88, 4.7136), (7253.94, 6279.22, 19.381)),
            (218463, 138024, 138023, 1, 32681, 32644, (5672.19, 6215.18, 12.967), (6122.92, 4981.45, 36.893)),
        ):
            rows = self.isle_rows(entry, cast, teleport)
            gate, = load(rows, cast, teleport)
            catalog = SimpleNamespace(travel_portals=[gate], transport_routes=[])
            self.assertFalse(travel.available_edges(catalog, 3 - race))
            states = {quest: "complete", assault: "none"}
            play = SimpleNamespace(quest_status=states.get, nearest=Mock(return_value=None),
                                   pending_worldport=None, walk_to=Mock())
            world = SimpleNamespace(pos=gate.entrance, map_id=870, char_race=race, client_catalog=catalog,
                                    play=play, quest_progress=SimpleNamespace(completed=lambda _: False))
            result = travel.follow_route(world, [gate], 1064, None, travel.TravelDeadline(2))
            self.assertEqual(result["blocked_leg"]["required_quest_id"], quest)
            self.assertEqual(result["blocked_leg"]["allowed_quest_states"], ("rewarded",))
            play.walk_to.assert_not_called()
            self.assertEqual(flight_journey.preview(world, 1064, ship[:2], None, None)["status"], "quest_required")
            states[quest] = "rewarded"
            for status, expected in (("none", ship), ("complete", base), ("rewarded", base), ("incomplete", ship)):
                states[assault] = status
                leg, = travel.plan_ground_route(world, [gate], 1064, None)
                self.assertEqual(leg.destination, expected)
                self.assertEqual(travel.describe_leg(leg)["landing_quest_id"], assault)
                result = flight_journey.preview(world, 1064, expected[:2], None, None)
                self.assertEqual(result["legs"][0]["expected_arrival"], expected)
                self.assertEqual(result["legs"][0]["landing"], "ship" if expected == ship else "base")
            self.assertEqual(gate.destination, ship)

    def test_return_to_the_garrison_filters_invisible_spawns(self):
        def portals(phase):
            return load(objects(218639, 1064, 138819, 138818, 870, phase=phase), 138819, 138818)

        ship, = portals(2)
        base, = portals(1)
        base = replace(base, spawn_id=84, entrance=(2000, 0, 0))
        self.assertFalse(portals(4))
        for status, goal in (("none", ship), ("incomplete", ship), ("complete", base), ("rewarded", base)):
            play = SimpleNamespace(quest_status=lambda q: status)
            world = SimpleNamespace(play=play, map_id=1064, pos=base.entrance if goal == ship else ship.entrance,
                                    quest_progress=SimpleNamespace(completed=lambda _: False))
            self.assertEqual(travel.plan_ground_route(world, [ship, base], 870, None), [goal])
            self.assertEqual(travel.plan_ground_route(world, [ship, base], 870, base.destination), [goal])
            self.assertIsNone(travel.plan_ground_route(world, [ship, base], 870, None, {goal.key}))

    def test_island_ship_to_shore_transfers_use_only_friendly_active_ships(self):
        for entry, cast, spell, race, quest, point in (
            (218837, 138024, 139553, 1, 32644, (5839.8, 6348.69, 1.7397)),
            (218839, 138022, 139556, 2, 32212, (6691.65, 6286.9, 1.5266)),
        ):
            rows = objects(entry, 1064, spell, spell, 1064)
            rows[0]["targets"][0]["destination"] = point
            portal, = load(rows, cast, spell)
            self.assertIsNone(portal.teleport_spell_id)
            self.assertEqual(portal.required_quest, quest)
            self.assertEqual(portal.quest_states, ("none", "incomplete"))
            self.assertFalse(objects(entry, 1126, spell, spell, 1064))
            self.assertFalse(objects(entry, 1064, spell, spell, 870))
            self.assertFalse(objects(entry, 1064, spell, spell, 1064, party=1))
            self.assertFalse(load(rows, cast, spell, landing_effect=77))
            catalog = SimpleNamespace(travel_portals=[portal], transport_routes=[])
            self.assertEqual(travel.available_edges(catalog, race, include_same_map=True), [portal])
            self.assertFalse(travel.available_edges(catalog, 3 - race, include_same_map=True))
            for status in ("none", "incomplete", "complete", "rewarded"):
                world = SimpleNamespace(play=SimpleNamespace(quest_status=lambda q: status))
                self.assertEqual(travel._missing_quests(world, portal), status in ("complete", "rewarded"))

    def test_garrison_to_shore_plans_a_crossing_and_a_short_deck_walk(self):
        start, = load(self.isle_rows(218463, 138024, 138023), 138024, 138023)
        shore, = load(objects(218837, 1064, 139553, 139553, 1064), 138024, 139553)
        shore = replace(shore, spawn_id=546864, entrance=(5683.5, 6212.47, 12.8678),
                        destination=(5839.8, 6348.69, 1.7397))
        states = {32681: "rewarded", 32644: "none"}
        world = SimpleNamespace(pos=start.entrance, map_id=870, play=SimpleNamespace(quest_status=states.get))
        self.assertEqual(travel.plan_ground_route(world, [start, shore], 1064, shore.destination), [start, shore])
        self.assertEqual(travel.plan_ground_route(world, [start, shore], 1064, None), [start])
        for status in ("complete", "rewarded"):
            states[32644] = status
            leg, = travel.plan_ground_route(world, [start, shore], 1064, shore.destination)
            self.assertEqual(leg.destination, start.landing.base)
            world.map_id, world.pos = 1064, leg.destination
            self.assertEqual(travel.plan_ground_route(world, [shore], 1064, shore.destination), [])
            world.map_id, world.pos = 870, start.entrance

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
