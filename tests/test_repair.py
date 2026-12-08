import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, TrackedObject
from wowcli.gameplay import repair
from wowcli.packet import PacketGuid


class RepairTests(unittest.TestCase):
    def test_packet_encodes_two_interleaved_guids_and_personal_wallet(self):
        item = 0x4000002211044433
        vendor = 0xF130020355637584
        reader = ByteReader(repair.request_packet(BitWriter, vendor, item))
        owned, npc = PacketGuid(), PacketGuid()
        owned.masks(reader, (2, 5))
        npc.masks(reader, (3,))
        self.assertFalse(reader.read_bit())
        for guid, byte in ((npc, 7), (owned, 4), (npc, 2), (owned, 0), (owned, 3),
                           (npc, 6), (npc, 1), (npc, 4), (owned, 6), (npc, 5),
                           (npc, 0), (owned, 7), (owned, 1)):
            guid.masks(reader, (byte,))
        for guid, byte in ((owned, 2), (npc, 1), (owned, 1), (npc, 4), (npc, 7), (npc, 3),
                           (npc, 2), (owned, 7), (npc, 5), (npc, 0), (owned, 5), (owned, 3),
                           (owned, 4), (owned, 6), (npc, 6), (owned, 0)):
            guid.seqs(reader, (byte,))
        self.assertEqual((owned.value(), npc.value(), reader.remaining()), (item, vendor, 0))

    def build_world(self):
        armor = TrackedObject(guid=0x4000000000000003, typeid=1)
        armor.fields.update({4: 0, 5: 55})
        sword = TrackedObject(guid=0x4000000000000004, typeid=1)
        sword.fields.update({4: 0, 5: 40})
        player = TrackedObject(guid=0x0700000000000001, typeid=4)
        player.fields.update({20 + 4 * 2: 3, 20 + 4 * 2 + 1: 0x40000000,
                              20 + 15 * 2: 4, 20 + 15 * 2 + 1: 0x40000000, 70: 43})
        play = SimpleNamespace(me=lambda: player, inventory=lambda: [],
                               objs={armor.guid: armor, sword.guid: sword},
                               _wait=lambda predicate, timeout: predicate())
        world = SimpleNamespace(play=play, client_catalog=SimpleNamespace(lookup=lambda *args: None),
                                send_packet=Mock(), pump=Mock(), emit=Mock())
        return world, player, armor, sword

    def test_repair_all_reports_partial_repair_and_only_observed_charge(self):
        world, player, armor, sword = self.build_world()
        vendor = SimpleNamespace(guid=44, entry=1234)

        def server_repair(*args):
            armor.fields[4] = 55
            player.fields[70] = 2

        world.send_packet.side_effect = server_repair
        result = repair.execute(world, BitWriter, vendor, None, 20, (4, 5), 70)
        self.assertEqual(result["status"], "partially_repaired")
        self.assertEqual(result["spent_copper"], 41)
        self.assertEqual([row["guid"] for row in result["repaired"]], [str(armor.guid)])
        self.assertEqual([row["guid"] for row in result["remaining"]], [str(sword.guid)])
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], result["status"])

    def test_already_full_single_item_does_not_send_a_repair_request(self):
        world, _, armor, _ = self.build_world()
        armor.fields[4] = 55
        vendor = SimpleNamespace(guid=44, entry=1234)
        result = repair.execute(world, BitWriter, vendor, (255, 4), 20, (4, 5), 70)
        self.assertEqual(result["status"], "already_full")
        self.assertEqual(result["spent_copper"], 0)
        world.send_packet.assert_not_called()
