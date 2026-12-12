import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.creature_portals import CreaturePortal, export_creature_portals
from wowcli.gameplay import travel
from wowcli.portal_data import FILENAME, load_portals


def insert(table, fields):
    return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()


def creature_rows(entry, spawn, entrance):
    template = [0] * 82
    template[0], template[8], template[80] = entry, "Acherus", ""
    row = [0] * 30
    row[:6] = [spawn, entry, 609, 4298, 4342, 1]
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
