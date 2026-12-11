import unittest

from wowcli.gameplay.violet_hold_crystal import DefenseCast


def _creature_guid(entry, counter):
    return (0xF13 << 52) | (entry << 32) | counter


class DefenseCastTest(unittest.TestCase):
    def test_only_new_defense_system_can_confirm_the_crystal(self):
        intro = _creature_guid(30837, 1)
        unrelated = _creature_guid(30658, 2)
        sphere = _creature_guid(30837, 3)
        watcher = DefenseCast({intro})

        def cast(source, spell_id, hits=()):
            watcher.observe({"caster_guid": str(source), "spell_id": spell_id, "hits": hits})

        cast(intro, 57912, ["192"])
        cast(unrelated, 58152, ["193"])
        self.assertEqual(watcher.result(), {"status": "activation_unconfirmed"})

        cast(sphere, 57886, [str(sphere)])
        cast(sphere, 57912, ["100", "91"])
        cast(_creature_guid(30837, 4), 58152, ["92"])
        self.assertFalse(watcher.result()["final_pulse_observed"])

        cast(sphere, 58152, ["100"])
        self.assertEqual(watcher.result(), {
            "status": "activated", "defense_guid": str(sphere), "spell_ids": [57886, 57912, 58152],
            "final_pulse_observed": True, "hit_guids": ["91", "100"],
        })
