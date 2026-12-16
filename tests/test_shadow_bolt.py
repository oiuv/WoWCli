import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import metamorphosis, shadow_bolt


class ShadowBoltTests(unittest.TestCase):
    def test_glyph_impact_tracks_all_three_components_for_the_requested_target(self):
        main_hit = {"spell_id": shadow_bolt.GLYPH_SPELL, "source_guid": "1", "target_guid": "2",
                    "type": "damage", "method": "spell"}
        first_trigger = dict(main_hit, spell_id=114328)
        second_trigger = dict(main_hit, spell_id=114329)
        fury = {"spell_id": shadow_bolt.FURY_ENERGIZE, "source_guid": "1", "target_guid": "1",
                "type": "energize", "power_type": metamorphosis.FURY_POWER}
        observation = Mock()
        observation.sample.side_effect = [
            [first_trigger, dict(main_hit, target_guid="3")],
            [second_trigger, dict(main_hit, source_guid="4"), fury],
            [main_hit],
            [],
        ]

        def wait_for_effects(collect, timeout, step):
            self.assertFalse(collect())
            self.assertFalse(collect())
            self.assertFalse(collect())
            self.assertTrue(collect())

        world = SimpleNamespace(char_guid=1, play=SimpleNamespace(_wait=wait_for_effects, objs={2: SimpleNamespace(alive=lambda: True)}))
        with patch.object(shadow_bolt.time, "monotonic", side_effect=[0, 0, 0.1, 0.5, 0.8]):
            damage, gains = shadow_bolt._observe(
                world, observation, 2, shadow_bolt.GLYPH_SPELL, True, 8, 0, lambda: True)

        self.assertEqual(damage, [first_trigger, second_trigger, main_hit])
        self.assertEqual(gains, [fury])

    def test_demon_form_shows_the_touch_of_chaos_command_without_casting(self):
        player = SimpleNamespace(shapeshift_form=metamorphosis.FORM)
        play = SimpleNamespace(me=lambda: player, pending_worldport=None, is_dead=lambda: False,
                               on_taxi=lambda: False, known_spells={shadow_bolt.SPELL, shadow_bolt.GLYPH_SPELL})
        world = SimpleNamespace(play=play, char_guid=1, map_id=0, pos=(0, 0, 0), _mguid=lambda: 1, casts=Mock())

        with patch.object(shadow_bolt, "spell_override", return_value={"spell_id": shadow_bolt.GLYPH_SPELL}):
            result = shadow_bolt._run(world, "@target", False, 8, 0, 0, (), ())

        self.assertEqual(result["status"], "replacement_available")
        self.assertEqual(result["command"], "metamorphosis touch")
        self.assertFalse(result["request_sent"])
        world.casts.run.assert_not_called()
