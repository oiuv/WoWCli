import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay.pets import care


class BattlePetCareTest(unittest.TestCase):
    def test_a_healthy_collection_does_not_spend_a_bandage(self):
        world = Mock()
        pets = [{"pet_id": 7, "health": 158, "max_health": 158}]
        with patch.object(care.journal, "read", return_value=(pets, [])):
            result = care._heal(world, None, 0, "pet-bandage", [])

        self.assertEqual(result["status"], "already_healthy")
        world.use_item.assert_not_called()
        world.play.inventory.assert_not_called()

    def test_an_executed_spell_requires_journal_confirmation(self):
        world = Mock()
        before = [{"pet_id": 1, "health": 0, "max_health": 145},
                  {"pet_id": 2, "health": 42, "max_health": 158}]
        after = [dict(before[0], health=145), before[1]]
        with patch.object(care.journal, "read", side_effect=[(before, []), (after, [])]):
            with patch.object(care, "_revive", return_value={"status": "executed"}):
                result = care._heal(world, None, 0, "pet-heal", [])

        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["healed_count"], 1)
        self.assertEqual(result["revived_count"], 1)
        self.assertEqual(result["changes"], [{"pet_id": "1", "before": 0, "health": 145, "max_health": 145}])

    def test_training_requires_the_unlock_beyond_the_trainer_reply(self):
        world = Mock()
        world.play.me.return_value.u32.return_value = 0
        world.play.money_copper.return_value = 5000
        world.play.known_spells = {119467}
        world.play.goto_object.return_value = SimpleNamespace(entry=63596, position=lambda: (0, 0, 0))
        world.npc_services.open_trainer.return_value = {
            "spells": [{"spell_id": 119467, "state": care.services.TRAINER_AVAILABLE, "cost_copper": 950}]
        }
        world.npc_services.learn.return_value = {"status": "learned"}
        with patch.object(care.journal, "read", return_value=([], [{"slot": 1, "unlocked": 0}])):
            result = care._train(world, None, None, 0, 0, ["63596"])

        self.assertFalse(result["trained"])
        self.assertEqual(result["status"], "unconfirmed")

    def test_healer_option_uses_only_an_unambiguous_uncoded_choice(self):
        repair = {"id": 1, "text": "Repair my gear.", "coded": False, "money": 0}
        choice = {"id": 0, "text": "我想治疗并复活我的小宠物。", "coded": False, "money": 1000}
        self.assertIs(care._heal_option({"menu": 15949, "options": [repair, choice]}), choice)
        self.assertIsNone(care._heal_option({"menu": 5000, "options": [repair, dict(choice, coded=True)]}))
        self.assertIsNone(care._heal_option({"menu": 5000, "options": [choice, dict(choice, id=2)]}))


if __name__ == "__main__":
    unittest.main()
