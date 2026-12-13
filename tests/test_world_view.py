import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import (BitWriter, MV_SEQ_PLAYER_MOVE, MvReader, PlayState, SMSG_PLAYER_MOVE, TrackedObject,
                        PLAYER_FLAGS_GHOST, UF_ENTRY, UF_GO_BYTES_1, UF_GO_FLAGS, UF_PLAYER_FLAGS, UF_UNIT_HEALTH,
                        build_movement_body, mv_read_create_movement)
from wowcli.transport_data import Dock, PathNode, Route
from wowcli.gameplay import quests
from wowcli.gameplay.social import Contacts
from wowcli.gameplay.world_view import UnitFields, execute, nearby


class WorldViewTests(unittest.TestCase):
    def test_filter_does_not_query_hidden_or_out_of_range_objects(self):
        def unit(guid, x):
            return SimpleNamespace(guid=guid, entry=300, kind="unit", position=lambda: (x, 0, 0),
                                   vehicle_id=509 if guid == 12 else None,
                                   fields={1: 5}, health=20, max_health=20, alive=lambda: True)

        names = Mock(return_value={("unit", 300): "Sample"})
        world = SimpleNamespace(play=SimpleNamespace(objs={i: unit(i, x)
            for i, x in ((10, 30), (12, 4), (13, 8), (99, 0))}),
            char_guid=99, pos=(0, 0, 0), map_id=0, group_members={},
            quest_discovery=SimpleNamespace(template_names=names))
        result = nearby(world, UnitFields(1, 2, 3), radius=10, kind="unit", entry=300, limit=1)
        self.assertEqual(result["matched"], 2)
        self.assertEqual(result["objects"][0]["guid"], "12")
        self.assertEqual(result["objects"][0]["name"], "Sample")
        self.assertEqual(result["objects"][0]["vehicle_id"], 509)
        names.assert_called_once_with(world, [("unit", 300)])

    def test_alive_filter_skips_objects_and_corpses_before_the_limit(self):
        objects = {}
        for guid, kind, hp in [(1, 5, 0), (2, 3, 0), (3, 3, 34), (4, 3, 35), (5, 4, 1)]:
            obj = objects[guid] = TrackedObject(guid, kind)
            obj.pos = (guid, 0., 0.)
            obj.fields.update({UF_ENTRY: 300, UF_UNIT_HEALTH: hp})
        objects[5].fields[UF_PLAYER_FLAGS] = PLAYER_FLAGS_GHOST
        world = SimpleNamespace(play=SimpleNamespace(objs=objects), map_id=1, pos=(0, 0, 0),
                                char_guid=99, group_members={}, social=Contacts(), emit=Mock(),
                                quest_discovery=SimpleNamespace(template_names=Mock(return_value={})))
        fields = UnitFields(1, 2, 3)
        execute(world, fields, [], {"alive": "1", "limit": "1"})
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(result["matched"], 2)
        self.assertEqual([row["guid"] for row in result["objects"]], ["3"])
        rows = nearby(world, fields, 10, alive=False)["objects"]
        self.assertEqual([row["guid"] for row in rows], ["2", "5"])
        self.assertTrue(rows[-1]["ghost"])
        for options in [{"alive": "2"}, {"kind": "go", "alive": "1"}, {"kind": "area-trigger", "alive": "0"}]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                execute(world, fields, [], options)

    def test_batch_lookups_keep_one_snapshot_and_do_not_retry_a_missing_name(self):
        play = SimpleNamespace(objs={}, _wait=Mock())
        cache = quests.QuestDiscovery(None)
        world = SimpleNamespace(play=play, map_id=1, pos=(0, 0, 0), char_guid=99, group_members={},
                                quest_discovery=cache, send_packet=Mock())
        for guid, kind, entry in [(1, 3, 90), (2, 3, 90), (3, 5, 90), (4, 5, 91)]:
            obj = play.objs[guid] = TrackedObject(guid, kind)
            obj.pos = (guid, 0., 0.)
            obj.fields.update({UF_ENTRY: entry, UF_UNIT_HEALTH: 35})

        def update(ready, timeout):
            play.objs[1].fields[UF_UNIT_HEALTH] = 0
            play.objs.clear()
            cache.creatures[90] = {"name": "Vendor"}
            return False

        play._wait.side_effect = update
        rows = nearby(world, UnitFields(1, 2, 3), 20, limit=3)["objects"]
        self.assertEqual([row["name"] for row in rows], ["Vendor", "Vendor", None])
        self.assertTrue(rows[0]["alive"])
        self.assertEqual(rows[0]["health"], 35)
        self.assertEqual([c.args[0] for c in world.send_packet.call_args_list],
                         [quests.CREATURE_QUERY, quests.GAME_OBJECT_QUERY])
        play._wait.assert_called_once()

    def test_aura_filter_precedes_limit_and_distinguishes_missing_from_unknown(self):
        def unit(guid, kind="unit"):
            return SimpleNamespace(guid=guid, entry=300, kind=kind, position=lambda: (guid, 0, 0),
                                   vehicle_id=None, fields={}, health=20, max_health=20, alive=lambda: True)

        def snapshot(guid):
            row = {"spell_id": 17743 if guid in (3, 4) else 55, "caster_guid": str(guid), "flags": 2}
            return {"aura_baseline_received": guid in (2, 4), "auras": [row]}

        fields = UnitFields(1, 2, 3)
        combat = Mock()
        combat.snapshot.side_effect = snapshot
        catalog = Mock()
        catalog.lookup.return_value = {"name": "Sleep"}
        catalog.spell_dispel_type.return_value = 0
        objects = {guid: unit(guid) for guid in (1, 2, 3, 4, 12)}
        objects[5] = unit(5, "go")
        world = SimpleNamespace(play=SimpleNamespace(objs=objects, combat=combat), client_catalog=catalog,
                                char_guid=99, pos=(0, 0, 0), map_id=0, group_members={},
                                quest_discovery=SimpleNamespace(template_names=Mock(return_value={})))
        result = nearby(world, fields, 10, aura=17743, limit=1)
        self.assertEqual(result["matched"], 2)
        self.assertEqual(result["aura_filter"], {"spell_id": 17743, "without": False, "unknown": 1})
        self.assertEqual(result["objects"][0]["guid"], "3")
        self.assertFalse(result["objects"][0]["aura_baseline_received"])
        self.assertEqual(result["objects"][0]["matching_auras"][0]["name"], "Sleep")
        self.assertEqual(combat.snapshot.call_count, 4)
        catalog.lookup.assert_called_once_with("spell", 17743)
        result = nearby(world, fields, 10, aura=17743, without=True)
        self.assertEqual([obj["guid"] for obj in result["objects"]], ["2"])
        self.assertEqual(result["aura_filter"], {"spell_id": 17743, "without": True, "unknown": 1})
        self.assertEqual(result["objects"][0]["matching_auras"], [])

    def test_reject_inapplicable_or_ambiguous_aura_filters(self):
        for options in ({"aura": "0"}, {"without-aura": "-1"}, {"aura": "4294967296"},
                        {"aura": "1", "without-aura": "2"}, {"kind": "go", "aura": "1"},
                        {"kind": "area-trigger", "without-aura": "2"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                execute(None, None, [], options)

    def test_player_names_are_resolved_only_for_visible_results_and_cached_across_scans(self):
        objects = {}
        for guid, distance in ((1, 0), (2, 3), (3, 2), (4, 9), (5, 18)):
            objects[guid] = TrackedObject(guid, 4)
            objects[guid].pos = (distance, 0, 0)
        world = SimpleNamespace(play=SimpleNamespace(objs=objects, _wait=lambda cond, timeout: cond()),
                                char_guid=1, pos=(0, 0, 0), map_id=1, group_members={"ally": 2},
                                social=Contacts(), query_player_name=Mock())
        world.query_player_name.side_effect = lambda guid: world.social.names.update({guid: "Liora"})
        fields = UnitFields(1, 2, 3)
        self.assertIsNone(nearby(world, fields, 10)["objects"][0]["name"])
        world.query_player_name.assert_not_called()
        for kind in ("player", "player", None):
            result = nearby(world, fields, 10, kind=kind, limit=2)
            self.assertEqual(result["matched"], 3)
            self.assertEqual([row["name"] for row in result["objects"]], ["Liora", "ally"])
        world.query_player_name.assert_called_once_with(3)

    def test_missing_player_name_still_reports_the_guid(self):
        player = TrackedObject(2, 4)
        player.pos = (1, 0, 0)
        world = SimpleNamespace(play=SimpleNamespace(objs={2: player}, _wait=lambda cond, timeout: False),
                                char_guid=1, pos=(0, 0, 0), map_id=1, group_members={},
                                social=Contacts(), query_player_name=Mock())
        row = nearby(world, UnitFields(1, 2, 3), 10, kind="player")["objects"][0]
        self.assertEqual(row["guid"], "2")
        self.assertIsNone(row["name"])

    def test_nearby_player_distinguishes_a_ghost_from_a_survivor_at_one_health(self):
        player = TrackedObject(42, 4)
        player.pos = (2., 0., 0.)
        world = SimpleNamespace(play=SimpleNamespace(objs={42: player}), char_guid=99,
                                pos=(0., 0., 0.), map_id=1050, group_members={"ally": 42}, social=Contacts())
        for hp, flags, expected in ((0, 0, (False, False)), (1, PLAYER_FLAGS_GHOST | 1, (False, True)),
                                    (1, 1, (True, False)), (900, 0, (True, False))):
            with self.subTest(hp=hp, flags=flags):
                player.fields.update({UF_UNIT_HEALTH: hp, UF_PLAYER_FLAGS: flags})
                row = nearby(world, UnitFields(1, 2, 3), radius=10, kind="player")["objects"][0]
                self.assertEqual((row["alive"], row["ghost"]), expected)
                self.assertEqual(row["health"], hp)

    def test_player_ghost_flag_only_applies_to_players(self):
        creature = TrackedObject(43, 3)
        creature.fields.update({UF_UNIT_HEALTH: 1, UF_PLAYER_FLAGS: PLAYER_FLAGS_GHOST})
        self.assertFalse(creature.is_ghost())
        self.assertTrue(creature.alive())

    def test_nearby_updates_game_object_state_and_distinguishes_interaction_flags(self):
        gate = TrackedObject(12, 5)
        gate.pos = (4, 0, 0)
        gate.fields.update({UF_ENTRY: 181575, UF_GO_BYTES_1: 0x64FF0A01, UF_GO_FLAGS: 0x640014})
        world = SimpleNamespace(play=SimpleNamespace(objs={12: gate}), char_guid=99, pos=(0, 0, 0),
                                map_id=533, group_members={},
                                quest_discovery=SimpleNamespace(template_names=Mock(return_value={})))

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

    def test_game_object_create_retains_deck_offset_and_initial_world_position(self):
        guid = 0x1FC0102000300018
        raw = guid.to_bytes(8, "little")

        def sequence(*order):
            return bytes(raw[i] ^ 1 for i in order if raw[i])

        for time2, time3 in ((False, False), (False, True), (True, False), (True, True)):
            bits = BitWriter()
            bits.bits(0, 39)
            bits.bits(0b101, 3)  # transport position, unused, stationary position
            for i in (4, 1, 0):
                bits.bit(raw[i])
            bits.bit(time2)
            for i in (6, 5, 3, 2, 7):
                bits.bit(raw[i])
            bits.bit(time3)
            packet = bits.flush() + (struct.pack("<I", 15) if time2 else b"")
            packet += struct.pack("<fbf", 18.25, -1, 3.0) + sequence(2, 4, 1)
            packet += struct.pack("<I", 21) if time3 else b""
            packet += struct.pack("<Iff", 9050, 1.5, 20.5) + sequence(6, 0, 5, 3, 7)
            packet += struct.pack("<4f", -140., 443., 0.75, 1096.)
            reader = MvReader(packet)
            movement = mv_read_create_movement(reader)
            self.assertEqual(reader.p, len(packet))
            self.assertEqual((movement["transport_time"], movement["transport_seat"]), (9050, -1))
            world = SimpleNamespace(char_guid=99)
            play = PlayState(world)
            play._on_create(3, 5, movement, {UF_ENTRY: 204279})
            rope = play.objs[3]
            self.assertEqual(rope.deck_attachment, (guid, (3., 18.25, 20.5, 1.5)))
            self.assertEqual(rope.position(), (1096., -140., 443.))

    def test_quest_object_moves_with_its_ship_and_stays_within_the_same_radius(self):
        ship = TrackedObject(0x1FC0000000000018, 5)
        ship.fields[UF_ENTRY] = 204018
        ship.pos, ship.transport_progress = (1280., -195., 422.), (1000, 1.)
        track = SimpleNamespace(pose=Mock(side_effect=[(ship.pos, 0.), ((990., -152., 422.), 1.5)]),
                                map_at=lambda t: 646)
        route = Route(24, 204018, "Gunship", "", 8254, 177974, (), track=track, patrol_map=646)
        rope = TrackedObject(12, 5)
        rope.pos = (1096., -140., 443.)
        rope.fields[UF_ENTRY] = 204279
        rope.observe_transport({"transport": ship.guid, "transport_local": (3., 18., 20., 1.5)})
        world = SimpleNamespace(on_transport=True, transport_local=(0., 14., 20., 0.), transport_guid=ship.guid,
                                pos=(0., 0., 0.), char_guid=99, map_id=646, group_members={},
                                client_catalog=SimpleNamespace(transport_routes=(route,)), quest_discovery=Mock(),
                                play=SimpleNamespace(vehicle=False, objs={ship.guid: ship, rope.guid: rope}))
        world.quest_discovery.template_names.return_value = {}
        rows = [nearby(world, UnitFields(1, 2, 3), 5.1, "go", 204279)["objects"][0] for _ in range(2)]
        self.assertNotEqual(rows[0]["position"], rows[1]["position"])
        self.assertEqual([row["distance"] for row in rows], [5., 5.])
        self.assertEqual(rows[0]["deck_position"], (3., 18., 20.))
        self.assertEqual(rope.pos, (1096., -140., 443.))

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
                                social=SimpleNamespace(names={2: "Passenger"}),
                                client_catalog=SimpleNamespace(transport_routes=(route,)), quest_discovery=Mock(),
                                play=SimpleNamespace(vehicle=False, objs={o.guid: o for o in (ship, passenger, ground, pier)}))
        world.quest_discovery.template_names.return_value = {}
        result = nearby(world, UnitFields(1, 2, 3), radius=100)
        track.pose.assert_called_once()
        self.assertEqual((result["position"], result["position_source"]), ((601., 0., 80.), "transport_estimate"))
        peer, hull, target = result["objects"]
        self.assertEqual((peer["guid"], peer["position"], peer["distance"]), ("2", (603., 0., 80.), 2))
        self.assertEqual(peer["transport_guid"], str(ship.guid))
        self.assertEqual(peer["name"], "Passenger")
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
