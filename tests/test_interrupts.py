import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import casting


class InterruptTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.char_guid = cli.player_guid(3)
        self.other = cli.player_guid(5)
        w.play.objs = {g: cli.TrackedObject(g, 4) for g in (w.char_guid, self.other)}
        w.play.objs[w.char_guid].fields.update({cli.UF_UNIT_TARGET: self.other & 0xFFFFFFFF,
                                               cli.UF_UNIT_TARGET + 1: self.other >> 32})
        w.group_members = {"ally": self.other}
        w.play.spellbook_seen, w.play.known_spells = True, {6552, 355}
        w.client_catalog = Mock(direct_interrupt_spells=frozenset({6552, 1766}), learned_replacements={})
        w.client_catalog.lookup.return_value = {"name": "Pummel"}
        w.emit, w.send_packet, w.play._wait = Mock(), Mock(), Mock()
        w.casts.run = Mock(return_value={"status": "executed"})
        self.log = {"caster_guid": str(w.char_guid), "target_guid": str(self.other),
                    "spell_id": 6552, "interrupted_spell_id": 19750}

    def read(self, line="interrupt 6552 @target"):
        cli.run_verb(self.world, None, line, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def begin(self):
        cast = {"spell_id": 19750, "cast_sequence": 1, "flags": 0, "cast_time_ms": 1500}
        self.world.play.cast_control.observe_start(cast, self.other)

    def test_catalog_uses_direct_base_effects_and_known_spells_only(self):
        data = struct.pack("<4s4I", b"WDBC", 4, 30, 120, 0)
        rows = [(0, 68, 6552), (1, 68, 355), (0, 3, 106839), (0, 68, 6552)]
        for key, (difficulty, effect, spell) in enumerate(rows, 1):
            data += struct.pack("<3I96xI8x", key, difficulty, effect, spell)
        catalog = ClientCatalog()
        catalog.tables["spell-effects"] = ClientTable(data), "mock"
        self.assertEqual(catalog.direct_interrupt_spells, {6552})
        self.assertEqual(self.read("interrupts")["spells"], [
            {"spell_id": 6552, "name": "Pummel", "cooldown": None, "estimated_cooldown": None}])
        self.world.play.spellbook_seen = False
        with self.assertRaisesRegex(ValueError, "spellbook"):
            self.read("interrupts")

    def test_no_action_without_valid_ability_visible_caster_and_matching_spell(self):
        w = self.world
        self.assertEqual(self.read("cast-state @self")["status"], "idle")
        for line in ("interrupts x", "interrupt", "interrupt 355 @target", "interrupt 1766 @target",
                     "interrupt 6552 @self", "interrupt 6552 12", "interrupt 6552 @target if-spell=0",
                     "interrupt 6552 @target wait=nan", "interrupt 6552 @target wait=1 wait=2",
                     "interrupt 6552 @target wait=-1", "interrupt 6552 @target bad"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                self.read(line)
        self.assertEqual(self.read()["status"], "no_cast_observed")
        self.assertEqual(self.read("interrupt 6552 Ally wait=1")["status"], "timed_out")
        self.begin()
        self.assertEqual(self.read("interrupt 6552 @target if-spell=42")["status"], "different_spell")
        w.play.combat.blocking_cooldown = Mock(return_value={"remaining_ms": 4000})
        self.assertEqual(self.read()["status"], "cooldown")
        w.play._wait.side_effect = lambda *a, **kw: w.play._forget(self.other)
        self.assertEqual(self.read("interrupt 6552 @target wait=3")["status"], "left_view")
        w.casts.run.assert_not_called()
        w.send_packet.assert_not_called()

    def test_wait_for_a_cast_then_match_interrupt_even_after_execution(self):
        w = self.world

        def wait(condition, timeout, **kwargs):
            self.assertFalse(condition())
            if timeout == 4:
                self.begin()
            else:
                with patch.object(casting, "decode_interrupt_log", return_value=self.log):
                    w.auto(casting.SPELL_INTERRUPT_LOG, bytes(20))
            self.assertTrue(condition())

        w.play._wait.side_effect = wait
        r = self.read("interrupt 6552 @target wait=4 if-spell=19750")
        self.assertEqual((r["status"], r["interrupt"], r["request_sent"]), ("interrupted", self.log, True))
        w.casts.run.assert_called_once_with(w, 6552, self.other, 3.0)
        self.assertIsNone(w.interrupts.pending)
        self.assertIsNone(w.interrupts.reply)

    def test_unrelated_early_and_changed_spell_logs_do_not_confirm_observed_cast(self):
        w = self.world
        w.play.objs[self.other].fields[cli.UF_UNIT_CHANNEL_SPELL] = 19750
        w.interrupts.observe(self.log)

        def other_logs(*args):
            for key in ("caster_guid", "target_guid", "spell_id"):
                w.interrupts.observe(dict(self.log, **{key: 42}))
            return {"status": "executed"}

        w.casts.run.side_effect = other_logs
        self.assertEqual(self.read()["status"], "unconfirmed")
        w.casts.run.side_effect = lambda *args: (
            w.interrupts.observe(dict(self.log, interrupted_spell_id=10)) or {"status": "executed"})
        self.assertEqual(self.read()["status"], "interrupted_other_spell")
        w.casts.run.side_effect = RuntimeError("connection closed")
        with self.assertRaises(RuntimeError):
            self.read()
        self.assertIsNone(w.interrupts.pending)

    def test_next_spell_skips_other_activity_and_auto_casts_once(self):
        w = self.world
        self.begin()
        requested = dict(self.log, spell_id=2139, interrupted_spell_id=20822)
        w.play.known_spells = {6552, 2139}
        w.client_catalog.direct_interrupt_spells = {6552, 2139}
        w.client_catalog.spell_details.side_effect = lambda spell: {
            "range": {"type": 0, "hostile": {"min": 0, "max": 40 if spell == 2139 else 5}},
        }
        w.pos = (0.0, 0.0, 0.0)
        w.play.objs[self.other].position = Mock(return_value=(20.0, 0.0, 0.0))

        def wait(condition, timeout, **kwargs):
            self.assertEqual(timeout, 8)
            self.assertFalse(condition())
            w.play.cast_control.observe_start(
                {"spell_id": 20822, "cast_sequence": 2, "flags": 0, "cast_time_ms": 3000}, self.other)
            self.assertTrue(condition())

        def cast(*args):
            w.interrupts.observe(requested)
            return {"status": "executed"}

        w.play._wait.side_effect = wait
        w.casts.run.side_effect = cast
        result = self.read("interrupt auto @target next-spell=20822,20823")
        self.assertEqual(result["expected_spell_ids"], [20822, 20823])
        self.assertEqual(result["ignored_spell_ids"], [19750])
        self.assertEqual(result["status"], "interrupted")
        w.casts.run.assert_called_once_with(w, 2139, self.other, 3.0)

    def test_watch_timeout_never_spends_the_interrupt_on_a_different_spell(self):
        self.begin()
        reply = self.read("interrupt 6552 @target next-spell=20822 wait=0.1")
        self.assertEqual(reply["status"], "timed_out")
        self.assertEqual(reply["ignored_spell_ids"], [19750])
        self.assertFalse(reply["request_sent"])
        self.world.casts.run.assert_not_called()

    def test_rejection_miss_and_no_response(self):
        self.begin()
        for cast, status in (({"status": "rejected", "reason_name": "OUT_OF_RANGE"}, "rejected"),
                             ({"status": "executed", "misses": [{"guid": str(self.other)}]}, "missed"),
                             ({"status": "timed_out"}, "unconfirmed")):
            self.world.casts.run.return_value = cast
            reply = self.read()
            self.assertEqual((reply["status"], reply["cast"], reply["request_sent"]), (status, cast, True))
