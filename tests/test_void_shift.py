import unittest

from wowcli.gameplay.void_shift import _confirmed, _from_effects, _project


class VoidShiftProjectionTests(unittest.TestCase):
    def test_raises_lower_percentage_before_exchanging_unequal_maximum_health(self):
        self.assertEqual(_project({"current": 900, "maximum": 1000}, {"current": 120, "maximum": 1200}),
                         {"caster": 250, "target": 1080})

    def test_when_both_are_low_only_the_lower_percentage_is_raised(self):
        self.assertEqual(_project({"current": 100, "maximum": 1000}, {"current": 240, "maximum": 1200}),
                         {"caster": 200, "target": 300})

    def test_recovers_transferred_health_when_a_later_update_includes_regeneration(self):
        before = {"caster": {"current": 200, "maximum": 1000}, "target": {"current": 1200, "maximum": 1200}}
        after = {"caster": {"current": 1000, "maximum": 1000}, "target": {"current": 335, "maximum": 1200}}
        events = [{"type": "heal", "target_guid": "1", "effective_amount": 800},
                  {"type": "damage", "target_guid": "2", "effective_amount": 900}]
        from_effects = _from_effects(before, {"caster": "1", "target": "2"}, events)
        self.assertEqual(from_effects, {"caster": 1000, "target": 300})
        self.assertTrue(_confirmed(_project(before["caster"], before["target"]), after, from_effects))
