import json
import struct
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import spell_info


def table(columns, values, strings=b"\0"):
    row = bytearray(columns * 4)
    for i, value in values.items():
        struct.pack_into("<f" if isinstance(value, float) else "<i", row, i * 4, value)
    return ClientTable(struct.pack("<4s4I", b"WDBC", 1, columns, len(row), len(strings)) + row + strings)


class SpellInfoTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w.client_catalog = ClientCatalog(tmp.name)
        self.data = w.client_catalog.tables
        self.data["spell"] = table(25, {0: 19750, 1: 1, 3: 6, 24: 101}, b"\0Heal\0Test\0"), "dbc/Spell.dbc"
        self.data["spell-misc"] = table(26, {0: 101, 17: 16, 18: 24, 19: 5, 25: 2}), "SpellMisc.dbc"
        self.data["spell-range"] = table(8, {0: 5, 3: 30., 4: 40.}), "SpellRange.dbc"
        self.data["spell-cast-times"] = table(4, {0: 16, 1: 1500}), "SpellCastTimes.dbc"
        self.data["spell-duration"] = table(4, {0: 24, 1: -1}), "SpellDuration.dbc"
        w.emit, w.send_packet = Mock(), Mock()
        w.pos, w.char_guid = (0, 0, 0), cli.player_guid(3)
        w.play.spellbook_seen, w.play.known_spells = True, {19750}
        w.unit_focus_guid = cli.player_guid(5)
        w.play.objs = {g: cli.TrackedObject(g, 4) for g in (w.char_guid, w.unit_focus_guid)}
        w.group_members = {"ally": w.unit_focus_guid}
        for obj in w.play.objs.values():
            obj.fields[cli.UF_UNIT_COMBAT_REACH] = struct.unpack("<I", struct.pack("<f", 1.5))[0]
        self.other = w.play.objs[w.unit_focus_guid]
        self.other.pos = (0, 0, 36)

    def read(self, args="19750 @focus"):
        cli.run_verb(self.world, None, "spell-info " + args, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_details_join_the_correct_tables_and_preserve_unknown_reaction(self):
        row = self.read()
        self.assertEqual((row["name"], row["description"], row["known"], row["schools"]),
                         ("Heal", "Test", True, ["holy"]))
        self.assertEqual((row["base_cast_ms"], row["base_duration_ms"]), (1500, -1))
        self.assertIn("cost", row)
        self.assertIn("cooldowns", row)
        target = row["target"]
        self.assertEqual(target["status"], "depends_on_reaction")
        self.assertEqual((target["hostile"]["status"], target["friendly"]["status"]), ("too_far", "in_range"))
        self.assertEqual(target["friendly"]["max_distance_exclusive"], 43)
        self.other.pos = (0, 0, 43)
        self.assertEqual(self.read("19750 Ally")["target"]["status"], "too_far")
        self.assertEqual(self.read("19750 @self")["target"]["status"], "not_checked")
        self.other.pos = None
        self.assertEqual(self.read()["target"]["status"], "unknown")
        self.world.send_packet.assert_not_called()

    def test_override_has_its_own_cast_time_and_target_range(self):
        base = self.world.client_catalog.spell_details(19750)
        replacement = dict(base, name="Fast Heal", base_cast_ms=0, range=None)
        with patch.object(spell_info, "spell_override", return_value={"spell_id": 902, "override_source": "talent"}), \
                patch.object(self.world.client_catalog, "spell_details", side_effect=[base, replacement]):
            row = self.read()
        self.assertEqual(row["base_cast_ms"], 1500)
        self.assertEqual(row["override"]["base_cast_ms"], 0)
        self.assertEqual(row["override"]["target"]["status"], "unknown")
        self.assertEqual(row["cost"]["spell_id"], 902)
        self.assertNotIn("target", row["cost"])

    def test_melee_minimum_and_ranged_reach(self):
        self.data["spell-range"] = table(8, {0: 5, 3: 5., 4: 5., 5: 1}), "SpellRange.dbc"
        self.other.pos = (0, 3, 4)
        self.assertEqual(self.read()["target"]["status"], "too_far")
        self.other.pos = (0, 0, 4.9)
        self.assertEqual(self.read()["target"]["status"], "in_range")
        limit = {"min": 8, "max": 25}
        self.assertEqual(spell_info._bounds(10, 3, 0, limit, 0)["status"], "too_close")
        self.assertEqual(spell_info._bounds(11, 3, 0, limit, 0)["status"], "in_range")
        self.assertEqual(spell_info._bounds(4, 3, 2, limit, 0)["status"], "too_close")
        self.assertEqual(spell_info._bounds(4, 3, 2, limit, 55294)["status"], "in_range")
        self.assertEqual(spell_info._bounds(7, 6, 1, {"min": 0, "max": 5}, 0)["status"], "in_range")

    def test_missing_data_unlearned_and_invalid_queries(self):
        self.world.play.known_spells.clear()
        self.assertFalse(self.read("19750")["known"])
        self.assertNotIn("cost", self.read("19750"))
        self.assertEqual(self.read("12")["status"], "not_found")
        self.world.play.spellbook_seen = False
        self.assertIsNone(self.read()["known"])
        for args in ("", "0", "-1", "4294967296", "19750 4", "19750 @focus bad"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.read(args)
        self.data["spell-range"] = table(5, {0: 5}), "bad.dbc"
        self.assertEqual(self.read()["status"], "data_unavailable")
        del self.data["spell-range"]
        self.assertEqual(self.read()["status"], "data_unavailable")
