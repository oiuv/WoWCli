import json
import math
import struct
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import spell_info


def table(columns, values, strings=b"\0"):
    row = bytearray(columns * 4)
    for i, value in values.items():
        struct.pack_into("<f" if isinstance(value, float) else "<i", row, i * 4, value)
    return ClientTable(struct.pack("<4s4I", b"WDBC", 1, columns, len(row), len(strings)) + row + strings)


class SpellInfoTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w.client_catalog = ClientCatalog(tmp.name)
        self.data = w.client_catalog.tables
        self.data["spell"] = table(25, {0: 19750, 1: 1, 3: 6, 24: 101}, b"\0Heal\0Test\0"), "dbc/Spell.dbc"
        self.data["spell-misc"] = table(26, {0: 101, 17: 16, 18: 24, 19: 5, 25: 2}), "SpellMisc.dbc"
        self.data["spell-range"] = table(8, {0: 5, 3: 30., 4: 40.}), "SpellRange.dbc"
        self.data["spell-cast-times"] = table(4, {0: 16, 1: 1500}), "SpellCastTimes.dbc"
        self.data["spell-duration"] = table(4, {0: 24, 1: -1}), "SpellDuration.dbc"
        w.emit, w.send_packet = Mock(), Mock()
        w.pos, w.char_guid = (0, 0, 0), cli.player_guid(3)
        w.play.spellbook_seen, w.play.known_spells = True, {19750}
        w.unit_focus_guid = cli.player_guid(5)
        w.play.objs = {g: cli.TrackedObject(g, 4) for g in (w.char_guid, w.unit_focus_guid)}
        w.group_members = {"ally": w.unit_focus_guid}
        for obj in w.play.objs.values():
            obj.fields[cli.UF_UNIT_COMBAT_REACH] = struct.unpack("<I", struct.pack("<f", 1.5))[0]
        self.other = w.play.objs[w.unit_focus_guid]
        self.other.pos = (0, 0, 36)

    def read(self, args="19750 @focus"):
        cli.run_verb(self.world, None, "spell-info " + args, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_details_join_the_correct_tables_and_preserve_unknown_reaction(self):
        row = self.read()
        self.assertEqual((row["name"], row["description"], row["known"], row["schools"]),
                         ("Heal", "Test", True, ["holy"]))
        self.assertEqual((row["base_cast_ms"], row["base_duration_ms"]), (1500, -1))
        self.assertIn("cost", row)
        self.assertIn("cooldowns", row)
        target = row["target"]
        self.assertEqual(target["status"], "depends_on_reaction")
        self.assertEqual((target["hostile"]["status"], target["friendly"]["status"]), ("too_far", "in_range"))
        self.assertEqual(target["friendly"]["max_distance_exclusive"], 43)
        self.other.pos = (0, 0, 43)
        self.assertEqual(self.read("19750 Ally")["target"]["status"], "too_far")
        self.assertEqual(self.read("19750 @self")["target"]["status"], "not_checked")
        self.other.pos = None
        self.assertEqual(self.read()["target"]["status"], "unknown")
        self.world.send_packet.assert_not_called()

    def control_data(self, mask, **attributes):
        self.data["spell"] = table(25, {0: 19750, 1: 1, 13: 45, 24: 101}, b"\0Heal\0"), "Spell.dbc"
        self.data["spell-categories"] = table(10, {0: 45, 1: 19750, 7: mask}), "SpellCategories.dbc"
        flags = {int(k.removeprefix("attr")) + 3: v for k, v in attributes.items()}
        self.data["spell-misc"] = table(26, {0: 101, **flags}), "SpellMisc.dbc"

    def test_control_prevention_is_per_spell_and_prefers_silence_over_pacify(self):
        w = self.world
        w.play.me().fields[cli.UF_UNIT_FLAGS] = 0x22000
        for mask, expected in ((1, "SILENCED"), (2, "PACIFIED"), (3, "SILENCED"), (0, None)):
            self.control_data(mask)
            row = self.read()["control_requirements"]
            self.assertEqual(row["status"], "unmet" if expected else "met")
            self.assertEqual(row.get("reason"), expected)
            self.assertEqual(row["active"], ["silenced", "pacified"])
        self.control_data(3, attr1=0x8000)
        self.assertEqual(self.read()["control_requirements"]["status"], "unknown")
        self.control_data(3, attr5=0x20000, attr6=4)
        self.assertEqual(self.read()["control_requirements"]["status"], "met")
        del self.data["spell-categories"]
        self.assertEqual(self.read()["control_requirements"]["status"], "unavailable")
        w.send_packet.assert_not_called()

    def test_control_exceptions_and_polymorph_require_their_own_evidence(self):
        w = self.world
        w.play.me().fields[cli.UF_UNIT_FLAGS] = 0xC40000
        self.control_data(4, attr5=0x60000, attr11=0x04000000)
        row = self.read()["control_requirements"]
        self.assertEqual(row["usable_while"], ["stunned", "confused", "fleeing"])
        self.assertEqual(row["status"], "met")
        w.play.combat.auras[w.char_guid] = {
            1: (0, {"spell_id": 118, "effect_mask": 1, "control_effects": [{"mechanic": "polymorph"}]})}
        row = self.read()["control_requirements"]
        self.assertEqual(row["active"][-1], "polymorph")
        self.assertEqual(row["reason"], "PREVENTED_BY_MECHANIC")
        self.control_data(0, attr5=8)
        self.assertEqual(self.read()["control_requirements"]["reason"], "CONFUSED")
        w.play.me().fields[cli.UF_UNIT_FLAGS] = 0x800000
        self.assertEqual(self.read()["control_requirements"]["reason"], "FLEEING")
        w.play.me().fields[cli.UF_UNIT_FLAGS] = 0x40000
        self.control_data(0)
        self.assertEqual(self.read()["control_requirements"]["reason"], "STUNNED")

    def test_override_has_its_own_cast_time_and_target_range(self):
        base = self.world.client_catalog.spell_details(19750)
        replacement = dict(base, name="Fast Heal", base_cast_ms=0, range=None)
        with patch.object(spell_info, "spell_override", return_value={"spell_id": 902, "override_source": "talent"}), \
                patch.object(self.world.client_catalog, "spell_details", side_effect=[base, replacement]):
            row = self.read()
        self.assertEqual(row["base_cast_ms"], 1500)
        self.assertEqual(row["override"]["base_cast_ms"], 0)
        self.assertEqual(row["override"]["aura_requirements"]["status"], "unavailable")
        self.assertEqual(row["override"]["control_requirements"]["status"], "unavailable")
        self.assertEqual(row["override"]["area_requirements"]["status"], "unavailable")
        self.assertEqual(row["override"]["item_requirements"]["status"], "unavailable")
        self.assertEqual(row["override"]["target"]["status"], "unknown")
        self.assertEqual(row["cost"]["spell_id"], 902)
        self.assertNotIn("target", row["cost"])

    def test_focus_name_is_optional_and_the_spell_must_exist(self):
        catalog = self.world.client_catalog
        self.assertIsNone(catalog.spell_focus(19750))
        with self.assertRaises(ValueError):
            catalog.spell_focus(2657)
        self.facing_rules()
        self.data["spell-casting-requirements"] = table(7, {0: 7, 6: 3}), "requirements.dbc"
        self.assertEqual(catalog.spell_focus(19750), {"id": 3, "name": None})
        self.data["spell-focus-objects"] = table(2, {0: 3, 1: 1}, b"\0Forge\0"), "focus.dbc"
        self.assertEqual(catalog.spell_focus(19750), {"id": 3, "name": "Forge"})

    def facing_rules(self, spell=19750, flags=1):
        self.data["spell"] = table(25, {0: spell, 12: 7, 14: 9, 24: 101}), "Spell.dbc"
        self.data["spell-casting-requirements"] = table(7, {0: 7, 1: flags}), "requirements.dbc"
        self.other.pos = (2, 0, 0)

    def test_reagents_are_consumed_but_tools_can_be_worn(self):
        self.data["spell"] = table(25, {0: 19750, 19: 4, 22: 7, 24: 101}), "Spell.dbc"
        self.data["spell-reagents"] = table(19, {0: 4, 1: 52186, 2: 52186, 9: 2, 10: 4}), "SpellReagents.db2"
        self.data["spell-totems"] = table(5, {0: 7, 1: 14, 2: 162, 3: 43567, 4: 43568}), "SpellTotems.dbc"
        self.data["totem-category"] = table(4, {0: 14, 1: 1}, b"\0Spanner\0"), "TotemCategory.dbc"
        play = self.world.play
        play.inventory = Mock(return_value=[(255, 23, 101, 52186, 5), (255, 24, 102, 43567, 1)])
        item = cli.TrackedObject(789, 1)
        item.fields[cli.UF_ENTRY] = 43568
        play.objs[789] = item
        play.me().fields[cli.UF_PLAYER_INV_SLOTS + 30] = 789
        row = self.read()["item_requirements"]
        self.assertEqual(row["status"], "unmet")
        self.assertEqual(row["materials"][0]["missing_count"], 1)
        self.assertEqual([(t["item_id"], t["in_bags"], t["equipped"]) for t in row["tools"]],
                         [(43567, 1, 0), (43568, 0, 1)])
        self.assertEqual(row["tool_categories"], [{"id": 14, "name": "Spanner"}, {"id": 162, "name": None}])
        play.inventory.return_value.append((19, 1, 103, 52186, 1))
        self.assertEqual(self.read()["item_requirements"]["status"], "met")
        self.data["spell-reagents"] = table(19, {0: 4, 1: 43568, 9: 1}), "SpellReagents.db2"
        self.assertTrue(self.read()["item_requirements"]["materials"][0]["may_consume_equipped"])
        del play.objs[789]
        self.assertEqual(self.read()["item_requirements"]["status"], "unknown")
        self.world.send_packet.assert_not_called()

    def test_missing_tool_table_preserves_materials_and_category_only_is_advisory(self):
        self.data["spell"] = table(25, {0: 19750, 19: 4, 22: 7, 24: 101}), "Spell.dbc"
        self.data["spell-reagents"] = table(19, {0: 4, 1: 52191, 9: 1}), "SpellReagents.db2"
        self.world.play.inventory = Mock(return_value=[(255, 23, 101, 52191, 1)])
        row = self.read()["item_requirements"]
        self.assertEqual(row["status"], "unavailable")
        self.assertEqual(row["unavailable"], ["tools"])
        self.assertEqual(row["materials"][0]["in_bags"], 1)
        self.data["spell-totems"] = table(5, {0: 7, 1: 162}), "SpellTotems.dbc"
        row = self.read()["item_requirements"]
        self.assertEqual(row["tool_categories"], [{"id": 162, "name": None}])
        self.assertEqual(row["status"], "met")
        self.assertEqual(row["tools"], [])

    def test_area_groups_compare_terrain_and_zone_across_chained_rows(self):
        self.assertEqual(self.read()["area_requirements"]["status"], "none")
        self.facing_rules()
        self.data["spell-casting-requirements"] = table(7, {0: 7, 4: -1}), "requirements.dbc"
        self.assertEqual(self.read()["area_requirements"]["status"], "none")
        self.data["spell-casting-requirements"] = table(7, {0: 7, 4: 1103}), "requirements.dbc"
        groups = table(8, {0: 1103, 1: 3576, 6: 87, 7: 202})
        self.data["area-group"] = groups, "AreaGroup.dbc"
        self.assertEqual(self.read()["area_requirements"]["status"], "unavailable")
        header = struct.pack("<4s4I", b"WDBC", 2, 8, 32, 1)
        first = struct.pack("<8I", 1103, 3576, 0, 0, 0, 0, 87, 202)
        for next_id in (1103, 0):
            second = struct.pack("<8I", 202, 0, 87, 362, 0, 0, 0, next_id)
            self.data["area-group"] = ClientTable(header + first + second + b"\0"), "AreaGroup.dbc"
            if next_id:
                self.assertEqual(self.read()["area_requirements"]["status"], "unavailable")
        self.data["area"] = table(30, {0: 87, 2: 12, 13: 1}, b"\0Goldshire\0"), "AreaTable.dbc"
        w = self.world
        w.map_id, w.zone_id = 0, 12
        self.assertEqual(self.read()["area_requirements"]["status"], "unknown")
        with patch("wowcli.gameplay.location.water.area_at", return_value=362):
            row = self.read()["area_requirements"]
            self.assertEqual([a["id"] for a in row["areas"]], [3576, 87, 362])
            self.assertEqual(row["areas"][1]["name"], "Goldshire")
            self.assertEqual((row["status"], row["matched_by"]), ("met", "terrain_area"))
        with patch("wowcli.gameplay.location.water.area_at", return_value=9):
            self.assertEqual(self.read()["area_requirements"]["reason"], "INCORRECT_AREA")
            w.zone_id = 3576
            self.assertEqual(self.read()["area_requirements"]["matched_by"], "zone")
            w.play.pending_worldport = object()
            self.assertEqual(self.read()["area_requirements"]["status"], "unknown")
        w.send_packet.assert_not_called()

    def test_quest_25428_exception_applies_to_the_subarea_only(self):
        self.facing_rules(spell=74793)
        self.data["spell-casting-requirements"] = table(7, {0: 7, 4: 2565}), "requirements.dbc"
        self.data["area-group"] = table(8, {0: 2565, 1: 5014}), "AreaGroup.dbc"
        self.world.map_id, self.world.zone_id = 1, 4861
        with patch("wowcli.gameplay.location.water.area_at", return_value=9):
            self.assertEqual(self.read("74793")["area_requirements"]["status"], "unmet")
        with patch("wowcli.gameplay.location.water.area_at", return_value=4861):
            row = self.read("74793")["area_requirements"]
            self.assertEqual((row["status"], row["areas"][-1]["quest_id"]), ("met", 25428))

    def test_horizontal_facing_is_independent_of_range(self):
        self.facing_rules()
        self.world.orientation = math.pi
        result = self.read()["target"]
        self.assertEqual(result["status"], "in_range")
        self.assertEqual(result["facing"]["reason"], "UNIT_NOT_INFRONT")
        self.world.orientation = math.tau - .4
        self.assertEqual(self.read()["target"]["facing"]["turn_radians"], .4)
        self.world.orientation = math.pi / 2
        self.assertTrue(self.read()["target"]["facing"]["facing_target"])
        self.other.pos = (0, 0, 2)
        self.assertEqual(self.read()["target"]["facing"]["status"], "unknown")
        self.world.send_packet.assert_not_called()

    def test_target_facing_and_position_rules_are_separate(self):
        self.facing_rules(53)
        self.other.o = math.pi
        check = self.read("53 @focus")["target"]["facing"]
        self.assertEqual((check["required_position"], check["reason"]), ("behind", "NOT_BEHIND"))
        self.other.o = 0
        self.assertEqual(self.read("53 @focus")["target"]["facing"]["status"], "met")
        self.facing_rules(12540)
        self.assertEqual(self.read("12540 @focus")["target"]["facing"]["reason"], "NOT_INFRONT")
        self.other.spline = Mock()
        self.other.spline.pos_at.return_value = (2, 0, 0)
        self.other.spline.heading_at.return_value = math.pi
        self.assertEqual(self.read("12540 @focus")["target"]["facing"]["status"], "met")

    def test_cloak_and_dagger_only_exempts_the_matching_rogue_skills(self):
        self.facing_rules(1833)
        self.world.orientation = math.pi
        self.world.play.combat.auras[self.world.char_guid] = {0: (0, {"spell_id": 138106})}
        for mask, expected in ((0x400, "met"), (1, "unmet")):
            self.data["spell-class-options"] = table(7, {0: 9, 2: mask, 6: 8}), "options.dbc"
            check = self.read("1833 @focus")["target"]["facing"]
            self.assertEqual(check["status"], expected)
            self.assertEqual("override_aura_id" in check, mask == 0x400)

    def test_optional_facing_table_and_ordinary_spells(self):
        self.facing_rules(flags=0)
        self.assertEqual(self.read()["target"]["facing"]["status"], "none")
        del self.data["spell-casting-requirements"]
        self.assertEqual(self.read()["target"]["facing"]["status"], "unavailable")

    def form_rules(self, allowed=0, excluded=0, attr=0, attr2=0, current=0, flags=1):
        self.data["spell"] = table(25, {0: 19750, 20: 7, 24: 101}), "Spell.dbc"
        self.data["spell-shapeshift"] = table(6, {0: 7, 1: excluded, 3: allowed}), "SpellShapeshift.dbc"
        self.data["spell-misc"] = table(26, {0: 101, 3: attr, 5: attr2, 19: 5}), "SpellMisc.dbc"
        form_id = current or (allowed | excluded).bit_length()
        self.data["shapeshift-forms"] = table(21, {0: form_id, 2: 1, 3: flags}, b"\0Form\0"), "forms.dbc"
        self.world.play.me().fields[cli.UF_UNIT_BYTES_2] = (current << 24) | 0x5678

    def test_current_form_and_exception_precedence(self):
        self.form_rules(allowed=1, attr=0x10000, current=1, flags=0x400)
        result = self.read()["form_requirements"]
        self.assertEqual(result["current"], {"id": 1, "name": "Form"})
        self.assertEqual(result["status"], "met")
        self.form_rules(allowed=1, excluded=1, current=1)
        self.assertEqual(self.read()["form_requirements"]["reason"], "excluded_form")
        self.form_rules(attr=0x10000, current=1, flags=0)
        self.assertEqual(self.read()["form_requirements"]["reason"], "shapeshifted")
        self.form_rules(attr=0x10000, current=17)
        self.assertEqual(self.read()["form_requirements"]["status"], "met")

    def test_no_form_and_optional_form(self):
        self.form_rules(allowed=1 << 29)
        row = self.read()["form_requirements"]
        self.assertEqual(row["reason"], "requires_form")
        self.assertFalse(row["allows_normal_form"])
        self.assertEqual(row["forms"][0]["id"], 30)
        self.form_rules(allowed=1 << 29, attr2=0x80000)
        self.assertEqual(self.read()["form_requirements"]["status"], "met")
        del self.data["spell-shapeshift"]
        self.assertEqual(self.read()["form_requirements"]["status"], "unavailable")

    def test_stealth_aura_needs_an_active_effect(self):
        self.form_rules(allowed=1 << 29, current=30, attr=0x20000)
        self.assertEqual(self.read()["form_requirements"]["status"], "unknown")
        combat = self.world.play.combat
        combat.complete_auras.add(self.world.char_guid)
        self.assertEqual(self.read()["form_requirements"]["reason"], "requires_stealth")
        self.data["spell-effects"] = table(30, {0: 1, 4: 16, 27: 1784, 28: 1}), "SpellEffect.dbc"
        aura = {"spell_id": 1784, "effect_mask": 2}
        combat.auras[self.world.char_guid] = {1: (0, aura)}
        result = self.read()["form_requirements"]
        self.assertEqual((result["status"], result["stealth_aura_id"]), ("met", 1784))
        aura["effect_mask"] = 1
        self.assertEqual(self.read()["form_requirements"]["status"], "unmet")

    def test_active_exception_skips_form_and_stealth(self):
        self.form_rules(allowed=1 << 29, attr=0x20000)
        self.world.play.combat.auras[self.world.char_guid] = {1: (0, {"spell_id": 51713, "effect_mask": 1})}
        with patch.object(self.world.client_catalog, "form_effects", return_value=({51713: [0]}, {})):
            result = self.read()["form_requirements"]
        self.assertEqual((result["status"], result["override_aura_id"]), ("met", 51713))

    def restrictions(self, entries, spell=19750):
        self.data["spell"] = table(25, {0: spell, 11: 3, 24: 101}), "Spell.dbc"
        self.data["spell-aura-restrictions"] = table(11, {0: 3, **entries}), "SpellAuraRestrictions.dbc"

    def test_state_rules_do_not_guess_an_unspecified_target(self):
        self.restrictions({3: 10, 4: 2, 5: 12})
        self.assertEqual(self.read("19750")["aura_requirements"]["status"], "unmet")
        self.world.play.me().fields[cli.UF_UNIT_AURA_STATE] = 1 << 9
        result = self.read("19750")["aura_requirements"]
        self.assertEqual(result["status"], "unknown")
        self.assertIsNone(result["checks"][1]["observed"])
        self.assertEqual(self.read()["aura_requirements"]["status"], "unmet")
        self.other.fields[cli.UF_UNIT_AURA_STATE] = 2
        self.assertEqual(self.read()["aura_requirements"]["status"], "met")
        self.world.play.me().fields[cli.UF_UNIT_AURA_STATE] |= 1 << 11
        self.assertFalse(self.read()["aura_requirements"]["checks"][2]["met"])

    def test_active_effect_can_replace_target_state_without_changing_the_observation(self):
        self.restrictions({4: 4}, 44572)
        aura = {"spell_id": 44544, "effect_mask": 1}
        self.world.play.combat.auras[self.world.char_guid] = {0: (0, aura)}
        check = self.read("44572 @focus")["aura_requirements"]["checks"][0]
        self.assertEqual((check["observed"], check["met"], check["override_aura_id"]), (False, True, 44544))
        aura["remaining_ms"] = 0
        self.assertEqual(self.read("44572 @focus")["aura_requirements"]["status"], "unmet")

    def test_aura_presence_and_exclusion_need_a_baseline_for_absence(self):
        self.restrictions({7: 19750, 10: 6788})
        combat = self.world.play.combat
        combat.auras[self.world.char_guid] = {0: (0, {"spell_id": 19750})}
        result = self.read()["aura_requirements"]
        self.assertEqual(result["status"], "unknown")
        self.assertIsNone(result["checks"][1]["name"])
        self.assertTrue(result["checks"][0]["met"])
        combat.complete_auras.add(self.other.guid)
        self.assertEqual(self.read()["aura_requirements"]["status"], "met")
        combat.auras[self.other.guid] = {2: (0, {"spell_id": 6788})}
        self.assertEqual(self.read()["aura_requirements"]["status"], "unmet")

    def test_absent_or_invalid_link_is_distinct_from_no_rules(self):
        self.assertEqual(self.read()["aura_requirements"]["status"], "none")
        self.restrictions({3: 33})
        self.assertEqual(self.read()["aura_requirements"]["status"], "unavailable")
        del self.data["spell-aura-restrictions"]
        self.assertEqual(self.read()["aura_requirements"]["status"], "unavailable")

    def hands(self, flags=0x01000400, subclass=1 << 15, item_class=2, inventory_mask=0, target=0):
        self.data["spell"] = table(25, {0: 1329, 16: 62, 21: target, 24: 101}), "Spell.dbc"
        self.data["spell-misc"] = table(26, {0: 101, 6: flags, 19: 5}), "SpellMisc.dbc"
        self.data["spell-equipped-items"] = table(
            6, {0: 62, 1: 1329, 3: item_class, 4: inventory_mask, 5: subclass}), "SpellEquippedItems.dbc"
        self.data["item-base"] = table(8, {0: 2092, 1: 2, 2: 15, 6: 13}), "Item.db2"
        self.world.play.known_spells = {1329}
        self.world.play.char_class = 4

    def wear(self, slot, entry=2092):
        guid = 100 + slot
        item = cli.TrackedObject(guid, 1)
        item.fields[cli.UF_ENTRY] = entry
        self.world.play.me().fields[cli.UF_PLAYER_INV_SLOTS + 2 * slot] = guid
        self.world.play.objs[guid] = item
        return item

    def test_both_hands_and_broken_or_unseen_items(self):
        self.hands()
        self.wear(15)
        req = self.read("1329")["equipment"]
        self.assertEqual(req["required_hands"], ["main-hand", "off-hand"])
        self.assertEqual(req["allowed_types"], ["dagger"])
        self.assertEqual(req["status"], "mismatch")
        self.assertEqual([i["status"] for i in req["items"]], ["matched", "empty"])
        item = self.wear(16)
        self.assertEqual(self.read("1329")["equipment"]["status"], "matched")
        item.fields[cli.UF_ITEM_MAX_DURABILITY] = 45
        self.assertEqual(self.read("1329")["equipment"]["items"][1]["status"], "broken")
        item.fields[cli.UF_ITEM_DURABILITY] = 1
        self.assertEqual(self.read("1329")["equipment"]["status"], "matched")
        self.world.play.objs.pop(item.guid)
        self.assertEqual(self.read("1329")["equipment"]["status"], "unknown")
        self.hands(flags=0x400)
        self.assertEqual(self.read("1329")["equipment"]["status"], "matched")
        self.world.send_packet.assert_not_called()

    def test_subclasses_shields_and_flexible_weapon_inventory_type(self):
        self.wear(15)
        self.hands(flags=0, subclass=0x4000c)
        req = self.read("1329")["equipment"]
        self.assertEqual(req["allowed_types"], ["bow", "gun", "crossbow"])
        self.assertEqual(req["items"][0]["status"], "wrong_subclass")
        self.assertEqual(req["status"], "mismatch")
        self.wear(16, 2362)
        self.assertEqual(self.read("1329")["equipment"]["status"], "unknown")
        self.hands(flags=0, item_class=4, subclass=64)
        self.data["item-base"] = table(8, {0: 2362, 1: 4, 2: 6, 6: 14}), "Item.db2"
        req = self.read("1329")["equipment"]
        self.assertEqual((req["status"], req["allowed_types"]), ("matched", ["shield"]))
        self.hands(flags=0x400, subclass=173555)
        self.assertIn("spear", self.read("1329")["equipment"]["allowed_types"])
        self.hands(flags=0x400, inventory_mask=1 << 21)
        self.assertEqual(self.read("1329")["equipment"]["status"], "matched")
        self.hands(flags=0x400, inventory_mask=1 << 17)
        self.assertEqual(self.read("1329")["equipment"]["items"][0]["status"], "wrong_inventory_type")

    def test_only_checked_equipment_blocks_rotation_and_never_an_enchant_target(self):
        self.assertEqual(self.read()["equipment"]["status"], "not_required")
        self.hands(target=48)
        self.data["spell-targets"] = table(9, {0: 48, 8: 0x10}), "SpellTargetRestrictions.dbc"
        self.assertEqual(self.read("1329")["equipment"]["status"], "item_target")
        self.hands()
        play = self.world.play
        self.assertIsNone(play.rotation_step(self.other, 2.))
        self.world.send_packet.assert_not_called()
        self.data.pop("spell-equipped-items")
        self.assertEqual(self.read("1329")["equipment"]["status"], "unknown")
        with patch.object(self.world, "cast") as cast, patch.object(play, "_cast_result", return_value=None):
            self.assertEqual(play.rotation_step(self.other, 2.), ("cast", 1329))
            cast.assert_called_once_with(1329, self.other.guid)

    def test_melee_minimum_and_ranged_reach(self):
        self.data["spell-range"] = table(8, {0: 5, 3: 5., 4: 5., 5: 1}), "SpellRange.dbc"
        self.other.pos = (0, 3, 4)
        self.assertEqual(self.read()["target"]["status"], "too_far")
        self.other.pos = (0, 0, 4.9)
        self.assertEqual(self.read()["target"]["status"], "in_range")
        limit = {"min": 8, "max": 25}
        self.assertEqual(spell_info.range_bounds(10, 3, 0, limit, 0)["status"], "too_close")
        self.assertEqual(spell_info.range_bounds(11, 3, 0, limit, 0)["status"], "in_range")
        self.assertEqual(spell_info.range_bounds(4, 3, 2, limit, 0)["status"], "too_close")
        self.assertEqual(spell_info.range_bounds(4, 3, 2, limit, 55294)["status"], "in_range")
        self.assertEqual(spell_info.range_bounds(7, 6, 1, {"min": 0, "max": 5}, 0)["status"], "in_range")

    def test_missing_data_unlearned_and_invalid_queries(self):
        self.world.play.known_spells.clear()
        self.assertFalse(self.read("19750")["known"])
        self.assertNotIn("cost", self.read("19750"))
        self.assertEqual(self.read("12")["status"], "not_found")
        self.world.play.spellbook_seen = False
        self.assertIsNone(self.read()["known"])
        for args in ("", "0", "-1", "4294967296", "19750 4", "19750 @focus bad"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.read(args)
        self.data["spell-range"] = table(5, {0: 5}), "bad.dbc"
        self.assertEqual(self.read()["status"], "data_unavailable")
        del self.data["spell-range"]
        self.assertEqual(self.read()["status"], "data_unavailable")
