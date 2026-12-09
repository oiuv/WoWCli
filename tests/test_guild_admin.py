import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import guild_admin


def sample_rank(rank_id=5, position=4):
    return {"id": rank_id, "order": position, "name": "Keeper", "rights": 0x800041, "daily_gold": 2,
            "tabs": [{"tab": n, "daily_withdrawals": 2 if n == 1 else 0, "rights": 3 if n == 1 else 0}
                     for n in range(1, 9)]}


class GuildAdministrationTests(unittest.TestCase):
    def test_decode_uses_rank_id_separately_from_position_and_reads_tab_order(self):
        bits = BitWriter()
        bits.bits(2, 17)
        for name in ("Keeper", "Guild Master"):
            bits.bits(len(name), 7)

        def record(rank_id, gold, slots, tab_flags, name, position, flags):
            first_tab = struct.pack("<IIII", rank_id, gold, slots, tab_flags)
            return first_tab + bytes(7 * 8) + name.encode("utf-8") + struct.pack("<II", position, flags)

        body = (bits.flush() + record(8, 3, 5, 1, "Keeper", 1, 0x80040)
                + record(0, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, "Guild Master", 0, 0xDDFFBF))
        master, other = guild_admin.decode_ranks(ByteReader(body))
        self.assertEqual((master["id"], master["order"], master["daily_gold"]), (0, 0, 0xFFFFFFFF))
        self.assertEqual((other["id"], other["order"], other["daily_gold"]), (8, 1, 3))
        self.assertEqual(other["tabs"][0], {"tab": 1, "rights": 1, "daily_withdrawals": 5})

    def test_partial_edit_preserves_unspecified_fields_and_sends_order(self):
        before = sample_rank()
        after = guild_admin.apply_changes(before, ["rights=withdraw_gold", "tab=2:view:7"], 2)
        self.assertEqual(after["rights"], 0x880040)
        self.assertEqual(after["name"], "Keeper")
        self.assertEqual(after["daily_gold"], 2)
        self.assertEqual(after["tabs"][0], before["tabs"][0])
        self.assertEqual(before["tabs"][1]["daily_withdrawals"], 0)
        body = guild_admin.rank_edit_packet(BitWriter, before, after)
        words = struct.unpack("<21I", body[:84])
        self.assertEqual(words[:5], (1, 3, 2, 1, 7))
        self.assertEqual(words[-4:], (2, 0x800041, 0x880040, 4))
        self.assertEqual(body[84:], b"\x0cKeeper")

    def test_empty_rights_keep_base_and_high_bank_tabs_require_purchase(self):
        before = sample_rank()
        self.assertEqual(guild_admin.apply_changes(before, ["rights=none"], 0)["rights"], 0x800040)
        with self.assertRaises(ValueError):
            guild_admin.apply_changes(before, ["tab=8:view:3"], 1)
        with self.assertRaises(ValueError):
            guild_admin.apply_changes(before, ["tab=1:view:3", "tab=1:view:4"], 1)

    def test_move_and_delete_preserve_server_persisted_gold_limits(self):
        admin = guild_admin.GuildAdmin()
        ranks = [sample_rank(0, 0), sample_rank(3, 1), sample_rank(5, 2)]
        ranks[0]["daily_gold"] = 0xFFFFFFFF
        world = SimpleNamespace(send_packet=Mock(),
                                guild=SimpleNamespace(read=lambda *args: {"guild": {"guid": "100"},
                                                                          "members": [{"rank_id": 0}]}))
        result = admin._restructure(world, BitWriter, None, (), 100, ranks, ranks[2], "guild-rank-move", "up")
        self.assertEqual(result, {"status": "quota_persistence_unavailable", "ranks_with_gold_limits": [3, 5]})
        result = admin._restructure(world, BitWriter, None, (), 100, ranks, ranks[2], "guild-rank-delete", "confirm=1")
        self.assertEqual(result, {"status": "quota_persistence_unavailable", "ranks_with_gold_limits": [3]})
        world.send_packet.assert_not_called()
