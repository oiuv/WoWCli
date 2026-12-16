import unittest
from types import SimpleNamespace

from wowcli.gameplay import metamorphosis


class MetamorphosisTests(unittest.TestCase):
    def test_form_waits_for_shapeshift_and_both_auras(self):
        player = SimpleNamespace(shapeshift_form=0)
        combat = SimpleNamespace(auras={10: {}})
        world = SimpleNamespace(char_guid=10, play=SimpleNamespace(combat=combat))

        def status():
            return metamorphosis._form(world, player)[0]

        self.assertEqual(status(), "inactive")
        player.shapeshift_form = metamorphosis.FORM
        self.assertEqual(status(), "transitioning")
        for slot, spell in enumerate((metamorphosis.SPELL, metamorphosis.OVERRIDES)):
            combat.auras[10][slot] = (
                20, {"spell_id": spell, "caster_guid": "10", "remaining_ms": None},
            )
        self.assertEqual(status(), "active")
        combat.auras[10].clear()
        player.shapeshift_form = 23
        self.assertEqual(status(), "other_form")

    def test_extension_compares_expirations_instead_of_remaining_durations(self):
        original = (0, 10.0, {"remaining_ms": 9000})
        extended = (0, 12.0, {"remaining_ms": 13000})
        countdown = (0, 12.0, {"remaining_ms": 7000})

        self.assertEqual(metamorphosis._extension(original, extended), 6000)
        self.assertEqual(metamorphosis._extension(original, countdown), 0)
        self.assertIsNone(metamorphosis._extension(None, extended))
