import struct
import unittest
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay.pets import battle_request
from wowcli.gameplay.pets.battle import (
    BATTLE_INPUT,
    FINAL_ROUND,
    MOVE_CAST,
    MOVE_CATCH,
    MOVE_SWAP_OR_PASS,
    REPLACE_FRONT,
    WildBattle,
    battle_input,
    decode_final,
    decode_round,
    wild_request,
)


class WildPetBattleTests(unittest.TestCase):
    def test_wild_request_coordinates_and_guid(self):
        body = wild_request(BitWriter(), 0x0012000000003400, (1, 2, 3), (5, 6, 7))
        expected = (1, 3.35, 2, 5, 7.35, 6, 5.35, 4, 3)
        for actual, value in zip(struct.unpack_from("<9f", body), expected):
            self.assertAlmostEqual(actual, value, places=5)
        self.assertEqual(body[36:40], bytes.fromhex("21001335"))
        self.assertAlmostEqual(struct.unpack_from("<f", body, 40)[0], 0.785398, places=6)
        self.assertEqual(body[44:], bytes(4))

    def test_location_has_distinct_team_coordinate_order_and_optional_fields(self):
        positions = struct.pack("<9f", 1, 2, 5, 4, 6, 8, 7, 9, 3)
        for flags, extra, facing, result in (
                (0xC0, b"", None, None), (0x80, struct.pack("<I", 4), None, 4),
                (0x40, struct.pack("<f", -1.5), -1.5, None),
                (0, struct.pack("<If", 8, .25), .25, 8)):
            self.assertEqual(battle_request.location(positions + bytes([flags]) + extra, 571),
                             {"status": "reported", "map": 571, "origin": [1, 2, 3],
                              "player": [4, 5, 6], "wild": [7, 8, 9],
                              "facing": facing, "location_result": result})

    def test_missing_or_bad_location_remains_separate_from_the_round(self):
        self.assertIsNone(battle_request.location(None, 0))
        for body in (bytes(36), bytes(37), bytes(41), bytes(36) + b"\xc0" + bytes(4),
                     struct.pack("<f", float("nan")) + bytes(32) + b"\xc0"):
            self.assertEqual(battle_request.location(body, 0), {"status": "invalid"})

    def test_cast_catch_and_swap_inputs(self):
        self.assertEqual(
            battle_input(BitWriter(), MOVE_CAST, 2, ability=429),
            bytes.fromhex("680102000000ad010000"),
        )
        self.assertEqual(
            battle_input(BitWriter(), MOVE_CATCH, 3), bytes.fromhex("e80303000000"),
        )
        self.assertEqual(
            battle_input(BitWriter(), MOVE_SWAP_OR_PASS, 4, front=1),
            bytes.fromhex("a8020400000001"),
        )

    def test_pass_resends_the_current_pet_including_zero(self):
        for index in range(3):
            session = WildBattle()
            session.active = True
            session.round = 4
            session.fronts = [index, 3]
            session.pets[index] = {"team": 0, "health": 50, "pet_id": 7, "level": 1, "xp": 0,
                                   "species": 40, "quality": 2, "index": index}
            world = Mock()
            bits = BitWriter()
            bits.bits(0b010, 3)
            bits.bits(1, 20)
            bits.bits(0x11, 7)
            bits.bit(1)
            final = bits.flush() + struct.pack("<IHHBHIII", 50, 1, 20, index, 1, 120, 0, 0)
            world.pump.side_effect = lambda _: session.receive(world, ByteReader, FINAL_ROUND, final)
            session.move(world, ByteReader, BitWriter, "pet-battle-pass", [])
            world.send_packet.assert_called_once_with(BATTLE_INPUT, bytes.fromhex("a80204000000") + bytes([index]))

    def test_pass_never_substitutes_for_forced_replacement(self):
        session = WildBattle()
        session.active = True
        session.fronts = [0, 3]
        session.pets[0] = {"team": 0, "health": 0}
        world = Mock()
        for flags in (REPLACE_FRONT, 0):
            session.flags = flags
            with self.assertRaises(ValueError):
                session.move(world, ByteReader, BitWriter, "pet-battle-pass", [])
        world.send_packet.assert_not_called()

    def test_swap_or_pass_requires_a_valid_slot(self):
        for front in (None, -1, 3):
            with self.assertRaises(ValueError):
                battle_input(BitWriter(), MOVE_SWAP_OR_PASS, 1, front=front)

    def test_round_health_and_trap_state(self):
        bits = BitWriter()
        bits.bits(1, 22)  # One effect
        bits.bits(0b10, 2)  # No ability effect ID, effect kind present
        bits.bits(1, 25)  # One target
        bits.bit(1)  # No auxiliary field
        bits.bits(3, 3)  # Health effect
        bits.bits(0, 2)  # Target and health fields present
        bits.bits(0b1111, 4)  # No source, turn, depth, or effect flags
        bits.bit(0)  # Round result present
        bits.bits(0, 23)  # Reserved fields and zero cooldown updates
        body = struct.pack("<BBHBBHI", 1, 0, 0, 0, 0, 0, 6)
        body += bits.flush() + struct.pack("<BIBB", 3, 34, 11, 1)
        self.assertEqual(decode_round(ByteReader(body)), (6, 1, 0, {3: 34}, [], []))

    def test_final_player_win_and_capture(self):
        bits = BitWriter()
        bits.bits(0b010, 3)  # Player won
        bits.bits(2, 20)
        bits.bits(0, 7)  # Player pet
        bits.bits(0x24, 7)  # Wild pet was caged and captured
        self.assertEqual(decode_final(ByteReader(bits.flush())), ("player", 1))


