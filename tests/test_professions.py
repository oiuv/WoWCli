import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay.professions import craft, skill_ranks


class ProfessionTests(unittest.TestCase):
    def test_rank_and_cap_reads_both_packed_skill_lanes(self):
        base = 42
        values = {
            base: 129 | (164 << 16),
            base + 64: 1 | (2 << 16),
            base + 128: 4 | (100 << 16),
            base + 192: 12345,
            base + 256: 75 | (150 << 16),
        }
        player = SimpleNamespace(u32=lambda field: values.get(field, 0))
        self.assertEqual(list(skill_ranks(player, base)), [
            {"skill_id": 129, "tier": 1, "rank": 4, "max_rank": 75},
            {"skill_id": 164, "tier": 2, "rank": 100, "max_rank": 150},
        ])


    def test_craft_confirms_each_product_before_sending_the_next_cast(self):
        recipe = {"spell_id": 3275, "product_item_ids": [1251],
                  "materials": [{"item_id": 2589, "required_count": 1}]}
        inventory = {2589: 2}

        def bags():
            return [(0, slot, 44 + slot, item, count)
                    for slot, (item, count) in enumerate(inventory.items()) if count]

        def cast(*args):
            inventory[2589] -= 1
            inventory[1251] = inventory.get(1251, 0) + 1
            return {"status": "executed"}

        play = SimpleNamespace(inventory=bags, _wait=lambda predicate, timeout: predicate())
        world = SimpleNamespace(play=play, casts=SimpleNamespace(run=Mock(side_effect=cast)))
        result = craft(world, recipe, 3)
        self.assertEqual((result["status"], result["crafted_count"]), ("missing_materials", 2))
        self.assertEqual(result["products"], [{"item_id": 1251, "added_count": 2}])
        self.assertEqual(world.casts.run.call_count, 2)

    def test_cast_success_without_a_bag_update_does_not_repeat(self):
        recipe = {"spell_id": 3275, "product_item_ids": [1251], "materials": []}
        play = SimpleNamespace(inventory=lambda: [], _wait=lambda predicate, timeout: predicate())
        world = SimpleNamespace(play=play, casts=SimpleNamespace(run=Mock(return_value={"status": "executed"})))
        result = craft(world, recipe, 3)
        self.assertEqual((result["status"], result["crafted_count"]), ("unconfirmed", 0))
        world.casts.run.assert_called_once_with(world, 3275, None, 30.0)
