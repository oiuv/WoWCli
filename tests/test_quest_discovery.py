import struct
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import quest_acceptance, quests


class QuestObservationTests(unittest.TestCase):
    def quest_giver(self):
        self.npc = SimpleNamespace(guid=12)
        player = SimpleNamespace(questgiver_hello=Mock(),
                                 offer=None, request_items=None)
        return quests.QuestDiscovery(Mock()), SimpleNamespace(play=player)

    def test_single_turnin_window_is_a_quest_and_keeps_the_offer_available(self):
        discovery, world = self.quest_giver()
        for attr, window, extra in (("offer", "quest_reward", {}),
                                    ("request_items", "quest_request_items", {"can_complete": False}),
                                    ("request_items", "quest_request_items", {"can_complete": True})):
            with self.subTest(window=window, **extra):
                record = {"quest": 5, "title": "Sample", "giver_guid": "12", "items": [], **extra}
                setattr(world.play, attr, record.copy())

                def receive(ready, timeout):
                    self.assertFalse(ready())
                    setattr(world.play, attr, record)
                    self.assertTrue(ready())

                world.play._wait = receive
                self.assertEqual(discovery.list_at(world, self.npc),
                                 [{"quest": 5, "title": "Sample", "window": window, **extra}])
                self.assertIs(getattr(world.play, attr), record)

    def test_quest_list_ignores_old_windows_and_new_replies_from_another_npc(self):
        discovery, world = self.quest_giver()
        world.play.offer = {"quest": 5, "title": "Old", "giver_guid": "12"}

        def receive(ready, timeout):
            world.play.request_items = {"quest": 5, "title": "Other", "giver_guid": "13"}
            self.assertFalse(ready())

        world.play._wait = receive
        with self.assertRaisesRegex(ValueError, "no quest dialog"):
            discovery.list_at(world, self.npc)

    def test_direct_quest_waits_for_log_fields_and_does_not_infer_acceptance_from_flags(self):
        for after, added in (("complete", True), ("incomplete", True), ("none", False)):
            with self.subTest(after=after):
                discovery, world = self.quest_giver()
                log = {}
                player = world.play
                player.quest_log = lambda: log
                player.quest_status = lambda quest: log.get(quest, "none")

                def receive(ready, timeout):
                    if player.quest_details is None:
                        player.quest_details = {"giver_guid": "12", "quest": 5, "title": "Sample",
                                                "flags": quest_acceptance.QUEST_FLAGS_AUTO_ACCEPT}
                        self.assertTrue(ready())
                    else:
                        self.assertFalse(ready())
                        if added:
                            log[5] = after
                        self.assertEqual(ready(), added)

                player._wait = receive
                row, = discovery.observe_list(world, self.npc)["quests"]
                self.assertEqual((row["window"], row["quest_status"], row["added_to_log"]),
                                 ("quest_details", after, added))
                player.questgiver_hello.assert_called_once_with(12)

    def test_menu_keeps_the_greeting_and_reports_only_newly_listed_quests(self):
        discovery, world = self.quest_giver()
        log = {4: "incomplete"}
        world.play.quest_log = lambda: log
        world.play.quest_status = lambda quest: log.get(quest, "none")
        rows = [{"quest": q, "title": "Sample"} for q in (4, 5, 6)]

        def receive(ready, timeout):
            log.update({4: "complete", 6: "incomplete", 7: "incomplete"})
            discovery.menu = {"guid": 12, "greeting": "Hello!", "quests": rows}
            self.assertTrue(ready())

        world.play._wait = receive
        result = discovery.observe_list(world, self.npc)
        self.assertEqual((result["window"], result["greeting"]), ("quest_list", "Hello!"))
        self.assertEqual([(r["quest"], r["quest_status"], r["added_to_log"]) for r in result["quests"]],
                         [(4, "complete", False), (5, "none", False), (6, "incomplete", True)])
        self.assertNotIn("quest_status", rows[0])

    def test_empty_gossip_window_is_a_reply_without_visible_quests(self):
        discovery, world = self.quest_giver()
        world.play.quest_log = lambda: {}
        world.play.questgiver_hello.side_effect = lambda guid: setattr(world, "gossip", {"guid": guid, "quests": []})
        world.play._wait = lambda ready, timeout: self.assertTrue(ready())
        self.assertEqual(discovery.observe_list(world, self.npc), {"window": "gossip", "quests": []})

    def test_poi_keeps_signed_coordinates_and_turn_in_index(self):
        header = BitWriter()
        header.bits(1, 20)
        header.bits(1, 18)
        header.bits(2, 21)
        body = struct.pack("<I5i11I", 0, -120, 44, -118, 46, -1,
                           1, 0, 0, 0, 2, 12, 0, 0, 0, 40, 1)
        decoded = quests.decode_poi(ByteReader(header.flush() + body + struct.pack("<I", 1)))
        self.assertEqual(decoded[40][0]["objective_index"], -1)
        self.assertEqual(decoded[40][0]["points"], [[-120, 44], [-118, 46]])

    def test_quest_map_requests_all_active_ids_once_and_ranks_current_map_markers(self):
        discovery = quests.QuestDiscovery(Mock())
        states = {40: "complete", 41: "incomplete", 42: "incomplete"}
        play = SimpleNamespace(me=lambda: object(), quest_log=lambda: states,
                               quest_status=states.get)
        world = SimpleNamespace(map_id=0, pos=(-122.0, 45.0, 1.0), play=play,
                                send_packet=Mock(), emit=Mock())
        discovery.prime_quests = Mock()
        discovery.quests = {40: {"title": "Report"}, 41: {"title": "Collect"}, 42: {"title": "Search"}}

        def receive(ready, _timeout):
            self.assertFalse(ready())
            discovery.pois.update({
                41: [{"map": 1, "area": 22, "floor": 0, "objective_index": 0, "objective": 38, "blob": 8,
                      "points": [[1, 2]]}],
                42: [],
                40: [{"map": 0, "area": 12, "floor": 2, "objective_index": -1, "objective": 0, "blob": 3,
                      "points": [[-120, 44], [-118, 46], [-120, 44]]}],
            })
            self.assertTrue(ready())

        play._wait = receive
        data = discovery.execute(world, BitWriter, "quest-map", [])
        world.send_packet.assert_called_once_with(quests.QUEST_POI_QUERY,
                                                  bytes([0, 0, 12]) + struct.pack("<3I", 40, 41, 42))
        current, other, empty = data["quests"]
        marker, = current["markers"]
        self.assertEqual((marker["center"], marker["distance_yards"], marker["point_count"]),
                         ([-119.0, 45.0], 3.0, 2))
        self.assertEqual((marker["kind"], marker["floor"], marker["objective_index"]), ("turn-in", 2, -1))
        self.assertEqual((other["marker_status"], other["marker_maps"]), ("filtered", [1]))
        self.assertEqual(empty["marker_status"], "no_markers")

        all_maps = discovery.execute(world, BitWriter, "quest-map", ["map=all", "kind=objective"])
        cross_map, = next(row["markers"] for row in all_maps["quests"] if row["quest"] == 41)
        self.assertIsNone(cross_map["distance_yards"])
        self.assertEqual(cross_map["objective_id"], 38)

    def test_quest_map_does_not_use_stale_markers_when_part_of_the_reply_is_missing(self):
        discovery = quests.QuestDiscovery(Mock())
        states = {40: "complete", 41: "incomplete"}
        play = SimpleNamespace(me=lambda: object(), quest_log=lambda: states, quest_status=states.get)
        world = SimpleNamespace(map_id=0, pos=(0, 0, 1), play=play, send_packet=Mock(), emit=Mock())
        discovery.prime_quests = Mock()
        discovery.pois = {40: [], 41: []}

        def partial(ready, _timeout):
            self.assertFalse(ready())
            discovery.pois[40] = []
            return False

        play._wait = partial
        data = discovery.execute(world, BitWriter, "quest-map", [])
        self.assertEqual((data["status"], data["unconfirmed_quests"]), ("partial", [41]))
        self.assertEqual([row["marker_status"] for row in data["quests"]], ["no_markers", "unconfirmed"])

    def test_go_uses_the_nearer_objective_area(self):
        discovery = quests.QuestDiscovery(Mock())
        discovery.lookup_marker_batch = Mock(return_value={40: [
            {"map": 0, "objective_index": 0, "blob": 1, "points": [[120, 100]]},
            {"map": 0, "objective_index": 0, "blob": 2, "points": [[10, 8], [12, 10]]},
        ]})
        play = SimpleNamespace(walk_to=Mock(return_value="ok"))
        world = SimpleNamespace(map_id=0, pos=(9, 9, 25), play=play, action_budget=lambda _: nullcontext())
        navigation = SimpleNamespace(height=Mock(return_value=[26]))
        visited = discovery.go(world, BitWriter, navigation, 40, 0)
        navigation.height.assert_called_once_with(0, 11, 9, all_levels=True)
        self.assertEqual(visited["destination"], (11, 9, 26))

    def test_quest_route_preview_reports_native_timeout_and_keeps_player_still(self):
        discovery = quests.QuestDiscovery(Mock())
        discovery.lookup_marker_batch = Mock(return_value={40: [
            {"map": 0, "objective_index": 0, "blob": 1, "points": [[120, 100]]},
        ]})
        play = SimpleNamespace(walk_to=Mock(), nav_path=Mock(return_value=(None, "navigation_timeout")))
        world = SimpleNamespace(map_id=0, pos=(9, 9, 25), play=play, action_budget=Mock(return_value=nullcontext()))
        navigation = SimpleNamespace(height=Mock(return_value=[26]))
        result = discovery.go(world, BitWriter, navigation, 40, 0, timeout=2, preview=True)
        self.assertEqual((result["status"], result["preview"], result["position"]),
                         ("navigation_timeout", True, world.pos))
        world.action_budget.assert_called_once_with(2)
        play.walk_to.assert_not_called()

    def test_object_response_keeps_localized_name_and_items(self):
        payload = (struct.pack("<II", 3, 100) + b"Sample Chest\x00" + bytes(6) + struct.pack("<I", 42) + bytes(31 * 4)
                   + struct.pack("<fBII", 1.0, 1, 321, 0))
        value = quests.decode_game_object(ByteReader(b"\x80" + struct.pack("<II", 99, len(payload)) + payload))
        self.assertEqual((value["entry"], value["name"], value["quest_items"]), (99, "Sample Chest", [321]))
        self.assertNotIn("focus_id", value)
        self.assertEqual(value["lock_id"], 42)
        forge = (struct.pack("<II", 8, 123) + b"Forge\x00" + bytes(6) + struct.pack("<II", 3, 10)
                 + bytes(30 * 4) + struct.pack("<fBI", 1., 0, 0))
        focus = quests.decode_game_object(ByteReader(b"\x80" + struct.pack("<II", 99, len(forge)) + forge))
        self.assertEqual((focus["focus_id"], focus["focus_radius"]), (3, 10))
        goober = struct.pack("<I", 10) + payload[4:]
        value = quests.decode_game_object(ByteReader(b"\x80" + struct.pack("<II", 99, len(goober)) + goober))
        self.assertEqual(value["lock_id"], 42)
