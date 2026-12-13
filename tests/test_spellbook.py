import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import ByteReader
from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import spellbook


def _buttons(state):
    masks = bytearray(132)
    # Slot 1 contains spell 403 and slot 132 contains item 6948.
    for plane, slot in ((3, 1), (3, 132), (5, 132), (6, 1), (6, 132)):
        bit = plane * 132 + slot - 1
        masks[bit // 8] |= 0x80 >> (bit % 8)
    return bytes(masks) + bytes.fromhex("92 25 00 1a 81") + bytes((state,))


def _table(fields, columns):
    row = [0] * fields
    for index, value in columns.items():
        row[index] = value
    return ClientTable(struct.pack("<4s4I", b"WDBC", 1, fields, fields * 4, 0)
                       + struct.pack(f"<{fields}I", *row))


def _world():
    return SimpleNamespace(
        play=SimpleNamespace(vehicle=False, known_spells={403, 33697}, spellbook_seen=True),
        client_catalog=SimpleNamespace(lookup=lambda kind, action: {"name": "Lightning Bolt"} if action == 403 else None,
                                       spell_passive=lambda _: False),
        player_actions=spellbook.ActionBar(), casts=Mock(), send_packet=Mock(), emit=Mock(),
    )


class RankChangeTests(unittest.TestCase):
    def setUp(self):
        self.world = _world()
        self.world.spell_charges = Mock()

    def change(self, op, data):
        return spellbook.receive_change(self.world, op, ByteReader(data))

    def test_promotion_demotion_and_unlearning_keep_active_spells_in_sync(self):
        single = bytes.fromhex("00 00 04") + struct.pack("<I", 3273)
        pair = bytes.fromhex("00 00 04 00 00 10") + struct.pack("<II", 3274, 3273)
        self.change(spellbook.LEARNED, single)
        self.assertEqual(self.change(spellbook.REPLACED, pair),
                         {"learned": [3274], "removed": [3273], "rank_pairs": [[3274, 3273]]})
        self.assertEqual(self.world.play.known_spells, {403, 33697, 3274})
        self.assertEqual(self.change(spellbook.REPLACED, pair)["learned"], [3273])
        self.assertEqual(self.world.play.known_spells, {403, 33697, 3273})
        self.assertEqual(self.change(spellbook.REMOVED, single), {"learned": [], "removed": [3273]})
        self.assertEqual(self.world.play.known_spells, {403, 33697})
        self.assertEqual(self.world.spell_charges.set_spellbook.call_count, 4)

    def test_unknown_ranks_and_empty_or_invalid_batches(self):
        self.assertIsNone(self.change(spellbook.REPLACED, bytes(6)))
        self.world.emit.assert_not_called()
        pair = bytes.fromhex("00 00 04 00 00 10") + struct.pack("<II", 3274, 3273)
        self.assertEqual(self.change(spellbook.REPLACED, pair),
                         {"learned": [], "removed": [], "rank_pairs": [[3274, 3273]]})
        for data in (pair[:-1], pair + bytes(1), bytes.fromhex("00 00 04 00 00 20") + pair[6:],
                     pair[:6] + struct.pack("<II", 403, 0)):
            with self.assertRaises(ValueError):
                self.change(spellbook.REPLACED, data)
        self.world.emit.assert_called_once()
        self.assertEqual(self.world.play.known_spells, {403, 33697})

    def test_multiple_replacements_use_the_previous_snapshot(self):
        self.world.play.known_spells.update({3273, 3102})
        data = bytes.fromhex("00 00 08 00 00 20") + struct.pack("<IIII", 3274, 3273, 3102, 2550)
        self.assertEqual(self.change(spellbook.REPLACED, data)["learned"], [2550, 3274])
        self.assertEqual(self.world.play.known_spells, {403, 33697, 3274, 2550})


class SpellbookTests(unittest.TestCase):
    def test_action_button_packet_reads_type_and_last_slot_across_bit_planes(self):
        self.assertEqual(spellbook.decode_buttons(ByteReader(_buttons(0))),
                         (0, {1: (403, 0), 132: (6948, 0x80)}))

    def test_action_button_change_is_a_request_until_a_new_snapshot(self):
        world = _world()
        bar = world.player_actions
        bar.receive(world, ByteReader(_buttons(0)))
        spellbook.execute(world, "action-set", ["132", "33697"])
        world.send_packet.assert_called_once_with(spellbook.SET_ACTION_BUTTON, bytes.fromhex("83 48 82 a0"))
        self.assertEqual(bar.snapshot(world, 132)["buttons"][0]["kind"], "item")
        self.assertEqual(bar.snapshot(world, 132)["pending"], [{"slot": 132, "spell_id": 33697}])
        with self.assertRaisesRegex(ValueError, "updated button"):
            spellbook.execute(world, "action-cast", ["132"])
        world.casts.execute.assert_not_called()

        bar.receive(world, ByteReader(_buttons(2)))
        self.assertFalse(bar.snapshot(world)["received"])
        self.assertEqual(bar.snapshot(world)["pending"], [])
        bar.receive(world, ByteReader(_buttons(1)))
        self.assertEqual(bar.snapshot(world)["buttons"][0]["action_id"], 403)

    def test_cast_uses_the_confirmed_player_spell_in_the_slot(self):
        world = _world()
        bar = world.player_actions
        bar.receive(world, ByteReader(_buttons(0)))
        spellbook.execute(world, "action-cast", ["1", "50", "timeout=4"])
        world.casts.execute.assert_called_once_with(world, ["403", "50", "timeout=4"])
        with self.assertRaisesRegex(ValueError, "does not contain a spell"):
            spellbook.execute(world, "action-cast", ["132"])

    def test_spell_search_includes_only_known_ids_and_observed_spell_buttons(self):
        world = _world()
        world.player_actions.receive(world, ByteReader(_buttons(0)))
        world.player_actions.buttons[2] = (403, 0x80)
        result = spellbook.describe_spellbook(world, "lightning bOLT")
        self.assertEqual(result, {"received": True, "action_bar_received": True, "spells": [
            {"spell_id": 403, "name": "Lightning Bolt", "passive": False, "action_slots": [1]},
        ]})
        self.assertEqual(spellbook.describe_spellbook(world, "6948")["spells"], [])

    def test_passive_flag_uses_the_spell_misc_link(self):
        catalog = ClientCatalog()
        catalog.tables = {"spell": (_table(25, {0: 20573, 24: 8923}), "Spell.dbc"),
                          "spell-misc": (_table(26, {0: 8923, 3: 0x40}), "SpellMisc.dbc")}
        self.assertTrue(catalog.spell_passive(20573))
        self.assertIsNone(catalog.spell_passive(2))
