from dataclasses import replace
import math
from types import SimpleNamespace
import time
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay import sister_mercy, transport_deck, transport_ride, transports
from wowcli.transport_data import CAPTAIN_ELLIS, MERCY_PIER, SISTER_MERCY, Dock, PathNode, Route, world_point


GUID = 0x1FC000000000001D
DOCK = Dock(PathNode(10, 571, (81.62, -3673.60, 0.647), 2, 60), 191503, 251503, 0.961, "Stairway to Mercy")
SHIP = Route(29, SISTER_MERCY, "Pirate boat", "Sister Mercy", 7570, 307638, (DOCK,))


class SisterMercyTests(unittest.TestCase):
    def setUp(self):
        play = SimpleNamespace(objs={}, is_dead=lambda: False, on_taxi=lambda: False, pending_worldport=None,
                               vehicle=False, rooted=False, walk_to=Mock(return_value="ok"), run_speed=lambda: 7.0)
        self.world = SimpleNamespace(map_id=571, play=play, pos=world_point(DOCK, MERCY_PIER), on_transport=False,
                                     transport_local=None, transport_guid=None, board_natural=Mock(),
                                     client_catalog=SimpleNamespace(transport_routes=[SHIP]))
        self.captain = SimpleNamespace(guid=11, deck_attachment=(GUID, (34.69, -0.28, 20.915, 0)), alive=lambda: True)
        self.impostor = SimpleNamespace(guid=12, deck_attachment=None, alive=lambda: True)
        play.objects_of = Mock(return_value=[self.impostor, self.captain])

    def board(self):
        self.world.on_transport = True
        self.world.transport_guid = GUID
        self.world.transport_local = (33.0, -1.2, 20.915, 0)

    def test_island_and_npc_are_discoverable_without_an_overland_shortcut(self):
        route, = transports.snapshot(self.world, [SHIP])
        dock, = route["docks"]
        self.assertEqual(dock["onboard_npcs"], [24910])
        self.assertEqual(dock["boarding_position"], self.world.pos)
        self.assertEqual(list(transport_ride.ride_legs([SHIP])), [])
        self.assertTrue(transport_ride._valid_selector("npc=24910"))
        self.assertGreaterEqual(transport_ride.script_budget(self.world.client_catalog, "187038", "npc=24910"), 308)
        self.assertEqual(transport_ride.script_budget(self.world.client_catalog, "20808", "npc=24910"), 0)

    def test_selects_only_the_captain_on_this_ship_in_local_range(self):
        self.board()
        near = transport_deck.in_reach
        objects = [self.impostor, self.captain]
        self.assertIs(near(self.world, objects, 3), self.captain)
        self.assertIsNone(near(self.world, objects, 1))
        self.assertIsNone(near(self.world, objects, 3, exclude={11}))
        self.assertIsNone(near(self.world, objects, 3, pred=lambda npc: False))
        self.world.transport_guid = GUID + 1
        self.assertIsNone(near(self.world, objects, 3))

    def test_repeated_npc_visit_and_wrong_dock_do_not_move(self):
        visit = lambda selector: sister_mercy.visit(self.world, SHIP, selector, time.monotonic() + 90)
        self.assertEqual(visit("dock=10")["status"], "not_aboard")
        self.assertEqual(visit("dock=1")["status"], "destination_dock_unavailable")
        self.assertEqual(visit("npc=1")["status"], "npc_route_unavailable")
        self.board()
        self.assertEqual(visit("npc=24910")["npc_guid"], "11")
        self.world.play.objects_of.return_value = [self.impostor]
        self.assertEqual(visit("npc=24910")["status"], "onboard_npc_unavailable")
        self.world.play.walk_to.assert_not_called()
        self.world.board_natural.assert_not_called()

    def test_requires_enough_time_and_supported_surfaces_before_boarding(self):
        with (patch.object(sister_mercy, "emit_data"), patch.object(transport_ride, "_docked", return_value=GUID),
              patch.object(sister_mercy.flight_route, "model_data", return_value=None)):
            visit = lambda seconds: sister_mercy.visit(self.world, SHIP, "npc=24910", time.monotonic() + seconds)
            self.assertEqual(visit(2)["status"], "insufficient_time_for_voyage")
            self.world.play.nearest = Mock(return_value=None)
            self.assertEqual(visit(120)["status"], "stairway_unavailable")
            self.world.play.nearest.return_value = SimpleNamespace(pos=(97.52, -3684.33, 2.94))
            self.assertEqual(visit(120)["status"], "deck_path_unavailable")
            self.world.board_natural.assert_not_called()

    def test_sailing_state_rotates_the_deck_offset_and_keeps_the_sample(self):
        self.board()
        old = self.world.pos
        ship = SimpleNamespace(guid=GUID, kind="go", entry=SISTER_MERCY, pos=DOCK.node.position,
                               transport_progress=(300000, 100.0))
        track = SimpleNamespace(pose=Mock(return_value=((100, 250, 1), math.pi / 2)))
        self.world.client_catalog.transport_routes = [replace(SHIP, track=track)]
        self.world.play.objs[GUID] = ship
        with patch.object(transports.time, "monotonic", return_value=111.0):
            value = transports.passenger_fields(self.world)
        track.pose.assert_called_once_with(3362)
        self.assertEqual(value["position_source"], "transport_estimate")
        self.assertLess(math.dist(value["position"], (101.2, 283, 21.915)), 0.001)
        self.assertEqual(self.world.pos, old)
        ship.transport_progress = None
        self.assertEqual(transports.passenger_fields(self.world), {})

    def test_command_reports_an_onboard_arrival(self):
        self.board()
        with patch.object(transport_ride, "emit_data") as emit:
            transport_ride.execute(self.world, ["187038", "npc=24910", "timeout=30"])
        result = emit.call_args.args[2]
        self.assertEqual(result["status"], "arrived")
        self.assertEqual(result["npc_entry"], CAPTAIN_ELLIS)
        self.assertEqual(result["transport_guid"], str(GUID))
        self.assertLess(math.dist(result["deck_position"], self.captain.deck_attachment[1][:3]), 3)
