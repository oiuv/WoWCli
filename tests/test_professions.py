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

        play = SimpleNamespace(inventory=bags, _wait=lambda predicate, timeout: predicate(),
                               combat=Mock(blocking_cooldown=Mock(return_value=None)), known_spells=set())
        world = SimpleNamespace(char_guid=7, play=play, casts=SimpleNamespace(run=Mock(side_effect=cast)))
        result = craft(world, recipe, 3)
        self.assertEqual((result["status"], result["crafted_count"]), ("missing_materials", 2))
        self.assertEqual(result["products"], [{"item_id": 1251, "added_count": 2}])
        self.assertEqual(world.casts.run.call_count, 2)

    def test_cast_success_without_a_bag_update_does_not_repeat(self):
        recipe = {"spell_id": 3275, "product_item_ids": [1251], "materials": []}
        play = SimpleNamespace(inventory=lambda: [], _wait=lambda predicate, timeout: predicate(),
                               combat=Mock(blocking_cooldown=Mock(return_value=None)), known_spells=set())
        world = SimpleNamespace(char_guid=7, play=play, casts=SimpleNamespace(run=Mock(return_value={"status": "executed"})))
        result = craft(world, recipe, 3)
        self.assertEqual((result["status"], result["crafted_count"]), ("unconfirmed", 0))
        world.casts.run.assert_called_once_with(world, 3275, None, 30.0)

    def test_research_can_confirm_a_new_recipe_without_a_fixed_product(self):
        play = SimpleNamespace(inventory=lambda: [], _wait=lambda predicate, timeout: predicate(),
                               combat=Mock(blocking_cooldown=Mock(return_value=None)), known_spells={60893})

        def research(*args):
            play.known_spells.add(53898)
            play.combat.blocking_cooldown.return_value = {"spell_id": 60893, "remaining_ms": 100}
            return {"status": "executed"}

        world = SimpleNamespace(char_guid=7, play=play, casts=SimpleNamespace(run=Mock(side_effect=research)))
        recipe = {"spell_id": 60893, "product_item_ids": [], "materials": [], "may_discover": True}
        result = craft(world, recipe, 2)
        self.assertEqual(result["status"], "cooldown")
        self.assertEqual(result["crafted_count"], 1)
        self.assertEqual(result["learned_spell_ids"], [53898])
        self.assertEqual(result["products"], [])
        world.casts.run.assert_called_once()

    def test_loot_based_craft_reports_the_actual_item_added(self):
        items = []
        play = SimpleNamespace(inventory=lambda: items, _wait=lambda predicate, timeout: predicate(),
                               combat=Mock(blocking_cooldown=Mock(return_value=None)), known_spells={60893})

        def research(*args):
            items.append((255, 24, 175, 40077, 2))
            return {"status": "executed"}

        world = SimpleNamespace(char_guid=7, play=play, casts=SimpleNamespace(run=Mock(side_effect=research)))
        recipe = {"spell_id": 60893, "product_item_ids": [], "materials": [], "variable_product": True}
        result = craft(world, recipe, 1)
        self.assertEqual(result["status"], "crafted")
        self.assertEqual(result["products"], [{"item_id": 40077, "added_count": 2}])

    def test_realm_not_ready_reports_cooldown_without_guessing_a_duration(self):
        play = SimpleNamespace(inventory=lambda: [], combat=Mock(blocking_cooldown=Mock(return_value=None)),
                               known_spells={60893})
        cast = {"status": "rejected", "reason": 70}
        world = SimpleNamespace(char_guid=7, play=play, casts=SimpleNamespace(run=Mock(return_value=cast)))
        recipe = {"spell_id": 60893, "product_item_ids": [], "materials": [], "may_discover": True}
        result = craft(world, recipe, 2)
        self.assertEqual((result["status"], result["crafted_count"]), ("cooldown", 0))
        self.assertIsNone(result["cooldown"])
        self.assertEqual(result["cast"], cast)
        world.casts.run.assert_called_once()
