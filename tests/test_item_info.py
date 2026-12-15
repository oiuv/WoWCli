from dataclasses import replace
import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import hotfixes, item_info, item_templates, quest_rewards


GUID = 0x4000004500230001


class ItemInfoTests(unittest.TestCase):
    def setUp(self):
        templates = item_templates.ItemTemplates()
        templates.fetch = Mock()
        templates.records = {
            100: item_templates.ItemTemplate("Ring", (0, 0, 0), 0, 0, inventory_type=11, item_level=44,
                                             class_mask=-1, race_mask=-1, bonding=2, stats=((7, 10),)),
        }
        templates.records[101] = replace(templates.records[100], name="Old ring", item_level=39)
        templates.appearances[100] = item_templates.ItemAppearance(4, 0, 23)
        player = SimpleNamespace(u64=lambda i: GUID if i == 120 else 0, u32=lambda i: 0)
        worn = SimpleNamespace(entry=101, item_modifier=lambda i: 0)
        carried = SimpleNamespace(entry=100, u32=lambda i: 1, item_modifier=lambda i: 27)
        play = SimpleNamespace(objs={GUID: worn, GUID + 1: carried}, char_class=1, known_spells=set(),
                               player_level=lambda: 60, me=lambda: player,
                               inventory=lambda: [(255, 23, GUID + 1, 100, 1)])
        catalog = SimpleNamespace(item_upgrade_rules={27: SimpleNamespace(bonus=4)})
        self.world = SimpleNamespace(play=play, item_templates=templates, char_race=1, client_catalog=catalog,
                                     emit=Mock(), reputation=Mock())
        self.world.realm_hotfixes = hotfixes.HotfixIndex()
        self.records = templates.records

    def info(self, *args):
        item_info.execute(self.world, cli.BitWriter, 100, 1, 2, args)
        self.assertEqual(self.world.emit.call_args.args, ("item_info",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_item_notices_are_limited_to_the_two_item_tables(self):
        self.assertIsNone(self.info("100")["realm_hotfixes"])
        self.world.realm_hotfixes.latest = {(hotfixes.ITEM_SPARSE_HASH, 100): 1234,
                                           (hotfixes.ITEM_BASE_HASH, 42): 1212,
                                           (hotfixes.BROADCAST_TEXT_HASH, 100): 5678}
        notice, = self.info("100")["realm_hotfixes"]
        self.assertEqual((notice["entry"], notice["table"], notice["timestamp"]), (100, "item-sparse", 1234))

    def test_sparse_layout_preserves_signed_masks_and_restrictions(self):
        record = bytearray(400)
        struct.pack_into("<I", record, 0, 100)
        struct.pack_into("<14i", record, 44, -1, 3, 60, 50, 165, 55, 312, 0, 0, 72, 5, -1, 20, 6)
        struct.pack_into("<I", record, 396, 2)
        record += bytes(10 + 29 * 4)
        struct.pack_into("<5I", record, 410 + 9 * 4, 189, 1584, 230, 0x400, 17)
        struct.pack_into("<II", record, 410 + 24 * 4, 44, 423)
        header = struct.pack("<4I", 100, 0, item_templates.ITEM_SPARSE_HASH, len(record))
        _, t = item_templates.decode_template(cli.ByteReader(header + record))
        self.assertEqual((t.class_mask, t.race_mask, t.item_level, t.required_level), (-1, 3, 60, 50))
        self.assertEqual((t.required_skill, t.required_skill_rank, t.required_spell), (165, 55, 312))
        self.assertEqual((t.required_faction, t.required_reputation), (72, 5))
        self.assertEqual((t.max_count, t.stack_size, t.container_slots, t.bonding), (-1, 20, 6, 2))

        self.assertEqual((t.item_set_id, t.zone_id, t.map_id, t.holiday_id), (189, 1584, 230, 423))
        self.assertEqual(t.limit_category_id, 44)
        self.assertEqual(t.bag_family, 0x400)

    def test_realm_set_id_survives_missing_local_data(self):
        self.assertIsNone(self.info("100")["item_set"])
        self.records[100] = replace(self.records[100], item_set_id=189)
        self.world.client_catalog.lookup = Mock(side_effect=FileNotFoundError())
        self.assertEqual(self.info("100")["item_set"], {"id": 189, "status": "data_unavailable"})

    @patch.object(item_info.location, "current")
    def test_item_location_and_holiday_conditions_preserve_unknown_values(self, current):
        catalog = self.world.client_catalog
        catalog.lookup = Mock(return_value=None)
        catalog.holiday_text = Mock(return_value={"name": "Love is in the Air"})
        self.assertEqual(self.info("100")["restrictions"]["location_status"], "unrestricted")
        self.records[100] = replace(self.records[100], holiday_id=423)
        condition = self.info("100")["restrictions"]
        self.assertEqual((condition["holiday_id"], condition["holiday_name"]), (423, "Love is in the Air"))
        current.assert_not_called()
        self.records[100] = replace(self.records[100], zone_id=1584, map_id=230)
        for map_id, zone_id, status in ((0, 0, "mismatch"), (230, 0, "unknown"), (230, 12, "mismatch"),
                                        (230, 1584, "match")):
            current.return_value = {"map_id": map_id, "zone_id": zone_id}
            self.assertEqual(self.info("100")["restrictions"]["location_status"], status)
        current.side_effect = ValueError("wait for the map")
        self.assertEqual(self.info("100")["restrictions"]["location_status"], "unknown")
        catalog.lookup.assert_any_call("area", 1584)
        catalog.lookup.assert_any_call("map", 230)

    def test_entry_keeps_base_level_and_both_alternative_slots(self):
        info = self.info("100")
        self.assertIsNone(info["instance"])
        self.assertEqual(info["binding"], "equip")
        self.assertEqual(info["base_stats"], [{"name": "stamina", "value": 10, "id": 7}])
        a, b = info["comparison"]
        self.assertEqual((a["level_delta"], a["equipped"]["guid"]), (5, str(GUID)))
        self.assertIsNone(b["equipped"])

    def test_set_changes_compare_each_slot_separately_and_never_count_an_equipped_copy_twice(self):
        self.records[100] = replace(self.records[100], item_set_id=32)
        self.records[101] = replace(self.records[101], item_set_id=31)

        def lookup(kind, key):
            if kind == "item-set":
                return {"id": key, "name": "Example", "required_skill_id": None, "required_skill_rank": 0,
                        "bonuses": [{"spell_id": 3000 + key, "pieces": 1}]}

        self.world.client_catalog.lookup = lookup
        a, b = self.info("100")["comparison"]
        loss, gain = a["set_changes"]
        self.assertEqual((loss["id"], loss["before"], loss["after"], loss["lost_spell_ids"]), (31, 1, 0, [3031]))
        self.assertEqual((gain["id"], gain["before"], gain["after"], gain["gained_spell_ids"]), (32, 0, 1, [3032]))
        self.assertEqual(b["set_changes"], [gain])
        self.world.item_templates.appearances[101] = self.world.item_templates.appearances[100]
        obj = self.world.play.objs[GUID]
        obj.u32 = lambda _: 0
        self.assertTrue(all(not row["set_changes"] for row in self.info("finger1")["comparison"]))

    def test_loading_an_unrelated_slot_does_not_hide_item_level_comparison(self):
        self.records[100] = replace(self.records[100], item_set_id=189)
        self.world.client_catalog.lookup = Mock(return_value=None)
        self.world.play.me().u64 = lambda i: {100: GUID + 9, 120: GUID}.get(i, 0)
        first, second = self.info("100")["comparison"]
        self.assertEqual(first["level_delta"], 5)
        self.assertIsNone(first["set_changes"])
        self.assertIsNone(second["set_changes"])

    def test_same_set_replacement_and_missing_definitions(self):
        for entry in (100, 101):
            self.records[entry] = replace(self.records[entry], item_set_id=189)
        self.world.client_catalog.lookup = Mock(side_effect=FileNotFoundError())
        same, extra = self.info("100")["comparison"]
        self.assertEqual(same["set_changes"], [])
        change, = extra["set_changes"]
        self.assertEqual((change["before"], change["after"], change["status"]), (1, 2, "data_unavailable"))
        self.assertIsNone(change["gained_spell_ids"])
        self.assertIsNone(change["lost_spell_ids"])

    def test_instance_resolves_by_position_and_guid_and_includes_upgrade(self):
        info = self.info("255", "23")
        self.assertEqual(info, self.info(str(GUID + 1)))
        self.assertTrue(info["instance"]["soulbound"])
        self.assertEqual(info["comparison"][0]["level_delta"], 9)
        self.world.client_catalog.item_upgrade_rules = {}
        unknown = self.info(hex(GUID + 1))
        self.assertIsNone(unknown["item_level"])
        self.assertNotIn("level_delta", unknown["comparison"][0])

    def test_reports_known_restrictions_and_distinguishes_unknown_reputation(self):
        self.records[100] = replace(self.records[100], required_level=90, required_spell=123,
                                    required_faction=72, required_reputation=5, required_skill=165,
                                    class_mask=2, race_mask=2, flags2=1)
        self.world.reputation.for_faction.return_value = None
        req = self.info("100")["requirements"]
        self.assertEqual(req["unmet"], ["level", "class", "race", "faction", "skill", "spell"])
        self.assertIsNone(req["current_reputation_rank"])
        self.world.reputation.for_faction.return_value = {"rank": item_info.reputation.RANK_NAMES[3]}
        self.assertIn("reputation", self.info("100")["requirements"]["unmet"])

    def test_invalid_position_or_guid_never_requests_a_template(self):
        for args in ((), ("255", "39"), ("head",), ("bag", "two"), ("0",), (str(GUID + 3),)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.info(*args)
        self.world.item_templates.fetch.assert_not_called()


    def test_reward_comparison_preserves_the_open_offer_and_every_choice(self):
        world = self.world
        world.client_catalog.lookup = Mock(return_value=None)
        world.quest_reward = Mock()
        self.records[102] = replace(self.records[100], name="Axe", inventory_type=13)
        self.records[103] = replace(self.records[100], name="Food", inventory_type=0)
        world.item_templates.appearances[102] = item_templates.ItemAppearance(2, 0, 42)
        choices = [{"entry": entry, "count": 1} for entry in (100, 102, 104)]
        offer = {"quest": 10, "giver_guid": "42", "choices": choices, "items": [{"entry": 103, "count": 5}]}
        world.play.offer = offer

        quest_rewards.compare_offer(world, cli.BitWriter, ("10",), 100, 2)
        self.assertEqual(world.emit.call_args.args, ("quest_reward_compare",))
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["quest"], result["giver_guid"]), (10, "42"))
        ring, axe, missing = result["choices"]
        self.assertEqual([(row["choice_index"], row["entry"]) for row in result["choices"]],
                         [(0, 100), (1, 102), (2, 104)])
        self.assertEqual(ring["equipment"]["status"], "requirements_met")
        first, second = ring["equipment"]["comparison"]
        self.assertEqual((first["equipped"]["entry"], first["level_delta"]), (101, 5))
        self.assertIsNone(second["equipped"])
        self.assertEqual(first["equipped"]["base_stats"], ring["base_stats"])
        self.assertEqual((axe["equipment"]["status"], axe["equipment"]["unmet"]), ("blocked", ["proficiency"]))
        self.assertEqual(missing["equipment"], {"status": "unknown", "unknown": ["item_template"]})
        fixed, = result["items"]
        self.assertEqual((fixed["entry"], fixed["count"], fixed["equipment"]["status"]), (103, 5, "not_equipment"))
        self.assertNotIn("choice_index", fixed)
        self.assertNotIn("choice_index", choices[0])
        self.assertIs(world.play.offer, offer)
        world.quest_reward.assert_not_called()

    def test_reward_comparison_rejects_a_mismatched_or_replaced_offer(self):
        world = self.world
        world.client_catalog.lookup = Mock(return_value=None)
        world.play.offer = {"quest": 10, "giver_guid": "42", "choices": [], "items": []}
        with self.assertRaisesRegex(ValueError, "with quest-offer first"):
            quest_rewards.compare_offer(world, cli.BitWriter, ("11",), 100, 2)
        world.item_templates.fetch.assert_not_called()

        def replace_offer(*args, **kwargs):
            world.play.offer = dict(world.play.offer)

        world.item_templates.fetch.side_effect = replace_offer
        with self.assertRaisesRegex(ValueError, "the reward offer changed"):
            quest_rewards.compare_offer(world, cli.BitWriter, ("10",), 100, 2)
        world.emit.assert_not_called()
