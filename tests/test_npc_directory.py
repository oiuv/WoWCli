import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import npc_directory, quests, transports


class NpcDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.play = SimpleNamespace(objs={}, _wait=Mock())
        self.world = SimpleNamespace(map_id=1, pos=(0., 0., 0.), play=self.play, emit=Mock(),
                                     quest_discovery=quests.QuestDiscovery(Mock()), send_packet=Mock(),
                                     npc_services=cli.services.NpcServices())

    def add(self, guid, entry, distance, flags, kind=3):
        actor = self.play.objs[guid] = cli.TrackedObject(guid, kind)
        actor.pos = distance, 0., 0.
        actor.fields.update({cli.UF_ENTRY: entry, cli.UF_UNIT_HEALTH: 10,
                             cli.UF_UNIT_NPC_FLAGS: flags & 0xFFFFFFFF, cli.UF_UNIT_NPC_FLAGS + 1: flags >> 32})
        return actor

    def query(self, *args):
        self.world.npc_services.execute(self.world, None, cli.UF_UNIT_NPC_FLAGS, "npc-services", args)
        self.assertEqual(self.world.emit.call_args.args, ("npc_services",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_filter_and_limit_precede_name_queries_and_distance_rounding(self):
        self.add(5, 11, 2.04, 0x20000)
        self.add(7, 13, 2.01, 0x20080)
        self.add(8, 13, 2.01, 0x20080)
        self.add(9, 17, 1., 0x80)
        self.add(3, 15, 3.01, 0x20000)
        self.add(4, 16, 1., 0x20000, 4)
        result = self.query("3", "limit=2", "service=banker")
        self.assertEqual((result["matched"], result["radius"], result["service"]), (3, 3, "banker"))
        self.assertEqual([row["guid"] for row in result["nearby"]], ["7", "8"])
        self.assertTrue(result["nearby"][0]["vendor"])
        self.world.send_packet.assert_called_once_with(quests.CREATURE_QUERY, bytes([13, 0, 0, 0]))
        self.play._wait.assert_called_once()

    def test_mail_stable_and_upgrade_flags_and_cached_names(self):
        self.add(12, 73629, 4., 0x4000001)
        self.add(13, 9987, 2., 0x400081)
        self.add(14, 5, 6., 1 << 32)
        self.add(15, 7, 5., 3)
        self.world.quest_discovery.creatures = {73629: {"name": "Hopswift"}, 9987: {}, 5: {}}
        rows = self.query()["nearby"]
        self.assertEqual([x["guid"] for x in rows], ["13", "12", "14"])
        self.assertTrue(rows[0]["stable"] and rows[0]["vendor"])
        self.assertTrue(rows[1]["mailbox"])
        self.assertEqual(self.query("service=mailbox")["nearby"][0]["name"], "Hopswift")
        self.assertEqual(self.query("service=item-upgrade")["nearby"], [rows[2]])
        self.assertEqual(self.query("1", "service=stable")["matched"], 0)
        self.world.send_packet.assert_not_called()

    def test_distance_uses_one_ship_position_for_both_passengers(self):
        npc = self.add(10, 3, 200., 0x80)
        npc.deck_attachment = 22, (3., 4., 0., 0.)
        self.world.transport_local = (0., 0., 0., 0.)
        frame = transports.PassengerFrame(22, (450., 20., 5.), 0.)
        with patch.object(transports, "passenger_frame", return_value=frame):
            row, = self.query("5", "service=vendor")["nearby"]
        self.assertEqual((row["distance"], row["transport_guid"]), (5., "22"))
        self.assertEqual(row["position"], [453., 24., 5.])

    def test_invalid_filters_are_reported_without_queries(self):
        for args in [("nan",), ("0",), ("service=missing",), ("limit=0",), ("limit=1", "limit=2"),
                     ("service=vendor", "service=banker"), ("10", "15")]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                npc_directory.nearby(self.world, cli.UF_UNIT_NPC_FLAGS, args)
        self.world.send_packet.assert_not_called()
