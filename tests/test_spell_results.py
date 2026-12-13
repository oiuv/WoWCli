import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay.spell_results import SPELL_FAILED_NAMES, failure_details, miss_details


class SpellResultTests(unittest.TestCase):
    def test_rejection_and_combat_state_report_the_same_missing_material(self):
        with patch("wowcli.cli.socket.create_connection"):
            world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        world.char_guid, world.emit = 7, Mock()
        with world.casts.expect(spell=1234) as seq, patch("wowcli.cli.log"):
            world.auto(cli.SMSG_CAST_FAILED, struct.pack("<IIBBI", 1234, 103, seq, 0x80, 6948))
            self.assertEqual(world.casts.result, {"spell_id": 1234, "cast_sequence": seq, "status": "rejected",
                                                  "reason": 103, "reason_name": "REAGENTS",
                                                  "reason_args": [6948], "missing_item_id": 6948})
            failure = world.play.combat.last_cast_failure
            self.assertEqual(failure["result"], 103)
            self.assertEqual(failure["reason_name"], "REAGENTS")
            self.assertEqual(failure["missing_item_id"], 6948)

    def test_names_cover_the_build_and_unknown_codes_are_preserved(self):
        self.assertEqual(set(SPELL_FAILED_NAMES), set(range(221)) | {254})
        self.assertEqual(failure_details(88, b"\xc0"), {"reason_name": "NO_POWER"})
        self.assertEqual(failure_details(100, b""), {"reason_name": "OUT_OF_RANGE"})
        self.assertEqual(failure_details(103, b"\x80\x01"), {"reason_name": "REAGENTS"})
        self.assertNotIn("missing_item_id", failure_details(103, bytes.fromhex("80 00 00 00 00")))
        casts = cli.casting.CastConfirmation()
        with casts.expect(spell=31) as seq:
            casts.receive_failure(struct.pack("<IIB", 31, 999, seq))
            self.assertEqual((casts.result["reason"], casts.result["reason_name"]), (999, "UNKNOWN"))

    def test_optional_parameters_follow_the_realm_field_order(self):
        extra = struct.pack("<BI", 0x40, 3905)
        self.assertEqual(failure_details(104, extra)["required_area_id"], 3905)
        pair = struct.pack("<BII", 0, 65, 2)
        self.assertEqual(failure_details(31, pair), {"reason_name": "EQUIPPED_ITEM_CLASS",
                                                   "reason_args": [65, 2], "required_subclass_mask": 65,
                                                   "required_item_class": 2})
        self.assertEqual(failure_details(135, pair)["totem_item_ids"], [65, 2])

    def test_misses_and_reflections_use_the_separate_miss_codes(self):
        self.assertEqual(miss_details(9, 11, 7), {"guid": "9", "reason": 11, "reason_name": "REFLECT",
                                                 "reflected_result": 7, "reflected_result_name": "IMMUNE"})
        self.assertEqual(miss_details(7, 2, None)["reason_name"], "RESIST")
        self.assertEqual(miss_details(7, 15, None)["reason_name"], "UNKNOWN")
