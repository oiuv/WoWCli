import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay.pets import battle, battle_view


def final(index=3):
    bits = BitWriter()
    bits.bits(0b010, 3)
    bits.bits(2, 20)
    bits.bits(0x11, 7)
    bits.bits(0x34, 7)
    bits.bit(1)
    return (bits.flush() + struct.pack("<IHHBHI", 190, 1, 7, 0, 2, 190)
            + struct.pack("<IHHBHI", 24, 1, 0, index, 1, 150) + bytes(8))


def turn(number, cooldown=None):
    bits = BitWriter()
    bits.bits(0, 22)
    bits.bits(0b1000, 4)
    bits.bits(int(cooldown is not None), 20)
    payload = b""
    if cooldown is not None:
        bits.bit(0)
        payload = struct.pack("<HHIBB", cooldown, 0, 429, 0, 0)
    return struct.pack("<BBHII", 1, 0, 0, 0, number) + bits.flush() + payload


class PetBattleViewTests(unittest.TestCase):
    def setUp(self):
        self.game = game = battle.WildBattle()
        self.world = SimpleNamespace(wild_battle=game, emit=Mock(), send_packet=Mock(),
                                     client_catalog=SimpleNamespace(battle_pet_ability_names={429: "Claw"}))
        game.active = True
        game.round = 1
        game.wild_guid = 2**63 + 8
        game.fronts = [0, 3]
        game.pets = {
            0: dict(index=0, team=0, pet_id=2**54 + 5, level=1, species=44, quality=3, health=47,
                    max_health=145, xp=7, abilities=[dict(slot=0, id=429, cooldown=0, lockdown=0)]),
            3: dict(index=3, team=1, pet_id=0, level=1, species=378, quality=2, health=24,
                    max_health=150, xp=0, abilities=[]),
        }

    def observe(self, code, payload):
        self.game.receive(self.world, ByteReader, code, payload)

    def test_repeated_reads_and_input_restrictions(self):
        self.game.flags = 12
        self.game.trap = 4
        info = battle_view.snapshot(self.world)
        self.assertEqual(info, battle_view.snapshot(self.world))
        self.assertTrue(info["must_replace"] and info["swap_locked"])
        self.assertEqual(info["trap_status"], "health_too_high")
        self.assertEqual(info["pets"][0]["abilities"][0]["name"], "Claw")
        self.assertEqual(info["pets"][0]["pet_id"], str(2**54 + 5))
        self.assertIsNone(info["pets"][1]["pet_id"])
        self.world.send_packet.assert_not_called()

    def test_back_to_back_turns_keep_intermediate_cooldowns(self):
        self.observe(battle.ROUND_RESULT, turn(1, 2))
        self.observe(battle.ROUND_RESULT, turn(2))
        row = battle_view.snapshot(self.world)
        self.assertEqual(row["round"], 3)
        self.assertTrue(row["trap_ready"])
        self.assertEqual(row["pets"][0]["abilities"][0]["cooldown"], 2)
        self.observe(battle.ROUND_RESULT, turn(3, 0))
        self.assertEqual(battle_view.snapshot(self.world)["pets"][0]["abilities"][0]["cooldown"], 0)

    def test_late_final_result_keeps_post_level_health_and_xp(self):
        self.world.pump = lambda _: self.observe(battle.ROUND_RESULT, turn(1))
        self.game.move(self.world, ByteReader, BitWriter, "pet-battle-cast", ["429"])
        self.assertEqual(battle_view.snapshot(self.world)["status"], "active")
        self.observe(battle.FINAL_ROUND, final())
        row = battle_view.snapshot(self.world)
        self.assertEqual((row["status"], row["winner"], row["captured"]), ("finished", "player", 1))
        self.assertTrue(row["pets"][1]["captured"])
        pet = row["pets"][0]
        self.assertEqual((pet["level_before"], pet["level"], pet["health"], pet["xp"]), (1, 2, 190, 7))
        self.assertTrue(pet["participated"])
        self.assertFalse(self.game.active)
        self.observe(battle.FINISHED, b"")
        self.assertEqual(battle_view.snapshot(self.world), row)

    def test_interrupted_and_idle_have_no_winner(self):
        self.observe(battle.FINISHED, b"")
        self.assertEqual(battle_view.snapshot(self.world), {"status": "interrupted", "wild_guid": str(2**63 + 8)})
        self.world.wild_battle = battle.WildBattle()
        self.assertEqual(battle_view.snapshot(self.world), {"status": "idle"})

    def test_reject_truncated_duplicate_and_unrecognized_final_slots(self):
        for payload in (final()[:-1], final(0), final(4), final() + b"x"):
            with self.assertRaises((ValueError, IndexError, struct.error)):
                battle_view.settlement(self.game, ByteReader(payload))
        self.observe(battle.FINAL_ROUND, b"")
        self.assertEqual(battle_view.snapshot(self.world)["status"], "invalid")
        self.assertIsNone(self.game.winner)
        self.assertFalse(self.game.active)
