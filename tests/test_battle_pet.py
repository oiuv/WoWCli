import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay.pets import journal
from wowcli.gameplay.pets.journal import decode_journal
from wowcli.cli import ByteReader


# Two pets and three loadout slots. The first pet has every optional field
# and a UTF-8 nickname. The second pet omits flags, breed, and quality.
POPULATED_JOURNAL = bytes.fromhex(
    "00004c1b910022b000001a5be0060000020007040903000102037d0000000007"
    "00cb00000009004801000007040030d40000670b000055000000e8939d0302e1"
    "0000002a0009040400000001004d000000c80100006df400008f050000060000"
    "0051000000000045230000"
)


class BattlePetJournalTests(unittest.TestCase):
    def test_populated_journal(self):
        pets, slots = decode_journal(ByteReader(POPULATED_JOURNAL))
        self.assertEqual(pets[0], {
            "pet_id": 0x0102030005060008,
            "species": 328,
            "creature": 54320,
            "display": 2919,
            "nickname": "\u84dd",
            "level": 7,
            "quality": 3,
            "breed": 9,
            "flags": 4,
            "health": 203,
            "max_health": 225,
            "power": 125,
            "speed": 85,
            "xp": 42,
        })
        self.assertEqual(pets[1]["pet_id"], 0x2244)
        self.assertEqual(pets[1]["species"], 456)
        self.assertEqual(
            (pets[1]["nickname"], pets[1]["quality"], pets[1]["breed"], pets[1]["flags"]),
            ("", 0, 0, 0),
        )
        self.assertEqual(slots, [
            {"slot": 1, "pet_id": pets[0]["pet_id"], "unlocked": 1},
            {"slot": 2, "pet_id": 0, "unlocked": 0},
            {"slot": 3, "pet_id": 0, "unlocked": 0},
        ])

    def test_quality_labels_preserve_journal_values_in_both_formats(self):
        for command in ("pet-lineup", "pet-journal"):
            world = Mock()
            records = decode_journal(ByteReader(POPULATED_JOURNAL))
            with patch.object(journal, "read", return_value=records):
                journal.execute(world, ByteReader, None, command, [])
            if command == "pet-lineup":
                pets = json.loads(world.emit.call_args.kwargs["data"])["pets"]
            else:
                pets = [call.kwargs for call in world.emit.call_args_list if call.args == ("battle_pet",)]
            self.assertEqual([(row["quality"], row["quality_name"]) for row in pets], [(3, "rare"), (0, "poor")])

    def test_rejects_truncated_journal(self):
        with self.assertRaises(struct.error):
            decode_journal(ByteReader(POPULATED_JOURNAL[:-1]))

    def test_rejects_unexpected_trailing_bytes(self):
        with self.assertRaises(ValueError):
            decode_journal(ByteReader(POPULATED_JOURNAL + b"\x00"))
