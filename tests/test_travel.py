import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import travel
from wowcli.gameplay.area_triggers import AreaTrigger
from wowcli.portal_data import Portal, export_portals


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
        alternate = travel.plan_route(portals, 0, (0, 0, 0), 2, excluded={2})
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
