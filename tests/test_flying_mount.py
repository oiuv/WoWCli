import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from navpath.vmap import VMapHit
from wowcli import cli
from wowcli.gameplay import flying_mount as flight


class FlightTriggerTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        world = self.world
        world.map_id, world.char_guid, world.pos = 1, 7, (0., 0., 10.)
        world.emit, world.pump, world.send_packet = Mock(), Mock(), Mock()
        world.move_stop, world.areatrigger = Mock(), Mock()
        world.play.is_dead = Mock(return_value=False)
        world.play.flight.authorized = world.play.flight.airborne = True
        world.play.flight.speed = 28.
        self.terrain = SimpleNamespace(height=lambda *args, **kwargs: [0.])

    def trigger(self, x, z, radius=1.8):
        gate = cli.AreaTrigger(6215, 1, (x, 0., z), 0, radius, (0., 0., 0.), 0.)
        self.world._walk_trigger_tracker = cli.AreaTriggerTracker([gate])

    def fly(self, verb, args, collision=None):
        self.world.play.flight.command(self.world, verb, args, lambda: {"mounted": True}, self.terrain, collision)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_fast_flight_crosses_a_small_volume_once_without_replaying_an_old_arrival(self):
        self.trigger(3, 10)
        self.world.play.teleport_arrival = {"kind": "same_map"}
        result = self.fly("fly-to", ["14,0,10"])
        self.assertEqual(result["status"], "arrived")
        self.assertNotIn("arrival", result)
        self.assertEqual(self.world.areatrigger.call_args_list, [call(6215, entered=True), call(6215, entered=False)])
        self.world.move_stop.assert_called_once()

    def test_teleport_before_and_at_the_endpoint_stops_the_old_leg(self):
        world = self.world

        def pump(_seconds):
            if world.areatrigger.called:
                world.pos = (4., 3., 2.)
                world.play.pos_corrected += 1
                world.play.teleport_arrival = {"kind": "same_map", "map_id": 1, "position": world.pos}

        world.pump.side_effect = pump
        for distance in (3, 30):
            with self.subTest(distance=distance):
                world.pos = (0., 0., 10.)
                world.areatrigger.reset_mock()
                self.trigger(3, 10)
                result = self.fly("fly-to", [f"{distance},0,10"])
                self.assertEqual(result["status"], "teleported")
                self.assertEqual(result["arrival"]["position"], [4., 3., 2.])
                self.assertEqual(result["position"], [4., 3., 2.])
                world.areatrigger.assert_called_once_with(6215, entered=True)
        world.move_stop.assert_not_called()

    def test_landing_on_a_transferred_platform_never_ascends_to_the_roof(self):
        world = self.world
        world.flight_packet = Mock()
        self.terrain.height = lambda *args, **kwargs: [1., 10.4, 132.]
        collision = Mock()
        collision.first_hit.return_value = VMapHit("Platform.wmo", (0., 0., 10.006), None)
        result = self.fly("fly-land", [], collision)
        self.assertEqual((result["status"], result["airborne"], result["mounted"]), ("landed", False, True))
        self.assertEqual(result["position"], [0., 0., 10.])
        world.flight_packet.assert_called_once_with(flight.FALL_LAND, flight.packets.FALL_LAND_FIELDS,
                                                    flags=flight.CAN_FLY)

    def test_landing_on_terrain_below_a_bridge_needs_walkability_and_ground_contact(self):
        self.world.flight_packet = Mock()
        self.terrain.data_dir = "assets"
        for floor, height in ((10.3, None), (10.3, 9.), (9., 10.)):
            with self.subTest(floor=floor, height=height):
                self.terrain.height = lambda *args, **kwargs: [floor, 35.]
                with patch.object(flight.flight_route.water, "ground_at", return_value=height):
                    result = self.fly("fly-land", [])
                self.assertEqual(result["status"], "landing_surface_unavailable")
                self.assertTrue(result["airborne"])
                self.world.flight_packet.assert_not_called()

        self.terrain.height = lambda *args, **kwargs: [10.3, 35.]
        with patch.object(flight.flight_route.water, "ground_at", return_value=10.):
            self.assertEqual(self.fly("fly-land", [])["status"], "landed")
        self.world.flight_packet.assert_called_once()

    def test_vertical_flight_stops_before_landing_when_a_world_transfer_starts(self):
        world = self.world
        self.trigger(0, 6)

        def pump(_seconds):
            if world.areatrigger.called:
                world.play.pending_worldport = 0
                world.play.pos_corrected += 1

        world.flight_packet = Mock()
        world.pump.side_effect = pump
        result = self.fly("fly-land", [])
        self.assertEqual((result["status"], result["target_map_id"]), ("transfer_pending", 0))
        self.assertTrue(all(c.args[0] not in (flight.FALL_LAND, flight.STOP_ASCEND)
                            for c in world.flight_packet.call_args_list))


