import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay import kalecgos


class KalecgosTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.auras = []
        self.objects = []
        self.world = SimpleNamespace(
            char_guid=5, map_id=580, pos=(1697., 926., 53.7), on_transport=False, _mguid=lambda: 5,
            gameobject_use=Mock(), emit=lambda event, data: self.events.append((event, json.loads(data))))
        self.play = self.world.play = SimpleNamespace(
            me=lambda: True, is_dead=lambda: False, pending_worldport=None, teleport_arrival=None,
            combat=SimpleNamespace(snapshot=lambda guid: {"auras": self.auras}),
            vehicle=False, rooted=False, on_taxi=lambda: False, flight=SimpleNamespace(airborne=False),
            own_spline=None, walk_to=Mock(side_effect=self.walk), _wait=Mock(side_effect=self.wait),
            objects_of=lambda entry, kinds: [obj for obj in self.objects if obj.entry == entry and obj.kind in kinds])
        self.portal(33, 1716.)

    def portal(self, guid, x, flags=0):
        self.objects.append(SimpleNamespace(guid=guid, kind="go", entry=187055, go_flags=flags,
                                            position=lambda: (x, 926., 53.08)))

    def wait(self, cond, timeout, step):
        return cond()

    def walk(self, point, *args, **options):
        self.assertTrue(options["require_path"])
        self.assertFalse(options["allow_ground_links"])
        self.world.pos = point()
        return "ok"

    def arrive(self, z):
        self.auras.append({"spell_id": 46021, "remaining_ms": 58000})
        self.world.pos = (1704., 928., z)
        self.play.teleport_arrival = {"kind": "same_map", "position": self.world.pos}

    def call(self, args):
        cli.run_verb(self.world, None, "kalecgos " + args)
        event, data = self.events[-1]
        self.assertEqual(event, "kalecgos_result")
        return data

    def test_new_transfer_and_correct_floor_are_both_required(self):
        self.portal(34, 1698., flags=16)
        self.world.gameobject_use.side_effect = lambda guid: self.arrive(-74.56)
        r = self.call("enter")
        self.assertEqual((r["status"], r["floor"], r["rift_guid"]), ("arrived", "spectral", "33"))
        self.assertEqual(self.call("enter")["status"], "already_inside")
        self.world.gameobject_use.assert_called_once_with(33)

    def test_aura_on_the_upper_floor_does_not_confirm_entry(self):
        self.world.gameobject_use.side_effect = lambda guid: self.arrive(53.08)
        r = self.call("enter 33")
        self.assertEqual((r["status"], r["floor"], r["spectral_remaining_ms"]), ("wrong_floor", "dragon", 58000))
        self.assertEqual(self.call("enter")["status"], "wrong_floor")
        self.world.gameobject_use.assert_called_once_with(33)

    def test_wait_for_new_rift_in_combat(self):
        self.objects = [SimpleNamespace(entry=24850, kind="unit", unit_flags=0x80000)]

        def spawn(cond, timeout, step):
            if not cond():
                self.portal(45, 1698.)
            return cond()

        self.play._wait.side_effect = spawn
        self.world.gameobject_use.side_effect = lambda guid: self.arrive(-74.56)
        self.assertEqual(self.call("enter timeout=12")["status"], "arrived")
        self.world.gameobject_use.assert_called_once_with(45)
        self.play.walk_to.assert_not_called()

    def test_missing_or_expired_guid_never_redirects_to_another_rift(self):
        self.assertEqual(self.call("enter 9")["status"], "rift_unavailable")

        def gone(point, *args, **options):
            self.objects.clear()
            self.portal(52, 1698.)
            self.assertIsNone(point())
            return "gone"

        self.play.walk_to.side_effect = gone
        self.assertEqual(self.call("enter")["status"], "rift_unavailable")
        self.world.gameobject_use.assert_not_called()

    def test_exhaustion_and_instance_guards_prevent_clicks(self):
        self.auras.append({"spell_id": 44867, "remaining_ms": 42000})
        self.assertEqual(self.call("status")["exhaustion_remaining_ms"], 42000)
        self.assertEqual(self.call("enter")["status"], "exhausted")
        self.world.map_id = 0
        self.assertEqual(self.call("enter")["status"], "outside_instance")
        self.world.gameobject_use.assert_not_called()
        self.play.walk_to.assert_not_called()

    def test_stale_transfer_and_invalid_requests(self):
        self.play.teleport_arrival = {"kind": "same_map"}
        self.world.gameobject_use.side_effect = lambda guid: self.auras.append({"spell_id": 46021, "remaining_ms": 30})
        self.assertEqual(self.call("enter")["status"], "transfer_unconfirmed")
        for args in ("", "status 33", "enter 0", "enter 42 43", "enter timeout=nan", "enter timeout=0"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.call(args)
        self.assertEqual(cli._session_budget(SimpleNamespace(hold=0), ["kalecgos enter"]), 64. + kalecgos.TIMEOUT)
