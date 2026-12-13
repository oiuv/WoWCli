import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import dispel_packets as packets


# Captured against two ordinary characters on an isolated build 18414 realm.
SHOT = bytes.fromhex("01400000c040f94e00000503594d00000606")
CLEANSE = bytes.fromhex("01400000c040edcd010003037b1300000606")
FAILED = bytes.fromhex("4a8000001006050306f94e0000594d0000")
HUNTER, PALADIN = 504403158265495556, 504403158265495554


class DispelTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.char_guid, w.unit_focus_guid = HUNTER, PALADIN
        w.play.objs = {guid: cli.TrackedObject(guid, 4) for guid in (HUNTER, PALADIN)}
        w.play.spellbook_seen, w.play.known_spells = True, {19801, 1978}
        w.client_catalog = Mock(direct_dispels={19801: [(38, 6, 1), (38, 6, 9)], 4987: [(38, 21, 4)]})
        w.client_catalog.lookup.return_value = {"name": "Tranquilizing Shot"}
        w.play.combat.auras[PALADIN] = {3: (1, {"spell_id": 20217})}
        w.send_packet, w.emit, w.play._wait = Mock(), Mock(), Mock()
        w.casts.run = Mock(return_value={"status": "executed"})

    def read(self, args="dispel 19801 @focus if-aura=20217"):
        cli.run_verb(self.world, None, args, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_decode_success_steal_failure_and_reject_malformed(self):
        row = packets.decode(packets.LOG, cli.ByteReader(SHOT))
        self.assertEqual(row, {"caster_guid": str(HUNTER), "target_guid": str(PALADIN), "spell_id": 19801,
                               "aura_ids": [20217], "status": "dispelled"})
        failure = packets.decode(packets.FAILED, cli.ByteReader(FAILED))
        self.assertEqual(failure, dict(row, status="failed"))
        steal = packets.decode(packets.LOG, cli.ByteReader(b"\x05" + SHOT[1:]))
        self.assertEqual(steal, dict(row, status="stolen"))
        cleanse = packets.decode(packets.LOG, cli.ByteReader(CLEANSE))
        self.assertEqual(cleanse, dict(row, caster_guid=str(PALADIN), spell_id=4987, aura_ids=[118253]))
        for opcode, body in ((packets.LOG, SHOT), (packets.FAILED, FAILED)):
            for data in (body[:-1], body + b"!", bytes(18), b"\xff" * 12):
                with self.assertRaises((IndexError, ValueError, struct.error)):
                    packets.decode(opcode, cli.ByteReader(data))

    def test_direct_catalog_and_learned_list(self):
        rows = [(0, 38, 1, 6), (0, 126, 1, 6), (1, 38, 4, 21), (0, 38, 1, 31), (0, 38, 3, 21)]
        data = struct.pack("<4s4I", b"WDBC", len(rows), 30, 120, 0)
        for i, (difficulty, effect, kind, target) in enumerate(rows, 1):
            data += struct.pack("<3I40xI44xI4xI8x", i, difficulty, effect, kind, target, i)
        c = ClientCatalog()
        c.tables["spell-effects"] = ClientTable(data), "mock"
        self.assertEqual(c.direct_dispels, {1: [(38, 6, 1)], 2: [(126, 6, 1)], 5: [(38, 21, 3)]})
        row, = self.read("dispels")["spells"]
        self.assertEqual([r["dispel"] for r in row["effects"]], ["magic", "enrage"])

    def test_guard_cooldown_and_invalid_requests_do_not_cast(self):
        w = self.world
        self.assertEqual(self.read("dispel 19801 @focus if-aura=1978")["status"], "not_observed")
        w.play.combat.complete_auras.add(PALADIN)
        self.assertEqual(self.read("dispel 19801 @focus if-aura=1978")["status"], "absent")
        w.play.combat.blocking_cooldown = Mock(return_value={"remaining_ms": 1000})
        self.assertEqual(self.read()["status"], "cooldown")
        for line in ("dispels x", "dispel", "dispel 4987 @self", "dispel 19801 @focus if-aura=0",
                     "dispel 19801 @focus @self", "dispel 19801 333", "dispel 1978 @focus"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                self.read(line)
        w.casts.run.assert_not_called()
        w.send_packet.assert_not_called()

    def test_confirmation_requires_ability_target_caster_and_aura(self):
        w = self.world
        w.auto(packets.LOG, SHOT)
        w.play._wait.side_effect = lambda *args, **kw: w.auto(packets.LOG, CLEANSE)
        self.assertEqual(self.read()["status"], "unconfirmed")
        w.play._wait.side_effect = lambda *args, **kw: w.auto(packets.LOG, SHOT)
        self.assertEqual(self.read()["status"], "dispelled")
        w.casts.run.assert_called_with(w, 19801, PALADIN, 3.0)
        self.assertIsNone(w.dispels.pending)
        w.play.combat.auras[PALADIN][4] = (1, {"spell_id": 18499})
        self.assertEqual(self.read("dispel 19801 @focus if-aura=18499")["status"], "other_aura")
        w.play._wait.side_effect = lambda *args, **kw: w.auto(packets.FAILED, FAILED)
        self.assertEqual(self.read()["status"], "failed")
        w.casts.run.return_value = {"status": "executed", "misses": [{"guid": str(PALADIN)}]}
        self.assertEqual(self.read()["status"], "missed")
        w.casts.run.return_value = {"status": "rejected", "reason": 89}
        self.assertEqual(self.read()["status"], "rejected")
        w.casts.run.side_effect = RuntimeError("lost connection")
        with self.assertRaises(RuntimeError):
            self.read()
        self.assertIsNone(w.dispels.pending)
