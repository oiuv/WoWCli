import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import transport_ride, travel
from wowcli.gameplay.area_triggers import AreaTrigger
from wowcli.portal_data import GameObjectPortal, Portal, _gameobject_portals, export_portals
from wowcli.transport_data import Dock, PathNode, Route


def edge(trigger_id, source_map, x, target_map, arrival_x):
    trigger = AreaTrigger(trigger_id, source_map, (x, 0.0, 0.0), 0, 2.0, (0.0, 0.0, 0.0), 0.0)
    return Portal(trigger, str(trigger_id), target_map, (arrival_x, 0.0, 0.0))


class TravelPlannerTests(unittest.TestCase):
    def test_uses_arrival_position_to_choose_the_shorter_next_approach(self):
        portals = [edge(1, 0, 5, 1, 200), edge(2, 0, 12, 1, 3), edge(3, 1, 4, 2, 0)]
        route = travel.plan_route(portals, 0, (0, 0, 0), 2)
        self.assertEqual([portal.trigger.id for portal in route], [2, 3])
        self.assertEqual(travel.plan_route(portals, 0, (0, 0, 0), 0), [])
        self.assertIsNone(travel.plan_route(portals, 0, (0, 0, 0), 9))
        alternate = travel.plan_route(portals, 0, (0, 0, 0), 2, excluded={("area_trigger", 2)})
        self.assertEqual([portal.trigger.id for portal in alternate], [1, 3])

    def test_last_hop_cost_includes_requested_destination(self):
        portals = [edge(1, 0, 4, 2, 900), edge(2, 0, 7, 2, 100)]
        route = travel.plan_route(portals, 0, (0, 0, 0), 2, destination=(101, 0, 0))
        self.assertEqual(route, [portals[1]])

    def test_entering_trigger_without_realm_arrival_is_unconfirmed(self):
        portal = edge(3, 0, 0, 2, 0)
        play = SimpleNamespace(teleport_arrival=None, pending_worldport=None,
                               is_dead=lambda: False, _wait=Mock())
        world = SimpleNamespace(pos=(0, 0, 0), map_id=0, play=play,
                                _observe_walk_area_triggers=Mock())
        self.assertEqual(travel._cross(world, portal, lambda: 10), {"status": "portal_unconfirmed"})
        world._observe_walk_area_triggers.assert_called_once_with()


class PortalExportTests(unittest.TestCase):
    def test_exports_only_teleport_destinations_and_decodes_mysql_labels(self):
        dump = b"""INSERT INTO other_tbl VALUES (5, 'other', 0, 1, 2, 3, 4);
INSERT INTO areatrigger_teleport VALUES
(4354,'Dark Portal',530,-248.113,922.9,84.3497,1.5708),
(221,'Magister\\'s, Terrace',585,5.5e0,-2.25,3,0);
"""
        data = export_portals(dump.splitlines())
        self.assertEqual(data, {"build": 18414, "portals": [
            {"trigger_id": 4354, "name": "Dark Portal", "target_map": 530,
             "destination": [-248.113, 922.9, 84.3497]},
            {"trigger_id": 221, "name": "Magister's, Terrace", "target_map": 585,
             "destination": [5.5, -2.25, 3.0]},
        ]})


