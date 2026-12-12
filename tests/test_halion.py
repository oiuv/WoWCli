import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import halion


class HalionTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.auras = {}
        self.world = SimpleNamespace(
            char_guid=5, map_id=724, halion=halion.Corporeality(), pos=(3156., 533., 72.9), on_transport=False, _mguid=lambda: 5,
            gameobject_use=Mock(), emit=lambda event, data: self.events.append((event, json.loads(data))))
        self.play = self.world.play = SimpleNamespace(
            objs={}, me=lambda: True, is_dead=lambda: False, pending_worldport=None,
            combat=SimpleNamespace(auras={5: self.auras}),
            vehicle=False, rooted=False, on_taxi=lambda: False, flight=SimpleNamespace(airborne=False),
            own_spline=None, walk_to=Mock(side_effect=self.walk),
            _wait=lambda cond, timeout, step: cond(), objects_of=self.objects)
        self.portal(13, 202794, 3172.)
        self.portal(22, 202796, 3156.)

    def objects(self, entry, kinds):
        return [obj for obj in self.play.objs.values() if obj.entry == entry and obj.kind in kinds]

    def portal(self, guid, entry, x, flags=0):
        self.play.objs[guid] = SimpleNamespace(guid=guid, kind="go", entry=entry, go_flags=flags,
                                               position=lambda: (x, 533., 72.9))

    def walk(self, point, *args, **options):
        self.assertTrue(options["require_path"])
        self.assertFalse(options["allow_ground_links"])
        self.world.pos = point()
        return "ok"

    def cross(self, guid):
        if guid == 13:
            self.auras[2] = (0., {"spell_id": 74807})
        elif guid == 22:
            self.auras.pop(2)
        else:
            self.fail("unexpected portal")

    def call(self, args):
        cli.run_verb(self.world, None, "halion " + args)
        event, data = self.events[-1]
        self.assertEqual(event, "halion_result")
        return data

    def test_only_matching_portals_and_fresh_phase_changes_count(self):
        self.portal(8, 202794, 3156., flags=16)
        self.world.gameobject_use.side_effect = self.cross
        self.assertEqual(self.call("leave")["status"], "already_physical")
        result = self.call("enter")
        self.assertEqual((result["status"], result["realm"], result["portal_guid"]), ("entered", "twilight", "13"))
        self.assertEqual([row["guid"] for row in result["portals"]], ["22"])
        self.assertEqual(self.call("enter")["status"], "already_twilight")
        result = self.call("leave 22 timeout=9")
        self.assertEqual((result["status"], result["portal_action"], result["realm"]), ("left", "enter", "physical"))
        self.assertEqual([c.args[0] for c in self.world.gameobject_use.call_args_list], [13, 22])

    def test_neither_movement_nor_another_players_aura_proves_entry(self):
        self.play.combat.auras[6] = {1: (0., {"spell_id": 74807})}
        self.assertEqual(self.call("enter 0xd")["status"], "phase_unconfirmed")
        self.assertEqual(self.call("status")["realm"], "physical")
        self.world.gameobject_use.assert_called_once_with(13)

    def test_missing_locked_and_replaced_portals_never_redirect(self):
        self.portal(9, 202794, 3157., flags=1)
        for target in ("9", "22", "77"):
            self.assertEqual(self.call("enter " + target)["status"], "portal_unavailable")

        def gone(point, *args, **kwargs):
            del self.play.objs[13]
            self.portal(33, 202794, 3156.)
            self.assertIsNone(point())
            return "gone"

        self.play.walk_to.side_effect = gone
        self.assertEqual(self.call("enter")["status"], "portal_unavailable")
        self.world.gameobject_use.assert_not_called()

    def test_walk_interrupt_and_character_guards(self):
        self.world.map_id = 571
        self.assertEqual(self.call("status")["status"], "outside_instance")
        self.world.map_id = 724
        self.play.rooted = True
        self.assertEqual(self.call("enter")["status"], "movement_unavailable")
        self.play.rooted = False
        self.play.walk_to.side_effect = lambda *a, **kw: self.cross(13)
        self.assertEqual(self.call("enter")["status"], "interrupted")
        self.play.is_dead = lambda: True
        self.assertEqual(self.call("leave")["status"], "character_unavailable")
        self.world.gameobject_use.assert_not_called()

    def test_status_preserves_duplicate_boss_guids_and_prioritizes_combat(self):
        for guid, entry, flags in [(51, 39863, 0), (52, 39863, 0x80000), (53, 40142, 0x80000)]:
            self.play.objs[guid] = SimpleNamespace(kind="unit", guid=guid, entry=entry, unit_flags=flags,
                                                  alive=lambda: True, attackable=lambda: True,
                                                  health=3, max_health=4)
        self.assertEqual([boss["guid"] for boss in self.call("status")["bosses"]], ["52", "51"])
        self.cross(13)
        self.assertEqual([boss["guid"] for boss in self.call("status")["bosses"]], ["53"])

    def test_corporeality_is_scoped_to_the_active_fight_and_requires_a_consistent_pair(self):
        with patch("wowcli.cli.socket.create_connection"):
            world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        world.map_id = 724
        world.emit = Mock()
        fields = [(50, 5049), (50, 5050), (1, 5051)]
        header = struct.pack("<III", 724, 4987, 0) + (len(fields) << 3).to_bytes(3, "big")
        world.auto(cli.pvp.INIT_STATES, header + b"".join(struct.pack("<iI", *pair) for pair in fields))
        self.assertEqual(world.halion.snapshot(), {"physical_percent": 50, "twilight_percent": 50})

        def update(field, value):
            world.auto(cli.SMSG_UPDATE_WORLD_STATE, struct.pack("<BiI", 0, value, field))

        update(5049, 60)
        self.assertIsNone(world.halion.snapshot())
        update(5050, 40)
        self.assertEqual(world.halion.snapshot(), {"physical_percent": 60, "twilight_percent": 40})
        update(5051, 0)
        self.assertIsNone(world.halion.snapshot())
        world.map_id = 571
        update(5051, 1)
        self.assertNotIn(5051, world.halion.fields)

    def test_usage_and_session_timeout(self):
        for args in ("", "status 1", "enter 0", "leave -1", "enter timeout=inf", "leave 2 2", "exit"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.call(args)
        for args, t in [("enter", halion.TIMEOUT), ("leave", halion.TIMEOUT), ("leave 5 timeout=81", 81.)]:
            self.assertEqual(cli._session_budget(SimpleNamespace(hold=0), ["halion " + args]), 64. + t)
