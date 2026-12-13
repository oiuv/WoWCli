import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import casting, combat_state


class SpellCooldownTests(unittest.TestCase):
    def setUp(self):
        self.state = combat_state.CombatState()
        self.catalog = Mock()
        self.catalog.spell_charge_category.return_value = None
        self.catalog.spell_recovery_ms.return_value = None
        self.catalog.spell_category_recovery.return_value = (88, 15000)
        self.cast = {"caster_guid": "2", "cast_source_guid": "2", "spell_id": 6552, "flags": 0, "cast_sequence": 2}
        timer = patch.object(combat_state.time, "monotonic", return_value=100)
        self.clock = timer.start()
        self.addCleanup(timer.stop)

    def current(self, **filters):
        return self.state.cooldown_snapshot(2, **filters)["estimated_spells"]

    def receive(self, opcode, data):
        self.state.handle(opcode, cli.ByteReader(data), lambda g: g == 2)

    def test_cast_release_produces_a_separate_nonblocking_estimate(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.emit, w.char_guid = Mock(), 2
        w.play.combat, w.client_catalog = self.state, self.catalog
        self.catalog.direct_interrupt_spells = {6552}
        self.catalog.lookup.return_value = {"name": "Pummel"}
        w.play.spellbook_seen, w.play.known_spells = True, {6552}
        with patch.object(casting, "decode_spell_go", return_value=self.cast):
            w.auto(cli.SMSG_SPELL_GO, bytes(40))
        self.clock.return_value = 102
        cli.run_verb(w, None, "cooldowns spell=6552", strict=True)
        timers = json.loads(w.emit.call_args.kwargs["data"])
        self.assertFalse(timers["observed"])
        self.assertFalse(timers["estimated_items"])
        row, = timers["estimated_spells"]
        self.assertEqual((row["category"], row["spell_remaining_ms"], row["remaining_ms"]), (88, 0, 13000))
        self.assertFalse(self.current(item_id=6948))
        self.assertFalse(self.current(spell_id=123))
        self.assertIsNone(self.state.blocking_cooldown(2, spell_id=6552))
        cli.run_verb(w, None, "interrupts", strict=True)
        spell, = json.loads(w.emit.call_args.kwargs["data"])["spells"]
        self.assertEqual(spell["estimated_cooldown"], row)
        self.assertIsNone(spell["cooldown"])
        self.clock.return_value = 115
        self.assertFalse(self.current())

    def test_only_source_player_releases_without_charges_start_timers(self):
        for change in ({"caster_guid": "9"}, {"cast_source_guid": "5"}, {"flags": 1}, {"cast_sequence": 0}):
            self.state.observe_spell_cast(2, dict(self.cast, **change), self.catalog)
        self.catalog.spell_charge_category.assert_not_called()
        self.catalog.spell_charge_category.return_value = 1219
        self.state.observe_spell_cast(2, self.cast, self.catalog)
        self.catalog.spell_charge_category.side_effect = FileNotFoundError()
        self.state.observe_spell_cast(2, self.cast, self.catalog)
        self.assertFalse(self.current())

    def test_changes_clear_and_login_replace_estimates(self):
        self.catalog.spell_recovery_ms.return_value = 30000
        self.state.observe_spell_cast(2, self.cast, self.catalog)
        self.clock.return_value = 105
        self.receive(combat_state.MODIFY_COOLDOWN, struct.pack("<BiBI", 0x20, -5000, 3, 6552))
        row, = self.current()
        self.assertEqual((row["spell_remaining_ms"], row["category_remaining_ms"]), (20000, 5000))
        self.receive(combat_state.CLEAR_COOLDOWN, b"\x14\x00\x03" + struct.pack("<I", 6552))
        self.assertFalse(self.current())
        self.state.observe_spell_cast(2, self.cast, self.catalog)
        self.state.receive_history(2, cli.ByteReader(bytes(3)))
        self.assertFalse(self.current())
        self.state.observe_spell_cast(2, self.cast, self.catalog)
        self.state.forget(2)
        self.assertFalse(self.current())

    def test_realm_timer_has_priority_before_or_after_release(self):
        self.state.observe_spell_cast(2, self.cast, self.catalog)
        self.assertTrue(self.current())
        self.receive(combat_state.SPELL_COOLDOWN, bytes.fromhex("a0000010") + struct.pack("<IIB", 6552, 8000, 3))
        self.assertFalse(self.current())
        self.state.observe_spell_cast(2, self.cast, self.catalog)
        self.assertFalse(self.current())
        self.assertEqual(self.state.blocking_cooldown(2, spell_id=6552)["remaining_ms"], 8000)