class ClickablePortalTests(unittest.TestCase):
    def setUp(self):
        self.portal = GameObjectPortal(7, 195141, 65728, "Portal", 1, (8.0, 0.0, 0.0), 2, (3.0, 4.0, 5.0))

    def test_route_keys_keep_spawn_and_trigger_ids_separate(self):
        crossing = edge(7, 0, 0, 1, 0)
        self.assertEqual(travel.plan_route([crossing, self.portal], 0, (0, 0, 0), 2), [crossing, self.portal])
        self.assertIsNone(travel.plan_route([crossing, self.portal], 0, (0, 0, 0), 2,
                                            excluded={("gameobject", 7)}))

    def test_walks_to_visible_object_before_click_and_confirms_arrival(self):
        item = SimpleNamespace(guid=123, position=lambda: self.portal.entrance)
        play = SimpleNamespace(nearest=Mock(return_value=item), teleport_arrival=None,
                               pending_worldport=None, is_dead=lambda: False)
        world = SimpleNamespace(pos=(0, 0, 0), map_id=1, play=play)

        def walk(goal, *args, **kwargs):
            self.assertTrue(kwargs["require_path"])
            self.assertEqual(goal(), (8.0, 0.0, 0.0))
            world.pos = (6, 0, 0)
            return "ok"

        def click(guid):
            self.assertEqual(guid, item.guid)
            self.assertLessEqual(abs(world.pos[0] - self.portal.entrance[0]), 5)
            world.map_id = 2
            play.teleport_arrival = {"map_id": 2, "kind": "cross_map", "position": self.portal.destination}

        play.walk_to = Mock(side_effect=walk)
        world.gameobject_use = Mock(side_effect=click)
        result = travel._cross_object(world, self.portal, lambda: 10)
        self.assertEqual(result["status"], "arrived")
        world.gameobject_use.assert_called_once_with(item.guid)

    def test_missing_object_is_never_clicked(self):
        play = SimpleNamespace(nearest=Mock(return_value=None), teleport_arrival=None, pending_worldport=None)
        world = SimpleNamespace(pos=self.portal.entrance, map_id=1, play=play, gameobject_use=Mock())
        self.assertEqual(travel._cross_object(world, self.portal, lambda: 10), {"status": "portal_unavailable"})
        world.gameobject_use.assert_not_called()

    def test_only_one_compatible_spell_destination_is_joined(self):
        row = {"spawn_id": 7, "entry": 195141, "spell_id": 65728, "name": "Portal",
               "map_id": 1, "entrance": (8, 0, 0), "targets": [
                   {"effect_index": 0, "target_map": 2, "destination": (3, 4, 5)},
                   {"effect_index": 1, "target_map": 4, "destination": (4, 3, 2)},
               ]}
        self.assertEqual(list(_gameobject_portals([row], {(65728, 0)})), [self.portal])
        self.assertEqual(list(_gameobject_portals([row], {(65728, 0), (65728, 1)})), [])


class TransportRouteTests(unittest.TestCase):
    def setUp(self):
        origin = Dock(PathNode(6, 1, (0.0, 0.0, 0.0), 2, 60), 30_000, 90_000, 0.0)
        target = Dock(PathNode(16, 0, (5.0, 0.0, 0.0), 2, 60), 140_000, 200_000, 0.0)
        route = Route(7, 20808, "Ratchet and Booty Bay", "The Maiden's Fancy", 3015, 231_000, (origin, target))
        self.ship, self.reverse = transport_ride.cross_map_legs([route])

    def test_walk_and_sailing_estimates_choose_a_crossing(self):
        nearby_gate = edge(3, 1, 20, 0, 10)
        distant_gate = edge(4, 1, 1500, 0, 10)
        start, goal = self.ship.entrance, self.ship.destination
        self.assertEqual(travel.plan_route([self.ship, nearby_gate], 1, start, 0, goal), [nearby_gate])
        self.assertEqual(travel.plan_route([self.ship, distant_gate], 1, start, 0, goal), [self.ship])

    def test_mixed_route_uses_the_disembarkation_pier_as_an_arrival(self):
        nearby = edge(5, 0, 4, 530, 10)
        distant = edge(6, 0, 950, 530, 10)
        plan = travel.plan_route([self.reverse, self.ship, distant, nearby], 1, self.ship.entrance, 530)
        self.assertEqual(plan, [self.ship, nearby])
        self.assertEqual(travel._describe(self.ship)["expected_arrival"], self.ship.destination)


    def test_unreachable_pier_allows_replanning_on_land(self):
        gate = edge(4, 1, 1500, 0, 10)
        play = SimpleNamespace(pending_worldport=None, is_dead=lambda: False)
        world = SimpleNamespace(map_id=1, pos=self.ship.entrance, on_transport=False, play=play)

        def cross(world, portal, remaining):
            world.map_id = portal.target_map
            world.pos = portal.destination
            return {"status": "arrived"}

        with patch.object(travel, "_cross_transport", return_value={"status": "pier_unreachable"}), \
                patch.object(travel, "_cross", side_effect=cross):
            result = travel._travel(world, [self.ship, gate], 0, None, 300)
        self.assertEqual(result["status"], "arrived")
        self.assertEqual(result["unavailable_transport_spawns"], [7])
        self.assertEqual([leg["kind"] for leg in result["legs"]], ["transport", "area_trigger"])