class FlyingMountTests(unittest.TestCase):
    def test_only_own_permission_updates_flight_and_keeps_root_on_ack(self):
        guid = 0x0700000000001122
        state = flight.Flight()
        world = SimpleNamespace(char_guid=guid, pos=(0.0, 0.0, 25.0),
                                play=SimpleNamespace(rooted=True, pending_worldport=None),
                                flight_packet=Mock())
        state.receive(world, cli.ByteReader(bytes.fromhex("5411000000227706")), flight.SET_CAN_FLY)
        self.assertFalse(state.authorized)
        state.receive(world, cli.ByteReader(bytes.fromhex("5411000000102306")), flight.SET_CAN_FLY)
        state.receive(world, cli.ByteReader(struct.pack("<fI", 17.5, 8) + bytes.fromhex("2c230610")),
                      flight.SET_FLIGHT_SPEED)
        state.acknowledge(world)
        self.assertEqual(state.speed, 17.5)
        self.assertEqual(world.flight_packet.call_args_list[0].kwargs["flags"], flight.CAN_FLY | flight.movement_root.FLAG)
        self.assertEqual(world.flight_packet.call_args_list[1].kwargs["speed"], 17.5)
        state.airborne = True
        state.receive(world, cli.ByteReader(bytes.fromhex("2506110000001023")), flight.UNSET_CAN_FLY)
        self.assertFalse(state.authorized)
        self.assertFalse(state.airborne)

    def hovering_player(self):
        world = SimpleNamespace(char_guid=1, map_id=0, pos=(0., 0., 42.), on_transport=False, _mguid=lambda: 1,
                                npc_services=SimpleNamespace(awaiting_taxi_spline=lambda: False))
        player = world.play = cli.PlayState(world)
        player.flight.authorized = player.flight.airborne = True
        player.objs[2] = SimpleNamespace(entry=49378, kind="unit", guid=2, deck_attachment=None,
                                         position=lambda: (1., 0., 41.))
        return player

    def test_hovering_interaction_does_not_start_a_walk_or_land(self):
        player = self.hovering_player()
        player.walk_to = Mock(return_value="ok")
        for verb in ("goto-npc", "talk", "gossip-open", "quest-list", "accept", "quest-offer", "turnin"):
            with self.subTest(verb=verb):
                target = player.goto_object(verb, [], 49378, ("unit",), 3.5, 30, 10, wait_s=0)
                self.assertIs(target, player.objs[2])
                self.assertEqual(player.flight.flags, flight.CAN_FLY | flight.FLYING)
        player.walk_to.assert_not_called()
        player.flight.airborne = False
        player.goto_object("accept", [], 49378, ("unit",), 3.5, 30, 10)
        player.walk_to.assert_called_once()

    def test_hovering_checks_height_visibility_and_player_control(self):
        player = self.hovering_player()
        player.w.pos = (1., 0., 20.)
        with self.assertRaisesRegex(ValueError, "out-of-range.*distance=21.00.*fly-to"):
            player.goto_object("turnin", [], 49378, ("unit",), 3.5, 30, 10)
        with self.assertRaisesRegex(ValueError, "not-visible"):
            player.goto_object("talk", [], 49378, ("unit",), 3.5, 30, 10, wait_s=0,
                               exclude=(2,), near=(1., 0., 41.))
        with self.assertRaisesRegex(ValueError, "land with fly-land"):
            player.goto_object("use-item", [], 49378, ("unit",), 30., 30, 10)
        player.vehicle = True
        with self.assertRaisesRegex(ValueError, "flight_unavailable"):
            player.goto_object("talk", [], 49378, ("unit",), 30., 30, 10)
        self.assertTrue(player.flight.airborne)

    def test_takeoff_requires_a_server_flight_grant(self):
        state = flight.Flight()
        state.available = Mock(return_value=True)
        world = SimpleNamespace(map_id=0, pos=(0.0, 0.0, 5.0), emit=Mock(), flight_packet=Mock())
        state.command(world, "fly-takeoff", [], lambda: {"mounted": True}, Mock())
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(result["status"], "flight_unavailable")
        world.flight_packet.assert_not_called()

    def test_temporary_wings_require_permission_and_select_the_local_floor(self):
        state = flight.Flight()
        state.available = Mock(return_value=True)
        state._vertical = Mock(return_value=True)
        state._set_airborne = Mock()
        aura = {"spell_id": 133755}
        world = SimpleNamespace(map_id=1098, char_guid=10, pos=(0.0, 0.0, -31.5), emit=Mock(),
                                play=SimpleNamespace(teleport_arrival=None, pending_worldport=None,
                                                     combat=SimpleNamespace(auras={10: {1: (0, aura)}})))
        terrain = SimpleNamespace(height=lambda *_args, **_opts: [-31.7, 151.5])
        collision = SimpleNamespace(first_hit=lambda *_args: None)
        mount = lambda: {"mounted": False}

        state.command(world, "fly-takeoff", ["6"], mount, terrain, collision)
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "flight_unavailable")
        state._vertical.assert_not_called()

        state.authorized, state.speed = True, 16.1
        state.command(world, "fly-takeoff", ["6"], mount, terrain)
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "collision_data_unavailable")
        state._vertical.assert_not_called()

        state.command(world, "fly-takeoff", ["6"], mount, terrain, collision)
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "airborne")
        self.assertAlmostEqual(state._vertical.call_args.args[2][2], -25.7)
        self.assertIsNone(flight._clear_route(terrain, 1098, (0, 0, -25.7), (10, 0, -25.7), local_floor=True))

    def test_route_checks_intermediate_ground_and_missing_data(self):
        terrain = SimpleNamespace(height=lambda _map, x, _y, **opts: [3.0, 10.0] if x == 5.0 else [1.0])
        self.assertEqual(flight._clear_route(terrain, 0, (0, 0, 10), (10, 0, 10)), "terrain_clearance")
        self.assertIsNone(flight._clear_route(terrain, 0, (0, 0, 13), (10, 0, 13)))
        terrain.height = lambda _map, x, _y, **opts: [] if x == 5.0 else [1.0]
        self.assertEqual(flight._clear_route(terrain, 0, (0, 0, 13), (10, 0, 13)), "terrain_unavailable")

    def test_steep_unwalkable_terrain_still_limits_cruise_and_manual_flight(self):
        terrain = SimpleNamespace(height=lambda _, x, y, **kw: [] if x == 5 else [1.],
                                  default_data_dir=lambda: "assets")
        with patch("wowcli.gameplay.flight_route.water.ground_at", return_value=30.) as sample:
            plan = flight.plan_flight(terrain, 571, (0, 0, 1.), (10, 0))
            self.assertEqual(plan["cruise_height"], 55.)
            sample.assert_called_once_with("assets", 571, 5., 0.)
            self.assertEqual(flight._clear_route(terrain, 571, (0, 0, 31), (10, 0, 31)), "terrain_clearance")
            self.assertIsNone(flight._clear_route(terrain, 571, (0, 0, 33), (10, 0, 33)))

    def test_raw_terrain_only_supplies_the_start_of_an_airborne_journey(self):
        terrain = SimpleNamespace(height=lambda _, x, y, **kw: [] if x == 0 else [1.], data_dir="assets")
        with patch("wowcli.gameplay.flight_route.water.ground_at", return_value=10.):
            start = (0, 0, 120.)
            self.assertEqual(flight.plan_flight(terrain, 571, start, (10, 0))["status"], "terrain_unavailable")
            plan = flight.plan_flight(terrain, 571, start, (10, 0), airborne=True)
            self.assertEqual(plan["status"], "planned")
            self.assertEqual(plan["cruise_height"], 120.)
            blocked = flight.plan_flight(terrain, 571, (10, 0, 120.), (0, 0), airborne=True)
            self.assertEqual(blocked["status"], "terrain_unavailable")
            self.assertIsNone(flight._surface(terrain, 571, start))
            self.assertEqual(flight._clear_route(terrain, 571, start, (10, 0, 120.), local_floor=True),
                             "terrain_unavailable")

    def test_unreadable_height_tiles_do_not_open_a_flight_path(self):
        terrain = SimpleNamespace(height=lambda *_args, **kw: [], data_dir="assets")
        for value in (None, float("nan"), struct.error("truncated height data")):
            with self.subTest(value=value), patch("wowcli.gameplay.flight_route.water.ground_at", side_effect=[value]):
                self.assertEqual(flight._clear_route(terrain, 571, (0, 0, 6), (10, 0, 6)), "terrain_unavailable")

    def test_interactive_command_uses_the_mount_display_field(self):
        play = SimpleNamespace(flight=flight.Flight(), me=lambda: None, on_taxi=lambda: False)
        world = SimpleNamespace(play=play, map_id=0, pos=(1.0, 2.0, 3.0), emit=Mock())
        cli.run_verb(world, None, "fly-state", strict=True)
        self.assertEqual(world.emit.call_args.args, ("flight_state",))
        self.assertFalse(json.loads(world.emit.call_args.kwargs["data"])["flight_authorized"])

    def test_route_separates_cruise_altitude_and_destination_surface(self):
        terrain = SimpleNamespace(height=lambda _map, x, _y, **opts: [12.0, 32.0] if x == 5.0 else [10.0])
        start, end = (0.0, 0.0, 10.2), (10.0, 0.0)
        plan = flight.plan_flight(terrain, 0, start, end)
        self.assertEqual(plan["status"], "planned")
        self.assertEqual(plan["waypoints"], [(0.0, 0.0, 57.0), (10.0, 0.0, 57.0), (10.0, 0.0, 10.15)])
        high = flight.plan_flight(terrain, 0, (0.0, 0.0, 90.0), end)
        self.assertEqual(high["cruise_height"], 90.0)
        below = flight.plan_flight(terrain, 0, (0.0, 0.0, 9.5), end)
        self.assertEqual(below["status"], "takeoff_surface_unavailable")


    def test_model_avoidance_builds_a_clear_detour(self):
        terrain = SimpleNamespace(height=lambda _map, _x, _y, **opts: [0.0])

        def hit(_map, start, end):
            if min(start[0], end[0]) < 5 < max(start[0], end[0]):
                fraction = (5 - start[0]) / (end[0] - start[0])
                y = start[1] + (end[1] - start[1]) * fraction
                z = start[2] + (end[2] - start[2]) * fraction
                if abs(y) < 1 and z < 60:
                    return VMapHit("Tower.wmo", (5, y, z), (4, -1, 0, 6, 1, 60))
            return None

        collision = SimpleNamespace(first_hit=hit)
        start = (0, 0, 0.2)
        plan = flight.plan_flight(terrain, 0, start, (10, 0), collision)
        self.assertEqual(plan["status"], "planned")
        self.assertEqual(plan["avoidance"], "detour")
        self.assertEqual(plan["avoided_model"]["model"], "Tower.wmo")
        self.assertGreater(len(plan["waypoints"]), 3)
        route = [start, *plan["waypoints"]]
        for a, b in zip(route, route[1:]):
            self.assertIsNone(flight.flight_route.model_hit(collision, 0, a, b))

    def test_takeoff_is_rejected_when_a_model_blocks_the_vertical_leg(self):
        terrain = SimpleNamespace(height=lambda _map, _x, _y, **opts: [0.0])
        collision = SimpleNamespace(first_hit=lambda _map, a, b: VMapHit("Roof.wmo", (0, 0, 4), None)
                                    if abs(a[0]) < 1 and a[2] < 4 < b[2] else None)
        plan = flight.plan_flight(terrain, 0, (0, 0, 0.2), (10, 0), collision)
        self.assertEqual(plan["status"], "model_clearance")
        self.assertEqual(plan["obstacle"]["model"], "Roof.wmo")
