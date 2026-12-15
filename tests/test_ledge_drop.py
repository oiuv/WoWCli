import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import knockback, ledge_drop


class LedgeDropTests(unittest.TestCase):
    def test_free_fall_and_slow_fall_apply_the_realm_speed_limits(self):
        normal = ledge_drop.Fall(7, 0, 0, False)
        slow = ledge_drop.Fall(7, 0, 0, True)
        origin = (0, 0, 90)
        self.assertAlmostEqual(normal.position(origin, 1)[2], 90 - knockback.GRAVITY / 2)
        self.assertEqual(slow.velocity(1), 7)
        terminal_time = 7 / knockback.GRAVITY
        self.assertAlmostEqual(slow.position(origin, 2)[2], 90 - 3.5 * terminal_time - 7 * (2 - terminal_time))
        self.assertEqual(slow.position(origin, 2)[:2], (14, 0))

    def test_landing_stops_and_reports_only_new_fall_damage(self):
        origin, landing = (0, 0, 22), (10, 0, 0)
        unit = SimpleNamespace(health=1000)
        play = SimpleNamespace(pos_corrected=3, teleport_arrival=None, pending_worldport=None,
                               movement_effects=SimpleNamespace(flags=0), run_speed=lambda: 7,
                               me=lambda: unit, is_dead=lambda: False, knockback=SimpleNamespace(active=False))
        damage = [{"sequence": 5, "cause": "fall", "map_id": 0}]
        world = SimpleNamespace(play=play, char_guid=7, map_id=0, orientation=0, pos=origin,
                                combat_log=SimpleNamespace(sequence=5), environment=SimpleNamespace(damage=damage),
                                move_forward=Mock(), move_stop=Mock(), pump=Mock())
        terrain = SimpleNamespace(default_data_dir=lambda: "data", NavError=RuntimeError)

        def send_fall(pos, *args, **fields):
            world.pos = pos
            if fields.get("landed"):
                unit.health = 800
                damage.extend([{"sequence": 6, "cause": "drowning", "map_id": 0},
                               {"sequence": 7, "cause": "fall", "map_id": 0, "amount": 200}])

        world.move_fall = Mock(side_effect=send_fall)
        with (patch.object(ledge_drop.foot_path, "blocked", return_value=None),
              patch.object(ledge_drop.flight_route, "model_data", return_value=object()),
              patch.object(ledge_drop, "_approach", return_value=("ready", ([0], [origin], origin))),
              patch.object(ledge_drop, "_air", return_value=("ready", (1.5, landing, [(1.5, landing)])))):
            result = ledge_drop._run(world, terrain, 8, 26, False)
        self.assertEqual(result["status"], "landed")
        self.assertEqual(result["position"], landing)
        self.assertTrue(result["landing_packet_sent"])
        self.assertEqual([row["sequence"] for row in result["fall_damage"]], [7])
        self.assertEqual((result["health_before"], result["health_after"]), (1000, 800))
        world.move_stop.assert_called_once_with()

    def test_height_limit_comes_before_movement(self):
        world = SimpleNamespace(play=SimpleNamespace(movement_effects=SimpleNamespace(flags=0),
                                                     run_speed=lambda: 7),
                                pos=(0, 0, 22), orientation=0, map_id=0, move_forward=Mock())
        terrain = SimpleNamespace(default_data_dir=lambda: "data", NavError=RuntimeError)
        route = ([0], [world.pos], world.pos)
        with (patch.object(ledge_drop.foot_path, "blocked", return_value=None),
              patch.object(ledge_drop.flight_route, "model_data", return_value=object()),
              patch.object(ledge_drop, "_approach", return_value=("ready", route)),
              patch.object(ledge_drop.knockback, "landing", return_value=(1.5, (10, 0, 0))),
              patch.object(ledge_drop.jumping, "_walkable", return_value=True)):
            result = ledge_drop._run(world, terrain, 8, 14, False)
        self.assertEqual(result["status"], "drop_too_high")
        self.assertEqual(result["drop_yards"], 22)
        self.assertFalse(result["movement_sent"])
        world.move_forward.assert_not_called()
