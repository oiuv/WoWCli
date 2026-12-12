from collections import Counter
import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.cli import BitWriter, ByteReader, run_verb
from wowcli.gameplay import loot_roll_packets as packets, loot_rolls


LOOT_GUID = 0xF130EFEF00000011


class LootRollPayloadTests(unittest.TestCase):
    def test_vote_preserves_a_nonzero_slot_and_guid_order(self):
        payload = packets.encode_vote(BitWriter, LOOT_GUID, 2, "greed")
        self.assertEqual(payload, bytes.fromhex("02 02 9b 10 f0 ee ee 31"))

    def test_complete_uses_the_exact_slot(self):
        body = bytes.fromhex("cd 10 02 f0 ee 31 ee")
        self.assertEqual(packets.decode_complete(ByteReader(body)), {"loot_guid": str(LOOT_GUID), "slot": 2})


class LootRollTests(unittest.TestCase):
    def setUp(self):
        self.counts = Counter()
        self.tracker = loot_rolls.LootRolls()
        self.token = object()
        self.history = Mock()
        self.world = SimpleNamespace(
            map_id=389, char_guid=30, emit=Mock(),
            play=SimpleNamespace(pending_worldport=None, objs={LOOT_GUID: SimpleNamespace(kind="unit")},
                                 _wait=lambda condition, _: condition()),
            party=SimpleNamespace(group={"guid": "501"}), loot_state=SimpleNamespace(windows={}),
            client_catalog=SimpleNamespace(lookup=lambda kind, entry: {"name": "Test item"}),
            instance_progress=SimpleNamespace(visit_token=self.token, observe_loot=self.history),
            instance_journal=object(), loot_rolls=self.tracker, send_packet=Mock(),
        )

    def _prompt(self, slot, entry=100):
        row = {"loot_guid": str(LOOT_GUID), "map_id": 389, "slot": slot, "entry": entry,
               "count": 1, "vote_mask": 7, "countdown_ms": 60000}
        self.tracker._start(self.world, row)
        return row

    def _dispatch(self, command, event):
        run_verb(self.world, None, command, strict=True)
        self.assertEqual(self.world.emit.call_args.args, (event,))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_session_auto_pass_is_separate_from_observed_passes_and_manual_votes(self):
        event = "loot_auto_pass"
        self.assertIsNone(self._dispatch("loot-auto-pass", event)["requested"])
        with self.assertRaises(ValueError):
            self._dispatch("loot-auto-pass maybe", event)
        self.world.send_packet.assert_not_called()
        self._prompt(1)
        result = self._dispatch("loot-auto-pass on", event)
        self.assertTrue(result["requested"])
        self.assertIsNone(result["last_auto_pass"])
        self.world.send_packet.assert_called_once_with(0x06E0, b"\x80")
        info = dict(loot_guid=str(LOOT_GUID), slot=2, entry=123, count=1, player_guid="30", choice="pass", number=128)
        self.tracker._update(self.world, info)
        self.assertEqual(self.world.emit.call_args.args[0], "loot_auto_passed")
        self.assertTrue(self._dispatch("loot-auto-pass", event)["last_auto_pass"]["is_self"])
        self.assertEqual(self._dispatch(f"loot-roll need {LOOT_GUID} 2", "loot_roll_vote")["status"], "no_pending_roll")
        self.assertEqual(self._dispatch("loot-rolls", "loot_rolls")["active"][0]["vote_status"], "unvoted")
        self.tracker.leave_map()
        self.assertTrue(self._dispatch("loot-auto-pass", event)["requested"])
        result = self._dispatch("loot-auto-pass off", event)
        self.assertFalse(result["requested"])
        self.assertIsNone(result["last_auto_pass"])
        self.world.send_packet.assert_called_with(0x06E0, b"\x00")

    def test_automatic_pass_preceding_start_matches_group_slot_and_item(self):
        info = dict(loot_guid=str(LOOT_GUID), slot=3, entry=100, count=1, player_guid="20", choice="pass", number=128)
        self.tracker._update(self.world, info)
        self.tracker._update(self.world, dict(info, entry=101, player_guid="21"))
        self._prompt(2)
        self._prompt(3)
        self.assertEqual(self.tracker.active[str(LOOT_GUID), 2]["votes"], {})
        self.assertEqual(self.tracker.active[str(LOOT_GUID), 3]["votes"], {"20": "pass"})
        self.assertEqual(self.tracker.active[str(LOOT_GUID), 3]["vote_status"], "unvoted")
        self.tracker._update(self.world, dict(info, slot=4))
        self.world.party.group = {"guid": "99"}
        self._prompt(4)
        self.assertEqual(self.tracker.active[str(LOOT_GUID), 4]["votes"], {})

    def test_vote_uses_an_observed_slot_and_rejects_repeated_or_disallowed_choices(self):
        first = self._prompt(1)
        self._prompt(2)
        self.assertEqual(self._dispatch("loot-roll need", "loot_roll_vote")["status"], "ambiguous")
        command = f"loot-roll disenchant {LOOT_GUID} 1"
        self.assertEqual(self._dispatch(command, "loot_roll_vote")["status"], "choice_unavailable")
        self.world.send_packet.assert_not_called()

        def acknowledge(op, payload):
            self.assertEqual(op, packets.VOTE)
            self.assertEqual(struct.unpack_from("<BB", payload), (1, 1))
            self.tracker._update(self.world, dict(first, player_guid="30", choice="need", number=0))

        self.world.send_packet.side_effect = acknowledge
        result = self._dispatch(f"loot-roll need {LOOT_GUID} 1", "loot_roll_vote")
        self.assertEqual((result["status"], result["vote"], result["slot"]), ("confirmed", "need", 1))
        self.assertEqual(self._dispatch(f"loot-roll pass {LOOT_GUID} 1", "loot_roll_vote")["status"], "not_pending")
        self.world.send_packet.assert_called_once()

    def test_an_expired_or_changed_group_offer_cannot_be_voted_on(self):
        row = self._prompt(1)
        self.world.party.group["guid"] = "502"
        result = self._dispatch(f"roll pass {LOOT_GUID} 1", "loot_roll_vote")
        self.assertEqual(result["status"], "not_pending")
        self.world.party.group["guid"] = "501"
        self.tracker.active[(row["loot_guid"], row["slot"])]["deadline"] = 1
        with patch.object(loot_rolls.time, "monotonic", return_value=2):
            result = self._dispatch(f"roll pass {LOOT_GUID} 1", "loot_roll_vote")
        self.assertEqual(result["status"], "not_pending")
        self.world.send_packet.assert_not_called()

    def test_two_identical_wins_are_saved_only_after_the_inventory_delta(self):
        first, second = self._prompt(0), self._prompt(1)
        with patch.object(loot_rolls.inventory, "carried_counts", return_value=self.counts):
            for row in (first, second):
                self.tracker._finish(self.world, dict(row, winner_guid="30", choice="greed", number=41), "won")
            self.counts[100] = 1
            self.tracker.check_receipts(self.world)
            self.history.assert_not_called()
            self.counts[100] = 2
            self.tracker.check_receipts(self.world)
        self.assertEqual(self.history.call_count, 2)
        rows = [call.args[3][0] for call in self.history.call_args_list]
        self.assertEqual([row["slot"] for row in rows], [0, 1])
        self.assertTrue(all(row["source"] == "party_roll" for row in rows))
        self.assertTrue(all(row["receipt"] == "received" for row in self.tracker.recent))

    def test_all_passed_and_another_players_win_close_without_local_receipt(self):
        first, second = self._prompt(0), self._prompt(1, entry=200)
        self.tracker._finish(self.world, dict(first, winner_guid="31", choice="need", number=50), "won")
        self.tracker._finish(self.world, second, "all_passed")
        self.assertFalse(self.tracker.active)
        self.assertFalse(self.tracker.receipts)
        self.assertEqual([row["status"] for row in self.tracker.recent], ["won", "all_passed"])
        self.history.assert_not_called()
