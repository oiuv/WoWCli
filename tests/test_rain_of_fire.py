import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.gameplay import rain_of_fire
from wowcli.gameplay.combat_log import CombatLog


class RainOfFireTests(unittest.TestCase):
    def test_damage_keeps_repeated_hits_from_this_caster_after_checkpoint(self):
        def event(sequence, caster="5", spell=104233, kind="damage"):
            return {"type": kind, "source_guid": caster, "spell_id": spell, "sequence": sequence}

        log = CombatLog()
        log.events.extend([event(7), event(8), event(9, caster="6"),
                           event(10, spell=42223), event(11, kind="miss"), event(12)])
        received = log.spell_damage_since("5", 104233, 7)

        self.assertEqual(received, [event(8), event(12)])

    def test_aftermath_identifies_destruction_when_catalog_is_unavailable(self):
        world = SimpleNamespace()
        with patch.object(rain_of_fire, "spell_override", return_value=None), patch.object(
            rain_of_fire.auras, "active_self_aura", return_value=(1, 0, {"spell_id": rain_of_fire.AFTERMATH}),
        ):
            self.assertEqual(rain_of_fire._variant(world),
                             {"spell_id": rain_of_fire.DESTRUCTION, "override_aura_id": rain_of_fire.AFTERMATH})
