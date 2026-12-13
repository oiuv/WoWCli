from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import equipment, gear_up, item_templates


class GearUpTests(unittest.TestCase):
    def setUp(self):
        self.worn = {}
        self.carried = []
        self.templates = item_templates.ItemTemplates()
        self.templates.fetch = Mock()
        self.player = SimpleNamespace(u64=lambda f: self.worn.get((f - 100) // 2, 0), u32=lambda f: 0)
        self.play = SimpleNamespace(me=lambda: self.player, inventory=lambda: self.carried,
                                    objs={}, player_level=lambda: 60, char_class=1, known_spells=set(),
                                    free_bag_slots=lambda: 1)
        self.world = SimpleNamespace(play=self.play, char_race=1, item_templates=self.templates, emit=Mock(),
                                     client_catalog=Mock())
        self.fields = (0, 1, 2)

    def add(self, entry, inv, level, worn=None, kind=4, subclass=0, dynamic=0, **overrides):
        guid = (1 << 62) + len(self.play.objs)
        self.play.objs[guid] = SimpleNamespace(entry=entry, u32=lambda i: dynamic if i == 0 else 0,
                                              item_modifier=lambda i: 0)
        if worn is not None:
            self.worn[worn] = guid
        else:
            self.carried.append((255, 23 + len(self.carried), guid, entry, 1))
        fields = dict(inventory_type=inv, item_level=level, class_mask=-1, race_mask=-1)
        self.templates.records[entry] = item_templates.ItemTemplate(str(entry), (0, 0, 0), 0, 0, **(fields | overrides))
        self.templates.appearances[entry] = item_templates.ItemAppearance(kind, subclass, 1)
        return guid

    def plan(self, **options):
        return gear_up.plan(self.world, cli.BitWriter, gear_up.Options(**options), 100, 300, self.fields,
                            enchantment_field=400)

    def run_gear(self, **options):
        return gear_up.execute(self.world, cli.BitWriter, cli.packed_guid, [], gear_up.Options(**options),
                               100, 300, self.fields, (3, 4, 5), enchantment_field=400)

    def test_selling_and_binding_are_opt_in(self):
        self.assertEqual(gear_up.parse([], {}), gear_up.Options(False, False, 0))
        for args in ("oops", "preview=true", "bind=1 bind=0", "junk-below=-1", "preview=2", "preveiw=1"):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, "usage"):
                gear_up.parse(args.split(), cli._kv_split(args.split())[1])

    def add_set(self, threshold=2):
        def lookup(kind, key):
            if kind == "item-set":
                return {"id": key, "name": "Test", "required_skill_id": None, "required_skill_rank": 0,
                        "bonuses": [{"spell_id": 29092, "pieces": threshold}]}

        self.world.client_catalog = SimpleNamespace(lookup=lookup)
        self.add(100, 11, 10, 10, item_set_id=2)
        self.add(101, 5, 10, 4, item_set_id=2)

    def test_set_guard_is_explicit_and_tries_another_ring_slot(self):
        self.assertTrue(gear_up.parse(["keep-sets=1"], {"keep-sets": "1"}).keep_sets)
        with self.assertRaises(ValueError):
            gear_up.parse(["keep-sets=yes"], {"keep-sets": "yes"})
        self.add_set()
        self.add(102, 11, 15, 11)
        self.add(103, 11, 35)
        self.add(104, 5, 20)
        default = self.run_gear(preview=True)
        self.assertEqual(default["moves"][0]["slot"], 10)
        self.assertEqual(default["moves"][0]["set_changes"][0]["lost_spell_ids"], [29092])
        guarded = self.run_gear(keep_sets=True, preview=True)
        self.assertTrue(guarded["keep_sets"])
        self.assertEqual([(r["entry"], r["slot"]) for r in guarded["moves"]], [(103, 11)])
        skipped, = guarded["skipped"]
        self.assertEqual((skipped["entry"], skipped["reason"]), (104, "set_bonus"))
        self.assertEqual(skipped["set_changes"][0]["lost_spell_ids"], [29092])

    def test_guard_uses_projected_piece_count_and_keeps_unresolved_sets(self):
        self.add_set()
        self.add(102, 7, 5, 6, item_set_id=2)
        self.add(103, 7, 35)
        self.add(104, 5, 20)
        moves, skipped = self.plan(keep_sets=True)
        self.assertEqual([r["entry"] for r in moves], [103])
        self.assertEqual(moves[0]["set_changes"][0]["after"], 2)
        self.assertEqual(skipped[0]["reason"], "set_bonus")
        self.world.client_catalog.lookup = Mock(return_value=None)
        moves, skipped = self.plan(keep_sets=True)
        self.assertEqual(moves, [])
        self.assertEqual([r["reason"] for r in skipped], ["set_data_unavailable"] * 2)
        self.assertEqual(len(self.plan()[0]), 2)

    @patch.object(equipment, "equip_carried")
    def test_set_guard_stops_if_a_different_slot_changed_after_planning(self, equip):
        self.add_set()
        self.add(103, 7, 35)
        self.templates.fetch.side_effect = lambda *a, **kw: self.worn.pop(10)
        result = self.run_gear(keep_sets=True)
        self.assertEqual(result["status"], "inventory_changed")
        equip.assert_not_called()

    def test_limit_category_replaces_the_matching_trinket_instead_of_filling_an_empty_slot(self):
        self.world.client_catalog = Mock()
        self.world.client_catalog.lookup.return_value = {"id": 44, "mode": "equip", "maximum": 1}
        self.add(50359, 12, 264, 12, limit_category_id=44)
        self.add(50366, 12, 277, limit_category_id=44)
        moves, _ = self.plan()
        self.assertEqual([(r["slot"], r["entry"]) for r in moves], [(12, 50366)])

    def test_limit_category_counts_earlier_moves_and_keeps_unrelated_candidates(self):
        self.world.client_catalog = Mock()
        self.world.client_catalog.lookup.return_value = {"id": 44, "mode": "equip", "maximum": 1}
        self.add(50359, 12, 264, limit_category_id=44)
        self.add(50366, 12, 277, limit_category_id=44)
        self.add(50000, 12, 240)
        moves, skipped = self.plan()
        self.assertEqual([(r["slot"], r["entry"]) for r in moves], [(12, 50366), (13, 50000)])
        self.assertEqual(skipped[0]["reason"], "item_limit_category")
        self.assertEqual(skipped[0]["conflicting_slots"], ["trinket1"])
        self.world.client_catalog.lookup.return_value = None
        self.assertEqual(self.plan()[1][0]["reason"], "limit_data_unavailable")

    def socket(self, guid, gem):
        self.play.objs[guid].u32 = lambda i: gem if i == 409 else 0
        self.world.client_catalog.socket_enchantment.side_effect = lambda value: (value, "")
        self.world.client_catalog.lookup.return_value = {"id": 148, "mode": "equip", "maximum": 1}
        self.templates.records[gem] = item_templates.ItemTemplate("Gem", (0, 0, 0), 0, 0, limit_category_id=148)

    def test_gem_limit_includes_earlier_moves_and_allows_other_copy_without_gem(self):
        self.socket(self.add(94985, 7, 522), 69922)
        self.socket(self.add(94821, 10, 500), 69923)
        plain = self.add(94821, 10, 500)
        moves, skipped = self.plan()
        self.assertEqual([(r["entry"], r["slot"]) for r in moves], [(94985, 6), (94821, 9)])
        self.assertEqual(moves[1]["guid"], str(plain))
        self.assertEqual(skipped[0]["reason"], "gem_limit")
        check = skipped[0]["gem_limits"]["checks"][0]
        self.assertEqual((check["sockets"], check["other_slots"], check["reason_code"]), ([2], ["legs"], 75))

    def test_gem_limit_prefers_replacing_conflict_and_drops_old_gems(self):
        self.socket(self.add(101, 11, 5, 10), 69922)
        self.socket(self.add(102, 11, 20), 69923)
        self.assertEqual(self.plan()[0][0]["slot"], 10)
        self.add(103, 11, 30)
        self.add(104, 11, 25)
        self.socket(self.add(105, 10, 15), 69923)
        moves, _ = self.plan()
        self.assertEqual([r["entry"] for r in moves], [103, 104, 105])

    def test_missing_gem_template_or_enchantment_skips_only_the_affected_upgrade(self):
        self.socket(self.add(101, 7, 20), 69922)
        self.add(102, 10, 15)
        self.templates.records.pop(69922)
        self.templates.fetch.side_effect = [None, ValueError("missing")]
        moves, skipped = self.plan()
        self.assertEqual(self.templates.fetch.call_args.args[2], [(0, 69922)])
        self.assertEqual(([r["entry"] for r in moves], skipped[0]["reason"]), ([102], "gem_data_unavailable"))
        self.templates.fetch.side_effect = None
        self.world.client_catalog.socket_enchantment.side_effect = OSError()
        self.assertEqual(self.plan()[1][0]["reason"], "gem_data_unavailable")

    def test_largest_general_purpose_bag_fills_last_free_slot(self):
        for slot in (19, 20, 21):
            self.add(slot, 18, 1, slot, kind=1, container_slots=6)
        self.add(1, 18, 10, kind=1, container_slots=8)
        self.add(2, 18, 10, kind=1, container_slots=18)
        self.add(3, 18, 10, kind=1, subclass=3, container_slots=22)
        plan, skipped = self.plan()
        self.assertEqual([(r["entry"], r["slot"]) for r in plan], [(2, 22)])
        self.assertEqual({r["reason"] for r in skipped}, {"special_bag", "no_upgrade"})

    def test_two_rings_prefer_the_weaker_slot_and_keep_only_the_best_pair(self):
        self.add(100, 11, 20, 10)
        self.add(101, 11, 10, 11)
        self.add(102, 11, 13)
        self.add(103, 11, 30)
        self.add(104, 11, 40)
        plan, _ = self.plan()
        self.assertEqual([(r["entry"], r["slot"], r["current_level"]) for r in plan], [(104, 11, 10), (103, 10, 20)])

    def test_restrictions_unknown_upgrades_and_existing_heirloom(self):
        self.add(1, 5, 3, 4, quality=7)
        self.add(2, 5, 50)
        self.add(3, 1, 50, required_level=61)
        self.add(4, 7, 80, class_mask=2)
        self.add(5, 8, 20, subclass=4)
        self.add(6, 15, 30, kind=2, subclass=3)
        guid = self.add(7, 9, 30)
        self.play.objs[guid].item_modifier = lambda i: None
        moves, skipped = self.plan()
        self.assertEqual(moves, [])
        self.assertEqual({r["entry"]: r["reason"] for r in skipped},
                         {2: "no_upgrade", 3: "level", 4: "class", 5: "proficiency",
                          6: "ranged_weapon", 7: "unknown_item"})

    def test_already_bound_items_are_eligible_without_binding_other_items(self):
        self.add(1, 11, 10, bonding=2, dynamic=1)
        self.add(2, 11, 20, bonding=2)
        self.assertEqual([r["entry"] for r in self.plan()[0]], [1])
        self.assertEqual([r["binds"] for r in self.plan(bind=True)[0]], [True, False])

    def test_keeps_offhand_and_does_not_duplicate_a_unique_ring(self):
        self.add(1, 14, 10, 16)
        self.add(2, 17, 90, kind=2, subclass=9)
        self.add(3, 11, 10, 11)
        self.add(3, 11, 10, flags=gear_up.UNIQUE_EQUIPPED)
        moves, skipped = self.plan()
        self.assertFalse(moves)
        self.assertEqual({r["reason"] for r in skipped}, {"unique_equipped", "hand_conflict"})

    @patch.object(gear_up, "_cleanup")
    @patch.object(equipment, "equip_carried")
    def test_preview_defers_cleanup_and_rejection_stops_further_actions(self, equip, cleanup):
        self.add(1, 5, 20)
        self.add(2, 7, 15)
        preview = self.run_gear(preview=True, junk_below=10)
        self.assertEqual((preview["status"], preview["equipped"]), ("preview", []))
        equip.assert_not_called()
        equip.return_value = {"status": "rejected", "reason_code": 8}
        result = self.run_gear(junk_below=10)
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(result["moves"][0]["reason_code"], 8)
        equip.assert_called_once()
        cleanup.assert_not_called()

    @patch.object(equipment, "equip_carried")
    def test_rechecks_both_slots_before_a_swap(self, equip):
        self.add(3, 10, 6)
        moves, _ = self.plan()
        self.worn[9] = 5
        self.assertEqual(gear_up._apply(self.world, 100, moves), "inventory_changed")
        self.worn.clear()
        self.carried.clear()
        self.assertEqual(gear_up._apply(self.world, 100, moves), "inventory_changed")
        equip.assert_not_called()
