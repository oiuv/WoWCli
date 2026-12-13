import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.client_data import ClientCatalog
from wowcli.gameplay.pets import battle


def one_effect(kind, masks, values, effect=0):
    bits = BitWriter()
    bits.bits(1, 22)
    bits.bit(0)  # ability effect ID present
    bits.bit(not effect)
    bits.bits(1, 25)
    bits.bit(1)
    bits.bits(kind, 3)
    for mask in masks:
        bits.bit(mask)
    bits.bit(0)  # target present
    if kind == 3:
        bits.bit(0)
    bits.bits(0b0110, 4)  # source and flags
    bits.bits(0b1000, 4)
    bits.bits(0, 20)
    packet = struct.pack("<BBHII", 4, 0, 0, 0, 1) + bits.flush() + struct.pack("<HIB", 0x1400, 710, 3)
    packet += b"".join(struct.pack("<I", v) for v in values)
    if effect:
        packet += bytes([effect])
    return packet + bytes([0])


class RoundHistory(unittest.TestCase):
    def setUp(self):
        catalog = ClientCatalog()
        catalog.tables["pet-ability-effect"] = (SimpleNamespace(fields=12, records={710: 648, 711: 0},
                                                              number=lambda row, i: row), "test")
        catalog.tables["pet-ability-turn"] = (SimpleNamespace(fields=6, records={648: 429},
                                                            number=lambda row, i: row), "test")
        catalog.battle_pet_ability_names = {429: "Claw"}
        self.world = SimpleNamespace(client_catalog=catalog, emit=Mock())
        self.game = game = battle.WildBattle()
        game.active = True
        game.fronts = [0, 3]
        game.wild_guid = 2**62
        game.pets = {i: dict(index=i, team=i // 3, health=120, max_health=150, species=44, quality=2)
                     for i in (0, 3)}

    def latest(self):
        return self.game.log.recent(self.game, ["1"])["rounds"][0]["effects"]

    def test_health_change_with_ability_and_family_advantage(self):
        self.game.receive(self.world, ByteReader, battle.ROUND_RESULT, one_effect(3, [], [45]))
        self.assertIsNone(self.game.error)
        row, = self.latest()
        self.assertEqual((row["source_slot"], row["ability_id"], row["ability"]), (1, 429, "Claw"))
        self.assertEqual(row["tags"], ["strong", "hit"])
        self.assertEqual(row["targets"], [{"slot": 4, "health_before": 120, "health_change": -75, "health": 45, "outcome": "damage"}])
        self.assertEqual(self.game.pets[3]["health"], 45)

    def test_zero_state_and_aura_optional_fields_follow_payload_order(self):
        self.game.receive(self.world, ByteReader, battle.ROUND_RESULT, one_effect(1, [1, 0], [94], 6))
        self.assertEqual(self.latest()[0]["targets"][0], {"slot": 4, "state_id": 94, "value": 0})
        packet = one_effect(7, [0, 0, 0, 1], [3, 0xFFFFFFFF, 537], 1)
        self.game.receive(self.world, ByteReader, battle.ROUND_RESULT, packet)
        self.assertEqual(self.latest()[0]["targets"][0], {"slot": 4, "aura_id": 3, "turns_remaining": -1,
                                                        "current_turn": 0, "aura_ability_id": 537})

    def test_sequential_health_deltas_and_successful_trap(self):
        self.game.log.record(self.world, self.game, 1, [
            (0, 0, 710, 0, [(3, 3, [90])]), (0, 0, 710, 0, [(3, 3, [60])]),
            (5, 0, 712, 2, [(0, 3, [1])]), (8, 3, None, 0, [(0, 3, [39])])])
        a, b, trap, speed = self.latest()
        self.assertEqual([v["targets"][0]["health_change"] for v in (a, b)], [-30, -30])
        self.assertTrue(trap["targets"][0]["caught"])
        self.assertNotIn("miss", trap["tags"])
        self.assertIsNone(trap["ability_id"])
        self.assertEqual(speed["type"], "speed")
        self.assertEqual(self.game.pets[3]["speed"], 39)

    def test_missing_effect_tables_do_not_hide_wire_values(self):
        self.world.client_catalog = ClientCatalog()
        self.world.client_catalog._table = Mock(side_effect=FileNotFoundError)
        self.game.log.record(self.world, self.game, 1, [(0, 0, 710, 2, [(3, 3, [120])])])
        row, = self.latest()
        self.assertEqual((row["effect_id"], row["ability"], row["tags"]), (710, None, ["miss"]))

    def test_no_false_hit_or_critical_when_the_server_also_reports_a_miss(self):
        self.game.pets[3]["health"] = 202
        self.game.log.record(self.world, self.game, 1, [
            (0, 0, 710, 5126, [(3, 3, [202])]),
            (0, 0, 710, 5120, [(3, 3, [110])]),
            (0, 3, 777, 0, [(3, 3, [160])])])
        miss, hit, heal = self.latest()
        self.assertEqual(miss["flags"], 5126)
        self.assertEqual(miss["tags"], ["miss", "strong"])
        self.assertEqual(miss["targets"][0]["outcome"], "miss")
        self.assertEqual(hit["tags"], ["strong", "hit"])
        self.assertEqual(hit["targets"][0]["outcome"], "damage")
        self.assertEqual(hit["targets"][0]["health_change"], -92)
        self.assertEqual(heal["targets"][0]["outcome"], "healing")

    def test_no_health_change_is_not_enough_to_infer_a_miss(self):
        self.game.log.record(self.world, self.game, 1, [
            (0, 0, 710, 0, [(3, 3, [120])]),
            (0, 0, 710, 4096 | 16, [(3, 3, [120])])])
        same, dodged = self.latest()
        self.assertEqual(same["targets"][0]["outcome"], "unchanged")
        self.assertEqual(dodged["targets"][0]["outcome"], "dodge")
        self.assertEqual(dodged["tags"], ["dodge"])

    def test_history_bound_and_read_order(self):
        for i in range(1, 25):
            self.game.log.record(self.world, self.game, i, [])
        result = self.game.log.recent(self.game, [])
        self.assertEqual(result["retained"], 20)
        self.assertEqual([t["round"] for t in result["rounds"]], [22, 23, 24])
        for invalid in [["0"], ["21"], ["1", "2"]]:
            with self.assertRaises(ValueError):
                self.game.log.recent(self.game, invalid)
