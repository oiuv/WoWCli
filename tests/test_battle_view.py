import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay.pets import battle, battle_moves, battle_view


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
                                     client_catalog=SimpleNamespace(battle_pet_ability_names={429: "Claw"},
                                                                    battle_pet_effect_abilities={710: 429},
                                                                    battle_pet_skill_types={429: (7, 0)},
                                                                    battle_pet_species_families={44: 7, 378: 4},
                                                                    battle_pet_effect_properties={429: {24}},
                                                                    battle_pet_damage_modifiers={(4, 7): 1.5}))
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

    def test_trap_chance_tracks_only_failed_throws_at_this_opponent(self):
        self.world.client_catalog.battle_pet_trap_parameters = {427: (20, 20)}
        self.game.trap_ability = 427

        def chance():
            return battle_view.snapshot(self.world)["trap_chance"]

        self.assertIsNone(chance())
        self.game.trap = 1
        self.assertEqual(chance(), {"slot": 4, "base_pct": 20, "failed_attempts": 0,
                                    "increase_per_failure_pct": 20, "estimated_pct": 20})
        self.game.pets[4] = dict(self.game.pets[3], index=4)
        self.game.log.record(self.world, self.game, 1, [(5, 0, 698, 0, [(0, 3, [0])])])
        self.assertEqual(chance()["estimated_pct"], 40)
        self.game.fronts[1] = 4
        self.assertEqual(chance()["estimated_pct"], 20)
        self.game.fronts[1] = 3
        for i in range(2, 7):
            self.game.log.record(self.world, self.game, i, [(5, 0, 698, 0, [(0, 3, [0])])])
        self.assertEqual(chance()["estimated_pct"], 100)
        self.game.log.record(self.world, self.game, 7, [(5, 0, 698, 2, [(0, 3, [1])])])
        self.assertEqual(chance()["failed_attempts"], 6)
        self.game.trap_ability = 77
        self.assertIsNone(chance())
        self.world.send_packet.assert_not_called()

    def test_forfeit_estimates_and_trap_ability_are_separate_from_trap_readiness(self):
        self.assertIsNone(battle_view.snapshot(self.world)["forfeit"])
        self.game.pets[1] = dict(self.game.pets[0], index=1, health=9, pet_id=17)
        self.game.forfeit_penalty, self.game.trap_ability, self.game.trap = 10, 427, 4
        self.world.client_catalog.battle_pet_ability_names[427] = "Trap"
        snap = battle_view.snapshot(self.world)
        self.assertEqual(snap["trap_ability"], {"ability_id": 427, "name": "Trap"})
        self.assertFalse(snap["trap_ready"])
        self.assertEqual(snap["forfeit"], {"penalty_pct": 10, "pets": [
            {"slot": 1, "pet_id": str(2**54 + 5), "health": 47, "estimated_loss": 4, "estimated_health": 43},
            {"slot": 2, "pet_id": "17", "health": 9, "estimated_loss": 0, "estimated_health": 9}]})
        self.game.forfeit_penalty = 110
        self.assertIsNone(battle_view.snapshot(self.world)["forfeit"])
        self.world.send_packet.assert_not_called()

    def test_initiative_uses_living_front_pets_and_observed_speed(self):
        def order():
            return battle_view.snapshot(self.world)["initiative"]

        self.assertEqual(order()["status"], "unknown")
        self.game.pets[0]["speed"], self.game.pets[3]["speed"] = 33, 22
        self.assertEqual(order(), {"status": "speed", "first": "player", "player_speed": 33, "wild_speed": 22})
        self.game.log.record(self.world, self.game, 1, [(8, None, None, 0, [(0, 3, [38])])])
        self.assertEqual(order()["first"], "wild")
        self.game.pets[1] = dict(self.game.pets[0], index=1, speed=38)
        self.game.fronts[0] = 1
        self.assertEqual((order()["first"], order()["status"]), (None, "tie"))
        self.game.pets[1].update(speed=50, health=0)
        self.assertEqual((order()["first"], order()["status"]), (None, "replacement"))
        self.game.pets[1]["health"] = 50
        self.game.flags = battle.REPLACE_FRONT
        self.assertEqual(order()["status"], "replacement")
        self.world.send_packet.assert_not_called()

    def test_observed_auras_across_rounds_and_remaining_duration(self):
        log = self.game.log
        self.world.client_catalog.battle_pet_ability_names[537] = "Attack Reduction"
        log.record(self.world, self.game, 1, [
            (1, 0, 710, 0, [(7, 3, [1, 0xffffffff, 0, 537])]),
            (6, 0, None, 0, [(1, 3, [23, 0xffffffce])]),
            (3, 0, None, 0, [(7, 3, [1, 0xffffffff, 1, 537])]),
            (1, 3, 712, 0, [(7, 0, [1, 3, 0, 161])]),
            (6, 3, None, 0, [(1, 0, [25, 75])])])
        own, wild = battle_view.snapshot(self.world)["pets"]
        self.assertEqual(wild["auras"], [{"aura_id": 1, "ability_id": 537, "name": "Attack Reduction",
                                         "source_slot": 1, "turns_remaining": -1, "current_turn": 1}])
        self.assertEqual(wild["modifiers"], {"damage_dealt_pct": -50})
        self.assertEqual(own["modifiers"], {"speed_pct": 75})
        self.assertIsNone(own["auras"][0]["name"])
        log.record(self.world, self.game, 2, [
            (3, 3, None, 0, [(7, 0, [1, 2, 2, 161])]),
            (2, 0, None, 0, [(7, 3, [1, 0, 0, 537])]),
            (6, 0, None, 0, [(1, 3, [23, 0])])])
        current, opponent = battle_view.snapshot(self.world)["pets"]
        self.assertEqual(current["auras"][0]["turns_remaining"], 2)
        self.assertEqual((opponent["auras"], opponent["modifiers"]), ([], {}))
        self.assertEqual(wild["modifiers"]["damage_dealt_pct"], -50)
        self.assertEqual(own["auras"][0]["turns_remaining"], 3)

    def test_aura_reapplication_and_failed_attempt_do_not_mix_instances(self):
        log = self.game.log
        log.record(self.world, self.game, 1, [
            (1, 3, 713, 0, [(7, 3, [1, 3, 0, 161])]),
            (1, 3, 713, 0, [(7, 3, [2, 3, 0, 161])]),
            (2, 3, None, 0, [(7, 3, [1, 0, 0, 161])]),
            (1, 0, 710, 2, [(7, 3, [3, 3, 0, 537])])])
        for number in range(2, 24):
            log.record(self.world, self.game, number, [])
        aura, = battle_view.snapshot(self.world)["pets"][1]["auras"]
        self.assertEqual((aura["aura_id"], aura["ability_id"], aura["source_slot"]), (2, 161, 4))
        self.assertEqual(log.rounds[0]["round"], 4)
        self.world.send_packet.assert_not_called()

    def test_trap_threshold_and_nonlethal_damage_follow_the_wild_front(self):
        self.game.trap = 4
        self.game.pets[3].update(health=95, max_health=215, quality=3)
        first = battle_view.snapshot(self.world)
        self.assertEqual(first["trap_health"], {"slot": 4, "threshold": 75, "damage_needed": 20,
                                                "max_nonlethal_damage": 94})
        self.assertEqual(first["pets"][1]["quality_name"], "rare")
        self.game.pets[3]["health"] = 75
        row = battle_view.snapshot(self.world)
        self.assertEqual(row["trap_health"]["damage_needed"], 0)
        self.assertFalse(row["trap_ready"])
        self.assertNotIn("pet-battle-catch", row["commands"])
        self.game.trap = 1
        self.game.pets[4] = dict(self.game.pets[3], index=4, health=1, max_health=154)
        self.game.fronts[1] = 4
        row = battle_view.snapshot(self.world)
        self.assertEqual(row["trap_health"], {"slot": 5, "threshold": 53, "damage_needed": 0,
                                             "max_nonlethal_damage": 0})
        self.assertIn("pet-battle-catch", row["commands"])

    def test_capture_limits_and_unknown_quality(self):
        self.game.pets[3]["quality"] = 77
        for status in (0, 3, 5, 6, 7, 8, 999):
            self.game.trap = status
            row = battle_view.snapshot(self.world)
            self.assertIsNone(row["trap_health"])
            self.assertIsNone(row["pets"][1]["quality_name"])
            self.assertNotIn("pet-battle-catch", row["commands"])
        self.game.trap = 4
        self.game.pets[3]["health"] = 0
        self.assertIsNone(battle_view.snapshot(self.world)["trap_health"])

    def test_repeated_reads_and_input_restrictions(self):
        self.game.flags = 12
        self.game.trap = 4
        info = battle_view.snapshot(self.world)
        self.assertEqual(info, battle_view.snapshot(self.world))
        self.assertTrue(info["must_replace"] and info["swap_locked"])
        self.assertEqual(info["trap_status"], "health_too_high")
        self.assertEqual(info["pets"][0]["abilities"][0]["name"], "Claw")
        self.assertEqual(info["pets"][0]["abilities"][0]["damage_vs_front"],
                         {"slot": 4, "matchup": "strong", "multiplier": 1.5})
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

    def test_name_matches_only_one_ability_on_current_front(self):
        self.world.client_catalog.battle_pet_ability_names = {429: "Quick Strike", 2: "Other"}
        self.assertEqual(battle_moves.select(self.game, self.world, "pet-battle-cast", ["quick", "STRIKE"]),
                         (429, None))
        for label in ("Quick", "Other", "222"):
            with self.assertRaises(ValueError):
                self.game.move(self.world, ByteReader, BitWriter, "pet-battle-cast", [label])
        self.world.send_packet.assert_not_called()

    def test_cast_by_id_without_local_names(self):
        self.world.client_catalog.battle_pet_ability_names = {}
        self.assertEqual(battle_moves.select(self.game, self.world, "pet-battle-cast", ["429"]), (429, None))
        with self.assertRaisesRegex(ValueError, "exact ability name"):
            battle_moves.select(self.game, self.world, "pet-battle-cast", ["Claw"])

    def test_legal_commands_follow_cooldowns_and_trap(self):
        self.assertEqual(battle_view.snapshot(self.world)["commands"],
                         ["pet-battle-cast 429", "pet-battle-pass", "pet-battle-forfeit"])
        self.observe(battle.ROUND_RESULT, turn(1, 2))
        self.assertEqual(battle_view.snapshot(self.world)["commands"],
                         ["pet-battle-catch", "pet-battle-pass", "pet-battle-forfeit"])
        with self.assertRaisesRegex(ValueError, "cooldown=2"):
            self.game.move(self.world, ByteReader, BitWriter, "pet-battle-cast", ["Claw"])
        self.world.send_packet.assert_not_called()
        self.observe(battle.ROUND_RESULT, turn(2, 0))
        self.assertIn("pet-battle-cast 429", battle_view.snapshot(self.world)["commands"])
        self.game.pets[0]["abilities"][0]["lockdown"] = 1
        self.assertNotIn("pet-battle-cast 429", battle_view.snapshot(self.world)["commands"])

    def test_swap_locks_and_mandatory_replacement(self):
        self.game.pets[1] = dict(self.game.pets[0], index=1, pet_id=300)
        self.game.pets[2] = dict(self.game.pets[0], index=2, pet_id=301, health=0)
        initial = battle_view.snapshot(self.world)["commands"]
        self.assertIn("pet-battle-swap 2", initial)
        self.assertNotIn("pet-battle-swap 3", initial)
        self.game.flags = 4
        with self.assertRaisesRegex(ValueError, "locked"):
            self.game.move(self.world, ByteReader, BitWriter, "pet-battle-swap", ["2"])
        self.game.flags = 12
        self.game.pets[0]["health"] = 0
        self.assertEqual(battle_view.snapshot(self.world)["commands"], ["pet-battle-swap 2", "pet-battle-forfeit"])
        self.world.send_packet.assert_not_called()

    def test_automatic_turn_waits_for_server(self):
        self.game.flags = 7
        self.assertFalse(battle_view.snapshot(self.world)["commands"])
        with self.assertRaisesRegex(ValueError, "multi-turn"):
            self.game.move(self.world, ByteReader, BitWriter, "pet-battle-pass", [])
        self.world.send_packet.assert_not_called()

    def test_reported_location_survives_settlement(self):
        self.game.location = {"status": "reported", "map": 0, "origin": [1, 2, 3]}
        self.assertEqual(battle_view.snapshot(self.world)["location"], self.game.location)
        self.observe(battle.FINAL_ROUND, final())
        result = battle_view.snapshot(self.world)
        self.assertEqual(result["status"], "finished")
        self.assertEqual(result["location"], self.game.location)

    def test_late_final_result_keeps_post_level_health_and_xp(self):
        self.world.pump = lambda _: self.observe(battle.ROUND_RESULT, turn(1))
        self.game.move(self.world, ByteReader, BitWriter, "pet-battle-cast", ["429"])
        self.assertEqual(battle_view.snapshot(self.world)["status"], "active")
        self.observe(battle.FINAL_ROUND, final())
        row = battle_view.snapshot(self.world)
        self.assertEqual((row["status"], row["winner"], row["captured"]), ("finished", "player", 1))
        self.assertTrue(row["pets"][1]["captured"])
        self.assertEqual(row["capture"]["status"], "unconfirmed")
        self.assertEqual(row["pets"][1]["quality_name"], "uncommon")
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

    def test_capture_keeps_wild_quality_and_reports_new_journal_id(self):
        self.game.pets[3]["quality"] = 0
        notice = dict(kind="updated", notification=True, pet_id="77", level=1,
                      species=378, quality=3, quality_name="rare")
        self.game.observe_journal(dict(notice, pet_id="78", notification=False))
        self.game.observe_journal(dict(notice, pet_id="79", species=45))
        self.game.observe_journal(dict(notice, pet_id=str(2**54 + 5)))
        self.game.observe_journal(notice)
        self.game.observe_journal(notice)
        self.observe(battle.FINAL_ROUND, final())
        row = battle_view.snapshot(self.world)
        self.assertEqual(row["pets"][1]["quality"], 0)
        self.assertEqual(row["capture"], {"status": "reported", "pet_id": "77", "species": 378,
                         "level": 1, "quality": 3, "quality_name": "rare", "wild_level": 1,
                         "wild_quality": 0, "wild_quality_name": "poor", "quality_changed": True})

    def test_multiple_matching_additions_cannot_identify_a_capture(self):
        for guid in ("80", "81"):
            self.game.observe_journal(dict(kind="updated", notification=True, pet_id=guid, species=378))
        self.observe(battle.FINAL_ROUND, final())
        receipt = self.game.result["capture"]
        self.assertEqual(receipt["status"], "unconfirmed")
        self.assertNotIn("pet_id", receipt)

    def test_reject_truncated_duplicate_and_unrecognized_final_slots(self):
        for payload in (final()[:-1], final(0), final(4), final() + b"x"):
            with self.assertRaises((ValueError, IndexError, struct.error)):
                battle_view.settlement(self.game, ByteReader(payload))
        self.observe(battle.FINAL_ROUND, b"")
        self.assertEqual(battle_view.snapshot(self.world)["status"], "invalid")
        self.assertIsNone(self.game.winner)
        self.assertFalse(self.game.active)
