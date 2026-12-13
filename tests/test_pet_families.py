import struct
import unittest
from unittest.mock import Mock

from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay.pets import families


def table(columns, *rows):
    header = struct.pack("<4s4I", b"WDBC", len(rows), columns, columns * 4, 1)
    return ClientTable(header + b"".join(rows) + b"\0"), "fixture"


def side(species, label, slot, *abilities):
    return {"species": species, "side": label, "slot": slot, "front": True,
            "abilities": [{"id": ability} for ability in abilities]}


class PetFamiliesTest(unittest.TestCase):
    def setUp(self):
        self.catalog = cat = ClientCatalog()
        cat.tables["pet"] = table(9, *(struct.pack("<9I", i, 0, 0, 0, family, 0, 0, 0, 0)
                                      for i, family in [(44, 7), (378, 4), (646, 2)]))
        cat.tables["pet-ability"] = table(8, *(struct.pack("<8I", i, family, 0, cd, 0, 0, 0, 0)
                                               for i, family, cd in [(492, 7, 2), (119, 4, 0), (123, 8, 3)]))
        cat.tables["pet-ability-turn"] = table(6, *(struct.pack("<6I", i, i + 1, 0, 1, 0, 0)
                                                    for i in (491, 118, 122)))
        cat.tables["pet-ability-effect"] = table(12, *(struct.pack("<12I", i, i - 1, 0, 0, kind, 0, *([0]*6))
                                                       for i, kind in [(492, 24), (119, 24), (123, 23)]))
        multipliers = {47: 1.5, 27: 0.66}
        cat.tables["pet-damage-mod"] = table(2, *(struct.pack("<If", i, multipliers.get(i, 1)) for i in range(100)))

    def test_trap_parameters_are_keyed_by_ability_not_effect(self):
        self.catalog.tables["pet-ability-effect"] = table(
            12, struct.pack("<12I", 698, 491, 0, 0, 25, 1, 20, 20, 0, 0, 0, 0),
            struct.pack("<12I", 704, 118, 0, 0, 24, 1, 20, 20, 0, 0, 0, 0))
        self.assertEqual(self.catalog.battle_pet_trap_parameters, {492: (20, 20)})

    def test_uses_attack_family_and_defending_front_in_both_directions(self):
        # Deliberately use a critter ability on a beast.
        attacker = side(44, "player", 1, 492, 119, 123)
        defender = side(378, "wild", 4, 119)
        families.enrich(self.catalog, [attacker, defender])
        strong, normal, heal = attacker["abilities"]
        self.assertEqual(strong["base_cooldown"], 2)
        self.assertEqual(strong["damage_vs_front"], {"slot": 4, "matchup": "strong", "multiplier": 1.5})
        self.assertEqual(normal["family_name"], "critter")
        self.assertEqual(normal["damage_vs_front"]["matchup"], "neutral")
        self.assertIsNone(heal["damage_vs_front"])
        self.assertEqual(defender["abilities"][0]["damage_vs_front"]["slot"], 1)
        families.enrich(self.catalog, [attacker, side(646, "wild", 4, 119)])
        self.assertEqual(strong["damage_vs_front"], {"slot": 4, "matchup": "weak", "multiplier": 0.66})

    def test_missing_or_partial_data_leaves_matchup_unknown(self):
        for empty in (False, True):
            if empty:
                self.catalog = ClientCatalog()
                self.catalog._table = Mock(side_effect=FileNotFoundError)
            else:
                self.catalog.tables["pet-damage-mod"] = table(2, struct.pack("<If", 0, 0.66))
            rows = [side(44, "player", 1, 492), side(378, "wild", 4, 119)]
            families.enrich(self.catalog, rows)
            skill = rows[0]["abilities"][0]
            self.assertIsNone(skill["damage_vs_front"])
            self.assertEqual(skill["family_name"], None if empty else "beast")

    def test_unknown_and_zero_families(self):
        self.assertEqual(families.name(0), "humanoid")
        self.assertIsNone(families.name(-1))
        self.assertIsNone(families.name(10))
