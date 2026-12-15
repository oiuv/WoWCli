import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import zen_pilgrimage as zen


class ZenPilgrimageTests(unittest.TestCase):
    def setUp(self):
        play = Mock(char_class=zen.MONK, known_spells={zen.OUTWARD},
                    pending_worldport=None, teleport_arrival=None)
        play.is_dead.return_value = False
        play.on_taxi.return_value = False
        play.combat.blocking_cooldown.return_value = None
        self.world = SimpleNamespace(char_guid=10, map_id=0, pos=(10, 20, 30),
                                     client_catalog=Mock(), emit=Mock(), casts=Mock(),
                                     _mguid=lambda: 10, play=play)
        play.zen_pilgrimage = zen.ZenPilgrimage()

    def test_preview_and_wrong_direction_do_not_cast(self):
        with patch.object(zen, "spell_override", return_value=None):
            cli.run_verb(self.world, SimpleNamespace(), "zen-pilgrimage preview=1", strict=True)
            result = self.world.play.zen_pilgrimage.travel(self.world, True, False, 2)
        self.assertEqual(result["status"], "return_unavailable")
        self.world.casts.run.assert_not_called()

    def test_outward_and_return_match_separate_realm_arrivals(self):
        world = self.world
        start = world.map_id, world.pos
        journey = world.play.zen_pilgrimage

        def arrive(spell, location):
            world.casts.run.return_value = {"status": "executed", "spell_id": spell}

            def notify(ready, timeout):
                self.assertFalse(ready())
                map_id, position = location
                world.play.teleport_arrival = {"map_id": map_id, "position": position,
                                               "kind": "cross_map"}
                world.play.pending_worldport = {"map_id": map_id}
                self.assertFalse(ready())
                world.map_id, world.pos = location
                world.play.pending_worldport = None
                self.assertTrue(ready())

            world.play._wait.side_effect = notify

        arrive(zen.OUTWARD, (zen.PEAK["map_id"], zen.PEAK["position"]))
        with patch.object(zen, "spell_override", return_value=None):
            outward = journey.travel(world, False, False, 2)
        self.assertEqual(outward["status"], "arrived")

        arrive(zen.RETURN, start)
        with patch.object(zen, "spell_override", return_value={"spell_id": zen.RETURN}):
            returned = journey.travel(world, True, False, 2)
        self.assertEqual(returned["status"], "arrived")
        self.assertEqual(returned["arrival"]["position"], start[1])
        self.assertIsNone(journey.departure)
        world.casts.run.assert_called_with(world, zen.OUTWARD, None, 2, check_cooldown=True)
        world.play.combat.blocking_cooldown.assert_called_with(
            world.char_guid, spell_id=zen.RETURN, catalog=world.client_catalog)

    def test_cast_is_not_enough_to_confirm_a_new_landing(self):
        world = self.world
        world.play.teleport_arrival = dict(zen.PEAK, kind="cross_map")
        world.casts.run.return_value = {"status": "executed", "spell_id": zen.OUTWARD}
        with patch.object(zen, "spell_override", return_value=None):
            result = world.play.zen_pilgrimage.travel(world, False, False, 2)
        self.assertEqual(result["status"], "arrival_unconfirmed")
        self.assertIsNone(world.play.zen_pilgrimage.departure)
