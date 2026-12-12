import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.gameplay import travel
from wowcli.gameplay.area_triggers import AreaTrigger
from wowcli.portal_data import FILENAME, Portal, load_portals, read_dump


TRIGGER = AreaTrigger(5718, 631, (4357., 2769., 356.), 0, 3., (0., 0., 0.), 0.)
LANDING = (529.302, -2124.49, 840.857)
SQL = """INSERT INTO areatrigger_teleport VALUES (5718,'Frozen Throne',631,529.3,-2124.7,1050,0);
INSERT INTO areatrigger_scripts VALUES (5718,'at_frozen_throne_teleport');
INSERT INTO spell_script_names VALUES (70860,'spell_frozen_throne_teleport_hack');
INSERT INTO spell_target_position VALUES (70860,0,631,529.302,-2124.49,840.857,3.1765);
"""


class FrozenThroneTests(unittest.TestCase):
    def load(self, sql):
        with TemporaryDirectory() as root:
            directory = Path(root)
            source = directory / "world.sql"
            source.write_text(sql, encoding="utf-8")
            (directory / FILENAME).write_text(json.dumps(read_dump(source)), encoding="utf-8")
            return load_portals(directory, [TRIGGER])

    def test_throne_requires_both_realm_scripts_and_the_aura_destination(self):
        portal, = self.load(SQL)
        self.assertEqual((portal.destination, portal.spell_id), (LANDING, 70860))
        for fragment in ("at_frozen_throne_teleport", "spell_frozen_throne_teleport_hack", "70860,0,631"):
            with self.subTest(fragment=fragment):
                replacement = "70860,0,0" if fragment[0].isdigit() else "unrelated"
                self.assertEqual(self.load(SQL.replace(fragment, replacement)), [])

    def setUp(self):
        gate = Portal(TRIGGER, "Frozen Throne", 631, LANDING, spell_id=70860)
        self.pad = SimpleNamespace(go_state=1, go_flags=49, position=lambda: TRIGGER.center)
        self.play = SimpleNamespace(
            in_combat=Mock(return_value=False), is_dead=lambda: False, on_taxi=lambda: False, vehicle=False,
            pending_worldport=None, transfer_aborts={}, teleport_arrival=None, rooted=False,
            nearest=Mock(return_value=self.pad), walk_to=Mock(), _wait=Mock(),
            nav_path=lambda start, end, **kw: ([end], "ok") if end != LANDING else (None, "nopath"))
        self.world = SimpleNamespace(
            play=self.play, pos=(4343., 2769., 356.), map_id=631, char_race=1, emit=Mock(),
            client_catalog=SimpleNamespace(travel_portals=[gate], transport_routes=()), on_transport=False,
            _observe_walk_area_triggers=Mock(), pump=Mock())

    def run_trip(self, execute=False):
        travel.execute(self.world, "travel-to" if execute else "travel-route", ["631", "throne"])
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_locked_and_combat_results_do_not_move(self):
        for execute in (False, True):
            result = self.run_trip(execute)
            self.assertEqual(result["status"], "destination_locked")
            self.assertEqual(result["blocked_leg"]["trigger_id"], 5718)
            self.assertEqual(result["entry"], 202223)
            self.assertIn("Sindragosa", result["required_bosses"])
        self.play.in_combat.return_value = True
        self.assertEqual(self.run_trip(True)["status"], "in_combat")
        self.play.walk_to.assert_not_called()

    def test_active_pad_allows_travel_despite_unchanged_flags_and_needs_a_new_arrival(self):
        self.pad.go_state = 0
        plan = self.run_trip()
        self.assertEqual(plan["status"], "planned")
        self.assertEqual(plan["legs"][0]["spell_id"], 70860)
        self.assertEqual(plan["destination"], list(LANDING))
        stale = {"kind": "same_map", "map_id": 631, "position": LANDING}
        self.play.teleport_arrival = stale

        def walk(goal, *_a, **_k):
            self.world.pos = goal()
            return "ok"
        self.play.walk_to.side_effect = walk
        self.assertEqual(self.run_trip(True)["status"], "portal_unconfirmed")

        def arrive():
            self.play.teleport_arrival = dict(stale)
            self.world.pos = LANDING
        self.world._observe_walk_area_triggers.side_effect = arrive
        self.assertEqual(self.run_trip(True)["status"], "arrived")

    def test_selector_uses_only_local_icecrown_data(self):
        self.world.map_id = 0
        self.assertEqual(self.run_trip()["status"], "outside_instance")
        self.world.map_id = 631
        self.world.client_catalog.travel_portals = []
        self.assertEqual(self.run_trip(True)["status"], "portal_data_unavailable")
        with self.assertRaisesRegex(ValueError, "Icecrown"):
            travel.execute(self.world, "travel-route", ["409", "throne"])
