import struct
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay.casting import CastConfirmation
from wowcli.gameplay.spell_overrides import action_bar_override, spell_override


def table(*rows):
    size = len(rows[0])
    data = struct.pack("<4s4I", b"WDBC", len(rows), size, size * 4, 0)
    return ClientTable(data + b"".join(struct.pack(f"<{size}I", *row) for row in rows)), "fixture"


class SpellOverrideTests(unittest.TestCase):
    def setUp(self):
        self.catalog = ClientCatalog()
        tables = self.catalog.tables
        tables["spell"] = table(*([spell] + [0] * 13 + [family] for spell, family in
                                  [(10, 1), (11, 2), (12, 3), (13, 4), (20, 1), (21, 1)]))
        tables["spell-class-options"] = table(
            [1, 0, 0, 0, 0, 4, 53], [2, 0, 0, 0, 0, 0, 53],
            [3, 0, 0, 0, 0, 0, 54], [4, 0, 0, 0, 0, 8, 53])
        def effect(key, aura, kind, difficulty=0):
            row = [0] * 30
            row[0], row[1], row[4], row[6] = key, difficulty, kind, 21
            row[22], row[27], row[28] = 4, aura, 1
            return row
        tables["spell-effects"] = table(effect(1, 11, 333), effect(2, 12, 332),
                                        effect(3, 11, 332, 1), effect(4, 13, 332),
                                        effect(5, 11, 275), effect(6, 12, 275))
        self.aura = {"spell_id": 11, "effect_amounts": [0., 20.], "effect_mask": 2}
        self.slots = {0: (time.monotonic(), self.aura)}
        play = SimpleNamespace(combat=SimpleNamespace(auras={7: self.slots}), _wait=Mock())
        self.world = SimpleNamespace(client_catalog=self.catalog, char_guid=7, play=play, cast=Mock())
        self.casts = CastConfirmation()

    def test_matches_effect_slot_family_and_all_four_mask_words(self):
        self.assertEqual(action_bar_override(self.world, 10), (20, 11))
        self.assertEqual(self.catalog.action_bar_effects(10, {11, 12, 13}), {11: [1], 13: [1]})
        self.assertEqual(self.catalog.form_effects(10, {11, 12, 13}), ({11: [1]}, {}))
        self.assertIsNone(action_bar_override(self.world, 13))
        self.aura["spell_id"] = 12
        self.assertIsNone(action_bar_override(self.world, 10))
        self.aura["spell_id"] = 13
        self.assertEqual(action_bar_override(self.world, 10), (20, 13))

    def test_no_missing_expired_or_conflicting_replacement(self):
        for amounts in ([], [20.], [0., 0.], [0., 20.5], [0., float("nan")], [0., 30.]):
            self.aura["effect_amounts"] = amounts
            self.assertIsNone(action_bar_override(self.world, 10))
        self.aura.update(effect_amounts=[0., 20.], effect_mask=1)
        self.assertIsNone(action_bar_override(self.world, 10))
        self.aura.update(effect_mask=2, remaining_ms=0)
        self.assertIsNone(action_bar_override(self.world, 10))
        self.aura.pop("remaining_ms")
        self.slots[1] = (time.monotonic(), dict(self.aura, spell_id=13, effect_amounts=[0., 21.]))
        self.assertIsNone(action_bar_override(self.world, 10))
        self.world.client_catalog = ClientCatalog(directory="missing-test-data")
        self.assertIsNone(action_bar_override(self.world, 10))

    def test_confirm_only_own_matching_sequence_even_if_aura_ends(self):
        def cast(spell, target, sequence):
            self.assertEqual((spell, target), (10, 9))
            self.slots.clear()
            reply = {"caster_guid": "7", "cast_sequence": sequence, "spell_id": 20}
            for wrong in (dict(reply, caster_guid="8"), dict(reply, cast_sequence=sequence + 1),
                          dict(reply, spell_id=21)):
                self.casts.match_success(7, wrong)
                self.assertIsNone(self.casts.result)
            self.casts.match_success(7, reply)
        self.world.cast.side_effect = cast
        result = self.casts.run(self.world, 10, 9, 1)
        self.assertEqual(result, dict(status="executed", spell_id=20, requested_spell_id=10,
                                      override_aura_id=11, caster_guid="7", cast_sequence=2))
        self.world.cast.side_effect = None
        self.assertEqual(self.casts.run(self.world, 10, 9, 1)["status"], "timed_out")
        self.assertIsNone(self.casts.override)

    def learned(self):
        self.world.play.known_spells = {10, 13, 20, 21}
        self.catalog.tables["specialization-spells"] = table([77, 267, 20, 13, 0])
        self.catalog.tables["talent"] = table([42, 0, 0, 0, 21, 0, 0, 0, 9, 13, 0])

    def test_observed_spellbook_selects_the_first_learned_replacement(self):
        self.learned()
        self.slots.clear()
        self.assertEqual(spell_override(self.world, 13), {"spell_id": 20, "override_source": "specialization"})
        self.world.play.known_spells.remove(20)
        self.assertEqual(spell_override(self.world, 13), {"spell_id": 21, "override_source": "talent"})
        self.world.play.known_spells.remove(21)
        self.assertIsNone(spell_override(self.world, 13))

    def test_learned_replacement_precedes_the_live_aura(self):
        self.learned()
        self.aura["effect_amounts"][1] = 21.
        def cast(spell, target, sequence):
            self.assertEqual(spell, 13)
            for actual in (20, 21):
                self.casts.match_success(7, {"caster_guid": "7", "cast_sequence": sequence, "spell_id": actual})
        self.world.cast.side_effect = cast
        r = self.casts.run(self.world, 13, 9, 1)
        self.assertEqual((r["status"], r["requested_spell_id"], r["learned_spell_id"],
                          r["spell_id"], r["override_aura_id"]), ("executed", 13, 20, 21, 11))

    def test_class_override_requires_a_learned_spell_and_uses_its_cooldown(self):
        self.learned()
        self.slots.clear()
        self.catalog.tables["spell"] = table([688] + [0] * 14, [112866] + [0] * 14)
        self.world.play.known_spells = {688}
        self.assertIsNone(spell_override(self.world, 688))
        self.world.play.known_spells.add(112866)
        check = self.world.play.combat.blocking_cooldown = Mock(return_value={"remaining_ms": 42})
        r = self.casts.run(self.world, 688, None, 1, check_cooldown=True)
        self.assertEqual((r["status"], r["spell_id"], r["requested_spell_id"], r["override_source"]),
                         ("cooldown", 112866, 688, "class"))
        check.assert_called_once_with(7, spell_id=112866, catalog=self.world.client_catalog)
        self.world.cast.assert_not_called()

    def test_confirm_rejection_or_original_id(self):
        def reject(spell, target, sequence):
            for sid, seq in ((20, sequence + 1), (21, sequence)):
                self.casts.receive_failure(struct.pack("<IIB", sid, 100, seq))
                self.assertIsNone(self.casts.result)
            self.casts.receive_failure(struct.pack("<IIB", target, 100, sequence))
        self.world.cast.side_effect = reject
        result = self.casts.run(self.world, 10, 20, 1)
        self.assertEqual((result["status"], result["reason_name"]), ("rejected", "OUT_OF_RANGE"))
        self.assertEqual((result["spell_id"], result["requested_spell_id"]), (20, 10))
        direct = self.casts.run(self.world, 10, 10, 1)
        self.assertEqual((direct["status"], direct["spell_id"]), ("rejected", 10))
        self.assertNotIn("requested_spell_id", direct)