class SingleHitEstimateTests(unittest.TestCase):
    def test_normal_and_critical_hits_have_different_capture_outcomes(self):
        from types import SimpleNamespace

        from wowcli.gameplay.pets import damage

        catalog = SimpleNamespace(battle_pet_single_hits={321: {
            "points": 30, "accuracy_pct": 95, "nonlethal": False}})
        caster = {"family": 2, "power": 20, "level": 4, "health": 100, "max_health": 100, "modifiers": {},
                  "hit_states": {"accuracy_pct": 10, "dodge_pct": 0, "targetable": True}}
        target = {"family": 4, "slot": 4, "level": 6, "health": 70, "max_health": 100, "modifiers": {},
                  "hit_states": {"accuracy_pct": 0, "dodge_pct": 20, "targetable": True}}
        move = {"id": 321, "damage_vs_front": {"multiplier": 1.0}}
        result = damage.estimate(catalog, caster, target, move, {"threshold": 35})
        self.assertEqual((result["base_accuracy_pct"], result["level_penalty_pct"], result["hit_chance_pct"]),
                         (95, 4, 81))
        self.assertEqual(result["normal_hit"], {
            "damage": {"min": 60, "max": 61}, "remaining_health": {"min": 9, "max": 10},
            "can_defeat": False, "all_outcomes_in_trap_health": True,
        })
        self.assertEqual(result["critical_hit"], {
            "damage": {"min": 70, "max": 70}, "remaining_health": {"min": 0, "max": 0},
            "can_defeat": True, "all_outcomes_in_trap_health": False,
        })
        catalog.battle_pet_single_hits[321]["nonlethal"] = True
        result = damage.estimate(catalog, caster, target, move, {"threshold": 35})
        self.assertEqual(result["critical_hit"]["remaining_health"], {"min": 1, "max": 1})
        self.assertTrue(result["critical_hit"]["all_outcomes_in_trap_health"])
        target["hit_states"]["targetable"] = False
        self.assertEqual(damage.estimate(catalog, caster, target, move, None)["hit_chance_pct"], 0)
        move["id"] = 999
        self.assertIsNone(damage.estimate(catalog, caster, target, move, {"threshold": 35}))

    def test_round_state_tracks_accuracy_dodge_and_untargetable_until_cleared(self):
        from wowcli.gameplay.pets import battle_effects

        pets = {0: {}}

        def state(state_id, value):
            battle_effects.apply(pets, {"type": "state", "targets": [
                {"slot": 1, "state_id": state_id, "value": value},
            ]})

        state(41, 50)
        state(73, 100)
        state(29, 1)
        self.assertEqual(battle_effects.snapshot(pets[0], {})["hit_states"],
                         {"accuracy_pct": 50, "dodge_pct": 100, "targetable": False})
        for state_id in (41, 73, 29):
            state(state_id, 0)
        self.assertEqual(battle_effects.snapshot(pets[0], {})["hit_states"],
                         {"accuracy_pct": 0, "dodge_pct": 0, "targetable": True})

    def test_reported_power_bounds_include_integer_modifier_rounding(self):
        from wowcli.gameplay.pets import damage

        for dealt in (0, 25, -50, -15):
            with self.subTest(dealt=dealt):
                matching = [raw_power for raw_power in range(5001)
                            if damage._add_percent(raw_power, dealt) // 100 == 20]
                self.assertEqual(damage._power_bounds(20, dealt), (min(matching), max(matching)))
