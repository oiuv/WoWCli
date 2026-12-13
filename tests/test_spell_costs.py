import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import runes, spell_costs as costs


def modifier(opcode, operation, *pairs):
    header = cli.BitWriter()
    header.bits(1, 22)
    header.bits(len(pairs), 21)
    values = b"".join(struct.pack("<fB", *pair) for pair in pairs)
    op = bytes([operation])
    return header.flush() + (op + values if opcode == costs.FLAT else values + op)


class SpellCostTests(unittest.TestCase):
    def setUp(self):
        self.catalog = ClientCatalog()
        self.world = world = SimpleNamespace(char_guid=1, client_catalog=self.catalog, emit=Mock())
        world.play = self.play = cli.PlayState(world)
        self.play.char_class = 2
        self.play.known_spells = {35395}
        self.play.objs[1] = self.me = cli.TrackedObject(1, 4)
        self.me.fields = {cli.UF_UNIT_POWER: 3500, cli.UF_UNIT_MAX_POWER: 120000,
                          cli.UF_OBJECT_END + 0x076: 60000}
        self.costs = self.play.combat.spell_costs
        self.row = [0] * 13
        self.row[1] = 35395
        self.row[9] = struct.unpack("<I", struct.pack("<f", 15.))[0]
        self.put("spell-power", self.row)
        self.put("class-powers", [0, 2, 0], [0, 2, 9])
        self.put("spell", [35395] + [0] * 13 + [42])
        self.put("spell-class-options", [42, 0, 0, 1 << 15, 0, 0, 10])

    def put(self, key, *rows):
        size = len(rows[0])
        data = struct.pack("<4s4I", b"WDBC", len(rows), size, size * 4, 0)
        for i, row in enumerate(rows):
            data += struct.pack(f"<{size}I", row[0] or i + 1, *row[1:])
        self.catalog.tables[key] = ClientTable(data), key

    def power_packet(self, guid, power, amount):
        # Only the low GUID byte is present, followed by one signed balance.
        body = bytes([2, 0, 0, 8, guid ^ 1]) + struct.pack("<Bi", power, amount)
        self.play._on_packet(cli.combat_state.POWER_UPDATE, body)

    def test_latest_self_power_packet_changes_cost_and_rotation_until_next_field(self):
        self.play.char_class = 1
        self.play.known_spells = {78}
        self.put("class-powers", [0, 1, 1])
        self.put("spell", [78] + [0] * 13 + [42])
        self.row[1], self.row[3], self.row[4], self.row[9] = 78, 1, 300, 0
        self.put("spell-power", self.row)
        self.me.fields.update({cli.UF_UNIT_POWER: 528, cli.UF_UNIT_MAX_POWER: 1000})

        def ready():
            return cli.rotation.power_ready(self.world, 78, cli.UF_OBJECT_END)

        self.assertTrue(ready())
        self.power_packet(1, 1, 239)
        self.assertEqual(self.query(78)["current"], 239)
        self.assertFalse(ready())
        self.me.fields[cli.UF_UNIT_POWER] = 315
        self.power_packet(1, 10, 0)  # Unrelated update must not reapply the older rage value.
        self.assertTrue(ready())
        self.assertEqual(self.query(78)["current"], 315)

    def test_secondary_balance_does_not_clobber_mana_or_use_another_units_values(self):
        self.play.objs[2] = cli.TrackedObject(2, 3)
        self.power_packet(1, 9, 3)
        self.power_packet(2, 9, 1)
        self.power_packet(1, 23, 456)
        self.assertEqual(self.me.u32(cli.UF_UNIT_POWER + 1), 3)
        self.assertEqual(self.me.u32(cli.UF_UNIT_POWER), 3500)
        self.assertEqual(self.play.combat.power[2], {9: 1})
        self.power_packet(1, 9, 0)
        self.assertEqual(self.me.u32(cli.UF_UNIT_POWER + 1), 0)

    def test_rage_and_chi_still_update_without_client_tables(self):
        with patch.object(self.catalog, "_table", side_effect=FileNotFoundError):
            for cls, kind, slot in ((1, 1, 0), (10, 12, 4)):
                self.play.char_class = cls
                self.power_packet(1, kind, 2)
                self.assertEqual(self.me.u32(cli.UF_UNIT_POWER + slot), 2)

    def query(self, spell=35395):
        cli.run_verb(self.world, None, f"spell-cost {spell}")
        event, = self.world.emit.call_args.args
        self.assertEqual(event, "spell_cost")
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def update(self, opcode, *values, operation=14):
        self.play.on_packet(opcode, modifier(opcode, operation, *values))
        self.assertNotIn(opcode, self.play.errors)

    def test_replacement_uses_its_own_family_modifiers_and_refreshes_after_unlearning(self):
        self.put("spell", [35395] + [0] * 13 + [42], [902] + [0] * 13 + [43])
        self.put("spell-class-options", [42, 0, 0, 1 << 15, 0, 0, 10], [43, 0, 4, 0, 0, 0, 10])
        self.put("specialization-spells", [1, 19, 902, 35395, 0])
        self.put("talent", [1] + [0] * 10)
        replacement = self.row.copy()
        replacement[1] = 902
        replacement[9] = struct.unpack("<I", struct.pack("<f", 3.))[0]
        self.put("spell-power", self.row, replacement)
        self.update(costs.PERCENT, (4., 2))
        self.assertEqual(self.query()["cost"], 9000)
        self.play.known_spells.add(902)
        result = self.query()
        self.assertEqual((result["spell_id"], result["requested_spell_id"], result["override_source"]),
                         (902, 35395, "specialization"))
        self.assertEqual((result["base_cost"], result["cost"], result["multiplier"]), (1800, 7200, 4.))
        self.assertEqual(self.query(902)["cost"], result["cost"])
        self.play.known_spells.remove(902)
        self.assertEqual(self.query()["cost"], 9000)
        self.assertNotIn("requested_spell_id", self.query())

    def test_aura_replacement_can_have_a_cost_without_being_a_learned_action(self):
        self.catalog.spell_power = Mock(return_value=(0, 0, 99, 0., ()))
        self.catalog.has_spell = lambda spell: spell == 902
        self.catalog.action_bar_effects = lambda spell, auras: {401: [0]}
        self.play.combat.auras[1] = {2: (0., {"spell_id": 401, "effect_mask": 1, "effect_amounts": [902.]})}
        result = self.query()
        self.assertEqual((result["spell_id"], result["override_aura_id"], result["cost"]), (902, 401, 99))
        self.catalog.spell_power.assert_called_once_with(902, 2)
        self.assertEqual(self.query(902)["status"], "not_known")

    def test_mana_uses_base_mana_and_latest_flat_then_multiplier(self):
        result = self.query()
        self.assertEqual((result["base_cost"], result["cost"], result["sufficient"]), (9000, 9000, False))
        self.update(costs.FLAT, (-1000, 47), (-200, 10))
        self.update(costs.PERCENT, (.25, 47))
        self.update(costs.FLAT, (150, 47), operation=2)
        self.assertEqual(self.query()["cost"], 2000)
        self.update(costs.PERCENT, (.125, 47))
        self.assertTrue(self.query()["sufficient"])
        self.assertEqual(self.query()["cost"], 1000)
        self.update(costs.FLAT, (0, 47))
        self.update(costs.PERCENT, (1, 47))
        self.assertEqual(self.query()["cost"], 9000)

    def test_fractional_base_mana_and_multiplier_use_realm_precision(self):
        self.row[9] = struct.unpack("<I", struct.pack("<f", 16.4))[0]
        self.put("spell-power", self.row)
        self.assertEqual(self.query()["cost"], 9840)
        self.update(costs.PERCENT, (.7, 47))
        self.assertEqual(self.query()["cost"], 6888)
        self.update(costs.PERCENT, (.19999998807907104, 47))
        self.assertEqual(self.query()["cost"], 1967)

    def test_missing_and_unsupported_data_do_not_suggest_a_free_cast(self):
        self.assertEqual(self.query(99)["status"], "not_known")
        self.put("spell-power", self.row, self.row)
        self.assertEqual(self.query()["status"], "unsupported_cost")
        self.catalog.spell_power = Mock(side_effect=FileNotFoundError)
        self.play.known_spells.add(99)
        self.assertEqual(self.query(99)["status"], "data_unavailable")
        with self.assertRaises(ValueError):
            self.query("bad")

    def test_active_stance_is_checked_again_after_each_change(self):
        mana, energy = self.row.copy(), self.row.copy()
        mana[11] = 115070
        energy[3], energy[4], energy[9], energy[11] = 3, 40, 0, 103985
        self.put("spell-power", mana, energy)
        self.put("class-powers", [0, 10, 0], [0, 10, 3])
        self.play.char_class = 10
        self.me.fields.update({cli.UF_UNIT_POWER + 1: 35, cli.UF_UNIT_MAX_POWER + 1: 100})
        combat = self.play.combat
        self.assertEqual(self.query()["status"], "auras_unavailable")
        combat.complete_auras.add(1)
        self.assertEqual(self.query()["required_aura_ids"], [103985, 115070])
        combat.auras[1] = {0: (0, {"spell_id": 103985})}
        tiger = self.query()
        self.assertEqual((tiger["cost_aura_id"], tiger["resource"], tiger["cost"], tiger["sufficient"]),
                         (103985, "energy", 40, False))
        combat.auras[1][1] = (0, {"spell_id": 115070})
        self.assertEqual(self.query()["status"], "ambiguous_auras")
        del combat.auras[1][0]
        serpent = self.query()
        self.assertEqual((serpent["cost_aura_id"], serpent["resource"], serpent["cost"]), (115070, "mana", 9000))

    def test_default_cost_requires_a_baseline_and_does_not_mask_an_unsupported_alternative(self):
        conditional = self.row.copy()
        conditional[3], conditional[11] = 15, 54879
        self.put("spell-power", self.row, conditional)
        self.assertEqual(self.query()["status"], "auras_unavailable")
        self.play.combat.complete_auras.add(1)
        self.assertIsNone(self.query()["cost_aura_id"])
        self.assertEqual(self.query()["cost"], 9000)
        self.play.combat.auras[1] = {1: (0, {"spell_id": 54879})}
        self.assertEqual(self.query()["status"], "unsupported_cost")
        self.play.combat.auras[1].clear()
        self.assertEqual(self.query()["cost"], 9000)

    def test_unknown_resource_and_unrelated_modifiers(self):
        self.me.fields.pop(cli.UF_UNIT_POWER)
        self.update(costs.PERCENT, (.1, 0))
        result = self.query()
        self.assertIsNone(result["sufficient"])
        self.assertEqual(result["cost"], 9000)
        self.me.fields.pop(cli.UF_OBJECT_END + 0x076)
        self.assertEqual(self.query()["status"], "power_unavailable")

    def test_direct_power_slot_and_ambiguous_modifiers(self):
        self.row[3], self.row[4], self.row[9] = 9, 3, 0
        self.put("spell-power", self.row)
        self.put("spell-class-options", [42, 0, 8, 1 << 15, 0, 0, 10])
        self.me.fields.update({cli.UF_UNIT_POWER + 1: 3, cli.UF_UNIT_MAX_POWER + 1: 5})
        self.assertEqual(self.query()["resource"], "holy_power")
        self.update(costs.FLAT, (-1, 3), (-1, 47))
        self.assertEqual(self.query()["cost"], 2)
        self.update(costs.FLAT, (-2, 47))
        self.assertEqual(self.query()["status"], "ambiguous_modifiers")

    def rune_spell(self, counts, gain=100):
        self.play.char_class = 6
        self.row[3], self.row[9] = 5, 0
        self.put("spell-power", self.row)
        self.put("spell", [35395, 0, 0, 0, 0, 241] + [0] * 8 + [42])
        self.put("spell-rune-cost", [241, *counts, gain])

    def test_rune_spell_uses_recharge_and_live_modifiers(self):
        self.rune_spell([0, 0, 1, 0])
        view = self.query()
        self.assertEqual((view["resource"], view["cost"], view["base_runic_power_gain"]), ("runes", 1, 100))
        self.assertEqual(view["rune_cost"]["frost"], 1)
        self.assertIsNone(view["sufficient"])
        self.update(costs.PERCENT, (0., 47))
        free = self.query()
        self.assertEqual((free["cost"], free["estimated_slots"], free["sufficient"]), (0, [], True))
        self.update(costs.PERCENT, (1., 47))
        self.play.on_packet(runes.CONVERT, bytes((3, 0)))
        self.play.runes.observe_cast(self.world, {
            "caster_guid": "1", "spell_id": 35395, "cast_sequence": 3,
            "runes": {"before_mask": 47, "after_mask": 15, "readiness": [255, 255, 255, 255, 44, 0]},
        })
        self.play.runes.delays[4:] = [8000, 18000]
        self.assertEqual(self.query()["estimated_slots"], [1])
        self.play.runes.delays[0] = 2000
        self.assertFalse(self.query()["sufficient"])
        self.play.runes.delays[4] = 0
        self.assertEqual(self.query()["estimated_slots"], [5])

    def test_rune_cost_with_no_family_and_with_a_broken_reference(self):
        self.rune_spell([0, 0, 1, 0], gain=0)
        self.put("spell", [35395, 0, 0, 0, 0, 241] + [0] * 9)
        self.assertEqual(self.query()["rune_cost"]["frost"], 1)
        self.put("spell", [35395, 0, 0, 0, 0, 241] + [0] * 8 + [777])
        self.assertIsNone(self.catalog.spell_power(35395, 6))

    def test_death_rune_cannot_cover_two_costs(self):
        self.rune_spell([0, 1, 1, 0], 200)
        slots = [{"slot": 2, "type": "death", "estimated_remaining_ms": 0},
                 {"slot": 3, "type": "unholy", "estimated_remaining_ms": None}]
        required = (0, 1, 1, 0)
        self.assertEqual(runes.allocation(slots, required), (None, None))
        slots[1]["estimated_remaining_ms"] = 200
        self.assertEqual(runes.allocation(slots, required), (False, None))
        slots[1]["estimated_remaining_ms"] = 0
        self.assertEqual(runes.allocation(slots, required), (True, [3, 2]))
        self.assertEqual(runes.allocation(slots, (0, 0, 0, 1)), (True, [2]))
        self.assertEqual(self.query()["base_runes"], dict(zip(runes.NAMES, required)))

    def test_invalid_packet_leaves_previous_modifiers_intact(self):
        self.update(costs.FLAT, (-10, 47))
        for payload in (modifier(costs.FLAT, 14, (5, 47))[:-1],
                        modifier(costs.FLAT, 14, (2, 47), (float("nan"), 33))):
            with self.assertRaises(ValueError):
                self.costs.receive(costs.FLAT, cli.ByteReader(payload))
        self.assertEqual(self.query()["cost"], 8990)
