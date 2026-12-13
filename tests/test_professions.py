import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import professions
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

    def test_secondary_list_keeps_professions_but_skips_riding_and_racials(self):
        values = {0: 754 | (129 << 16), 1: 762 | (975 << 16), 2: 356 | (185 << 16), 3: 794}
        catalog = Mock()
        catalog.lookup.return_value = {"category": 9, "name": "skill"}
        player = SimpleNamespace(u32=lambda field: values.get(field, 0))
        self.assertEqual([row["skill_id"] for row in professions.snapshot(player, 0, catalog)],
                         [129, 185, 356, 794, 975])

    def test_profession_preview_and_confirmation_require_a_primary_skill(self):
        world = Mock()
        world.play.spellbook_seen = True
        world.play.known_spells = {2329, 2330, 28672}
        values = {0: 129 | (171 << 16), 128: 10 | (400 << 16)}
        world.play.me.return_value.u32.side_effect = lambda field: values.get(field, 0)
        world.client_catalog.lookup.side_effect = lambda kind, sid: {
            "category": 11 if sid == 171 else 9, "name": str(sid)}
        world.client_catalog.profession_recipes.return_value = [{"spell_id": 2329}, {"spell_id": 2330}]

        def execute(*args):
            professions.execute(world, 0, "profession-unlearn", list(args))
            self.assertEqual(world.emit.call_args.args, ("profession_unlearn",))
            return json.loads(world.emit.call_args.kwargs["data"])

        def wait(check, _timeout):
            self.assertFalse(check())
            world.play.me.return_value = None
            self.assertFalse(check())
            values[0] = 129
            world.play.me.return_value = SimpleNamespace(u32=lambda field: values.get(field, 0))
            world.play.known_spells.clear()
            return check()

        world.play._wait.side_effect = wait
        preview = execute("171")
        self.assertEqual(preview["status"], "preview")
        self.assertEqual(preview["skill"]["rank"], 400)
        self.assertEqual(preview["recipe_count"], 2)
        self.assertEqual(preview["active_specialization_ids"], [28672])
        for args in ([], ["171", "force"], ["171", "confirm=0"], ["129", "confirm=1"], ["202", "confirm=1"]):
            with self.assertRaises(ValueError):
                execute(*args)
        world.send_packet.assert_not_called()
        result = execute("171", "confirm=1")
        world.send_packet.assert_called_once_with(0x0268, struct.pack("<I", 171))
        self.assertEqual((result["status"], result["observed_removed_recipes"]), ("unlearned", 2))

    def test_profession_timeout_does_not_repeat_the_request(self):
        world = Mock()
        world.play.known_spells = set()
        world.play.spellbook_seen = False
        skill = {"skill_id": 171, "category": "primary"}
        with self.assertRaisesRegex(ValueError, "spellbook"):
            professions.unlearn(world, 0, skill, True)
        world.send_packet.assert_not_called()
        world.play.spellbook_seen = True
        world.play._wait.return_value = False
        world.client_catalog.profession_recipes.return_value = []
        self.assertEqual(professions.unlearn(world, 0, skill, True)["status"], "unconfirmed")
        world.send_packet.assert_called_once()

    def test_unlearn_specialty_previews_only_its_own_known_recipes(self):
        world = Mock()
        world.client_catalog.lookup.side_effect = lambda _kind, sid: {"name": str(sid)}
        world.play.spellbook_seen = True
        world.play.known_spells = {20219, 12895, 3918, 28675, 12715}
        skills = [{"skill_id": 202}, {"skill_id": 171}]
        result = professions.unlearn_specialty(world, skills, 20219, False)
        self.assertEqual(result["command"], "profession-spec-unlearn 20219 confirm=1")
        self.assertEqual(result["affected_recipes"], [{"spell_id": 12895, "name": "12895"}])
        for sid in (0, 202, 20222, 28672, 9787):
            with self.assertRaises(ValueError):
                professions.unlearn_specialty(world, skills, sid, True)
        with self.assertRaises(ValueError):
            professions.execute(world, 0, "profession-spec-unlearn", ["20219", "confirm=0"])
        world.send_packet.assert_not_called()

        def wait(check, _timeout):
            world.play.known_spells.remove(20219)
            self.assertFalse(check())
            world.play.known_spells.remove(12895)
            return check()

        world.play._wait.side_effect = wait
        result = professions.unlearn_specialty(world, skills, 20219, True)
        world.send_packet.assert_called_once_with(0x1841, bytes([0]))
        self.assertEqual(result["status"], "unlearned")
        self.assertEqual(result["observed_removed_recipe_ids"], [12895])

    def test_unlearn_specialty_uses_realm_indices_and_needs_spellbook_confirmation(self):
        for i, sid in enumerate((20219, 20222, 28677, 28675, 28672)):
            world = Mock()
            world.play.spellbook_seen = True
            world.play.known_spells = {sid}
            world.play._wait.return_value = False
            world.client_catalog.lookup.return_value = None
            skills = [{"skill_id": 202 if i < 2 else 171}]
            result = professions.unlearn_specialty(world, skills, sid, True)
            self.assertEqual(result["status"], "unconfirmed")
            self.assertFalse(result["specialty_removed"])
            world.send_packet.assert_called_once_with(0x1841, bytes([i]))

    def test_preview_checks_all_materials_without_casting(self):
        world = Mock(map_id=0)
        world.play.known_spells = {123}
        world.play.combat.blocking_cooldown.return_value = {"remaining_ms": 500}
        world.play.inventory.return_value = [(0, 1, 33, 7, 5), (0, 2, 34, 7, 2), (0, 3, 35, 9, 1)]
        world.client_catalog.spell_focus.return_value = None
        world.client_catalog.spell_tools.return_value = ([11], [{"id": 14, "name": "Arclight Spanner"}])
        world.play.equipped_inventory.return_value = [(255, 16, 11, 11, 1)]
        world.client_catalog.lookup.side_effect = lambda kind, entry: {"name": "Ore"} if entry == 7 else None
        recipe = {"spell_id": 123, "name": "Recipe", "materials": [{"item_id": 7, "required_count": 2},
                                                                    {"item_id": 9, "required_count": 1}],
                  "variable_product": False, "product_item_ids": [10], "may_discover": False}
        world.client_catalog.profession_recipes.return_value = [recipe]

        def preview(args):
            professions._craft_recipe(world, [{"skill_id": 186}], args)
            self.assertEqual(world.emit.call_args.args, ("craft_result",))
            return json.loads(world.emit.call_args.kwargs["data"])

        row = preview(["123", "count=4", "preview=1"])
        self.assertEqual(row, preview(["123", "preview=1", "count=4"]))
        self.assertEqual((row["status"], row["crafted_count"], row["max_by_materials"]), ("preview", 0, 1))
        self.assertEqual(row["cooldown"]["remaining_ms"], 500)
        self.assertEqual(row["supplies_status"], "unmet")
        self.assertEqual(row["tool_categories"][0]["id"], 14)
        self.assertEqual(row["tools"][0]["total_needed"], 1)
        self.assertEqual(row["tools"][0]["missing_count"], 0)
        self.assertEqual(preview(["123", "preview=1"])["supplies_status"], "met")
        self.assertFalse(row["materials_sufficient"])
        self.assertEqual([(m["name"], m["total_needed"], m["missing_count"]) for m in row["materials"]],
                         [("Ore", 8, 1), (None, 4, 3)])
        self.assertTrue(preview(["123", "preview=1"])["materials_sufficient"])
        world.play.equipped_inventory.return_value.append((255, 4, 100, 7, 1))
        worn = preview(["123", "preview=1", "count=4"])["materials"][0]
        self.assertEqual((worn["equipped"], worn["missing_count"]), (1, 1))
        self.assertNotIn("may_consume_equipped", worn)
        recipe["materials"] = []
        self.assertIsNone(preview(["123", "preview=1"])["max_by_materials"])
        world.casts.run.assert_not_called()
        world.send_packet.assert_not_called()

    def test_invalid_preview_does_not_turn_into_a_real_craft(self):
        for value in ("", "abc", "0", "1 count=0", "1 preview=0", "1 preview=1 preview=1",
                      "1 count=2 count=3", "1 preview", "1 preview=1 count=x"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                professions._craft_args(value.split())
        self.assertEqual(professions._craft_args(["7", "count=2"]), (7, 2, False))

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
