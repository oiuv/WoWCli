import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay.pets import companion
from wowcli.packet import BitWriter, ByteReader


def response(nickname, pet_id=2, entry=7385):
    bits = BitWriter()
    name = nickname.encode()
    bits.bit(True)
    bits.bits(len(name), 8)
    bits.bits(0, 36)
    return struct.pack("<QII", pet_id, 314, entry) + bits.flush() + name


def field(unit, start, value):
    unit.fields.update({start: value & 0xFFFFFFFF, start + 1: value >> 32})


class CompanionTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.char_guid = cli.player_guid(4)
        self.viewer = cli.TrackedObject(w.char_guid, 4)
        self.owner = cli.TrackedObject(cli.player_guid(5), 4)
        self.cat = cli.TrackedObject(0xF130000001000007, 3)
        self.cat.fields[cli.UF_ENTRY] = 7385
        field(self.viewer, cli.UF_UNIT_TARGET, self.owner.guid)
        field(self.cat, cli.UF_UNIT_SUMMONED_BY, self.owner.guid)
        field(self.cat, cli.UF_UNIT_BATTLE_PET_COMPANION_GUID, 2)
        w.play.objs = {x.guid: x for x in (self.viewer, self.owner, self.cat)}
        w.client_catalog = Mock(battle_pet_species_by_creature={7385: (40, 7)})
        w.quest_discovery.creature = Mock(return_value={"name": "Bombay Cat"})
        w.emit, w.send_packet = Mock(), Mock()
        w.play._wait = Mock()

    def query(self, args="@target"):
        cli.run_verb(self.w, None, "pet-inspect " + args, strict=True)
        self.assertEqual(self.w.emit.call_args.args, ("pet_inspect",))
        return json.loads(self.w.emit.call_args.kwargs["data"])

    def test_interleaved_id_bytes_and_name_length(self):
        data = companion.encode(0x0807060504030201, 0x100F0E0D0C0B0A09)
        self.assertEqual(data, bytes.fromhex("ff ff 07 0b 00 0c 05 0d 03 06 0e 08 0a 09 02 11 04 0f"))
        self.assertEqual(companion.decode(ByteReader(response("月影"))), (2, 7385, 314, "月影"))
        with self.assertRaises(ValueError):
            companion.decode(ByteReader(response("cat")[:-1]))

    def test_confirm_unnamed_and_renamed_ignore_stale_or_unrelated_answers(self):
        def answer(name, **kwargs):
            self.w.send_packet.side_effect = lambda *a: self.w.companion_names.receive(
                ByteReader(response(name, **kwargs)))

        for nickname in ("", "Moon Shadow"):
            answer(nickname)
            reply = self.query()
            self.assertEqual((reply["status"], reply["species"], reply["nickname"]), ("confirmed", 40, nickname))
            self.assertEqual(reply["owner_guid"], str(self.owner.guid))
        for args in ({"entry": 7386}, {"pet_id": 123}):
            answer("other", **args)
            self.assertEqual(self.query()["status"], "unconfirmed")

    def test_ignore_missing_pet_invalid_owner_and_dismissal(self):
        self.assertEqual(self.query()["species"], 40)
        self.w.send_packet.reset_mock()
        self.assertEqual(self.query("")["status"], "not_observed")
        with self.assertRaises(ValueError):
            self.query(str(self.cat.guid))
        field(self.cat, cli.UF_UNIT_BATTLE_PET_COMPANION_GUID, 0)
        self.assertEqual(self.query()["status"], "not_observed")
        self.w.send_packet.assert_not_called()
        field(self.cat, cli.UF_UNIT_BATTLE_PET_COMPANION_GUID, 2)
        self.w.play._wait.side_effect = lambda *a, **kw: self.w.play.objs.pop(self.cat.guid)
        self.assertEqual(self.query()["status"], "changed")
