import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli import cli
from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import profession_inspection as inspection


def reply(guid, spells, link=3273, skill=129):
    raw = guid.to_bytes(8, "little")
    bits = cli.BitWriter()
    bits.bits(1, 22)
    bits.bits(1, 22)
    for index in (5, 6, 0, 2):
        bits.bit(raw[index])
    bits.bits(1, 22)
    for index in (4, 1, 3):
        bits.bit(raw[index])
    bits.bits(len(spells), 22)
    bits.bit(raw[7])
    result = struct.pack("<I", link) + bits.flush() + struct.pack("<I", 33)
    result += cli.guid_byte_seq(guid, (3,)) + struct.pack("<I", skill)
    result += cli.guid_byte_seq(guid, (0, 1)) + struct.pack("<I", 75)
    result += cli.guid_byte_seq(guid, (6, 7, 5, 4))
    result += b"".join(struct.pack("<I", spell) for spell in spells)
    return result + cli.guid_byte_seq(guid, (2,))


class ProfessionInspectionTests(unittest.TestCase):
    def setUp(self):
        w = self.world = cli.WorldClient.__new__(cli.WorldClient)
        w.char_guid, w.leader_guid = cli.player_guid(1), cli.player_guid(2)
        w.group_members = {"tank": w.leader_guid}
        w.social = SimpleNamespace(names={})
        w.client_catalog, w.emit, w.send_packet = Mock(), Mock(), Mock()
        w.client_catalog.profession_link.return_value = ("First Aid", 3273)
        w.client_catalog.profession_recipes.return_value = [{"spell_id": 3275}]
        w.play = cli.PlayState.__new__(cli.PlayState)
        w.play.w = w
        w.play.objs = {guid: cli.TrackedObject(guid, 4) for guid in (w.char_guid, w.leader_guid)}
        w.profession_inspection = inspection.ProfessionInspection()

    def read(self, line):
        cli.run_verb(self.world, None, "profession-inspect " + line, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_response_matches_player_profession_and_link_spell(self):
        w = self.world
        def wait(predicate, timeout):
            for row in (reply(w.char_guid, []), reply(w.leader_guid, [], link=3274),
                        reply(w.leader_guid, [], skill=171)):
                w.profession_inspection.receive(cli.ByteReader(row))
                self.assertFalse(predicate())
            w.profession_inspection.receive(cli.ByteReader(reply(w.leader_guid, [3275, 3276])))
            self.assertTrue(predicate())
        w.play._wait = wait
        data = self.read("@leader 129 spell=3275")
        self.assertEqual(data["status"], "observed")
        self.assertEqual((data["rank"], data["max_rank"]), (33, 75))
        self.assertEqual(data["spell_count"], 2)
        self.assertTrue(data["listed"])
        self.assertEqual(data["spell_ids"], [3275])
        w.client_catalog.profession_recipes.assert_called_once_with(129, {3275})
        w.send_packet.assert_called_once_with(inspection.REQUEST, struct.pack("<II", 3273, 129) + bytes((0x82, 6, 3)))
        self.assertIsNone(w.profession_inspection.pending)

    def test_empty_and_malformed_lists(self):
        for guid in (cli.player_guid(0x101), 0x0706050403020100):
            packet = reply(guid, [])
            result = inspection.decode(cli.ByteReader(packet))
            self.assertEqual(result["guid"], str(guid))
            self.assertEqual(result["spell_ids"], [])
            with self.assertRaises(ValueError):
                inspection.decode(cli.ByteReader(packet + bytes(1)))
            with self.assertRaises((ValueError, IndexError, struct.error)):
                inspection.decode(cli.ByteReader(reply(guid, [3275])[:-3]))

    def test_missing_tables_do_not_lose_the_realm_observation_or_disconnect(self):
        w = self.world
        w.client_catalog.profession_link.side_effect = FileNotFoundError("SkillLine.dbc")
        with self.assertRaisesRegex(ValueError, "profession data unavailable"):
            self.read("Tank 129")
        w.send_packet.assert_not_called()
        w.client_catalog.profession_link.side_effect = None
        w.play._wait = lambda *args: w.profession_inspection.receive(cli.ByteReader(reply(w.leader_guid, [3275])))
        w.client_catalog.profession_recipes.side_effect = FileNotFoundError("SpellReagents.db2")
        data = self.read("Tank 129")
        self.assertEqual(data["spell_ids"], [3275])
        self.assertEqual(data["recipe_data_error"], "SpellReagents.db2")
        self.assertEqual(data["status"], "observed")
        self.assertFalse(self.read("Tank 129 spell=3276")["listed"])

    def test_timeout_and_invalid_choices(self):
        self.world.play._wait = lambda *args: False
        self.assertEqual(self.read("Tank 129")["status"], "unconfirmed")
        self.world.send_packet.reset_mock()
        for args in ("Tank", "Missing 129", "3 129", "Tank 0", "Tank 129 spell=0", "Tank 129 3275"):
            with self.assertRaises(ValueError):
                self.read(args)
        self.world.send_packet.assert_not_called()

    def test_catalog_prefers_base_profession_spell_and_rejects_gathering(self):
        def table(rows, text=b""):
            fields = len(rows[0])
            header = struct.pack("<4s4I", b"WDBC", len(rows), fields, fields * 4, len(text))
            return ClientTable(header + b"".join(struct.pack(f"<{fields}I", *row) for row in rows) + text)
        catalog = ClientCatalog()
        labels = b"\0Tailoring\0Linen\0"
        catalog.tables = {
            "skill": (table([[197, 11, 1, 0, 0, 0, 1, 0, 0], [186, 11, 0, 0, 0, 0, 0, 0, 0]], labels), "skill"),
            "skill-abilities": (table([[1, 197, 2385] + [0] * 10, [2, 197, 3908] + [0] * 10]), "skills"),
            "spell": (table([[2385, 11] + [0] * 23, [3908, 1] + [0] * 23], labels), "spell"),
        }
        self.assertEqual(catalog.profession_link(197), ("Tailoring", 3908))
        with self.assertRaises(ValueError):
            catalog.profession_link(186)
