import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.creature_portals import CreaturePortal, export_creature_portals
from wowcli.gameplay import taxi_ride, travel
from wowcli.gameplay.services import TAXI_REPLY
from wowcli.portal_data import FILENAME, load_portals


def insert(table, fields):
    return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()


def creature_rows(entry, spawn, entrance, map_id=609):
    template = [0] * 82
    template[0], template[8], template[80] = entry, "Acherus", ""
    row = [0] * 30
    row[:6] = [spawn, entry, map_id, 4298, 4342, 1]
    row[11:14], row[27] = entrance, ""
    return [insert("creature", row), insert("creature_template", template)]


UPPER = (2383.65, -5645.24, 420.78)
LOWER = (2389.99, -5640.93, 377.167)
HALL = (2402.62, -5633.28, 377.021)
HEART = (2419.91, -5620.48, 420.644)


class AcherusTests(unittest.TestCase):
    def test_export_matches_the_pad_aura_and_the_realms_destination(self):
        rows = creature_rows(29581, 114711, UPPER) + creature_rows(29580, 114712, LOWER)
        rows.extend([insert("spell_target_position", [54725, 0, 609, *HALL, 0]),
                     insert("spell_target_position", [54699, 0, 609, *HEART, 0]),
                     insert("creature_template_addon", [29580, 0, "54700 1234"]),
                     insert("creature_template_addon", [29581, 0, "54724"])])
        self.assertEqual(export_creature_portals(rows[:-2])["proximity"], [])
        export = export_creature_portals(rows)
        self.assertEqual(len(export["proximity"]), 2)
        with TemporaryDirectory() as folder:
            path = Path(folder)
            (path / FILENAME).write_text(json.dumps(dict(build=18414, portals=[], **export)), encoding="utf-8")
            self.assertEqual(load_portals(path, []), [])
            lower, = load_portals(path, [], {(54725, 0)})
            upper, = load_portals(path, [], {(54699, 0)})
        self.assertEqual((lower.entry, lower.entrance, lower.destination), (29581, UPPER, HALL))
        self.assertEqual((upper.entry, upper.entrance, upper.destination), (29580, LOWER, HEART))

    def test_eastern_plaguelands_pads_only_use_matching_spawns_and_destinations(self):
        hall = (2402.15, -5633.74, 377.021)
        heart = (2418.67, -5621.41, 420.644)
        rows = creature_rows(29588, 102564, LOWER, 0) + creature_rows(29589, 102565, UPPER, 0)
        rows += creature_rows(29588, 114712, LOWER, 609)
        rows.extend([insert("creature_template_addon", [29588, 0, "54742"]),
                     insert("creature_template_addon", [29589, 0, "54745"]),
                     insert("spell_target_position", [54744, 0, 609, *HEART, 0]),
                     insert("spell_target_position", [54746, 0, 0, *hall, 0]),
                     insert("spell_target_position", [54744, 0, 0, *heart, 0])])
        self.assertEqual([row["entry"] for row in export_creature_portals(rows[:-1])["proximity"]], [29589])
        export = export_creature_portals(rows)
        with TemporaryDirectory() as folder:
            path = Path(folder)
            (path / FILENAME).write_text(json.dumps(dict(build=18414, portals=[], **export)), encoding="utf-8")
            pads = load_portals(path, [], {(54744, 0), (54746, 0)})
        self.assertCountEqual([(pad.source_map, pad.entry, pad.activation_spell, pad.destination) for pad in pads],
                              [(0, 29588, 54744, heart), (0, 29589, 54746, hall)])

    def test_same_map_walk_needs_a_pad_only_across_the_floor_gap(self):
        pads = [CreaturePortal(11, 29581, "Down", 609, UPPER, HALL, "proximity", activation_spell=54725),
                CreaturePortal(12, 29580, "Up", 609, LOWER, HEART, "proximity", activation_spell=54699)]

        def path(start, end, *, allow_partial):
            self.assertFalse(allow_partial)
            return ([end], "ok") if abs(start[2] - end[2]) < 15 else (None, "nopath")

        world = SimpleNamespace(play=SimpleNamespace(nav_path=path), map_id=609, pos=HEART)
        self.assertEqual(travel.plan_ground_route(world, pads, 609, UPPER), [])
        self.assertEqual(travel.plan_ground_route(world, pads, 609, LOWER), [pads[0]])
        world.pos = HALL
        self.assertEqual(travel.plan_ground_route(world, pads, 609, HEART), [pads[1]])
        self.assertIsNone(travel.plan_ground_route(world, pads, 609, HEART, {pads[1].key}))

    def test_proximity_waits_for_a_fresh_teleport_without_clicking(self):
        portal = CreaturePortal(11, 29581, "Down", 609, UPPER, HALL, "proximity", activation_spell=54725)
        arrival = {"kind": "same_map", "map_id": 609, "position": HALL}
        play = SimpleNamespace(nearest=Mock(return_value=None), transfer_aborts={}, pending_worldport=None,
                               is_dead=lambda: False, teleport_arrival=arrival, walk_to=Mock())
        world = SimpleNamespace(map_id=609, pos=UPPER, play=play)
        self.assertEqual(travel._cross_spell_area(world, portal, lambda: 9)["status"], "portal_locked")
        play.walk_to.assert_not_called()
        play.nearest.return_value = SimpleNamespace(position=lambda: UPPER)

        def walk(goal, *args, abort_fn, **kwargs):
            self.assertLess(math.dist(goal(), UPPER), 0.01)
            self.assertFalse(abort_fn())
            world.pos = HALL
            play.teleport_arrival = arrival.copy()
            self.assertTrue(abort_fn())
            return "abort"

        play.walk_to.side_effect = walk
        result = travel._cross_spell_area(world, portal, lambda: 9)
        self.assertEqual(result, {"status": "arrived", "arrival": arrival})


