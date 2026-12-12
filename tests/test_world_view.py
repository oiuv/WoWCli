import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import (MV_SEQ_PLAYER_MOVE, PlayState, SMSG_PLAYER_MOVE, TrackedObject, UF_ENTRY,
                        UF_GO_BYTES_1, UF_GO_FLAGS, build_movement_body)
from wowcli.transport_data import Dock, PathNode, Route
from wowcli.gameplay.world_view import UnitFields, nearby


class WorldViewTests(unittest.TestCase):
    def test_filter_does_not_query_hidden_or_out_of_range_objects(self):
        def unit(guid, x):
            return SimpleNamespace(guid=guid, entry=300, kind="unit", position=lambda: (x, 0, 0),
                                   vehicle_id=509 if guid == 12 else None,
                                   fields={1: 5}, health=20, max_health=20, alive=lambda: True)

        creature = Mock(return_value={"name": "Sample"})
        world = SimpleNamespace(play=SimpleNamespace(objs={i: unit(i, x)
            for i, x in ((10, 30), (12, 4), (13, 8), (99, 0))}),
            char_guid=99, pos=(0, 0, 0), map_id=0, group_members={},
            quest_discovery=SimpleNamespace(creature=creature))
        result = nearby(world, UnitFields(1, 2, 3), radius=10, kind="unit", entry=300, limit=1)
        self.assertEqual(result["matched"], 2)
        self.assertEqual(result["objects"][0]["guid"], "12")
        self.assertEqual(result["objects"][0]["name"], "Sample")
        self.assertEqual(result["objects"][0]["vehicle_id"], 509)
        creature.assert_called_once_with(world, 300)

    def test_nearby_updates_game_object_state_and_distinguishes_interaction_flags(self):
        gate = TrackedObject(12, 5)
        gate.pos = (4, 0, 0)
        gate.fields.update({UF_ENTRY: 181575, UF_GO_BYTES_1: 0x64FF0A01, UF_GO_FLAGS: 0x640014})
        world = SimpleNamespace(play=SimpleNamespace(objs={12: gate}), char_guid=99, pos=(0, 0, 0),
                                map_id=533, group_members={}, quest_discovery=SimpleNamespace(game_object=Mock(return_value=None)))

        def read():
            return nearby(world, UnitFields(1, 2, 3), radius=10, kind="go", entry=181575)["objects"][0]

        row = read()
        self.assertEqual((row["go_type"], row["go_state"], row["go_flags"]), (10, 1, 0x640014))
        self.assertEqual(row["interaction_blocks"], ["condition", "not_selectable"])
        gate.fields.update({UF_GO_BYTES_1: 0x64FF0A00, UF_GO_FLAGS: 3})
        self.assertEqual(read()["go_state"], 0)
        self.assertEqual(read()["interaction_blocks"], ["in_use", "locked"])
        gate.fields[UF_GO_FLAGS] = 0x28  # Transport and no-despawn are independent.
        self.assertEqual(read()["interaction_blocks"], [])
        del gate.fields[UF_GO_FLAGS]
        self.assertEqual(read()["go_flags"], 0)

    def test_passenger_uses_one_ship_pose_for_world_targets_ship_and_other_players(self):
        ship = TrackedObject(0x1FC000000000001E, 5)
        ship.fields.update({UF_ENTRY: 186371})
        ship.pos = (0., 0., 100.)
        ship.transport_progress = (5000, 1.0)
        dock = Dock(PathNode(1, 571, ship.pos, 2, 60), 0, 60000, 0)
        track = SimpleNamespace(pose=Mock(return_value=((600., 0., 100.), 0)))
        route = Route(30, 186371, "Stolen Zeppelin", "", 3031, 483414, (dock,), track=track)
        passenger = TrackedObject(2, 4)
        passenger.pos = (1., 0., 80.)
        passenger.deck_attachment = (ship.guid, (3., 0., -20., 0.))
        ground = TrackedObject(3, 3)
        ground.pos = (601., 0., 0.)
        ground.fields.update({UF_ENTRY: 23755})
        pier = TrackedObject(4, 3)
        pier.pos = (0., 1., 80.)
        sample = (1., 0., 80.)
        world = SimpleNamespace(on_transport=True, transport_local=(1., 0., -20., 0.),
                                transport_guid=ship.guid, pos=sample, char_guid=99, map_id=571, group_members={},
                                client_catalog=SimpleNamespace(transport_routes=(route,)), quest_discovery=Mock(),
                                play=SimpleNamespace(vehicle=False, objs={o.guid: o for o in (ship, passenger, ground, pier)}))
        world.quest_discovery.game_object.return_value = None
        world.quest_discovery.creature.return_value = None
        result = nearby(world, UnitFields(1, 2, 3), radius=100)
        track.pose.assert_called_once()
        self.assertEqual((result["position"], result["position_source"]), ((601., 0., 80.), "transport_estimate"))
        peer, hull, target = result["objects"]
        self.assertEqual((peer["guid"], peer["position"], peer["distance"]), ("2", (603., 0., 80.), 2))
        self.assertEqual(peer["transport_guid"], str(ship.guid))
        self.assertEqual(hull["position"], (600., 0., 100.))
        self.assertEqual((target["entry"], target["distance"]), (23755, 80))
        self.assertNotIn("position_source", target)
        self.assertEqual((world.pos, ship.pos, passenger.pos), (sample, dock.node.position, sample))

    def test_movement_keeps_the_latest_offset_until_a_passenger_steps_off(self):
        player = TrackedObject(2, 4)
        play = SimpleNamespace(w=SimpleNamespace(), objs={player.guid: player})
        ship = 0x1FC000000000001E

        def send(data):
            body = build_movement_body(MV_SEQ_PLAYER_MOVE, player.guid, 11., -2., 1., 0., transport=data)
            PlayState._on_packet(play, SMSG_PLAYER_MOVE, body)

        for x in (1., 3.):
            offset = (x, -0.5, -17.75, 1.25)
            send((ship, *offset, 20, -1))
            self.assertEqual(player.deck_attachment, (ship, offset))
            self.assertIsNone(player.seated_transport)
        send(None)
        self.assertIsNone(player.deck_attachment)
        self.assertEqual(player.position(), (11., -2., 1.))

    def test_dynamic_area_reports_spell_caster_duration_and_position(self):
        area = TrackedObject(12, 8)
        area.pos = (4, 0, 0)
        area.fields.update({5: 926, 8: 23, 9: 1, 10: 0xFFFFFFFF, 11: 141014})
        world = SimpleNamespace(play=SimpleNamespace(objs={12: area}), char_guid=99, pos=(0, 0, 0),
                                map_id=1098, group_members={})
        fields = UnitFields(1, 2, 3)
        self.assertEqual(nearby(world, fields, radius=10)["objects"], [])
        self.assertEqual(nearby(world, fields, radius=10, kind="area-trigger")["objects"], [{
            "guid": "12", "entry": 926, "kind": "area-trigger", "distance": 4,
            "position": (4, 0, 0), "spell_id": 141014, "caster_guid": str(2**32 + 23),
            "duration_ms": -1,
        }])
