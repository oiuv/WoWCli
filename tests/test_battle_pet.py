import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay.pets import journal
from wowcli.gameplay.pets.journal import decode_journal
from wowcli.cli import ByteReader, WorldClient, packed_guid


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
            world = Mock(battle_pet_journal_lock="acquired")
            world.client_catalog.battle_pet_species_families = {}
            records = decode_journal(ByteReader(POPULATED_JOURNAL))
            with patch.object(journal, "read", return_value=records):
                journal.execute(world, ByteReader, None, command, [])
            if command == "pet-lineup":
                pets = json.loads(world.emit.call_args.kwargs["data"])["pets"]
            else:
                pets = [call.kwargs for call in world.emit.call_args_list if call.args == ("battle_pet",)]
            self.assertEqual([(row["quality"], row["quality_name"]) for row in pets], [(3, "rare"), (0, "poor")])

    def test_lineup_uses_named_or_numeric_filters_and_keeps_all_slots(self):
        world = Mock(battle_pet_journal_lock="acquired")
        world.client_catalog.battle_pet_species_families = {328: 4, 456: 2}
        world.quest_discovery.creature.return_value = {"name": "Rabbit"}
        pets, slots = decode_journal(ByteReader(POPULATED_JOURNAL))
        pets[0]["flags"] |= 1
        pets.append(dict(pets[0], pet_id=45, flags=0))

        def lineup(*args):
            with patch.object(journal, "read", return_value=(pets, slots)):
                journal.execute(world, ByteReader, None, "pet-lineup", args)
            return json.loads(world.emit.call_args.kwargs["data"])

        row = lineup("quality=Rare", "family=critter", "species=328", "favorite=1", "equipped=1")
        self.assertEqual((row["total"], row["matched"], len(row["slots"])), (3, 1, 3))
        self.assertEqual(row["pets"][0]["slot"], 1)
        self.assertTrue(row["pets"][0]["favorite"])
        self.assertEqual(row["pets"][0]["family_name"], "critter")
        self.assertFalse(lineup("family=2", "equipped=1")["pets"])
        self.assertEqual(lineup("quality=3", "equipped=0")["pets"][0]["pet_id"], "45")
        world.quest_discovery.creature.assert_not_called()
        limited = lineup("species=328", "limit=1")
        self.assertEqual((limited["matched"], limited["pets"][0]["pet_id"]), (2, "45"))
        named = lineup("species=328", "names=1")
        self.assertEqual([pet["name"] for pet in named["pets"]], ["Rabbit", "Rabbit"])
        self.assertEqual(named["pets"][0]["nickname"], "\u84dd")
        world.quest_discovery.creature.assert_called_once_with(world, 54320)

    def test_reject_bad_lineup_options_before_query(self):
        world = Mock()
        for args in (["family=10"], ["quality=purple"], ["favorite=2"], ["equipped="],
                     ["names=yes"], ["limit=0"], ["species=-2"], ["quality=2", "quality=3"]):
            with self.assertRaises(ValueError):
                journal.execute(world, ByteReader, None, "pet-lineup", args)
        world.send_packet.assert_not_called()

    def test_lock_notices_are_scoped_to_the_character(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = WorldClient("localhost", 8085, b"test" * 10, "test")
        w.emit, w.send_packet = Mock(), Mock()
        self.assertEqual(w.battle_pet_journal_lock, "unknown")
        w.auto(journal.LOCK_DENIED, b"")
        with self.assertRaisesRegex(ValueError, "denied"):
            journal.execute(w, ByteReader, packed_guid, "pet-equip", ["1", "3"])
        w.send_packet.assert_not_called()
        w.auto(journal.LOCK_ACQUIRED, b"")
        w.emit.assert_called_with("pet_journal_lock", status="acquired")
        w.reset_character_state()
        self.assertEqual(w.battle_pet_journal_lock, "unknown")

    def equip_world(self):
        w = Mock(battle_pet_journal_lock="acquired")
        w.wild_battle.active = False
        w.client_catalog.battle_pet_species_flags = {}
        return w

    def snapshot(self, first, second):
        return ([{"pet_id": 3, "species": 7}, {"pet_id": 4, "species": 6}],
                [{"slot": 1, "unlocked": True, "pet_id": first},
                 {"slot": 2, "unlocked": True, "pet_id": second}])

    def test_equip_validates_both_sides_of_a_swap_and_skips_duplicate(self):
        w = self.equip_world()
        with patch.object(journal, "read", side_effect=[self.snapshot(3, 4), self.snapshot(4, 3),
                                                       self.snapshot(4, 3)]):
            journal.execute(w, ByteReader, packed_guid, "pet-equip", ["1", "4"])
            first = json.loads(w.emit.call_args.kwargs["data"])
            self.assertEqual(first, {"pet_id": "4", "slot": 1, "previous_pet_id": "3", "source_slot": 2,
                                     "request_sent": True, "status": "equipped"})
            journal.execute(w, ByteReader, packed_guid, "pet-equip", ["1", "4"])
        repeat = json.loads(w.emit.call_args.kwargs["data"])
        self.assertEqual(repeat["status"], "already_equipped")
        self.assertFalse(repeat["request_sent"])
        w.send_packet.assert_called_once_with(journal.CMSG_BATTLE_PET_SET_BATTLE_SLOT, b"\x00\x02\x05")
        with patch.object(journal, "read", side_effect=[self.snapshot(3, 4), self.snapshot(4, 0)]):
            with self.assertRaisesRegex(SystemExit, "not confirmed"):
                journal.execute(w, ByteReader, packed_guid, "pet-equip", ["1", "4"])

    def test_equip_rejects_battle_companion_and_lock_change(self):
        w = self.equip_world()
        w.wild_battle.active = True
        with self.assertRaisesRegex(ValueError, "active pet battle"):
            journal.execute(w, ByteReader, packed_guid, "pet-equip", ["1", "4"])
        w.wild_battle.active = False
        w.client_catalog.battle_pet_species_flags = {6: 0x80}
        with patch.object(journal, "read", return_value=self.snapshot(3, 4)):
            with self.assertRaisesRegex(ValueError, "companion"):
                journal.execute(w, ByteReader, packed_guid, "pet-equip", ["1", "4"])
        w.client_catalog.battle_pet_species_flags = {}

        def lose_lock(*args):
            w.battle_pet_journal_lock = "denied"
            return self.snapshot(3, 4)

        with patch.object(journal, "read", side_effect=lose_lock):
            with self.assertRaisesRegex(ValueError, "denied"):
                journal.execute(w, ByteReader, packed_guid, "pet-equip", ["1", "4"])
        w.send_packet.assert_not_called()

    def test_rejects_truncated_journal(self):
        with self.assertRaises(struct.error):
            decode_journal(ByteReader(POPULATED_JOURNAL[:-1]))

    def test_rejects_unexpected_trailing_bytes(self):
        with self.assertRaises(ValueError):
            decode_journal(ByteReader(POPULATED_JOURNAL + b"\x00"))
