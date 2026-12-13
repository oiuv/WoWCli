import json
import unittest
from unittest.mock import Mock, patch

from wowcli import cli, command_help
from wowcli.gameplay import death_gate


DK = 504403158265495559
ORIGIN = (1177, -4302, 22.1)
GATE = 17371203852413435922


class DeathGateTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.char_guid, w.play.char_class = DK, 6
        w.map_id, w.pos = 1, ORIGIN
        w.play.known_spells.add(50977)
        w.play._wait = lambda check, seconds, step: check()
        w.emit, w.gameobject_use = Mock(), Mock()
        w.casts.run = Mock(side_effect=self.open_gate)

    def gate(self, guid, owner=DK, distance=3, flags=0):
        w = self.world
        obj = cli.TrackedObject(guid, 5)
        obj.fields[cli.UF_ENTRY] = death_gate.ENTRY
        obj.pos = (w.pos[0] + distance, *w.pos[1:])
        obj.fields.update({cli.UF_GO_CREATED_BY: owner & 0xFFFFFFFF, cli.UF_GO_CREATED_BY + 1: owner >> 32,
                           cli.UF_GO_BYTES_1: 1 | 22 << 8, cli.UF_GO_FLAGS: flags})
        w.play.objs[guid] = obj

    def open_gate(self, *args):
        self.gate(GATE)
        return {"status": "executed", "spell_id": 50977}

    def run_gate(self, args=""):
        cli.run_verb(self.world, None, "death-gate " + args, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("death_gate",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def effects(self, caster=DK):
        for spell in (52751, 53822):
            cast = {"spell_id": spell, "caster_guid": str(caster), "hits": [str(DK)]}
            self.world.play.death_gate.observe(DK, cast)

    def test_same_and_cross_map_return_matches_current_character_departure(self):
        w = self.world
        for source in (0, 1):
            with self.subTest(map_id=source):
                w.map_id, w.pos = source, ORIGIN
                def click(guid):
                    self.assertEqual(guid, GATE)
                    self.effects()
                    del w.play.objs[guid]
                    w.map_id, w.pos = ((0, death_gate.ACHERUS["position"]) if w.pos == ORIGIN else (source, ORIGIN))
                    w.play.teleport_arrival = {"map_id": w.map_id, "position": w.pos}

                w.gameobject_use.side_effect = click
                visit = self.run_gate("timeout=20")
                self.assertEqual(visit["status"], "arrived")
                self.assertEqual(visit["gate_guid"], str(GATE))
                self.assertEqual(visit["destination"], "acherus")
                self.assertEqual(visit["effects"], [52751, 53822])
                self.assertEqual(self.run_gate()["destination"], "departure")
                self.assertIsNone(w.play.death_gate.departure)
        self.assertEqual(command_help.lookup(["death-gate"])["guides"], ["docs/travel/death-gate.md"])

    def test_ignore_preexisting_or_foreign_gates_and_skip_unusable_ones(self):
        w = self.world
        self.gate(GATE + 1)
        for options, status in (({"owner": DK + 1}, "gate_unconfirmed"), ({"distance": 9}, "out_of_range"),
                                ({"flags": 0x10}, "gate_blocked")):
            with self.subTest(status=status):
                w.play.objs.pop(GATE, None)
                def summon(*args):
                    self.gate(GATE, **options)
                    return {"status": "executed", "spell_id": 50977}
                w.casts.run.side_effect = summon
                self.assertEqual(self.run_gate()["status"], status)
        w.gameobject_use.assert_not_called()

    def test_arrival_requires_fresh_transfer_and_own_effects(self):
        w = self.world
        stale = {"map_id": 1, "position": ORIGIN}
        w.play.teleport_arrival = stale
        w.gameobject_use.side_effect = lambda guid: self.effects()
        self.assertEqual(self.run_gate()["status"], "arrival_unconfirmed")
        del w.play.objs[GATE]

        def other(guid):
            self.effects(DK + 1)
            w.play.teleport_arrival = dict(stale)

        w.gameobject_use.side_effect = other
        self.assertEqual(self.run_gate()["status"], "arrival_unconfirmed")
        self.assertIsNone(w.play.death_gate.pending)

    def test_class_spell_cooldown_and_invalid_options_prevent_cast(self):
        w = self.world
        for args in ("bad", "timeout=nan", "timeout=0", "timeout=1 timeout=2"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.run_gate(args)
        w.play.char_class = 1
        self.assertEqual(self.run_gate()["status"], "not_death_knight")
        w.play.char_class = 6
        w.play.known_spells.clear()
        self.assertEqual(self.run_gate()["status"], "not_learned")
        w.play.known_spells.add(50977)
        with patch.object(w.play.combat, "blocking_cooldown", return_value={"remaining_ms": 5000}):
            self.assertEqual(self.run_gate()["status"], "cooldown")
        w.casts.run.assert_not_called()
        w.casts.run.side_effect = None
        w.casts.run.return_value = {"status": "rejected", "reason": 100}
        self.assertEqual(self.run_gate()["cast"]["reason"], 100)
        w.gameobject_use.assert_not_called()
