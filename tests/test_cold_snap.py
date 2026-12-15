import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.gameplay import cold_snap, combat_state


class ColdSnapTests(unittest.TestCase):
    def test_clear_receipts_are_scoped_to_visible_guid_and_cast_window(self):
        combat = combat_state.CombatState()
        combat.cooldowns[2] = {120: 15.0}

        def receive(guid, spells, opcode=combat_state.CLEAR_COOLDOWN):
            decoder = ("decode_clear_cooldowns" if opcode == combat_state.CLEAR_COOLDOWNS
                       else "decode_clear_cooldown")
            with patch.object(combat_state, decoder, return_value=(guid, spells)):
                combat.handle(opcode, None, lambda target: target in (2, 3))

        with patch.object(combat_state.time, "monotonic", return_value=10.0) as clock:
            receive(2, [45438])
            checkpoint = combat.cooldown_clear_sequence
            before = {spell: cold_snap._timer(combat, 2, spell) for spell in cold_snap.RESET_SPELLS}
            receive(3, [120])
            receive(4, [120])
            receive(2, [45438, 122], combat_state.CLEAR_COOLDOWNS)
            clock.return_value = 16.0
            cleared = combat.cleared_since(2, checkpoint)
            self.assertEqual(cleared, {45438, 122})
            report = cold_snap._cooldown_results(combat, 2, before, cleared)
            self.assertEqual([row["status"] for row in report],
                             ["clear_confirmed", "clear_confirmed", "unconfirmed"])
            self.assertIsNone(report[-1]["after"])

    def test_heal_uses_only_a_fresh_self_heal_from_cold_snap(self):
        event = {"sequence": 1, "type": "heal", "spell_id": 11958, "source_guid": "2", "target_guid": "2"}
        incoming = dict(event, sequence=2, source_guid="3")
        outgoing = dict(event, sequence=3, target_guid="3")
        other_spell = dict(event, sequence=4, spell_id=2061)
        log = SimpleNamespace(events=[event, incoming, outgoing, other_spell])
        self.assertIsNone(cold_snap._heal(log, 2, 1))
        native = dict(event, sequence=5, effective_amount=30000)
        log.events.append(native)
        self.assertEqual(cold_snap._heal(log, 2, 1), native)
