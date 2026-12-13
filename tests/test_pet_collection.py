from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.cli import BitWriter, packed_guid
from wowcli.gameplay.pets import collection


class PetCollectionTest(unittest.TestCase):
    def test_flag_packet_contains_mode_between_guid_mask_bits(self):
        packet = collection.flag_packet(BitWriter, packed_guid, 0x0000020000000300, 0x10, True)
        self.assertEqual(packet, bytes.fromhex("10000000b8000203"))
        packet = collection.flag_packet(BitWriter, packed_guid, 0x0000020000000300, 0x10, False)
        self.assertEqual(packet, bytes.fromhex("1000000088000203"))

    def test_locked_alternative_leaves_the_first_tier_selected(self):
        catalog = SimpleNamespace(battle_pet_abilities={75: {0: [(110, 1), (152, 10)]}},
                                  battle_pet_ability_names={110: "Bite"}, battle_pet_skill_types={110: (7, 0)})
        world = SimpleNamespace(client_catalog=catalog)
        rows = collection._abilities(world, {"species": 75, "level": 4, "flags": 16})
        self.assertEqual(rows[0]["name"], "Bite")
        self.assertEqual(rows[0]["family_name"], "beast")
        self.assertEqual(rows[0]["base_cooldown"], 0)
        self.assertTrue(rows[0]["selected"])
        self.assertFalse(rows[1]["unlocked"])

    def test_release_requires_confirmation_before_any_mutation(self):
        world = Mock(wild_battle=SimpleNamespace(active=False))
        with patch.object(collection.journal, "read", return_value=([{"pet_id": 42}], [])):
            with self.assertRaisesRegex(ValueError, "confirm=1"):
                collection.execute(world, None, packed_guid, BitWriter, (0, 0), "pet-release",
                                   "pet-release 42 confirm=0")
        world.send_packet.assert_not_called()

    def test_a_missing_cage_does_not_confirm_a_new_pet(self):
        world = Mock()
        cage = {"item_guid": "32", "bag": 255, "slot": 24, "species": 55, "level": 5, "breed": 3, "quality": 2}
        with patch.object(collection, "_cages", side_effect=[[cage], []]):
            with patch.object(collection.journal, "read", return_value=([], [])):
                with patch.object(collection.item_use, "confirm", return_value={"status": "executed"}):
                    result = collection._uncage(world, None, 32)
        self.assertEqual(result["status"], "unconfirmed")
        self.assertTrue(result["consumed"])


if __name__ == "__main__":
    unittest.main()
