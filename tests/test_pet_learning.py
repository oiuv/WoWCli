import unittest
from unittest.mock import Mock, patch

from wowcli.cli import packed_guid
from wowcli.gameplay.pets import learning


class BattlePetLearningTest(unittest.TestCase):
    def test_a_stack_is_preserved_before_learning(self):
        world = Mock()
        item = {"item_guid": "42", "species": 277, "count": 2, "species_flags": 0, "required_level": 0}
        with patch.object(learning, "_items", return_value=[item]):
            with patch.object(learning.journal, "read", return_value=([], [])):
                result = learning._learn(world, None, packed_guid, 0, 1, 42)

        self.assertEqual(result["status"], "split_required")
        self.assertFalse(result["consumed"])
        world.send_packet.assert_not_called()

    def test_learning_respects_the_unique_species_limit(self):
        world = Mock()
        item = {"item_guid": "42", "species": 1350, "count": 1, "species_flags": 0x40, "required_level": 0}
        with patch.object(learning, "_items", return_value=[item]):
            with patch.object(learning.journal, "read", return_value=([{"pet_id": 8, "species": 1350}], [])):
                result = learning._learn(world, None, packed_guid, 0, 1, 42)

        self.assertEqual(result["status"], "species_limit")
        self.assertEqual(result["species_limit"], 1)
        world.send_packet.assert_not_called()

    def test_depleted_item_and_wrong_species_are_reported_as_unconfirmed(self):
        world = Mock()
        world.play.me.return_value.u32.return_value = 90
        world.play.inventory.return_value = []
        item = {"item_guid": "42", "species": 40, "count": 1, "species_flags": 0, "required_level": 0}
        with patch.object(learning, "_items", return_value=[item]):
            with patch.object(learning.journal, "read", side_effect=[([], []), ([{"pet_id": 9, "species": 41}], [])]):
                result = learning._learn(world, None, packed_guid, 0, 1, 42)

        self.assertEqual(result["status"], "unconfirmed")
        self.assertTrue(result["consumed"])
        self.assertEqual(result["new_pets"], [{"pet_id": "9", "species": 41}])
        world.send_packet.assert_called_once()


if __name__ == "__main__":
    unittest.main()