class ScourgeGryphonTests(unittest.TestCase):
    down = CreaturePortal(114476, 29488, "Gryphon", 609, (2348.7, -5694.9, 384.1),
                          (2430.4, -5730.0, 158.1), "taxi_ride", ride_seconds=12,
                          ride_trigger="spellclick", activation_spell=54568, taxi_path_id=1053, required_quest=12657)
    up = CreaturePortal(114334, 29501, "Gryphon", 609, (2409.1, -5722.4, 154.1),
                        (2356.1, -5664.3, 383.7), "taxi_ride", ride_seconds=21,
                        ride_trigger="spellclick", activation_spell=54575, taxi_path_id=1054, required_class=6)

    def test_only_load_a_matching_spell_click_and_single_map_flight(self):
        rows = creature_rows(29488, 114476, self.down.entrance) + creature_rows(29501, 114334, self.up.entrance)
        rows += [insert("npc_spellclick_spells", [29488, 54568, 3, 0]),
                 insert("npc_spellclick_spells", [29501, 54575, 3, 0]),
                 insert("conditions", [18, 29488, 54568, 0, 1, 8, 0, 12657, 0, 0, 0]),
                 insert("conditions", [18, 29488, 54568, 0, 2, 28, 0, 12657, 0, 0, 0]),
                 insert("conditions", [18, 29501, 54575, 0, 0, 15, 0, 32, 0, 0, 0])]
        self.assertEqual(export_creature_portals(rows[:4])["taxi_ride"], [])
        data = export_creature_portals(rows)
        self.assertEqual(len(data["taxi_ride"]), 2)
        flights = {leg.activation_spell: (leg.taxi_path_id, [SimpleNamespace(map_id=609, position=pt)
                   for pt in (leg.entrance, leg.destination)]) for leg in (self.down, self.up)}
        with TemporaryDirectory() as folder:
            path = Path(folder)
            (path / FILENAME).write_text(json.dumps(dict(build=18414, portals=[], **data)), encoding="utf-8")
            self.assertEqual(load_portals(path, []), [])
            lookup = Mock(return_value=flights)
            down, up = load_portals(path, [], flight_lookup=lookup)
            lookup.assert_called_once_with({54568, 54575})
            self.assertEqual((down.required_quest, down.destination, down.taxi_path_id), (12657, self.down.destination, 1053))
            self.assertEqual((up.required_class, up.destination, up.taxi_path_id), (6, self.up.destination, 1054))
            flights[54568][1][0].map_id = 0
            del flights[54575]
            self.assertEqual(load_portals(path, [], flight_lookup=lookup), [])

    def test_quest_preflight_before_walking_to_the_pad(self):
        play = SimpleNamespace(quest_status=Mock(return_value="none"), walk_to=Mock())
        world = SimpleNamespace(play=play, char_class=6, map_id=609,
                                quest_progress=SimpleNamespace(completed=Mock(return_value=False)))
        pad = CreaturePortal(11, 29581, "Down", 609, UPPER, HALL, "proximity", activation_spell=54725)
        with patch.object(travel, "plan_ground_route", return_value=[pad, self.down]):
            result = travel.follow_route(world, [], 609, self.down.destination, travel.TravelDeadline(60))
        self.assertEqual(result["status"], "quest_required")
        self.assertEqual(result["legs"], [])
        self.assertEqual(result["blocked_leg"]["required_quest_id"], 12657)
        play.walk_to.assert_not_called()
        for state in ("complete", "rewarded"):
            play.quest_status.return_value = state
            self.assertIsNone(taxi_ride.requirement(world, self.down))
        play.quest_status.return_value = "none"
        world.quest_progress.completed.return_value = None
        self.assertIsNone(taxi_ride.requirement(world, self.down))
        self.assertIsNone(taxi_ride.requirement(world, self.up))
        world.char_class = 1
        self.assertEqual(taxi_ride.requirement(world, self.up), "class_required")

    def flight(self, event):
        play = SimpleNamespace(is_dead=lambda: False, pending_worldport=None, teleport_arrival=None,
                               taxi_spline=None, on_taxi=lambda: play.taxi_spline is not None)
        services = SimpleNamespace(replies={TAXI_REPLY: 2})
        world = SimpleNamespace(map_id=609, pos=self.down.entrance, play=play, npc_services=services, spellclick=Mock())

        def wait(ready, seconds):
            if play.taxi_spline is None:
                self.assertFalse(ready())
                if event == "rejected":
                    services.replies[TAXI_REPLY] = 2
                elif event != "silent":
                    play.taxi_spline = 99, 609, 52, self.down.destination
            elif event != "stuck":
                self.assertFalse(ready())
                play.taxi_spline = None
                if event == "landed":
                    world.pos = self.down.destination
            return ready()

        play._wait = wait
        result = taxi_ride.take_flight(world, self.down, 123, lambda: 30)
        world.spellclick.assert_called_once_with(123)
        return result

    def test_wait_for_a_new_flight_and_the_actual_landing(self):
        self.assertEqual(self.flight("rejected")["status"], "flight_rejected")
        self.assertEqual(self.flight("silent")["status"], "flight_unconfirmed")
        self.assertEqual(self.flight("stuck")["status"], "timed_out")
        self.assertEqual(self.flight("diverted")["status"], "unexpected_arrival")
        result = self.flight("landed")
        self.assertEqual(result["status"], "arrived")
        self.assertEqual(result["arrival"]["spline_id"], 52)
