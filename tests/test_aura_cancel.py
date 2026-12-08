import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter
from wowcli.gameplay import aura_cancel, combat_state


PLAYER = 0x0700000000000201
SPELL = 105361


def observed(spell, flags=0x03):
    return 1.0, {"spell_id": spell, "flags": flags}


class AuraCancelTests(unittest.TestCase):
    def setUp(self):
        self.combat = combat_state.CombatState()
        self.combat.complete_auras.add(PLAYER)
        self.active = {4: observed(SPELL), 5: observed(20217)}
        self.combat.auras[PLAYER] = self.active
        self.world = SimpleNamespace(
            char_guid=PLAYER, emit=Mock(), send_packet=Mock(),
            play=SimpleNamespace(me=lambda: object(), combat=self.combat, _wait=Mock()),
            client_catalog=SimpleNamespace(
                lookup=Mock(side_effect=lambda kind, spell: {"name": "Seal of Command"} if spell == SPELL else None),
                spell_passive=Mock(return_value=False),
            ),
        )

    def cancel(self, *args):
        aura_cancel.execute(self.world, BitWriter, args)
        self.assertEqual(self.world.emit.call_args.args, ("aura_cancel_result",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_waits_for_aura_removal_after_sending_native_packet(self):
        def wait(until, timeout):
            self.assertFalse(until())
            self.active.pop(4)
            self.assertTrue(until())

        self.world.play._wait.side_effect = wait
        result = self.cancel('"Seal', "of", 'Command"')
        self.world.send_packet.assert_called_once_with(aura_cancel.CANCEL_AURA, bytes.fromhex("919b01001880030006"))
        self.assertEqual(result, {"spell_id": SPELL, "status": "removed", "request_sent": True,
                                  "slots_before": [4], "slots_after": []})
        self.assertIn(5, self.active)

    def test_unconfirmed_reports_a_remaining_matching_slot(self):
        self.active[6] = observed(SPELL)
        self.world.play._wait.side_effect = lambda until, timeout: self.active.pop(4)
        result = self.cancel(str(SPELL))
        self.assertEqual((result["status"], result["slots_before"], result["slots_after"]),
                         ("unconfirmed", [4, 6], [6]))

    def test_does_not_send_for_absent_harmful_or_passive_auras(self):
        self.assertEqual(self.cancel("123")["status"], "not_active")
        self.combat.complete_auras.clear()
        self.assertEqual(self.cancel("123")["status"], "not_observed")
        self.active[4] = observed(SPELL, 0x11)
        self.assertEqual(self.cancel(str(SPELL))["status"], "not_beneficial")
        self.active[4] = observed(SPELL)
        self.world.client_catalog.spell_passive.return_value = True
        self.assertEqual(self.cancel(str(SPELL))["status"], "passive")
        self.world.send_packet.assert_not_called()

    def test_numeric_id_works_without_extracted_spell_table(self):
        self.world.client_catalog.spell_passive.side_effect = FileNotFoundError
        self.assertTrue(self.cancel(str(SPELL))["request_sent"])
        self.world.client_catalog.lookup.assert_not_called()
