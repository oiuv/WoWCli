import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay import character_stats
from wowcli.cli import TrackedObject, UF_OBJECT_END, UF_UNIT_END, UF_UNIT_LEVEL, run_verb


def _encoded_float(value):
    return struct.unpack("<I", struct.pack("<f", value))[0]


def _world():
    unit = TrackedObject(42, 4)
    unit.fields[UF_UNIT_LEVEL] = 8
    unit.fields.update({
        UF_OBJECT_END + 0x052: 30,
        UF_OBJECT_END + 0x057: 3,
        UF_OBJECT_END + 0x05C: 0xFFFFFFFE,
        UF_OBJECT_END + 0x061: 203,
        UF_OBJECT_END + 0x067: 4,
        UF_OBJECT_END + 0x038: 2200,
        UF_OBJECT_END + 0x040: _encoded_float(7.5),
        UF_OBJECT_END + 0x041: _encoded_float(18.5),
        UF_OBJECT_END + 0x049: _encoded_float(0.875),
        UF_OBJECT_END + 0x079: 30,
        UF_OBJECT_END + 0x07C: _encoded_float(0.25),
        UF_OBJECT_END + 0x07D: 0xFFFFFFF9,
        UF_UNIT_END + 0x5A9: _encoded_float(5.5),
        UF_UNIT_END + 0x5AC: _encoded_float(8.5),
        UF_UNIT_END + 0x5B1: _encoded_float(9.5),
        UF_UNIT_END + 0x5B8: _encoded_float(6.5),
        UF_UNIT_END + 0x68A: 20,
        UF_UNIT_END + 0x699: 21,
        UF_UNIT_END + 0x6C4 + 25: 40,
    })
    return SimpleNamespace(play=SimpleNamespace(me=lambda: unit),
                           char_name="Tester", char_guid=42, char_class=7, char_race=2, emit=Mock())


def _stats(world):
    run_verb(world, None, "character-stats", strict=True)
    return json.loads(world.emit.call_args.kwargs["data"])


class CharacterStatsTests(unittest.TestCase):
    def test_inebriation_uses_second_byte_separately_from_aura_modifier(self):
        world = _world()
        fields = world.play.me().fields
        fields[UF_UNIT_END + 0x320] = 60
        for percent, label in [(0, "sober"), (1, "tipsy"), (49, "tipsy"), (50, "drunk"),
                               (89, "drunk"), (90, "smashed"), (100, "smashed")]:
            fields[UF_UNIT_END + 0x008] = 0xA50001 | (percent << 8)
            self.assertEqual(_stats(world)["inebriation"],
                             {"percent": percent, "state": label, "aura_modifier": 60, "last_change": None})

    def test_inebriation_change_ignores_other_players(self):
        w = _world()
        w.char_guid = 0x0807060504030201
        packet = bytes.fromhex("ff 05") + struct.pack("<II", 2594, 1) + bytes.fromhex("04 06 09 00 02 07 03")
        character_stats.observe_inebriation(w, cli.ByteReader(packet))
        w.emit.assert_called_once()
        notice = {"item_id": 2594, "state": "tipsy"}
        self.assertEqual(w.last_inebriation, notice)
        character_stats.observe_inebriation(w, cli.ByteReader(b"\x80" + bytes(9)))
        self.assertEqual(_stats(w)["inebriation"]["last_change"], notice)
        with self.assertRaises(ValueError):
            character_stats.observe_inebriation(w, cli.ByteReader(packet + bytes(1)))
        with self.assertRaises(ValueError):
            character_stats.observe_inebriation(w, cli.ByteReader(b"\x80" + struct.pack("<IIB", 0, 4, 0)))

    def test_character_sheet_decodes_signed_counts_percentages_and_swing_time(self):
        stats = _stats(_world())
        self.assertEqual(stats["attributes"]["strength"], 30)
        self.assertEqual(stats["attribute_modifiers"]["positive"]["strength"], 3)
        self.assertEqual(stats["attribute_modifiers"]["negative"]["strength"], -2)
        self.assertEqual(stats["defense"]["armor"], 203)
        self.assertEqual(stats["defense"]["resistances"]["arcane"], 4)
        self.assertEqual(stats["defense"]["block_pct"], 5.5)
        self.assertEqual(stats["weapons"]["main_hand"], {"swing_time_ms": 2200, "min_damage": 7.5,
                                                          "max_damage": 18.5, "crit_pct": 8.5})
        self.assertEqual(stats["attack_power"], {"melee": 37.5, "ranged": 0.0})
        self.assertEqual(stats["spells"]["cast_time_multiplier"], 0.875)
        self.assertEqual(stats["spells"]["crit_pct"]["fire"], 9.5)
        self.assertEqual(stats["spells"]["damage_bonus"]["arcane"], 20)
        self.assertEqual(stats["spells"]["healing_bonus"], 21)
        self.assertEqual((stats["mastery"], stats["combat_ratings"]["mastery"]), (6.5, 40))

    def test_character_sheet_reads_current_fields_on_every_query(self):
        world = _world()
        self.assertEqual(_stats(world)["defense"]["armor"], 203)
        world.play.me().fields[UF_OBJECT_END + 0x061] = 139
        self.assertEqual(_stats(world)["defense"]["armor"], 139)

    def test_character_sheet_requires_player_state(self):
        world = _world()
        world.play.me = lambda: None
        with self.assertRaisesRegex(ValueError, "player state has not arrived"):
            run_verb(world, None, "character-stats", strict=True)
