import struct
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli import cli
from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import fish_tackle


def table(name, rows, strings=b"\0"):
    fields = len(rows[0])
    data = struct.pack("<4s4I", b"WDBC", len(rows), fields, fields * 4, len(strings))
    data += b"".join(struct.pack(f"<{fields}i", *row) for row in rows)
    return ClientTable(data + strings), name


class FishingTackleTests(unittest.TestCase):
    def test_reads_only_usable_item_spells_and_fishing_skill_enchants(self):
        catalog = ClientCatalog()
        item = [0] * 134
        item[0], item[14], item[15], item[16] = 6529, 5, 356, 25
        item[69:74] = (8087, 300, 301, -1, 0)
        item[74:79] = (0, 1, 5, 0, 0)
        catalog.tables["item"] = table("Item-sparse.db2", [item])

        def effect(record, spell, effect_type, aura, reference, amount=0):
            row = [0] * 30
            row[0], row[27], row[2], row[4], row[13], row[6] = record, spell, effect_type, aura, reference, amount
            return row

        catalog.tables["spell-effects"] = table("SpellEffect.dbc", [
            effect(1, 8087, 54, 0, 263),
            effect(2, 8082, 6, 30, 356, 25),
            effect(3, 301, 54, 0, 264),
            effect(4, 302, 6, 30, 182, 25),
        ])
        first, second = [0] * 26, [0] * 26
        first[0], first[2], first[8] = 263, 3, 8082
        second[0], second[2], second[8] = 264, 3, 302
        catalog.tables["item-enchantment"] = table("SpellItemEnchantment.dbc", [first, second])

        profile = catalog.item_use_profile(6529)
        self.assertEqual(profile, {"spells": [8087, 301], "required_level": 5,
                                   "required_skill_id": 356, "required_skill_rank": 25})
        recipe, bonus = fish_tackle._lure(catalog, [8087], 5)
        self.assertEqual((recipe["id"], bonus), (263, 25))
        self.assertIsNone(fish_tackle._lure(catalog, [301], 5))

    def test_requirement_uses_effective_skill_from_current_equipment(self):
        use = {"required_level": 5, "required_skill_id": 356, "required_skill_rank": 50}
        capable = {356: {"rank": 30, "effective_rank": 55}}
        beginner = {356: {"rank": 30, "effective_rank": 30}}
        self.assertEqual(fish_tackle._requirements(capable, 10, {"broken": False}, use), "ready")
        self.assertEqual(fish_tackle._requirements(beginner, 10, {"broken": False}, use), "skill_too_low")
        self.assertEqual(fish_tackle._requirements(capable, 10, None, use), "pole_required")
        self.assertEqual(fish_tackle._requirements(capable, 10, {"broken": True}, use), "pole_broken")

    def test_skill_reads_the_loaded_character_fields(self):
        fields = fish_tackle.Fields(0, 0, 0, 0, 100, 62, 63)
        values = {100: 356, 228: 30, 356: 75, 420: 25}
        player = SimpleNamespace(me=lambda: SimpleNamespace(u32=lambda field: values.get(field, 0)))
        self.assertEqual(fish_tackle._skill(player, fields), {"rank": 30, "effective_rank": 55, "max_rank": 75})

    def test_cli_passes_the_stock_durability_fields(self):
        world = SimpleNamespace()
        with patch.object(fish_tackle, "execute") as dispatch:
            cli.run_verb(world, None, "fish-tackle")
        args = dispatch.call_args.args
        self.assertIs(args[0], world)
        self.assertEqual((args[2].durability, args[2].max_durability),
                         (cli.UF_ITEM_DURABILITY, cli.UF_ITEM_MAX_DURABILITY))
