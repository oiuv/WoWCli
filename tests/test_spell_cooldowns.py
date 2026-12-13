import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import casting, combat_state, control_bar, vehicles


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

    def test_shared_cooldown_uses_only_the_other_spells_category_timer(self):
        self.catalog.spell_cooldown_category.return_value = 1261
        self.state.history[2] = {469: combat_state.Cooldown(0, 1261, 180, 160),
                                 100: combat_state.Cooldown(0, 108, 190, 175)}
        self.clock.return_value = 104
        query = {"spell_id": 6673, "catalog": self.catalog}
        row = self.state.blocking_cooldown(2, **query)
        self.assertEqual((row["spell_id"], row["shared_from_spell_id"], row["category"]), (6673, 469, 1261))
        self.assertEqual((row["spell_remaining_ms"], row["remaining_ms"]), (0, 56000))
        self.assertEqual(len(self.state.cooldown_snapshot(2)["observed"]), 2)
        self.assertIsNone(self.state.blocking_cooldown(3, **query))
        self.assertIsNone(self.state.blocking_cooldown(2, item_id=6948, **query))
        self.catalog.spell_cooldown_category.side_effect = FileNotFoundError
        self.assertIsNone(self.state.blocking_cooldown(2, **query))
        self.catalog.spell_cooldown_category.side_effect = None
        self.clock.return_value = 160
        self.assertIsNone(self.state.blocking_cooldown(2, **query))
        self.assertEqual(self.state.blocking_cooldown(2, spell_id=469)["remaining_ms"], 20000)

    def test_shared_estimates_allow_confirm_but_observed_category_hold_blocks(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.emit, w.cast, w.char_guid = Mock(), Mock(), 2
        w.play.combat, w.client_catalog = self.state, self.catalog
        w.play._wait = Mock()
        self.catalog.spell_cooldown_category.return_value = 1261
        self.state.spell_estimates[2] = {469: combat_state.Cooldown(0, 1261, 100, 160)}
        cli.run_verb(w, None, "cooldowns spell=6673", strict=True)
        report = json.loads(w.emit.call_args.kwargs["data"])
        self.assertFalse(report["observed"])
        self.assertEqual(report["estimated_spells"][0]["shared_from_spell_id"], 469)
        casts = casting.CastConfirmation()
        result = casts.run(w, 6673, None, .01, check_cooldown=True)
        self.assertEqual(result["status"], "timed_out")
        w.cast.assert_called_once()
        self.state.history[2] = {469: combat_state.Cooldown(0, 1261, 0, 0, True)}
        result = casts.run(w, 6673, None, .01, check_cooldown=True)
        self.assertEqual(result["status"], "cooldown")
        self.assertIsNone(result["cast_sequence"])
        self.assertTrue(result["cooldown"]["on_hold"])
        self.assertEqual(result["cooldown"]["shared_from_spell_id"], 469)
        w.cast.assert_called_once()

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

    def test_vehicle_release_estimates_are_scoped_and_yield_to_a_reported_timer(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.emit, w.char_guid = Mock(), 1
        w.play.combat, w.client_catalog = self.state, self.catalog
        self.catalog.lookup.return_value = {"name": "Ram"}
        self.catalog.spell_category_recovery.return_value = None
        self.catalog.spell_recovery_ms.return_value = 4000
        w.play.vehicle, w.play.vehicle_guid = True, 2
        bar = vehicles.ControlBar(2, ((67441, 9),), 0x800)
        w.play.control_bar = bar
        with patch.object(casting, "decode_spell_go", return_value=dict(self.cast, spell_id=67441)):
            w.auto(cli.SMSG_SPELL_GO, bytes(40))
        self.clock.return_value = 101
        self.assertFalse(self.state.cooldown_snapshot(1)["estimated_spells"])
        w.play._wait = lambda predicate, timeout: predicate()
        w.send_packet = Mock(side_effect=lambda *args: setattr(w.play, "control_bar", bar._replace(flags=0x800)))
        cli.run_verb(w, None, "vehicle-cooldowns 67441", strict=True)
        result = json.loads(w.emit.call_args.kwargs["data"])
        row, = result["estimated_spells"]
        self.assertEqual((row["remaining_ms"], row["name"]), (3000, "Ram"))
        self.assertEqual(result["cooldowns"], [])
        self.assertFalse(vehicles.cooldowns(w, ["67440"])["estimated_spells"])
        self.assertIsNone(self.state.blocking_cooldown(2, spell_id=67441))
        timer = control_bar.ControlCooldown(0, 67441, 0, 2200)
        bar = bar._replace(cooldowns=(timer,))
        reported = vehicles.cooldowns(w, [])
        self.assertEqual(reported["cooldowns"][0]["remaining_ms"], 2200)
        self.assertFalse(reported["estimated_spells"])
        self.clock.return_value = 104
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

    def test_item_equip_reports_instance_and_estimates_without_blocking(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.emit, w.char_guid, w.play.combat = Mock(), 2, self.state
        guid = 0x4000000000000023
        w.play.objs[guid] = Mock(entry=55814)
        w.auto(0x1904, struct.pack("<QI", guid, 91351))
        self.assertEqual(w.emit.call_args.args, ("item_equip_cooldown",))
        self.assertEqual(json.loads(w.emit.call_args.kwargs["data"]),
                         {"item_guid": str(guid), "item_id": 55814, "spell_id": 91351, "estimated_ms": 30000})
        self.clock.return_value = 105
        cli.run_verb(w, None, "cooldowns item=55814", strict=True)
        row, = json.loads(w.emit.call_args.kwargs["data"])["estimated_items"]
        self.assertEqual((row["remaining_ms"], row["source"], row["item_guid"]), (25000, "equip", str(guid)))
        self.assertIsNone(self.state.blocking_cooldown(2, item_id=55814))
        self.receive(combat_state.MODIFY_COOLDOWN, struct.pack("<BiBI", 0x20, -5000, 3, 91351))
        row, = self.state.cooldown_snapshot(2, spell_id=91351)["estimated_items"]
        self.assertEqual(row["remaining_ms"], 20000)
        self.clock.return_value = 125
        self.assertFalse(self.state.cooldown_snapshot(2)["estimated_items"])

    def test_equip_estimate_yields_to_real_timer_and_item_cast(self):
        packet = bytes.fromhex("a0000010") + struct.pack("<IIB", 91351, 60000, 3)
        self.state.observe_equip(2, 23, 55814, 91351)
        self.receive(combat_state.SPELL_COOLDOWN, packet)
        event = self.state.observe_equip(2, 23, 55814, 91351)
        self.assertIsNone(event["estimated_ms"])
        self.assertFalse(self.state.cooldown_snapshot(2)["estimated_items"])
        self.assertEqual(self.state.blocking_cooldown(2, spell_id=91351)["remaining_ms"], 60000)
        self.receive(combat_state.CLEAR_COOLDOWN, b"\x14\x00\x03" + struct.pack("<I", 91351))
        self.state.observe_equip(2, 23, 55814, 91351)
        self.catalog.item_use_cooldown.return_value = (0, 90000, 0)
        self.state.observe_item_cast(2, 55814, 91351, self.catalog)
        row, = self.state.cooldown_snapshot(2, item_id=55814)["estimated_items"]
        self.assertNotIn("source", row)
        self.assertEqual(row["remaining_ms"], 90000)

    def test_unresolved_item_and_invalid_equip_notices(self):
        self.assertIsNone(self.state.observe_equip(2, 23, 0, 91351)["item_id"])
        self.assertTrue(self.state.cooldown_snapshot(2, spell_id=91351)["estimated_items"])
        for item, spell in ((0, 91351), (23, 0)):
            with self.assertRaises(ValueError):
                self.state.observe_equip(2, item, 0, spell)

    def test_realm_timer_has_priority_before_or_after_release(self):
        self.state.observe_spell_cast(2, self.cast, self.catalog)
        self.assertTrue(self.current())
        self.receive(combat_state.SPELL_COOLDOWN, bytes.fromhex("a0000010") + struct.pack("<IIB", 6552, 8000, 3))
        self.assertFalse(self.current())
        self.state.observe_spell_cast(2, self.cast, self.catalog)
        self.assertFalse(self.current())
        self.assertEqual(self.state.blocking_cooldown(2, spell_id=6552)["remaining_ms"], 8000)
