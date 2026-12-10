import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, run_verb
from wowcli.gameplay import loot, loot_packets as packets


class MasterLootTests(unittest.TestCase):
    def setUp(self):
        self.view = 0x4000000000012345
        self.target = 0x0700000000000002
        self.state = loot.LootSession()
        self.state.master.candidates[self.view] = (self.target,)
        self.window = {"loot_guid": self.view, "source_guid": 17, "removed": set(),
                       "items": [{"slot": 5, "slot_type": 2, "entry": 21499,
                                  "count": 1, "random_property_id": 0}]}
        self.state.windows[self.view] = self.window
        self.world = SimpleNamespace(
            loot_state=self.state, char_guid=32, inventory_failure=None,
            party=SimpleNamespace(group={"loot_method": 2, "looter_guid": "32",
                                         "members": [{"guid": "32", "name": "Neryth"},
                                                     {"guid": str(self.target), "name": "Seryne"}]}),
            play=SimpleNamespace(_wait=Mock()), send_packet=Mock(), emit=Mock())

    def receipt(self, target):
        return {"recipient_guid": str(target), "entry": 21499, "count": 1,
                "random_property_id": 0, "received": False, "created": False, "bonus": False}

    def test_uses_exact_loot_view_and_observed_candidate(self):
        with self.assertRaisesRegex(ValueError, "open window"):
            run_verb(self.world, None, "master-give 17 5 Seryne", strict=True)
        with self.assertRaisesRegex(ValueError, "candidate list"):
            run_verb(self.world, None, f"master-give {self.view} 5 Neryth", strict=True)
        self.world.send_packet.assert_not_called()

    def test_confirms_only_the_matching_award_after_the_slot_is_removed(self):
        def observe(done, timeout):
            self.state.master.pushes.append(self.receipt(self.target))
            self.assertFalse(done())
            self.state.master.pushes.clear()
            self.state.master.pushes.append(self.receipt(self.world.char_guid))
            self.window["removed"].add(5)
            self.assertFalse(done())
            self.state.master.pushes.append(self.receipt(self.target))
            self.assertTrue(done())

        self.world.play._wait.side_effect = observe
        run_verb(self.world, None, f"master-give {self.view} 5 seryne", strict=True)
        event, = self.world.emit.call_args.args
        result = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual((event, result["status"]), ("master_give_result", "awarded"))
        self.assertEqual((result["recipient_guid"], result["entry"]), (str(self.target), 21499))
        self.assertTrue(result["slot_removed"])
        opcode, payload = self.world.send_packet.call_args.args
        self.assertEqual(opcode, packets.MASTER_GIVE)
        reader = ByteReader(payload)
        target = packets.PacketGuid()
        view = packets.PacketGuid()
        target.masks(reader, (0, 2, 4, 1, 7, 6))
        self.assertEqual(reader.read_bits(23), 1)
        view.masks(reader, (6, 1, 7, 0, 3, 4, 5, 2))
        target.masks(reader, (3, 5))
        self.assertEqual(reader.read_u8(), 5)
        view.seqs(reader, (3, 0, 6, 7, 1, 4, 2, 5))
        target.seqs(reader, (4, 5, 2, 3, 6, 0, 7, 1))
        self.assertEqual((view.value(), target.value(), reader.remaining()), (self.view, self.target, 0))

    def test_slot_removal_alone_is_unconfirmed(self):
        self.world.play._wait.side_effect = lambda condition, timeout: self.window["removed"].add(5)
        result = self.state.master._give(self.world, BitWriter, self.view, 5, "Seryne")
        self.assertEqual(result["status"], "unconfirmed")
        self.assertTrue(result["slot_removed"])
        self.assertIsNone(result["receipt"])

    def test_map_change_drops_old_windows_and_candidates(self):
        self.state.leave_map()
        self.assertFalse(self.state.windows)
        self.assertFalse(self.state.master.candidates)
