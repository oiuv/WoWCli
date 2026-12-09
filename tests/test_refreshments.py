import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import run_verb
from wowcli.client_data import ClientCatalog, ClientTable


def make_table(fields, rows, strings=b""):
    header = struct.pack("<4s4I", b"WDBC", len(rows), fields, fields * 4, len(strings))
    records = b""
    for columns in rows:
        values = [0] * fields
        for column, value in columns.items():
            values[column] = value
        records += struct.pack(f"<{fields}I", *values)
    return ClientTable(header + records + strings), "fixture"


class RefreshmentDataTests(unittest.TestCase):
    def test_combined_food_follows_on_use_spell_triggers_to_seated_recovery(self):
        catalog = ClientCatalog()
        catalog.tables = {
            "item-base": make_table(8, [{0: 100, 2: 5}, {0: 101, 2: 1}, {0: 102, 2: 5}]),
            "item": make_table(134, [{0: 100, 14: 87, 69: 900, 100: 1},
                                     {0: 101, 69: 903, 100: 1}, {0: 102, 69: 901, 74: 1, 100: 1}],
                               b"\0Rice Pudding\0"),
            "spell": make_table(25, [{0: 900}, {0: 901, 17: 10}, {0: 902, 17: 10}, {0: 903}]),
            "spell-interrupts": make_table(8, [{0: 10, 3: 0x40000}]),
            "spell-effects": make_table(30, [
                {0: 1, 2: 64, 23: 901, 27: 900}, {0: 2, 2: 64, 23: 902, 27: 900},
                {0: 3, 2: 6, 4: 84, 27: 901}, {0: 4, 2: 6, 4: 85, 27: 902},
                {0: 5, 2: 6, 4: 84, 27: 903}, {0: 6, 1: 1, 2: 6, 4: 84, 27: 902},
            ]),
        }
        self.assertEqual(catalog.refreshments([100, 101, 102]), {
            100: {"name": "Rice Pudding", "required_level": 87, "recovery_spells": {"health": [901], "mana": [902]}},
        })


class RefreshmentCommandsTests(unittest.TestCase):
    def setUp(self):
        self.bags = [(255, 26, 54, 117, 2), (255, 27, 55, 117, 1),
                     (255, 28, 56, 159, 1), (255, 29, 57, 86069, 1)]
        self.records = {
            117: {"name": "Tough Jerky", "required_level": 1, "recovery_spells": {"health": [433]}},
            159: {"name": "Refreshing Spring Water", "required_level": 1, "recovery_spells": {"mana": [430]}},
            86069: {"name": "Rice Pudding", "required_level": 87,
                    "recovery_spells": {"health": [104934], "mana": [104269]}},
        }
        self.world = SimpleNamespace(
            char_guid=123, emit=Mock(), client_catalog=SimpleNamespace(refreshments=lambda _: self.records),
            play=SimpleNamespace(inventory=lambda: self.bags, combat=SimpleNamespace(auras={}),
                                 me=lambda: SimpleNamespace(u32=lambda _: 5), _wait=lambda predicate, _: predicate()),
        )

    def result(self, event):
        invocation = self.world.emit.call_args
        self.assertEqual(invocation.args, (event,))
        return json.loads(invocation.kwargs["data"])

    def test_lists_carried_amount_and_does_not_guess_between_usable_foods(self):
        run_verb(self.world, None, "refreshments drink", strict=True)
        self.assertEqual([(row["entry"], row["meets_level"]) for row in self.result("refreshments")["items"]],
                         [(159, True), (86069, False)])
        with patch("wowcli.gameplay.refreshments.item_use.confirm") as use:
            run_verb(self.world, None, "eat Rice Pudding", strict=True)
            self.assertEqual(self.result("refreshment_result")["status"], "level_required")
            self.records[86069]["required_level"] = 5
            run_verb(self.world, None, "eat", strict=True)
            selected = self.result("refreshment_result")
            self.assertEqual(selected["status"], "selection_required")
            self.assertEqual([(row["entry"], row["count"]) for row in selected["choices"]], [(117, 3), (86069, 1)])
            use.assert_not_called()

    def test_distinguishes_item_cast_from_a_new_recovery_aura(self):
        self.world.play.combat.auras[123] = {4: (20.0, {"spell_id": 433})}
        used = {"status": "executed", "consumed": 1}
        with patch("wowcli.gameplay.refreshments.item_use.confirm", return_value=used) as use:
            run_verb(self.world, None, 'eat "Tough Jerky"', strict=True)
            use.assert_called_once_with(self.world, 255, 26, 54, 117, timeout=15.0)
            self.assertEqual(self.result("refreshment_result")["status"], "executed")

        def confirm(*args, **kwargs):
            self.world.play.combat.auras[123][4] = (25.0, {"spell_id": 433})
            return used

        with patch("wowcli.gameplay.refreshments.item_use.confirm", side_effect=confirm):
            run_verb(self.world, None, "eat 117", strict=True)
        result = self.result("refreshment_result")
        self.assertEqual(result["status"], "recovery_started")
        self.assertEqual(result["recovery_auras"], [{"slot": 4, "spell_id": 433, "resource": "health"}])
        self.assertEqual(result["item_use"]["consumed"], 1)
