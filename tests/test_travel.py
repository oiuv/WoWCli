import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import ByteReader, PlayState, TrackedObject
from wowcli.creature_portals import CreaturePortal, export_creature_portals, load_creature_portals
from wowcli.gameplay import game_error, transfer_abort, transport_ride, travel
from wowcli.gameplay.area_triggers import AreaTrigger, AreaTriggerTracker, decode_denial
from wowcli.gameobject_portals import LOCAL_DEVICES, export_objects
from wowcli.gossip_portals import GossipPortal, export_gossip_portals, load_gossip_portals
from wowcli.portal_data import FILENAME, GameObjectPortal, Portal, _gameobject_portals, export_portals, load_portals, read_dump
from wowcli.transport_data import Dock, PathNode, Route


def edge(trigger_id, source_map, x, target_map, arrival_x):
    trigger = AreaTrigger(trigger_id, source_map, (x, 0.0, 0.0), 0, 2.0, (0.0, 0.0, 0.0), 0.0)
    return Portal(trigger, str(trigger_id), target_map, (arrival_x, 0.0, 0.0))


class TravelPlannerTests(unittest.TestCase):
    def test_portal_approach_detours_around_a_trigger_between_mesh_vertices(self):
        start, waypoint, end = (0, 0, 0), (5, 5, 0), (10, 0, 0)
        trigger = AreaTrigger(6487, 644, (5.5, 0, 0), 1, 0, (0.2, 4, 4), 0)
        nav_path = Mock(side_effect=lambda a, b, **_: ([a, b], "ok"))
        path, status = travel._path_around_trigger(nav_path, trigger, start, end, waypoint)
        self.assertEqual(status, "ok")
        self.assertIn(waypoint, path)
        self.assertFalse(trigger.crosses_path(path))

        nav_path.reset_mock()
        self.assertEqual(travel._path_around_trigger(nav_path, trigger, waypoint, end, start), ([waypoint, end], "ok"))
        nav_path.assert_called_once_with(waypoint, end, allow_partial=False)
        self.assertEqual(travel._path_around_trigger(nav_path, trigger, start, end, (5, 0, 0)), (None, "nopath"))

    def test_uses_arrival_position_to_choose_the_shorter_next_approach(self):
        portals = [edge(1, 0, 5, 1, 200), edge(2, 0, 12, 1, 3), edge(3, 1, 4, 2, 0)]
        route = travel.plan_route(portals, 0, (0, 0, 0), 2)
        self.assertEqual([portal.trigger.id for portal in route], [2, 3])
        self.assertEqual(travel.plan_route(portals, 0, (0, 0, 0), 0), [])
        self.assertIsNone(travel.plan_route(portals, 0, (0, 0, 0), 9))
        alternate = travel.plan_route(portals, 0, (0, 0, 0), 2, excluded={("area_trigger", 2)})
        self.assertEqual([portal.trigger.id for portal in alternate], [1, 3])

    def test_nearby_gate_prunes_remote_mesh_queries_and_long_direct_walk(self):
        close = edge(1, 571, 5, 571, 500)
        far = [edge(n, 571, 1000 + n, 571, 500) for n in range(2, 22)]
        calls = []

        def distance(a, b):
            calls.append((a[0], b[0]))
            return abs(a[0] - b[0])

        route = travel.plan_route([*far, close], 571, (0, 0, 0), 571, (504, 0, 0), walk_distance=distance)
        self.assertEqual(route, [close])
        self.assertEqual(calls, [(0, 5), (500, 504)])

    def test_shorter_estimate_cannot_hide_a_better_walkable_gate(self):
        first = edge(1, 571, 3, 571, 99)
        second = edge(2, 571, 6, 571, 96)
        for detour in (float("inf"), 35):
            def distance(a, b):
                if b == first.entrance:
                    return detour
                return abs(a[0] - b[0])

            route = travel.plan_route([first, second], 571, (0, 0, 0), 571, (100, 0, 0), walk_distance=distance)
            self.assertEqual(route, [second])

    def test_only_confirmed_approach_can_price_a_connecting_leg(self):
        first = edge(1, 571, 3, 571, 50)
        second = edge(2, 571, 8, 571, 90)
        final = edge(3, 571, 51, 571, 200)

        def distance(a, b):
            if a == first.destination and b == final.entrance:
                return float("inf")
            return abs(a[0] - b[0])

        route = travel.plan_route([first, second, final], 571, (0, 0, 0), 571, (201, 0, 0), walk_distance=distance)
        self.assertEqual(route, [second, final])

    def test_last_hop_cost_includes_requested_destination(self):
        portals = [edge(1, 0, 4, 2, 900), edge(2, 0, 7, 2, 100)]
        route = travel.plan_route(portals, 0, (0, 0, 0), 2, destination=(101, 0, 0))
        self.assertEqual(route, [portals[1]])

    def test_box_door_checks_an_inside_face_when_the_center_is_off_mesh(self):
        start = (-11217.1, 1618.95, 33.36)
        door = AreaTrigger(78, 0, (-11207.3, 1684.24, 26.907), 1, 0, (14, 9.9, 9), 6.256)
        landing = (-11207.407, 1680.281, 24.77)

        def path(origin, goal, *, allow_partial):
            self.assertFalse(allow_partial)
            if abs(goal[0] - landing[0]) < 0.01 and abs(goal[1] - landing[1]) < 0.01:
                self.assertTrue(door.contains(goal))
                return [origin, landing], "ok"
            return None, "nopath"

        world = SimpleNamespace(play=SimpleNamespace(nav_path=path))
        self.assertEqual(travel.reachable_trigger(world, door, start), landing)
        world.play.nav_path = lambda *a, **kw: ([start], "ok")
        self.assertIsNone(travel.reachable_trigger(world, door, start))

    def test_shallow_trigger_reuses_the_lower_lift_during_approach(self):
        start = (0, -10, 125.146)
        trigger = AreaTrigger(4560, 530, (0, 0, 125.240), 1, 0, (8.333, 9.583, 0.4444), 0)
        portal = Portal(trigger, "Legion Teleporter", 530, (-100, 100, 201.25), spell_id=37387)
        events = []

        def nav_path(origin, goal, *, allow_partial=False, z_lift=0.5):
            return [origin, (*goal[:2], 125.141 + z_lift)], "ok"

        def walk(goal, _range, _verb, _args, *, pathfinder, allow_ground_links, defer_area_trigger, **kwargs):
            self.assertFalse(allow_ground_links)
            self.assertEqual(defer_area_trigger, trigger.id)
            path, _ = pathfinder(start, goal())
            self.assertTrue(trigger.contains(path[-1]))
            world.pos = path[-1]
            events.append("stopped")
            return "ok"

        def observe():
            self.assertEqual(events, ["stopped", 0.25])
            self.assertTrue(trigger.contains(world.pos))
            play.teleport_arrival = {"map_id": 530, "kind": "same_map", "position": portal.destination}

        play = SimpleNamespace(nav_path=Mock(side_effect=nav_path), walk_to=walk, is_dead=lambda: False,
                               teleport_arrival=None, transfer_aborts={}, pending_worldport=None)
        world = SimpleNamespace(pos=start, map_id=530, play=play, pump=events.append, _observe_walk_area_triggers=observe)
        self.assertEqual(travel._cross(world, portal, lambda: 10)["status"], "arrived")
        self.assertEqual([call.kwargs["z_lift"] for call in play.nav_path.call_args_list], [0.1111, 0.1111])

    def test_entering_trigger_without_realm_arrival_is_unconfirmed(self):
        portal = edge(3, 0, 0, 2, 0)
        play = SimpleNamespace(cross_map_arrival=None, pending_worldport=None, transfer_aborts={},
                               is_dead=lambda: False, _wait=Mock())
        world = SimpleNamespace(pos=(0, 0, 0), map_id=0, play=play,
                                _observe_walk_area_triggers=Mock())
        self.assertEqual(travel._cross(world, portal, lambda: 10), {"status": "portal_unconfirmed"})
        world._observe_walk_area_triggers.assert_called_once_with()

    def test_voltarus_exit_walks_out_only_if_entry_did_not_already_transfer(self):
        portal = edge(5061, 571, 0, 571, 20)
        self.assertEqual(travel.describe_leg(portal)["movement"], "enter_then_leave")
        for on_entry in (True, False):
            with self.subTest(on_entry=on_entry):
                tracker = AreaTriggerTracker([portal.trigger])
                moves = []
                play = SimpleNamespace(teleport_arrival=None, pending_worldport=None, transfer_aborts={},
                                       is_dead=lambda: False, nav_path=lambda a, b, **kw: ([a, b], "ok"))
                world = SimpleNamespace(map_id=571, pos=(0, 0, 0), play=play, _walk_trigger_tracker=tracker)

                def observe():
                    moves.extend(tracker.observe(world.map_id, world.pos))

                def transfer():
                    world.pos = portal.destination
                    play.teleport_arrival = {"map_id": 571, "kind": "same_map", "position": world.pos}

                def walk(goal, *args, **kwargs):
                    self.assertTrue(kwargs["require_path"])
                    world.pos = goal()
                    observe()
                    transfer()
                    return "abort"

                world._observe_walk_area_triggers = observe
                world.pump = lambda dt: transfer() if on_entry else None
                play.walk_to = walk
                self.assertEqual(travel._cross(world, portal, lambda: 12)["status"], "arrived")
                self.assertEqual(moves, [(5061, True)] if on_entry else [(5061, True), (5061, False)])

    def test_voltarus_downward_route_requires_the_verified_entry_script(self):
        dump = """INSERT INTO areatrigger_teleport VALUES
(5051,'Up',571,6183.08,-2012.55,404.264,0),
(5061,'Down',571,6179.99,-2023.06,245.26,0),
(5079,'Up',571,6173.23,-2028.86,455.793,0),
(5080,'Down',571,6166.97,-2016.03,411.954,0);
INSERT INTO areatrigger_scripts VALUES (5061,'SmartTrigger'),(5080,'another_script');
"""
        with TemporaryDirectory() as root:
            source = Path(root) / "world.sql"
            source.write_text(dump, encoding="utf-8")
            (Path(root) / FILENAME).write_text(json.dumps(read_dump(source)), encoding="utf-8")
            triggers = [edge(i, 571, 0, 571, 5).trigger for i in (5051, 5061, 5079, 5080)]
            portals = load_portals(Path(root), triggers)
        self.assertEqual([(p.trigger.id, p.transfer_on_exit) for p in portals],
                         [(5051, False), (5061, True), (5079, False)])

    def test_retry_inside_a_portal_walks_out_and_only_returns_when_needed(self):
        portal = edge(12, 0, 0, 939, 5)
        for transfer_on_leave in (True, False):
            with self.subTest(transfer_on_leave=transfer_on_leave):
                tracker = AreaTriggerTracker([portal.trigger])
                start = (0, 0, 0)
                self.assertEqual(tracker.observe(0, start), [(12, True)])
                play = SimpleNamespace(cross_map_arrival=None, pending_worldport=None, transfer_aborts={},
                                       is_dead=lambda: False, _wait=lambda ready, _: ready(),
                                       nav_path=lambda a, b, **kw: ([a, b], "ok"))
                world = SimpleNamespace(map_id=0, pos=start, play=play, _walk_trigger_tracker=tracker,
                                        _observe_walk_area_triggers=Mock())
                moves = []

                def walk(goal, *args, **kwargs):
                    self.assertTrue(kwargs["require_path"])
                    world.pos = goal()
                    moves.extend(tracker.observe(world.map_id, world.pos))
                    if transfer_on_leave or len(moves) == 2:
                        world.map_id, world.pos = 939, portal.destination
                        play.cross_map_arrival = {"map_id": 939, "kind": "cross_map", "position": world.pos}
                    return "ok"

                play.walk_to = walk
                self.assertEqual(travel._cross(world, portal, lambda: 12)["status"], "arrived")
                self.assertEqual(moves, [(12, False)] if transfer_on_leave else [(12, False), (12, True)])
                world._observe_walk_area_triggers.assert_not_called()

    def test_retry_without_a_walkable_exit_never_sends_a_duplicate_enter(self):
        portal = edge(12, 0, 0, 939, 5)
        tracker = AreaTriggerTracker([portal.trigger])
        tracker.observe(0, (0, 0, 0))
        play = SimpleNamespace(cross_map_arrival=None, transfer_aborts={}, walk_to=Mock(),
                               nav_path=lambda *a, **kw: (None, "nopath"))
        world = SimpleNamespace(map_id=0, pos=(0, 0, 0), play=play, _walk_trigger_tracker=tracker,
                                _observe_walk_area_triggers=Mock())
        self.assertEqual(travel._cross(world, portal, lambda: 12), {"status": "trigger_exit_unreachable"})
        play.walk_to.assert_not_called()
        world._observe_walk_area_triggers.assert_not_called()

    def test_game_errors_preserve_unknown_codes_and_optional_arguments(self):
        code = bytes.fromhex("EF 03 00 00")
        for args, first, second in (("", None, None), ("00", None, None), ("80 07 00 00 00", 7, None),
                                    ("40 08 00 00 00", None, 8), ("C0 07 00 00 00 08 00 00 00", 7, 8)):
            self.assertEqual(game_error.decode(ByteReader(code + bytes.fromhex(args))),
                             {"error_code": 1007, "argument1": first, "argument2": second})
        with self.assertRaises(ValueError):
            game_error.decode(ByteReader(code + b"\x00\x01"))

    def test_trigger_denials_are_scoped_and_keep_more_specific_entry_errors(self):
        portal = edge(9245, 870, 0, 1136, 0)
        world = SimpleNamespace(pos=(0, 0, 0), map_id=870, emit=Mock(), challenge_mode=Mock(),
                                _observe_walk_area_triggers=Mock())
        play = world.play = PlayState(world)
        play.is_dead = Mock(return_value=False)
        raw = (9245).to_bytes(4, "little")
        play.on_packet(0x148F, raw)
        self.assertEqual(world.emit.call_args.args, ("area_trigger_denied",))
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"]), {"trigger_id": 9245, "entered": None})

        def denied(resolved, _timeout):
            self.assertFalse(resolved())
            play.on_packet(0x148F, (10).to_bytes(4, "little") + b"\x80")
            self.assertFalse(resolved())
            play.on_packet(0x148F, raw + b"\x00")
            self.assertTrue(resolved())

        play._wait = denied
        refusal = {"trigger_id": 9245, "entered": False}
        self.assertEqual(travel._cross(world, portal, lambda: 10),
                         {"status": "area_trigger_denied", "trigger_denial": refusal})
        self.assertTrue(play.trigger_denials[10]["entered"])
        before = travel._portal_snapshot(play, portal)
        play.on_packet(game_error.OPCODE, (460).to_bytes(4, "little"))
        play.on_packet(0x148F, raw + b"\x00")
        row = travel._wait_arrival(world, portal, before, lambda: 10)
        self.assertEqual((row["status"], row["game_error"]["error_code"], row["trigger_denial"]),
                         ("raid_group_required", 460, refusal))
        with self.assertRaises(ValueError):
            decode_denial(ByteReader(raw + b"\x00\x00"))
        with patch("wowcli.cli.log"):
            play.on_packet(0x148F, raw + b"\x00\x00")
        self.assertEqual(play.trigger_denials[9245], refusal)

    def test_only_fresh_instance_errors_end_a_cross_map_wait(self):
        portal, local = edge(9245, 870, 0, 1136, 0), edge(3, 870, 0, 870, 0)
        world = SimpleNamespace(pos=(0, 0, 0), map_id=870, emit=Mock(), challenge_mode=Mock(),
                                _observe_walk_area_triggers=Mock())
        play = world.play = PlayState(world)
        play.is_dead = Mock(return_value=False)
        for code, status in ((459, "level_required"), (460, "raid_group_required"), (462, "access_requirements_unmet")):
            payload = code.to_bytes(4, "little")
            play.on_packet(game_error.OPCODE, payload)
            before = travel._portal_snapshot(play, local)

            def wait(resolved, _timeout):
                self.assertFalse(resolved())
                play.on_packet(game_error.OPCODE, bytes.fromhex("EA 01 00 00 00"))
                self.assertFalse(resolved())
                play.on_packet(game_error.OPCODE, payload)
                self.assertTrue(resolved())

            play._wait = wait
            error = {"error_code": code, "argument1": None, "argument2": None}
            self.assertEqual(travel._cross(world, portal, lambda: 15), {"status": status, "game_error": error})
            self.assertEqual(world.emit.call_args.args, ("game_error",))
            self.assertEqual(json.loads(world.emit.call_args.kwargs["data"]), error)
            self.assertFalse(any(travel._portal_response(play, local, before)))

    def test_only_a_fresh_abort_for_the_attempted_map_ends_the_route_wait(self):
        portal = edge(3, 0, 0, 939, 0)
        world = SimpleNamespace(pos=(0, 0, 0), map_id=0, emit=Mock(), _observe_walk_area_triggers=Mock())
        play = world.play = PlayState(world)
        play.is_dead = Mock(return_value=False)
        play.on_packet(transfer_abort.OPCODE, bytes.fromhex("B4 AB 03 00 00"))
        stale = {"map_id": 939, "reason_code": 13, "reason": "map_not_allowed", "argument": None}
        self.assertEqual(play.transfer_aborts[939], stale)

        def wait(resolved, _timeout):
            self.assertFalse(resolved())
            play.on_packet(transfer_abort.OPCODE, bytes.fromhex("B4 AA 03 00 00"))
            self.assertFalse(resolved())
            play.on_packet(transfer_abort.OPCODE, bytes.fromhex("64 03 AB 03 00 00"))
            self.assertTrue(resolved())

        play._wait = wait
        expected = {"map_id": 939, "reason_code": 25, "reason": "expansion_required", "argument": 3}
        self.assertEqual(travel._cross(world, portal, lambda: 10), {
            "status": "transfer_aborted", "transfer_abort": expected,
        })
        self.assertEqual(world.emit.call_args.args, ("transfer_aborted",))
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"]), expected)

    def test_same_map_portal_reports_the_server_lock_and_accepts_a_fresh_arrival(self):
        trigger = AreaTrigger(5698, 631, (0, 0, 0), 0, 2, (0, 0, 0), 0)
        portal = Portal(trigger, "Spire", 631, (100, 0, 0), (-30, 0, 0))
        previous = {"map_id": 631, "position": portal.destination, "kind": "same_map"}
        play = SimpleNamespace(teleport_arrival=previous, pending_worldport=None, transfer_aborts={},
                               is_dead=lambda: False, _wait=Mock())
        world = SimpleNamespace(pos=trigger.center, map_id=631, play=play)
        world._observe_walk_area_triggers = Mock()
        self.assertEqual(travel._cross(world, portal, lambda: 10), {"status": "portal_unconfirmed"})

        def server_teleports(position):
            play.teleport_arrival = {"map_id": 631, "position": position, "kind": "same_map"}

        world._observe_walk_area_triggers.side_effect = lambda: server_teleports(portal.blocked_destination)
        self.assertEqual(travel._cross(world, portal, lambda: 10)["status"], "destination_locked")
        world._observe_walk_area_triggers.side_effect = lambda: server_teleports(portal.destination)
        self.assertEqual(travel._cross(world, portal, lambda: 10)["status"], "arrived")


class TravelTimeoutTests(unittest.TestCase):
    def test_death_on_the_final_walk_is_not_a_path_failure(self):
        play = SimpleNamespace(pending_worldport=None, is_dead=lambda: True, rooted=True)
        world = SimpleNamespace(map_id=644, pos=(0, 0, 0), play=play)

        def walk(*args, abort_fn, **kwargs):
            self.assertTrue(abort_fn())
            return "abort"

        play.walk_to = walk
        result = travel.follow_route(world, [], 644, (12, 0, 0), travel.TravelDeadline(10))
        self.assertEqual(result["status"], "character_unavailable")

    def test_root_stall_stops_the_trip_without_blacklisting_the_portal(self):
        portal = GameObjectPortal(7, 195141, 65728, "Portal", 1, (12, 0, 0), 2, (3, 4, 5))
        play = SimpleNamespace(pending_worldport=None, is_dead=lambda: False, rooted=False,
                               nearest=Mock(return_value=None))
        world = SimpleNamespace(map_id=1, pos=(0, 0, 0), play=play, gameobject_use=Mock())

        def trapped(*args, **kwargs):
            play.rooted = True
            return "stuck"

        play.walk_to = Mock(side_effect=trapped)
        report = travel.follow_route(world, [portal], 2, None, travel.TravelDeadline(60))
        self.assertEqual(report["status"], "movement_locked")
        self.assertEqual(report["legs"][0]["status"], "movement_locked")
        self.assertEqual(report["unavailable_portal_spawns"], [])
        play.walk_to.assert_called_once()
        world.gameobject_use.assert_not_called()

    def test_rooted_walks_respect_arrival_timeout_and_path_errors(self):
        for left, outcome, expected in ((10, "stuck", "movement_locked"), (0, "stuck", "timed_out"),
                                        (10, "no_path", "destination_unreachable"), (10, "ok", "arrived")):
            with self.subTest(outcome=outcome, left=left):
                budget = SimpleNamespace(remaining=Mock(return_value=10))
                play = SimpleNamespace(pending_worldport=None, is_dead=lambda: False, rooted=True)
                world = SimpleNamespace(map_id=1, pos=(0, 0, 0), play=play)

                def walk(*args, **kwargs):
                    budget.remaining.return_value = left
                    return outcome

                play.walk_to = walk
                result = travel.follow_route(world, [], 1, (10, 0, 0), budget)
                self.assertEqual(result["status"], expected)

    def test_root_stall_before_a_trigger_never_tries_to_activate_it(self):
        portal = edge(3, 0, 20, 1, 0)
        play = SimpleNamespace(cross_map_arrival=None, transfer_aborts={}, pending_worldport=None,
                               is_dead=lambda: False, rooted=True, walk_to=Mock(return_value="stuck"))
        world = SimpleNamespace(map_id=0, pos=(0, 0, 0), play=play, _observe_walk_area_triggers=Mock())
        with patch.object(travel, "reachable_trigger", return_value=portal.entrance):
            self.assertEqual(travel._cross(world, portal, lambda: 30), {"status": "movement_locked"})
        world._observe_walk_area_triggers.assert_not_called()

    def test_final_walk_distinguishes_the_deadline_from_an_unreachable_destination(self):
        destination = (100, 0, 0)
        for time_left, outcome, expected in ((0, "abort", "timed_out"),
                                             (10, "no_path", "destination_unreachable"),
                                             (0, "ok", "arrived")):
            with self.subTest(outcome=outcome):
                budget = SimpleNamespace(remaining=Mock(return_value=10))
                play = SimpleNamespace(pending_worldport=None, is_dead=lambda: False)
                world = SimpleNamespace(map_id=1, pos=(0, 0, 0), play=play)

                def walk(*args, abort_fn, **kwargs):
                    budget.remaining.return_value = time_left
                    self.assertEqual(abort_fn(), not time_left)
                    return outcome

                play.walk_to = walk
                result = travel.follow_route(world, [], 1, destination, budget)
                self.assertEqual(result["status"], expected)

    def test_an_expired_area_trigger_approach_never_dispatches_a_final_trigger(self):
        portal = edge(3, 0, 20, 1, 0)
        remaining = Mock(return_value=3)
        play = SimpleNamespace(cross_map_arrival=None, transfer_aborts={}, pending_worldport=None,
                               is_dead=lambda: False)
        world = SimpleNamespace(map_id=0, pos=(0, 0, 0), play=play, _observe_walk_area_triggers=Mock())

        def walk(*args, **kwargs):
            remaining.return_value = 0
            return "abort"

        play.walk_to = walk
        with patch.object(travel, "reachable_trigger", return_value=portal.entrance):
            result = travel._cross(world, portal, remaining)
        self.assertEqual(result, {"status": "timed_out"})
        world._observe_walk_area_triggers.assert_not_called()

    def test_an_expired_click_approach_is_neither_unreachable_nor_clicked(self):
        portal = CreaturePortal(331778, 51391, "Teleporter", 643, (20, 0, 0), (100, 0, 0), "spellclick")
        source = SimpleNamespace(guid=123, position=lambda: portal.entrance)
        remaining = Mock(return_value=3)
        play = SimpleNamespace(nearest=Mock(return_value=source), pending_worldport=None, is_dead=lambda: False)
        world = SimpleNamespace(map_id=643, pos=(0, 0, 0), play=play, spellclick=Mock())

        def walk(*args, **kwargs):
            remaining.return_value = 0
            return "stuck"

        play.walk_to = walk
        self.assertEqual(travel._cross_click(world, portal, remaining), {"status": "timed_out"})
        world.spellclick.assert_not_called()

    def test_a_silent_portal_distinguishes_the_window_from_the_total_deadline(self):
        portal = edge(7, 0, 20, 1, 0)
        for starting_time, elapsed, expected in ((1, 1, "timed_out"), (18, 12, "portal_unconfirmed")):
            with self.subTest(starting_time=starting_time):
                remaining = Mock(return_value=starting_time)
                play = SimpleNamespace(cross_map_arrival=None, transfer_aborts={}, pending_worldport=None,
                                       is_dead=lambda: False)
                world = SimpleNamespace(map_id=0, pos=portal.entrance, play=play, _observe_walk_area_triggers=Mock())

                def wait(predicate, timeout):
                    self.assertFalse(predicate())
                    self.assertEqual(timeout, elapsed)
                    remaining.return_value -= elapsed

                play._wait = wait
                self.assertEqual(travel._cross(world, portal, remaining), {"status": expected})
                world._observe_walk_area_triggers.assert_called_once_with()


class CreaturePortalTests(unittest.TestCase):
    def test_throne_of_the_tides_teleporters(self):
        self.check_spellclick_pair(643, "Throne of Tides Teleporter", "npc_throne_of_the_tides_teleporter", (
            (331778, 51391, (-560.247, 819.2, 245.397), (-14.72, 796.57, 808.12)),
            (331779, 51395, (-14.5399, 796.316, 808.236), (-560.25, 819.19, 245.28)),
        ))

    def test_stonecore_teleporters(self):
        self.check_spellclick_pair(725, "Stonecore Teleporter", "npc_stonecore_instance_portal", (
            (329699, 51396, (853.858, 999.752, 317.399), (1313.197, 1236.351, 246.957)),
            (329698, 51397, (1313.26, 1236.83, 247.286), (853.575, 999.710, 317.326)),
        ))

    def test_firelands_baleroc_teleporters(self):
        self.check_spellclick_pair(720, "Circle of Thorns Portal", "npc_firelands_instance_portal", (
            (341047, 54348, (-359.944, 206.012, 52.32), (362.498, -97.7795, 78.3288)),
            (341048, 54367, (362.498, -97.7795, 78.3288), (-359.944, 206.012, 52.32)),
        ))

    def test_siege_dock_portals_require_script_click_target_and_client_teleport(self):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()

        template = [0] * 82
        script = "npc_siege_of_orgrimmar_portal_to_galakras"
        template[0], template[8], template[80] = 73536, "Portal to Orgrimmar", script
        base = [sql("creature_template", template)]
        for spawn, x, override in ((559525, 691, ""), (559902, 785, ""), (1, 691, "other")):
            row = [0] * 30
            row[:6], row[11:14], row[27] = [spawn, 73536, 1136, 0, 0, 24], (x, 1150, 356), override
            base.append(sql("creature", row))

        def export(spell=148032, flags=3, map_id=1136, effect=0):
            return export_creature_portals(base + [
                sql("npc_spellclick_spells", [73536, spell, flags, 0]),
                sql("spell_target_position", [148032, effect, map_id, 1440, -5016, 12, 1.65]),
            ])["spellclick"]

        for changes in (dict(spell=1), dict(flags=1), dict(map_id=1), dict(effect=1)):
            self.assertEqual(export(**changes), [])
        rows = export()
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            data = {"build": 18414, "portals": [], "spellclick": rows}
            (folder / FILENAME).write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(load_portals(folder, ()), [])
            portals = load_portals(folder, (), {(148032, 0)})
        self.assertEqual([p.spawn_id for p in portals], [559525, 559902])
        for portal in portals:
            self.assertEqual(portal.activation_spell, 148032)
            self.assertEqual(portal.destination, (1440, -5016, 12))
            self.assertEqual(travel.describe_leg(portal)["spell_id"], 148032)

    def test_siege_hidden_portal_waits_for_spawn_and_skips_its_shared_unlock(self):
        start, landing = (0, 0, 0), (1000, 0, 0)
        pair = [CreaturePortal(i, 73536, "Dock", 1136, point, landing, "spellclick", activation_spell=148032)
                for i, point in enumerate((start, (90, 0, 0)), 1)]
        play = SimpleNamespace(nearest=Mock(return_value=None), walk_to=Mock(), _wait=Mock(),
                               is_dead=lambda: False, pending_worldport=None, teleport_arrival=None,
                               transfer_aborts={}, run_speed=lambda: 7, nav_path=lambda a, b, **kw: ([a, b], "ok"))
        world = SimpleNamespace(pos=start, map_id=1136, play=play, spellclick=Mock())
        result = travel.follow_route(world, pair, 1136, landing, travel.TravelDeadline(10))
        self.assertEqual(result["status"], "portal_unavailable")
        self.assertEqual(result["unlock_event"], "sha_of_pride_aftermath")
        self.assertEqual(result["blocked_leg"]["spawn_id"], 1)
        self.assertEqual(len(result["legs"]), 1)
        play.walk_to.assert_not_called()
        world.spellclick.assert_not_called()
        self.assertEqual(play._wait.call_args.args[1], 2.0)

        obj = SimpleNamespace(guid=33, npc_flags=travel.NPC_SPELLCLICK_FLAG, position=lambda: start)
        play._wait.side_effect = lambda predicate, seconds: setattr(play.nearest, "return_value", obj)
        arrival = {"kind": "same_map", "map_id": 1136, "position": landing}
        world.spellclick.side_effect = lambda guid: setattr(play, "teleport_arrival", arrival)
        self.assertEqual(travel._cross_click(world, pair[0], lambda: 6)["status"], "arrived")
        world.spellclick.assert_called_once_with(33)
        obj.npc_flags = 0
        self.assertEqual(travel._cross_click(world, pair[0], lambda: 6)["status"], "portal_locked")
        world.spellclick.assert_called_once_with(33)

    def test_firelands_event_uses_gossip_and_distinguishes_the_two_platforms(self):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()

        template = [0] * 82
        template[0], template[8], template[80] = 54247, "Circle of Thorns Portal", "npc_firelands_circle_of_thorns_portal"
        rows = [sql("creature_template", template), sql("npc_spellclick_spells", [54247, 90102, 1, 0])]
        for spawn, height, override in ((580217, 246.768, ""), (580218, 85.7451, ""), (580219, 90, "unrelated")):
            row = [0] * 30
            row[:6] = [spawn, 54247, 720, 0, 0, 120]
            row[13], row[27] = height, override
            rows.append(sql("creature", row))
        routes = export_creature_portals(rows)
        self.assertEqual(routes["spellclick"], [])
        portals = load_creature_portals(routes["gossip_hello"], "gossip_hello")
        self.assertEqual({p.spawn_id: p.destination for p in portals}, {
            580217: (173.153091, 283.155334, 84.603622),
            580218: (504.063416, 476.256317, 246.745483),
        })

    def test_firelands_route_avoids_the_gap_between_the_two_portals(self):
        west, east, grove, upper = (-360, 206, 52), (362, -98, 78), (183, 288, 86), (504, 476, 247)
        across = CreaturePortal(341047, 54348, "Portal", 720, west, east, "spellclick")
        back = CreaturePortal(341048, 54367, "Portal", 720, east, west, "spellclick")
        up = CreaturePortal(580218, 54247, "Portal", 720, grove, upper, "gossip_hello")

        def path(start, goal, *, allow_partial):
            self.assertFalse(allow_partial)
            return ([start, goal], "ok") if {start, goal} == {west, grove} else (None, "nopath")

        world = SimpleNamespace(map_id=720, pos=west, play=SimpleNamespace(nav_path=path))
        edges = [across, back, up]
        self.assertEqual(travel.plan_ground_route(world, edges, 720, upper), [up])
        world.pos = east
        self.assertEqual(travel.plan_ground_route(world, edges, 720, upper), [back, up])
        self.assertIsNone(travel.plan_ground_route(world, edges, 720, upper, {back.key}))

    def check_spellclick_pair(self, map_id, name, script, layout):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});"

        rows = [sql("areatrigger_teleport", [6201, "Entrance", 643, -601.151, 809.526, 244.809, 0])]
        for spawn, entry, position, _ in layout:
            template = [0] * 82
            template[0], template[8], template[80] = entry, name, script
            template[60] = ""
            row = [0] * 30
            row[:6] = [spawn, entry, map_id, 5004, 5004, 6]
            row[11:14], row[27] = position, ""
            rows.extend((sql("creature_template", template), sql("creature", row),
                         sql("npc_spellclick_spells", [entry, 75045, 1, 0])))
            row[0], row[27] = spawn + 2, "overridden_script"
            rows.append(sql("creature", row))

        with TemporaryDirectory() as directory:
            folder = Path(directory)
            dump = folder / "world.sql"
            dump.write_text("\n".join(rows), encoding="utf-8")
            result = read_dump(dump)
            (folder / FILENAME).write_text(json.dumps(result), encoding="utf-8")
            portals = load_portals(folder, ())
        self.assertEqual(portals, [CreaturePortal(spawn, entry, name, map_id, position, landing, "spellclick")
                                  for spawn, entry, position, landing in layout])
        for portal in portals:
            self.assertEqual(travel.plan_route(portals, map_id, portal.entrance, map_id, portal.destination), [portal])

    def test_clicks_the_nearby_unit_and_requires_a_fresh_same_map_landing(self):
        entrance, destination = (-560.247, 819.2, 245.397), (-14.72, 796.57, 808.12)
        portal = CreaturePortal(331778, 51391, "Teleporter", 643, entrance, destination, "spellclick")
        unit = SimpleNamespace(guid=123, position=lambda: entrance)
        arrival = {"map_id": 643, "kind": "same_map", "position": destination}
        play = SimpleNamespace(nearest=Mock(return_value=unit), pending_worldport=None, transfer_aborts={},
                               teleport_arrival=arrival, is_dead=lambda: False, _wait=Mock())
        world = SimpleNamespace(pos=entrance, map_id=643, play=play, spellclick=Mock())
        self.assertEqual(travel._cross_click(world, portal, lambda: 10), {"status": "portal_unconfirmed"})
        world.spellclick.assert_called_once_with(123)
        self.assertTrue(all(call.args == (51391, ("unit",)) for call in play.nearest.call_args_list))

        world.spellclick.side_effect = lambda _: setattr(play, "teleport_arrival", dict(arrival))
        self.assertEqual(travel._cross_click(world, portal, lambda: 10), {"status": "arrived", "arrival": arrival})


    def test_dragon_soul_selects_the_landing_by_native_entry_and_source_elevation(self):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()

        layout = (
            (570899, 57882, (-2275.57, -2441.76, 89.8645), (-1810.5516, -2396.0664, 45.6659)),
            (343211, 57882, (-1817.64, -2383.53, 343.879), (-1768.1762, -2391.7094, 45.6463)),
            (344315, 57882, (13496.4, -12130.4, 158.573), (-1768.1762, -2391.7094, 45.6463)),
            (344317, 57882, (-12128.2, 12181.2, 0.317583), (-1768.1762, -2391.7094, 45.6463)),
            (343210, 57328, (-1733.02, -1810.59, -213.36), (-1788.1086, -2374.2214, 45.6464)),
            (343212, 57328, (-1878.42, -3081.37, -169.203), (-1784.1575, -2413.6674, 45.6492)),
        )
        rows = []
        for entry in {entry for _, entry, _, _ in layout}:
            template = [0] * 82
            template[0], template[8], template[80] = entry, "Wyrmrest teleporter", "npc_dragon_soul_teleport"
            rows.append(sql("creature_template", template))
        for spawn, entry, entrance, _ in layout:
            row = [0] * 30
            row[:6] = [spawn, entry, 967, 5892, 5892, 120]
            row[11:14], row[27] = entrance, ""
            rows.append(sql("creature", row))
        routes = export_creature_portals(rows)
        self.assertEqual(routes["spellclick"], [])
        self.assertEqual([(row["spawn_id"], row["entry"], row["entrance"], row["destination"])
                          for row in routes["gossip_hello"]], list(layout))

    def test_immediate_npc_teleport_uses_the_live_gossip_flag_before_opening(self):
        entrance, landing = (0, 0, 0), (20, 0, 0)
        portal = CreaturePortal(12, 57882, "Teleporter", 967, entrance, landing, "gossip_hello")
        unit = SimpleNamespace(guid=123, position=lambda: entrance, npc_flags=0x1000000)
        play = SimpleNamespace(nearest=lambda *args, **opts: unit, pending_worldport=None, transfer_aborts={},
                               teleport_arrival=None, is_dead=lambda: False, _wait=Mock())
        world = SimpleNamespace(pos=entrance, map_id=967, play=play, gossip_hello=Mock(), gossip_select=Mock())
        self.assertEqual(travel._cross_click(world, portal, lambda: 10), {"status": "portal_locked"})
        world.gossip_hello.assert_not_called()

        arrival = {"map_id": 967, "position": landing, "kind": "same_map"}
        def approach(_goal, _stop_range, *args, abort_fn, **kwargs):
            self.assertFalse(abort_fn())
            world.pos = (0, 0, -4.75)  # The mesh ends below the hovering NPC.
            self.assertTrue(abort_fn())
            return "abort"

        unit.npc_flags |= 1
        world.pos = (10, 0, -4.75)
        play.walk_to = approach
        world.gossip_hello.side_effect = lambda _: setattr(play, "teleport_arrival", arrival)
        self.assertEqual(travel._cross_click(world, portal, lambda: 10), {"status": "arrived", "arrival": arrival})
        world.gossip_hello.assert_called_once_with(unit.guid)
        world.gossip_select.assert_not_called()


    def test_vortex_exports_server_spawned_shortcuts_and_static_vehicle_rides(self):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()

        template = [0] * 82
        template[0], template[8], template[80] = 45455, "Slipstream", "npc_vortex_pinnacle_slipsteam"
        rows = [sql("instance_template", [657, 0, "instance_the_vortex_pinnacle", 1]), sql("creature_template", template)]
        for spawn, position in ((371473, (-765.44, -41.37, 639.93)), (371471, (-1198.79, 107.046, 740.707))):
            row = [0] * 30
            row[:6] = [spawn, 45455, 657, 5035, 5035, 6]
            row[11:14], row[27] = position, ""
            rows.append(sql("creature", row))
        records = export_creature_portals(rows)
        rides = list(load_creature_portals(records["vehicle_ride"], "vehicle_ride"))
        shortcuts = list(load_creature_portals(records["gossip_hello"], "gossip_hello"))
        self.assertEqual([(route.spawn_id, route.destination, route.ride_seconds) for route in rides], [
            (371473, (-906.08, -176.514, 665.6), 11), (371471, (-1193.67, 472.835, 634.8), 17),
        ])
        self.assertEqual({route.spawn_id for route in shortcuts}, {None})
        self.assertEqual(len({route.key for route in shortcuts}), 3)
        self.assertEqual(len([route for route in shortcuts if route.possible_arrivals]), 2)
        self.assertEqual({route.entrance: route.approach_point for route in shortcuts}, {
            (-313.26, -28.47, 626.23): (-318.152, -26.447, 627.147),
            (-381.66, 38.43, 625.29): (-379.0, 34.0, 627.147),
        })

    def test_floating_shortcut_uses_ground_contact_within_native_npc_range(self):
        entrance, stand, landing = (0, 0, 0), (5.5, 0, 0), (90, 0, 0)
        portal = CreaturePortal(None, 45455, "Slipstream", 657, entrance, landing, "gossip_hello", approach_point=stand)
        npc = SimpleNamespace(guid=21, position=lambda: entrance, npc_flags=1, combat_reach=9.0)
        play = SimpleNamespace(nearest=Mock(return_value=npc), me=lambda: SimpleNamespace(combat_reach=1.5),
                               pending_worldport=None, transfer_aborts={}, teleport_arrival=None, is_dead=lambda: False)
        world = SimpleNamespace(pos=(20, 0, 0), map_id=657, play=play, gossip_hello=Mock())

        def walk(goal, _radius, *args, abort_fn, **kwargs):
            self.assertEqual(goal(), stand)
            self.assertFalse(abort_fn())
            world.pos = (12, 0, 0)  # In NPC range before the ground waypoint.
            self.assertTrue(abort_fn())
            return "abort"

        play.walk_to = walk
        arrival = {"map_id": 657, "kind": "same_map", "position": landing}
        world.gossip_hello.side_effect = lambda _: setattr(play, "teleport_arrival", arrival)
        self.assertEqual(travel._cross_click(world, portal, lambda: 10), {"status": "arrived", "arrival": arrival})
        world.gossip_hello.assert_called_once_with(npc.guid)

    def test_vehicle_route_plans_both_rides_across_disconnected_platforms(self):
        a, b, c, d = (0, 0, 0), (30, 0, 0), (60, 0, 0), (90, 0, 0)
        first = CreaturePortal(371473, 45455, "First", 657, a, b, "vehicle_ride", 11)
        second = CreaturePortal(371471, 45455, "Second", 657, c, d, "vehicle_ride", 17)

        def path(start, goal, *, allow_partial):
            self.assertFalse(allow_partial)
            return ([start, goal], "ok") if {start, goal} == {b, c} else (None, "nopath")

        shortcut = CreaturePortal(None, 45455, "Shortcut", 657, a, d, "gossip_hello")
        play = SimpleNamespace(nav_path=path, nearest=Mock(return_value=None))
        world = SimpleNamespace(map_id=657, pos=a, play=play)
        edges = [first, second, shortcut]
        self.assertEqual(travel.plan_ground_route(world, edges, 657, d), [first, second])
        play.nearest.return_value = SimpleNamespace(guid=11)
        self.assertEqual(travel.plan_ground_route(world, edges, 657, d), [shortcut])

    def test_scripted_ride_selects_the_source_and_waits_for_the_carrier_to_set_the_player_down(self):
        entrance, landing = (0, 0, 0), (100, 0, 0)
        portal = CreaturePortal(371473, 45455, "Slipstream", 657, entrance, landing, "vehicle_ride", 11)
        source = SimpleNamespace(guid=23, npc_flags=1, position=lambda: entrance)
        carrier = SimpleNamespace(guid=42, entry=45455, npc_flags=0, position=lambda: entrance)
        play = SimpleNamespace(nearest=lambda _entry, _kinds, pred: next(obj for obj in (carrier, source) if pred(obj)),
                               vehicle=False, vehicle_guid=None, vehicle_seat=None, teleport_arrival=None,
                               transfer_aborts={}, own_spline=None, pending_worldport=None, is_dead=lambda: False,
                               objs={42: carrier})
        world = SimpleNamespace(map_id=657, pos=entrance, play=play, gossip_hello=Mock())

        def wait_for_boarding(predicate, timeout):
            self.assertEqual(timeout, 6)
            self.assertFalse(predicate())
            play.vehicle, play.vehicle_guid, play.vehicle_seat = True, 42, 0
            self.assertTrue(predicate())

        def wait_for_landing(predicate, timeout):
            self.assertFalse(predicate())
            world.pos = landing
            self.assertFalse(predicate())
            play.vehicle = False
            play.own_spline = (10, landing)
            self.assertFalse(predicate())
            play.own_spline = None
            self.assertTrue(predicate())

        observations = iter((wait_for_boarding, wait_for_landing))
        play._wait = lambda *args: next(observations)(*args)
        self.assertEqual(travel._cross_click(world, portal, lambda: 40), {
            "status": "arrived", "vehicle_guid": "42",
            "arrival": {"kind": "vehicle_landing", "map_id": 657, "position": landing},
        })
        world.gossip_hello.assert_called_once_with(source.guid)


    def test_gate_exports_rope_seat_and_cannons_to_their_nearest_markers(self):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()

        rows = [sql("npc_spellclick_spells", [66904, 46598, 1, 0])]
        for entry, name, script in ((64710, "Rope", "npc_gss_rope"),
                                    (66904, "Artillery", "vehicle_artillery_to_wall")):
            template = [0] * 82
            template[0], template[8], template[80] = entry, name, script
            rows.append(sql("creature_template", template))
        spawns = ((1, 64710, 962, (100, 0, 382)),
                  (2, 66904, 962, (0, 0, 311)),
                  (3, 66904, 962, (90, 0, 311)),
                  (4, 59481, 962, (70, 27, 364)),
                  (5, 59481, 962, (20, 27, 364)),
                  (6, 59481, 1, (0, 0, 311)))
        for spawn, entry, map_id, position in spawns:
            row = [0] * 30
            row[:6] = [spawn, entry, map_id, 5976, 5978, 6]
            row[11:14], row[27] = position, ""
            rows.append(sql("creature", row))

        records = export_creature_portals(rows)
        rides = list(load_creature_portals(records["vehicle_ride"], "vehicle_ride"))
        self.assertEqual([(r.spawn_id, r.ride_trigger, r.ride_carrier_entry, r.destination) for r in rides], [
            (1, "spellclick", 64740, (111.85, 0, 296.1)),
            (2, "spellclick", 66904, (20, 27, 364)),
            (3, "spellclick", 66904, (70, 27, 364)),
        ])
        self.assertEqual(rides[0].approach_point, (96, 0, 382))

    def test_spellclick_rides_wait_for_the_expected_carrier_and_completed_landing(self):
        entrance, landing = (0, 0, 0), (100, 0, 0)
        for entry, carrier_entry, carrier_guid in ((64710, 64740, 42), (66904, 66904, 23)):
            with self.subTest(entry=entry):
                source = SimpleNamespace(guid=23, entry=entry, npc_flags=0, position=lambda: entrance)
                carrier = SimpleNamespace(entry=carrier_entry)
                portal = CreaturePortal(1, entry, "Wall ride", 962, entrance, landing, "vehicle_ride", 10,
                                        ride_trigger="spellclick", ride_carrier_entry=carrier_entry)
                play = SimpleNamespace(nearest=Mock(return_value=source), vehicle=False, vehicle_guid=None,
                                       vehicle_seat=None, pending_worldport=None, own_spline=None,
                                       teleport_arrival=None, transfer_aborts={}, is_dead=lambda: False,
                                       objs={23: source, 42: carrier})
                world = SimpleNamespace(map_id=962, pos=entrance, play=play, spellclick=Mock(), gossip_hello=Mock())
                self.assertEqual(travel._cross_click(world, portal, lambda: 40), {"status": "portal_locked"})
                world.spellclick.assert_not_called()
                source.npc_flags = travel.NPC_SPELLCLICK_FLAG

                def board(predicate, _timeout):
                    self.assertFalse(predicate())
                    play.vehicle, play.vehicle_seat = True, 0
                    play.vehicle_guid = 23 if carrier_guid != 23 else 42
                    self.assertFalse(predicate())
                    play.vehicle_guid = carrier_guid
                    self.assertTrue(predicate())

                def land(predicate, _timeout):
                    play.vehicle = False
                    self.assertFalse(predicate())
                    world.pos, play.own_spline = landing, (10, landing)
                    self.assertFalse(predicate())
                    play.own_spline = None
                    self.assertTrue(predicate())

                observations = iter((board, land))
                play._wait = lambda *args: next(observations)(*args)
                self.assertEqual(travel._cross_click(world, portal, lambda: 40), {
                    "status": "arrived", "vehicle_guid": str(carrier_guid),
                    "arrival": {"kind": "vehicle_landing", "map_id": 962, "position": landing},
                })
                world.spellclick.assert_called_once_with(source.guid)
                world.gossip_hello.assert_not_called()


    def test_spell_area_requires_active_cast_and_confirms_a_new_same_map_transfer(self):
        entrance, landing = (0, 0, 0), (100, 0, 0)
        portal = CreaturePortal(12, 70734, "Exit Chamber", 1098, entrance, landing, "spell_area",
                                activation_spell=141014)
        play = SimpleNamespace(objs={}, transfer_aborts={}, pending_worldport=None, is_dead=lambda: False,
                               teleport_arrival={"kind": "same_map", "map_id": 1098, "position": landing},
                               walk_to=Mock())
        world = SimpleNamespace(map_id=1098, pos=(6, 0, 0), play=play)
        self.assertEqual(travel._cross_spell_area(world, portal, lambda: 10), {"status": "portal_locked"})
        play.walk_to.assert_not_called()

        active = TrackedObject(42, 8)
        active.pos, active.fields[11] = (1, 0, 0), 141014
        play.objs[42] = active

        def walk(destination, _radius, *args, abort_fn, **kwargs):
            self.assertEqual(destination(), active.pos)
            self.assertFalse(abort_fn())
            world.pos = landing
            play.teleport_arrival = {"kind": "same_map", "map_id": 1098, "position": landing}
            self.assertTrue(abort_fn())
            return "abort"

        play.walk_to.side_effect = walk
        self.assertEqual(travel._cross_spell_area(world, portal, lambda: 10),
                         {"status": "arrived", "arrival": play.teleport_arrival})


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

    def test_local_walk_in_portals_require_a_known_map_and_no_overriding_script(self):
        dump = """INSERT INTO areatrigger_teleport VALUES
(527,'Darnassus exit',1,8380.56,998.536,29.1294,3.4),
(542,'Darnassus entrance',1,9946.25,2612.97,1316.49,4.7),
(702,'Overridden tower',0,-9015.76,874.94,148.62,5.2),
(704,'Unexpected map',1,-9018.56,887.664,29.63,5.3),
(4917,'Arena recovery',559,53,45,39,0);
INSERT INTO areatrigger_scripts VALUES (702,'realm_specific_transfer');
"""
        with TemporaryDirectory() as root:
            directory = Path(root)
            source = directory / "world.sql"
            source.write_text(dump, encoding="utf-8")
            (directory / FILENAME).write_text(json.dumps(read_dump(source)), encoding="utf-8")
            triggers = [edge(key, map_id, 0, map_id, 1).trigger
                        for key, map_id in ((527, 1), (542, 1), (702, 0), (704, 1), (4917, 559))]
            portals = load_portals(directory, triggers)
        self.assertEqual([p.trigger.id for p in portals], [527, 542])
        self.assertEqual(portals[0].destination, (8380.56, 998.536, 29.1294))

    def test_local_routes_keep_distinct_entrances_with_a_shared_return_point(self):
        dump = """INSERT INTO areatrigger_teleport VALUES
(4561,'Invasion Point',530,-3278.63,2831.31,123.01,0),
(4562,'Second exit',530,-3278.63,2831.31,123.01,0),
(5127,'Unverified return',0,2462.8,-5598.2,550.2,0),
(5128,'West wing',0,2472.67,-5530.10,420.642,0),
(4311,'Human base',534,4954,-1886.2,1326,0),
(4312,'Orc base',534,5499.96,-2756.8,1488.96,0),
(4313,'Night Elf base',534,5163.02,-3428.31,1627.61,0),
(6215,'The Hatchery',1,4566.25,-2585.61,829.505,0);
INSERT INTO areatrigger_scripts VALUES (4312,'custom_script');
"""
        with TemporaryDirectory() as root:
            source = Path(root) / "world.sql"
            source.write_text(dump, encoding="utf-8")
            rows = [r for r in read_dump(source)["portals"] if r.get("same_map")]
        self.assertEqual({r["trigger_id"] for r in rows}, {4561, 4562, 5128, 4311, 4313, 6215})
        self.assertEqual(rows[0]["destination"], rows[1]["destination"])

    def test_local_trigger_uses_the_actual_volume_at_the_end_of_the_path(self):
        trigger = AreaTrigger(702, 0, (5., 0., 32.), 1, 0., (6., 9., 13.), 0.)
        tower = Portal(trigger, "Mage Tower", 0, (20., 0., 148.62))
        floor = (5., 0., 29.82)

        def path(start, end, *, allow_partial):
            self.assertFalse(allow_partial)
            return ([floor], "ok") if end == tower.entrance else (None, "nopath")

        world = SimpleNamespace(pos=(0., 0., 30.), map_id=0, play=SimpleNamespace(nav_path=path))
        self.assertEqual(travel.plan_ground_route(world, [tower], 0, tower.destination), [tower])
        floor = (5., 0., 22.)
        self.assertIsNone(travel.plan_ground_route(world, [tower], 0, tower.destination))

    def test_naxxanar_uses_final_sql_landings_only_on_known_bindings(self):
        dump = """INSERT INTO areatrigger_teleport VALUES
(5332,'Lower',571,3734.47,3563.81,290.806,0),
(5334,'Ground',571,3801.91,3587.51,49.309,0),
(5338,'Return',571,3737.85,3559.91,298.52,0),
(5339,'Return',571,3737.85,3559.91,298.52,0),
(5340,'Last Rites',571,3688.66,3577.32,473.338,0),
(5341,'Breaking Through',571,3744.32,3567.88,341.6,0);
INSERT INTO areatrigger_scripts VALUES
(5332,'at_last_rites'),(5334,'another_script'),(5338,'at_last_rites'),(5340,'at_last_rites');
"""
        with TemporaryDirectory() as root:
            source = Path(root) / "world.sql"
            source.write_text(dump, encoding="utf-8")
            rows = {row["trigger_id"]: row for row in read_dump(source)["portals"] if row.get("same_map")}
        self.assertEqual(set(rows), {5332, 5338, 5339, 5340, 5341})
        self.assertEqual(rows[5340]["destination"][2], 473.338)
        self.assertEqual(rows[5341]["destination"][2], 341.6)

    def test_naxxanar_lower_platform_walk_avoids_the_adjacent_upper_portal(self):
        start = (3737.85, 3559.91, 298.52)
        wrong = AreaTrigger(5340, 571, (3738.64, 3567.67, 298.52), 1, 0, (1.38, 8.5, 1.4), 0)
        target = AreaTrigger(5341, 571, (3740.32, 3567.88, 298.52), 1, 0, (1.23, 7.86, 2.04), 0)
        catalog = SimpleNamespace(area_triggers=lambda: [target, wrong])
        play = SimpleNamespace(nav_path=lambda a, b, **kw: ([a, b], "ok"))
        world = SimpleNamespace(play=play, client_catalog=catalog)
        path, status = travel._trigger_pathfinder(world, target)(start, target.center)
        self.assertEqual(status, "ok")
        self.assertTrue(wrong.crosses_path([start, target.center]))
        self.assertFalse(wrong.crosses_path(path))
        self.assertTrue(target.contains(path[-1]))

    def test_unplanned_local_transfer_interrupts_the_final_walk(self):
        def walk(*args, **kwargs):
            self.assertTrue(kwargs["stop_on_transfer"])
            return "transfer"

        world = SimpleNamespace(pos=(0, 0, 0), map_id=571, play=SimpleNamespace(walk_to=walk))
        result = travel.follow_route(world, [], 571, (5, 0, 0), travel.TravelDeadline(30))
        self.assertEqual(result["status"], "unexpected_arrival")

    def test_spire_imports_the_native_script_destination_and_standard_exit(self):
        dump = """INSERT INTO areatrigger_teleport VALUES
(5698,'Spire entrance',631,4138.76,2769,351,0),
(5700,'Spire exit',631,-482.01,2211.44,541.2,0),
(5718,'Frozen Throne',631,529,45,395,0);
INSERT INTO areatrigger_scripts VALUES
(5698,'at_icc_saurfang_portal'),(5718,'at_frozen_throne_teleport');
"""
        with TemporaryDirectory() as root:
            directory = Path(root)
            source = directory / "world.sql"
            source.write_text(dump, encoding="utf-8")
            triggers = [edge(trigger_id, 631, 0, 631, 0).trigger for trigger_id in (5698, 5700, 5718)]
            (directory / FILENAME).write_text(json.dumps(read_dump(source)), encoding="utf-8")
            entry, exit_portal = load_portals(directory, triggers)
        self.assertEqual(entry.trigger.id, 5698)
        self.assertEqual(entry.destination, (4126.35, 2769.23, 350.963))
        self.assertEqual(entry.blocked_destination, (-549.5, 2211.5, 539.3))
        self.assertEqual(exit_portal.trigger.id, 5700)
        self.assertEqual(exit_portal.destination, (-482.01, 2211.44, 541.2))
        self.assertIsNone(exit_portal.blocked_destination)


    def test_legion_teleporter_joins_native_spells_and_filters_by_faction(self):
        dump = """INSERT INTO areatrigger_teleport VALUES (99,'Other',1,1,2,3,0);
INSERT INTO areatrigger_scripts VALUES (4560,'at_legion_teleporter');
INSERT INTO spell_target_position VALUES
(37387,0,530,-2832.71,1950.02,201.25,4.06),
(37389,0,530,-2742.77,2727,124.81,5.29);
"""
        trigger = edge(4560, 530, 0, 530, 1).trigger
        with TemporaryDirectory() as root:
            directory = Path(root)
            source = directory / "world.sql"
            source.write_text(dump, encoding="utf-8")
            output = directory / FILENAME
            output.write_text(json.dumps(read_dump(source)), encoding="utf-8")
            self.assertEqual(load_portals(directory, (trigger,)), [])
            portals = load_portals(directory, (trigger,), {(37387, 0), (37389, 0)})
            source.write_text(dump.replace("at_legion_teleporter", "another_script"), encoding="utf-8")
            output.write_text(json.dumps(read_dump(source)), encoding="utf-8")
            self.assertEqual(load_portals(directory, (trigger,), {(37387, 0), (37389, 0)}), [])

        alliance, horde = portals
        self.assertNotEqual(alliance.key, horde.key)
        self.assertEqual(alliance.destination, (-2832.71, 1950.02, 201.25))
        self.assertEqual(horde.destination, (-2742.77, 2727, 124.81))
        self.assertEqual(travel.describe_leg(alliance)["required_quest_id"], 10589)
        self.assertEqual(travel.describe_leg(horde)["required_quest_id"], 10604)
        catalog = SimpleNamespace(travel_portals=portals, transport_routes=())
        self.assertEqual(travel.available_edges(catalog, 1, include_same_map=True), [alliance])
        self.assertEqual(travel.available_edges(catalog, 10, include_same_map=True), [horde])
        self.assertEqual(travel.available_edges(catalog, 24, include_same_map=True), [])

    def test_a_known_missing_portal_quest_is_reported_before_movement(self):
        trigger = edge(4560, 530, 0, 530, 1).trigger
        portal = Portal(trigger, "Legion Teleporter", 530, (100, 0, 0), required_quest=10589)
        progress = SimpleNamespace(completed=Mock(return_value=False))
        player = SimpleNamespace(walk_to=Mock())
        world = SimpleNamespace(pos=(0, 0, 0), map_id=530, quest_progress=progress, play=player)
        self.assertEqual(travel._cross(world, portal, lambda: 15), {"status": "quest_required"})
        progress.completed.assert_called_once_with(10589)
        player.walk_to.assert_not_called()


class ClickablePortalTests(unittest.TestCase):
    def setUp(self):
        self.portal = GameObjectPortal(7, 195141, 65728, "Portal", 1, (8.0, 0.0, 0.0), 2, (3.0, 4.0, 5.0))

    def test_devices_combine_spawn_template_and_matching_teleport_effect(self):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()

        for entry, map_id, kind, script, spell, target, expected in (
                (181575, 533, 10, "", 28444, (4, 5, 6), (4, 5, 6)),
                (181576, 533, 10, "", 28444, (4, 5, 6), (4, 5, 6)),
                (181577, 533, 10, "", 28444, (4, 5, 6), (4, 5, 6)),
                (181578, 533, 10, "", 28444, (4, 5, 6), (4, 5, 6)),
                (202277, 533, 10, "", 72613, (4, 5, 6), (4, 5, 6)),
                (202278, 533, 10, "", 72617, (4, 5, 6), (4, 5, 6)),
                (193952, 571, 22, "", 60905, (4, 5, 6), (4, 5, 6)),
                (194011, 571, 22, "", 61419, (4, 5, 6), (4, 5, 6)),
                (194012, 571, 22, "", 61420, (4, 5, 6), (4, 5, 6)),
                (203180, 0, 10, "", 76897, (4, 5, 6), (4, 5, 6)),
                (203181, 0, 10, "", 76896, (4, 5, 6), (4, 5, 6)),
                (203752, 0, 10, "", 78923, (4, 5, 6), (4, 5, 6)),
                (203753, 0, 10, "", 78924, (4, 5, 6), (4, 5, 6)),
                (205359, 646, 22, "", 84699, (4, 5, 6), (4, 5, 6)),
                (205360, 646, 22, "", 84700, (4, 5, 6), (4, 5, 6)),
                (215766, 870, 22, "", 131469, (4, 5, 6), (4, 5, 6)),
                (215834, 870, 22, "", 131603, (4, 5, 6), (4, 5, 6)),
                (223664, 1136, 10, "", 149407, (4, 5, 6), (4, 5, 6)),
                (189985, 578, 22, "go_nexus_portal", 49305, (982.173, 1055.45, 359.967), (985.33, 1057.04, 359.97)),
                (204979, 644, 10, "go_halls_of_origination_transit_device_2", 82916, (1, 2, 3), (1, 2, 3))):
            with self.subTest(entry=entry):
                template = [0] * 50
                template[0], template[1], template[3], template[48] = entry, kind, "Device", script
                slot = 14 if kind == 22 else 24
                template[slot] = spell
                obj = [0] * 22
                obj[:3], obj[9:12], obj[20] = [77, entry, map_id], (10, 20, 30), ""
                targets = [sql("spell_target_position", [spell, 0, map_id, *target, 0])]

                def export():
                    return export_objects([sql("gameobject_template", template), sql("gameobject", obj), *targets])

                rows = export()
                self.assertEqual(list(_gameobject_portals(rows, {(spell, 0)})), [
                    GameObjectPortal(77, entry, spell, "Device", map_id, (10, 20, 30), map_id, expected),
                ])
                self.assertEqual(list(_gameobject_portals(rows, {(spell, 1)})), [])
                effects = {(spell, 0), (spell, 1)}
                targets.append(sql("spell_target_position", [spell, 1, map_id, 5, 6, 7, 0]))
                self.assertEqual(list(_gameobject_portals(export(), effects)), [])
                targets.pop()
                for record, index, changed in ((obj, 2, map_id + 1), (obj, 20, "custom"), (template, 48, ""),
                                               (template, 48, "custom"), (template, 1, 2), (template, slot, 1)):
                    if record[index] == changed:
                        continue
                    old, record[index] = record[index], changed
                    self.assertEqual(export(), [])
                    record[index] = old

    def test_blasted_lands_gates_export_one_caster_level_condition_on_all_continents(self):
        def sql(name, *values):
            return f"INSERT INTO {name} VALUES ({','.join(map(repr, values))});".encode()

        for entry, spell in ((195141, 65728), (195142, 65729)):
            template = [0] * 50
            template[0], template[1], template[3], template[14], template[48] = entry, 22, "Gate", spell, ""
            rows = [sql("gameobject_template", *template), sql("spell_target_position", spell, 0, 0, 5, 6, 7, 0)]
            for source in (0, 1, 530):
                obj = [0] * 22
                obj[:3], obj[9:12], obj[20] = [source + 1, entry, source], (1, 2, 3), ""
                rows.append(sql("gameobject", *obj))

            rule = [17, 0, spell, 0, 0, 27, 0, 58, 3, 0, 0, 184, 66, "", "level"]

            def exported(*conditions):
                data = export_objects([*rows, *(sql("conditions", *c) for c in conditions)])
                return list(_gameobject_portals(data, {(spell, 0)}))

            gates = exported(rule)
            self.assertEqual([(p.source_map, p.target_map, p.required_level) for p in gates],
                             [(0, 0, 58), (1, 0, 58), (530, 0, 58)])
            self.assertEqual(exported([*rule[:7], 62, *rule[8:]])[0].required_level, 62)
            self.assertFalse(LOCAL_DEVICES[entry].accepts(1, spell, 1))
            self.assertIsNone(exported()[0].required_level)
            self.assertIsNone(exported(rule, rule)[0].required_level)
            for index, value in ((4, 1), (5, 26), (6, 1), (8, 1), (10, 1)):
                self.assertIsNone(exported([*rule[:index], value, *rule[index + 1:]])[0].required_level)

    def test_level_gate_reports_the_block_before_walking_and_allows_other_crossings(self):
        start, end = (0, 0, 0), (100, 0, 0)
        city = GameObjectPortal(1, 195141, 65728, "Gate", 1, start, 0, end, required_level=58)
        alternate = GameObjectPortal(2, 9, 10, "Other", 1, (300, 0, 0), 0, end)
        play = SimpleNamespace(player_level=lambda: 57, walk_to=Mock())
        world = SimpleNamespace(map_id=1, pos=start, play=play, gameobject_use=Mock())
        self.assertEqual(travel.plan_ground_route(world, [city, alternate], 0, None), [alternate])
        result = travel.follow_route(world, [city], 0, end, travel.TravelDeadline(60))
        self.assertEqual((result["status"], result["level"], result["blocked_leg"]["required_level"]),
                         ("level_required", 57, 58))
        play.walk_to.assert_not_called()
        world.gameobject_use.assert_not_called()
        for level in (58, 90, None):
            play.player_level = lambda: level
            self.assertEqual(travel.plan_ground_route(world, [city, alternate], 0, None), [city])
            self.assertEqual(travel._route_failure(world, [city], 0, None), {})

    def test_device_measurement_finds_the_detour_to_a_disconnected_platform(self):
        start, gate, end = (0, 0, 0), (0, 100, 0), (10, 0, 0)
        portal = GameObjectPortal(7, 189985, 49305, "Nexus Portal", 578, gate, 578, end)

        def walk(a, b, *, allow_partial):
            self.assertFalse(allow_partial)
            return ([a, (0, 97, 0)], "ok") if (a, b) == (start, gate) else (None, "nopath")

        world = SimpleNamespace(map_id=578, pos=start, play=SimpleNamespace(nav_path=walk))
        self.assertEqual(travel.plan_ground_route(world, [portal], 578, end), [portal])
        self.assertIsNone(travel.plan_ground_route(world, [portal], 578, end, {portal.key}))
        world.play.nav_path = lambda a, b, **kwargs: ([a, b], "ok")
        self.assertEqual(travel.plan_ground_route(world, [portal], 578, end), [])

    def test_dalaran_crystals_read_direct_and_scripted_destinations_separately(self):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()

        records = []
        for entry, spell, script in ((191229, 42953, "go_tele_to_violet_stand"),
                                     (191230, 54620, "go_tele_to_dalaran_crystal")):
            template = [0] * 50
            template[0], template[1], template[3], template[24], template[48] = entry, 10, "Crystal", spell, script
            spawn = [0] * 22
            spawn[:3], spawn[9:12], spawn[20] = [entry + 1, entry, 571], [3, 4, 5], ""
            records.extend([sql("gameobject_template", template), sql("gameobject", spawn)])
        records.extend([sql("spell_target_position", [42953, 0, 571, 5, 6, 7, 0]),
                        sql("spell_target_position", [54620, 0, 571, 0, 0, 1, 0])])
        command = [54620, 0, 0, 6, 571, 0, 0, 11, 12, 13, 0]
        rows = export_objects([*records, sql("spell_scripts", command)])
        direct = {(42953, 0), (54620, 0)}
        down, up = _gameobject_portals(rows, direct, {(54620, 0)})
        self.assertEqual((down.destination, down.required_quest, down.quest_states),
                         ((5, 6, 7), 12790, ("incomplete", "rewarded")))
        self.assertEqual((up.destination, up.required_quest, up.quest_states), ((11, 12, 13), 12845, ("rewarded",)))
        self.assertEqual(list(_gameobject_portals(rows, direct)), [down])
        self.assertEqual(list(_gameobject_portals(rows, (), {(54620, 0)})), [up])
        for index, value in ((1, 2), (2, 3), (3, 7), (4, 0), (5, 1)):
            invalid = command.copy()
            invalid[index] = value
            self.assertEqual(export_objects([*records, sql("spell_scripts", invalid)]), [rows[0]])

    def test_crystal_requirements_distinguish_complete_and_rewarded_and_preserve_unknown(self):
        portal = GameObjectPortal(9, 191229, 42953, "Crystal", 571, (0, 0, 0), 571, (1, 2, 3),
                                  12790, ("incomplete", "rewarded"))
        report = travel.describe_leg(portal)
        self.assertEqual(report["required_quest_id"], 12790)
        self.assertEqual(report["allowed_quest_states"], ("incomplete", "rewarded"))
        for status, bit, blocked in (("none", False, True), ("complete", False, True), ("incomplete", False, False),
                                     ("rewarded", True, False), ("none", None, False)):
            with self.subTest(status=status, bit=bit):
                world = SimpleNamespace(play=SimpleNamespace(quest_status=lambda _: status),
                                        quest_progress=SimpleNamespace(completed=lambda _: bit), gameobject_use=Mock())
                with patch.object(travel, "_approach_interactive", return_value=(None, {"status": "portal_unavailable"})) as walk:
                    result = travel._cross_click(world, portal, lambda: 10)
                self.assertEqual(result["status"], "quest_required" if blocked else "portal_unavailable")
                self.assertEqual(walk.called, not blocked)
                world.gameobject_use.assert_not_called()

    def test_short_walk_does_not_query_the_mesh_for_distant_crystals(self):
        gate = GameObjectPortal(7, 191230, 54620, "Crystal", 571, (1000, 0, 0), 571, (1, 2, 3))
        a, b = (0, 0, 0), (3, 4, 0)
        world = SimpleNamespace(map_id=571, pos=a, play=SimpleNamespace(nav_path=Mock(return_value=([a, b], "ok"))))
        self.assertEqual(travel.plan_ground_route(world, [gate], 571, b), [])
        world.play.nav_path.assert_called_once_with(a, b, allow_partial=False)

    def test_revisiting_a_costlier_device_skips_the_mesh_query(self):
        start, first, second = (0, 0, 0), (100, 0, 0), (200, 0, 0)
        goal = (500, 0, 0)
        a = GameObjectPortal(1, 205359, 84699, "Throne", 646, start, 646, first)
        b = GameObjectPortal(2, 205360, 84700, "Temple", 646, second, 646, goal)
        walk = Mock(side_effect=lambda x, y, **kw: ([x, y], "ok"))
        world = SimpleNamespace(map_id=646, pos=start, play=SimpleNamespace(nav_path=walk))
        self.assertEqual(travel.plan_ground_route(world, [a, b], 646, goal), [a, b])
        self.assertNotIn((first, start), [call.args for call in walk.call_args_list])
        self.assertIn((first, second), [call.args for call in walk.call_args_list])

    def test_visible_wing_gate_is_checked_before_walking_and_again_before_clicking(self):
        start, end = (0, 0, 0), (100, 0, 0)
        gate = GameObjectPortal(30009, 181575, 28444, "Gate", 533, start, 533, end)
        obj = SimpleNamespace(guid=11, position=lambda: start, go_flags=0x640010)
        play = SimpleNamespace(nearest=Mock(return_value=obj), walk_to=Mock(), pending_worldport=None,
                               in_combat=lambda: False, is_dead=lambda: False,
                               nav_path=Mock(return_value=([start, end], "ok")))
        world = SimpleNamespace(map_id=533, pos=start, play=play, gameobject_use=Mock())
        result = travel.follow_route(world, [gate], 533, end, travel.TravelDeadline(60))
        self.assertEqual((result["status"], result["interaction_blocks"], result["go_flags"]),
                         ("portal_locked", ["not_selectable"], 0x640010))
        self.assertEqual(result["blocked_leg"]["spawn_id"], 30009)
        play.walk_to.assert_not_called()
        obj.go_flags = 0x20
        self.assertEqual(travel._route_failure(world, [gate], 533, end), {})
        play.in_combat = lambda: True
        self.assertEqual(travel._route_failure(world, [gate], 533, end)["status"], "in_combat")
        self.assertEqual(travel._cross_click(world, gate, lambda: 10), {"status": "in_combat"})
        play.in_combat = lambda: False
        obj.go_flags = 0x24
        self.assertEqual(travel._cross_click(world, gate, lambda: 10),
                         {"status": "portal_locked", "go_flags": 0x24, "interaction_blocks": ["condition"]})
        world.gameobject_use.assert_not_called()

    def test_halls_blocks_both_devices_before_using_them_in_combat(self):
        for entry in (204972, 204979):
            with self.subTest(entry=entry):
                point = (0, 0, 0)
                if entry == 204972:
                    portal = GossipPortal("go", 55, entry, "Device", 644, point, ((None, "Teleport"),), 644, (100, 0, 0))
                    cross = travel._cross_gossip
                else:
                    portal = GameObjectPortal(56, entry, 82916, "Device", 644, point, 644, (100, 0, 0))
                    cross = travel._cross_click
                obj = SimpleNamespace(guid=12, position=lambda: point)
                play = SimpleNamespace(nearest=Mock(return_value=obj), in_combat=Mock(return_value=True))
                world = SimpleNamespace(play=play, map_id=644, pos=point, gameobject_use=Mock())
                self.assertEqual(cross(world, portal, lambda: 10), {"status": "in_combat"})
                world.gameobject_use.assert_not_called()

    def test_unverified_local_spellcasters_stay_out_of_routes(self):
        row = {"spawn_id": 7, "entry": 1, "spell_id": 82916, "name": "Device", "map_id": 644,
               "entrance": (0, 1, 2), "targets": [{"effect_index": 0, "target_map": 644, "destination": (7, 8, 9)}]}
        self.assertEqual(list(_gameobject_portals([row], {(82916, 0)})), [])
        row["entry"] = 204979
        row["targets"][0]["target_map"] = 0
        self.assertEqual(list(_gameobject_portals([row], {(82916, 0)})), [])

    def test_exports_the_orb_only_when_its_native_script_is_bound(self):
        def insert(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});"

        entry, spawn, spell = 179879, 160436, 23460
        entrance = (-7662.91, -1218.73, 287.788)
        destination = (-7672.46, -1107.19, 396.65)
        template = [0] * 50
        template[:4] = [entry, 2, 4891, "Orb of Command"]
        template[48] = "go_orb_of_command"
        obj = [0] * 22
        obj[:3], obj[9:12], obj[20] = [spawn, entry, 0], entrance, ""
        overridden = obj.copy()
        overridden[0], overridden[20] = spawn + 1, "go_custom_orb"
        rows = [
            insert("areatrigger_teleport", [3726, "Blackwing Lair", 469, *destination, 0]),
            insert("gameobject_template", template),
            insert("gameobject", obj),
            insert("gameobject", overridden),
            insert("spell_target_position", [spell, 0, 469, *destination, 0.59]),
        ]
        with TemporaryDirectory() as root:
            directory = Path(root)
            source = directory / "world.sql"
            source.write_text("\n".join(rows), encoding="utf-8")
            output = directory / FILENAME
            output.write_text(json.dumps(read_dump(source)), encoding="utf-8")
            self.assertEqual(load_portals(directory, (), {(spell, 0)}), [
                GameObjectPortal(spawn, entry, spell, "Orb of Command", 0, entrance, 469, destination),
            ])
            self.assertEqual(load_portals(directory, ()), [])

            template[48] = "go_custom_orb"
            rows[1] = insert("gameobject_template", template)
            source.write_text("\n".join(rows), encoding="utf-8")
            output.write_text(json.dumps(read_dump(source)), encoding="utf-8")
            self.assertEqual(load_portals(directory, (), {(spell, 0)}), [])

    def test_route_keys_keep_spawn_and_trigger_ids_separate(self):
        crossing = edge(7, 0, 0, 1, 0)
        self.assertEqual(travel.plan_route([crossing, self.portal], 0, (0, 0, 0), 2), [crossing, self.portal])
        self.assertIsNone(travel.plan_route([crossing, self.portal], 0, (0, 0, 0), 2,
                                            excluded={("gameobject", 7)}))

    def test_walks_to_visible_object_before_click_and_confirms_arrival(self):
        item = SimpleNamespace(guid=123, position=lambda: self.portal.entrance, go_flags=0x20)
        play = SimpleNamespace(nearest=Mock(return_value=item), cross_map_arrival=None, transfer_aborts={},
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
            play.cross_map_arrival = {"map_id": 2, "kind": "cross_map", "position": self.portal.destination}

        play.walk_to = Mock(side_effect=walk)
        world.gameobject_use = Mock(side_effect=click)
        result = travel._cross_click(world, self.portal, lambda: 10)
        self.assertEqual(result["status"], "arrived")
        world.gameobject_use.assert_called_once_with(item.guid)

    def test_missing_object_is_never_clicked(self):
        play = SimpleNamespace(nearest=Mock(return_value=None), cross_map_arrival=None, pending_worldport=None)
        world = SimpleNamespace(pos=self.portal.entrance, map_id=1, play=play, gameobject_use=Mock())
        self.assertEqual(travel._cross_click(world, self.portal, lambda: 10), {"status": "portal_unavailable"})
        world.gameobject_use.assert_not_called()

    def test_only_one_compatible_spell_destination_is_joined(self):
        row = {"spawn_id": 7, "entry": 195141, "spell_id": 65728, "name": "Portal",
               "map_id": 1, "entrance": (8, 0, 0), "targets": [
                   {"effect_index": 0, "target_map": 2, "destination": (3, 4, 5)},
                   {"effect_index": 1, "target_map": 4, "destination": (4, 3, 2)},
               ]}
        self.assertEqual(list(_gameobject_portals([row], {(65728, 0)})), [self.portal])
        self.assertEqual(list(_gameobject_portals([row], {(65728, 0), (65728, 1)})), [])


class GossipPortalTests(unittest.TestCase):
    def setUp(self):
        self.portal = GossipPortal("unit", 10, 14387, "NPC", 0, (5, 0, 0), ((80, 1), (82, 0)), 409, (3, 4, 5))
        source = SimpleNamespace(guid=19, position=lambda: self.portal.entrance)
        play = SimpleNamespace(nearest=Mock(return_value=source), cross_map_arrival=None, face=Mock(), transfer_aborts={},
                               pending_worldport=None, is_dead=lambda: False, _wait=Mock())
        self.world = SimpleNamespace(pos=self.portal.entrance, map_id=0, play=play, gossip=None,
                                     gossip_select=Mock(), gossip_hello=Mock())

    def test_follows_observed_submenus_and_waits_for_native_arrival(self):
        world = self.world
        world.gossip_hello.side_effect = lambda _: self._menu(80, 1)

        def select(_option, _guid, menu):
            if menu == 80:
                self._menu(82, 0)
            else:
                world.map_id = 409
                world.play.cross_map_arrival = {"map_id": 409, "kind": "cross_map", "position": (3, 4, 5)}
                # Realms can send a local movement correction directly after a map transfer.
                world.play.teleport_arrival = {"map_id": 409, "kind": "same_map", "position": (3, 4, 5.1)}

        world.gossip_select.side_effect = select
        result = travel._cross_gossip(world, self.portal, lambda: 10)
        self.assertEqual(result["status"], "arrived")
        self.assertEqual(result["arrival"], world.play.cross_map_arrival)
        self.assertEqual([call.args for call in world.gossip_select.call_args_list], [(1, 19, 80), (0, 19, 82)])

    def test_will_not_select_a_now_paid_or_unrelated_menu(self):
        for menu, money in ((80, 5000), (81, 0)):
            with self.subTest(menu=menu, money=money):
                self.world.gossip_hello.side_effect = lambda _: self._menu(menu, 1, money)
                result = travel._cross_gossip(self.world, self.portal, lambda: 10)
                self.assertEqual(result["status"], "gossip_option_unavailable")
                self.world.gossip_select.assert_not_called()

    def _menu(self, menu, option, money=0):
        self.world.gossip = {"menu": menu, "guid": 19, "options": [{"id": option, "coded": False, "money": money}]}

    def test_exports_free_options_with_fixed_destinations_and_checks_spell_effects(self):
        def sql(table, fields):
            values = []
            for value in fields:
                values.append(f"'{value}'" if isinstance(value, str) else str(value))
            return f"INSERT INTO {table} VALUES ({','.join(values)});".encode()

        creature = [0] * 82
        creature[0], creature[8], creature[12], creature[60], creature[80] = 14387, "NPC", 80, "SmartAI", ""
        spawn = [0] * 30
        spawn[0], spawn[1], spawn[2], spawn[11], spawn[27] = 10, 14387, 0, 5, ""
        start = [0] * 30
        start[:10] = [14387, 0, 0, 2, 62, 0, 100, 0, 82, 0]
        start[13] = 72  # Close the gossip window, then follow the linked action.
        link = [0] * 30
        link[:7] = [14387, 0, 2, 0, 61, 0, 100]
        link[13], link[14], link[20] = 11, 25139, 7
        menu = [0] * 14
        menu[0], menu[1], menu[5], menu[7] = 80, 1, 1, 82
        finish = [0] * 14
        finish[0], finish[5] = 82, 1

        def exported():
            return export_gossip_portals([
                sql("creature_template", creature), sql("creature", spawn),
                sql("smart_scripts", start), sql("smart_scripts", link),
                sql("gossip_menu_option", menu), sql("gossip_menu_option", finish),
                sql("spell_target_position", [25139, 0, 409, 3, 4, 5, 0]),
            ])

        rows = exported()
        self.assertEqual(list(load_gossip_portals(rows, {(25139, 0)})), [self.portal])
        self.assertFalse(list(load_gossip_portals(rows, set())))
        finish[10] = 5000
        self.assertEqual(exported(), [])
        finish[10] = 0
        link[13], link[14], link[25:28] = 62, 409, [3, 4, 5]
        self.assertEqual(list(load_gossip_portals(exported(), set())), [self.portal])

    def test_smartai_dialogue_uses_reward_conditions_from_the_dump(self):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()

        creature = [0] * 82
        creature[0], creature[8], creature[12], creature[60], creature[80] = 14387, "Lothos", 5750, "SmartAI", ""
        spawn = [0] * 30
        spawn[0], spawn[1], spawn[5], spawn[11], spawn[27] = 165158, 14387, 1, 5, ""
        menu = [0] * 14
        menu[0], menu[5] = 5750, 1
        cast = [0] * 30
        cast[:10] = [14387, 0, 0, 0, 62, 0, 100, 0, 5750, 0]
        cast[13], cast[14], cast[20] = 11, 25139, 7
        reward = [15, 5750, 0, 0, 0, 8, 0, 7848, 0, 0, 0, 0, 0, "", ""]

        def load(*conditions):
            rows = export_gossip_portals([
                sql("creature", spawn), sql("creature_template", creature), sql("gossip_menu_option", menu),
                sql("smart_scripts", cast), sql("spell_target_position", [25139, 0, 409, 1080, -483, -108, 0]),
                *(sql("conditions", rule) for rule in conditions),
            ])
            portal, = load_gossip_portals(rows, {(25139, 0)})
            return portal

        portal = load(reward)
        self.assertEqual(travel.describe_leg(portal)["quest_options"],
                         [[{"quest_id": 7848, "allowed_states": ("rewarded",)}]])
        world = self.world
        world.play.quest_status = Mock()
        world.quest_progress = SimpleNamespace(completed=lambda q: False)
        other = GossipPortal("unit", 88, 11, "Other", 0, (100, 0, 0), ((10, 1),), 409, (0, 0, 0))
        for status in ("none", "incomplete", "complete", "failed"):
            world.play.quest_status.return_value = status
            result = travel.follow_route(world, [portal], 409, None, travel.TravelDeadline(5))
            self.assertEqual(result["status"], "quest_required")
            self.assertEqual(travel.plan_ground_route(world, [portal, other], 409, None), [other])
        world.gossip_hello.assert_not_called()
        world.play.quest_status.return_value = "rewarded"
        self.assertEqual(travel.plan_ground_route(world, [portal, other], 409, None), [portal])
        world.play.quest_status.assert_called_with(7848)
        self.assertFalse(load().visibility)
        for index, value in ((1, 999), (2, 1), (5, 5), (6, 1), (10, 1)):
            rule = reward.copy()
            rule[index] = value
            self.assertFalse(load(rule).visibility)
        alternative = reward.copy()
        alternative[4], alternative[7] = 1, 99
        self.assertFalse(load(reward, alternative).visibility)

    def test_mostrasz_requires_bound_quest_script_and_free_native_choice(self):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()

        creature = [0] * 82
        creature[0], creature[8], creature[12], creature[80] = 56314, "Mostrasz", 56314, "npc_mostrasz_56314"
        spawn = [0] * 30
        spawn[:6] = [353934, 56314, 0, 4922, 5155, 1]
        spawn[11:14], spawn[27] = [-3071.19, -3994.43, 267.288], ""
        menu = [0] * 14
        menu[0], menu[5] = 56314, 1

        def exported():
            return export_gossip_portals([sql("creature_template", creature), sql("creature", spawn),
                                          sql("gossip_menu_option", menu)])

        row, = exported()
        portal, = load_gossip_portals([row], ())
        self.assertEqual(portal.choices, ((56314, 0),))
        self.assertEqual(portal.destination, (14.685211, -1463.118896, 173.92))
        self.assertEqual(portal.target_map, 0)
        self.assertEqual(travel.describe_leg(portal)["quest_options"],
                         [[{"quest_id": 29934, "allowed_states": ("incomplete",)}]])
        with self.assertRaises(ValueError):
            list(load_gossip_portals([dict(row, required_quest=0)], ()))
        for fields, index, value in ((creature, 12, 0), (menu, 10, 10), (menu, 9, 1), (menu, 7, 1),
                                     (spawn, 27, "npc_other"), (spawn, 2, 1), (spawn, 5, 0)):
            previous, fields[index] = fields[index], value
            self.assertEqual(exported(), [])
            fields[index] = previous

    def test_ravenholdt_menu_is_only_routed_with_an_incomplete_quest(self):
        row = dict(source_kind="unit", spawn_id=353934, entry=56314, name="Mostrasz", map_id=0,
                   entrance=self.portal.entrance, choices=[(56314, 0)], required_quest=29934,
                   targets=[dict(target_map=0, destination=(14.685211, -1463.118896, 173.92), spell_effect=None)])
        portal, = load_gossip_portals([row], ())
        world = self.world
        world.play.quest_status = Mock()
        world.play.teleport_arrival = None
        for state in ("none", "failed", "complete", "rewarded"):
            world.play.quest_status.return_value = state
            result = travel.follow_route(world, [portal], 0, portal.destination, travel.TravelDeadline(5))
            self.assertEqual(result["status"], "quest_required")
            self.assertEqual(result["blocked_leg"]["entry"], 56314)
            self.assertEqual(travel.plan_ground_route(world, [portal], 0, (150, -1463, 174)), [])
        world.gossip_hello.assert_not_called()
        world.play.quest_status.return_value = "incomplete"
        self.assertEqual(travel.plan_ground_route(world, [portal], 0, portal.destination), [portal])
        world.play.quest_status.assert_called_with(29934)
        world.gossip_hello.side_effect = lambda _: self._menu(56314, 0)
        arrival = {"map_id": 0, "kind": "same_map", "position": portal.destination}
        world.gossip_select.side_effect = lambda *_: setattr(world.play, "teleport_arrival", arrival)
        self.assertEqual(travel._cross_gossip(world, portal, lambda: 2)["status"], "arrived")
        world.gossip_select.assert_called_once_with(0, 19, 56314)

    def test_zephyr_uses_the_bound_script_free_option_and_dump_spell_destination(self):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()

        creature = [0] * 82
        creature[0], creature[8], creature[12], creature[80] = 25967, "Zephyr", 9205, "npc_zephyr"
        spawn = [0] * 30
        spawn[0], spawn[1], spawn[2], spawn[5], spawn[11], spawn[27] = 100739, 25967, 530, 1, -1747, ""
        menu = [0] * 14
        menu[0], menu[5] = 9205, 1

        def exported():
            return export_gossip_portals([
                sql("creature_template", creature), sql("creature", spawn),
                sql("gossip_menu_option", menu), sql("spell_target_position", [37778, 0, 1, -8167, -4766, 34, 0]),
            ])

        portals = list(load_gossip_portals(exported(), {(37778, 0)}))
        self.assertEqual(portals, [GossipPortal("unit", 100739, 25967, "Zephyr", 530, (-1747, 0, 0),
                                              ((9205, 0),), 1, (-8167, -4766, 34))])
        self.assertEqual(list(load_gossip_portals(exported(), set())), [])
        menu[10] = 5000
        self.assertEqual(exported(), [])
        menu[10], spawn[27] = 0, "npc_other"
        self.assertEqual(exported(), [])


    def test_ulduar_exports_native_checkpoints_for_raid_spawns(self):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()

        template = [0] * 50
        template[0], template[1], template[3], template[48] = 194569, 10, "Ulduar Teleporter", "go_ulduar_teleporter"
        spawn = [0] * 23
        spawn[:6] = [73286, 194569, 603, 4273, 4665, 24]
        spawn[9:12] = [-706.122, -92.6024, 429.876]
        spawn[20] = ""
        rows = export_gossip_portals([
            sql("gameobject_template", template), sql("gameobject", spawn),
            sql("spell_target_position", [64014, 0, 603, -706.122, -92.6, 429.876, 0]),
            sql("spell_target_position", [64032, 0, 603, 131.248, -35.38, 409.803, 0]),
        ])
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["instance_checkpoint"])
        portal, = load_gossip_portals(rows, ())
        self.assertEqual(portal, GossipPortal(
            "go", 73286, 194569, "Ulduar Teleporter", 603, tuple(spawn[9:12]),
            ((None, "Teleport to the Formation Grounds."),), 603, (131.248, -35.38, 409.803),
            checkpoint_network="go_ulduar_teleporter",
        ))
        self.assertEqual(travel.plan_route([portal], 603, portal.entrance, 603, portal.destination), [portal])

    def test_shadowfang_exports_both_native_landings_for_the_same_courtyard_menu(self):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()

        template = [0] * 82
        template[0], template[8], template[80] = 51400, "Haunted Stable Hand", "npc_haunted_stable_hand_portal"
        spawn = [0] * 30
        spawn[:6] = [325951, 51400, 33, 209, 209, 6]
        spawn[11:14], spawn[27] = (-205.156, 2103.66, 76.979), ""
        rows = export_gossip_portals([sql("creature_template", template), sql("creature", spawn)])
        portals = list(load_gossip_portals(rows, ()))
        lower, upper = (-224.482, 2199.782, 79.761), (-249.633, 2261.914, 100.890)
        courtyard = [route for route in portals if route.possible_arrivals]
        self.assertEqual(len(portals), 4)
        self.assertEqual({route.destination for route in courtyard}, {lower, upper})
        self.assertEqual({route.choices for route in courtyard}, {((None, "Teleport to The Courtyard."),)})
        self.assertEqual(len({route.key for route in courtyard}), 2)
        for route in courtyard:
            self.assertEqual(set(travel.describe_leg(route)["possible_arrivals"]), {lower, upper})

    def test_replans_after_a_known_alternate_landing_without_opening_the_same_portal_again(self):
        entrance, expected, actual = (0, 0, 0), (100, 0, 0), (30, 0, 0)
        label = "Teleport to The Courtyard."
        candidates = (expected, actual)
        edges = [GossipPortal("unit", 325951, 51400, "Stable Hand", 33, entrance, ((None, label),), 33,
                              point, checkpoint_network="npc_haunted_stable_hand_portal", possible_arrivals=candidates)
                 for point in candidates]
        npc = SimpleNamespace(guid=19, position=lambda: entrance)
        play = SimpleNamespace(nearest=Mock(return_value=npc), teleport_arrival=None, transfer_aborts={},
                               pending_worldport=None, face=Mock(), is_dead=lambda: False)
        world = SimpleNamespace(map_id=33, pos=entrance, play=play, gossip=None)
        world.gossip_hello = Mock(side_effect=lambda guid: setattr(world, "gossip", {
            "guid": guid, "menu": 0, "options": [{"id": 0, "text": label, "money": 0, "coded": False}],
        }))

        def teleport(*_):
            world.pos = actual
            play.teleport_arrival = {"map_id": 33, "kind": "same_map", "position": actual}

        def walk(goal, *args, **kwargs):
            self.assertEqual(world.pos, actual)
            self.assertEqual(goal(), expected)
            world.pos = expected
            return "ok"

        world.gossip_select = Mock(side_effect=teleport)
        play.walk_to = Mock(side_effect=walk)
        result = travel.follow_route(world, edges, 33, expected, travel.TravelDeadline(20))
        self.assertEqual(result["status"], "arrived")
        self.assertEqual(len(result["legs"]), 1)
        self.assertTrue(result["legs"][0]["alternate_landing"])
        self.assertEqual(result["legs"][0]["arrival"]["position"], actual)
        world.gossip_hello.assert_called_once_with(19)
        world.gossip_select.assert_called_once_with(0, 19, 0)
        play.walk_to.assert_called_once()

    def test_halls_of_origination_exports_live_menu_text_and_usable_departures(self):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()

        script = "go_halls_of_origination_transit_device"
        template = [0] * 50
        template[0], template[1], template[3], template[48] = 204972, 10, "Transit Device", script
        rows = [sql("gameobject_template", template)]
        template[0], template[48] = 204979, script + "_2"
        rows.append(sql("gameobject_template", template))
        for spawn_id, entry, point in (
            (542237, 204972, (-938.634, 472.339, 53.8349)),
            (189862, 204972, (-536.462, 193.262, 79.839)),
            (189869, 204979, (-506.194, -337.028, 162.363)),
        ):
            spawn = [0] * 23
            spawn[:6] = [spawn_id, entry, 644, 4945, 4945, 6]
            spawn[9:12], spawn[20] = point, ""
            rows.append(sql("gameobject", spawn))

        routes = list(load_gossip_portals(export_gossip_portals(rows), ()))
        chamber = "Teleport to Chamber of Prophecy."
        tomb = "Teleport to Tobm of the Earthrager."
        vault = "Teleport to The Vaults of Lights."
        self.assertEqual([(route.spawn_id, route.choices[0][1]) for route in routes], [
            (542237, chamber), (542237, tomb), (542237, vault), (189862, tomb), (189862, vault),
        ])
        self.assertTrue(all(route.checkpoint_network == script and route.target_map == 644 for route in routes))
        self.assertEqual({route.spawn_id: route.approach_detour for route in routes}, {
            542237: (6487, (-942.0, 479.0, 52.682)), 189862: None,
        })

    def test_deadmines_exports_native_coordinates_and_skips_the_current_pad(self):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()

        template = [0] * 50
        template[0], template[1], template[3], template[48] = (
            208002, 10, "Goblin Teleporter", "go_deadmines_teleport",
        )
        pads = {
            187654: ("Teleport to entrance.", (-64.1528, -385.99, 53.192)),
            187652: ("Teleport to The Mast Room.", (-305.321, -491.292, 49.232)),
            187653: ("Teleport to The Foundry.", (-201.096, -606.05, 19.3022)),
            187655: ("Teleport to Ironclad Cove.", (-129.915, -788.898, 17.3409)),
        }
        rows = [sql("gameobject_template", template)]
        for spawn_id, (_, position) in pads.items():
            spawn = [0] * 23
            spawn[:6] = [spawn_id, 208002, 36, 1581, 1581, 6]
            spawn[9:12] = position
            spawn[20] = ""
            rows.append(sql("gameobject", spawn))
        portals = list(load_gossip_portals(export_gossip_portals(rows), ()))
        self.assertEqual(
            {(portal.spawn_id, portal.choices, portal.destination, portal.checkpoint_network) for portal in portals},
            {(spawn_id, ((None, label),), position, "go_deadmines_teleport")
             for spawn_id in pads for dest_id, (label, position) in pads.items() if spawn_id != dest_id},
        )

    def test_well_of_eternity_exports_all_destinations_from_a_heroic_pad(self):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()

        template = [0] * 50
        template[0], template[1], template[3], template[48] = (
            209998, 10, "Time Transit Device", "go_well_of_eternity_teleport",
        )
        spawn = [0] * 23
        spawn[:6] = [191354, 209998, 939, 5788, 5993, 4]
        spawn[9:12] = [3221.69, -5003.71, 194.093]
        spawn[20] = ""
        checkpoints = {
            107934: ("Teleport to Start.", (3219.32, -4995.56, 194.1)),
            107979: ("Teleport to Azshara's Palace.", (3490.91, -5005.29, 197.63)),
            107691: ("Teleport to Well of Eternity.", (3062.74, -5564.3, 18.13)),
        }
        rows = export_gossip_portals([
            sql("gameobject_template", template), sql("gameobject", spawn),
            *(sql("spell_target_position", [spell, 0, 939, *point, 0])
              for spell, (_, point) in checkpoints.items()),
        ])
        portals = list(load_gossip_portals(rows, ()))
        self.assertEqual(
            [(portal.checkpoint_network, portal.choices, portal.destination) for portal in portals],
            [("go_well_of_eternity_teleport", ((None, label),), point) for label, point in checkpoints.values()],
        )

    def test_same_map_gossip_requires_a_fresh_teleport_at_the_expected_checkpoint(self):
        destination = (131.248, -35.38, 409.803)
        portal = GossipPortal("go", 73286, 194569, "Ulduar Teleporter", 603, (0, 0, 0),
                              ((None, "Teleport to the Formation Grounds."),), 603, destination)
        world = self.world
        world.map_id = 603
        world.gameobject_use = Mock(side_effect=lambda _: setattr(world, "gossip", {"guid": 19, "menu": 0, "options": []}))
        world.play.teleport_arrival = {"map_id": 603, "position": destination, "kind": "same_map"}

        self.assertEqual(travel._cross_gossip(world, portal, lambda: 10), {
            "status": "gossip_option_unavailable", "observed_menu_id": 0, "offered_options": [],
        })
        world.gossip_select.assert_not_called()

        def open_portal(_guid):
            world.gossip = {"guid": 19, "menu": 0, "options": [
                {"id": 1, "text": "Teleport to the Formation Grounds.", "coded": False, "money": 0},
            ]}

        world.gameobject_use.side_effect = open_portal
        self.assertEqual(travel._cross_gossip(world, portal, lambda: 10)["status"], "portal_unconfirmed")
        for position, expected in (((100, -35, 409), "unexpected_arrival"), (destination, "arrived")):
            with self.subTest(expected=expected):
                def move(*_):
                    world.play.teleport_arrival = {"map_id": 603, "position": position, "kind": "same_map"}
                world.gossip_select.side_effect = move
                self.assertEqual(travel._cross_gossip(world, portal, lambda: 10)["status"], expected)


    def test_travel_uses_native_menu_to_avoid_speculative_checkpoint_transfers(self):
        locked = GossipPortal("go", 191367, 209441, "Time Transit Device", 938, (0, 0, 0),
                              ((None, "Bronze Dragonshrine."),), 938, (120, 0, 0),
                              checkpoint_network="go_end_time_teleport")
        alternate = GossipPortal("go", 191369, 209442, "Time Transit Device", 938, (1, 0, 0),
                                 ((None, "Bronze Dragonshrine."),), 938, (120, 0, 0),
                                 checkpoint_network="go_end_time_teleport")
        entryway = GossipPortal("go", 191367, 209441, "Time Transit Device", 938, (0, 0, 0),
                                ((None, "Entryway of Time."),), 938, (20, 0, 0),
                                checkpoint_network="go_end_time_teleport")
        play = SimpleNamespace(is_dead=lambda: False, pending_worldport=None, walk_to=Mock(return_value="ok"))
        world = SimpleNamespace(map_id=938, pos=(0, 0, 0), play=play)
        with patch.object(travel, "_cross_gossip", return_value={
            "status": "gossip_option_unavailable", "observed_menu_id": 0, "offered_options": ["Entryway of Time."],
        }) as cross:
            report = travel.follow_route(world, [locked, alternate, entryway], 938, locked.destination,
                                         travel.TravelDeadline(30))
        cross.assert_called_once()
        play.walk_to.assert_called_once()
        self.assertEqual(report["status"], "arrived")
        self.assertEqual([leg["status"] for leg in report["legs"]], ["gossip_option_unavailable"])


    def test_black_temple_checkpoint_uses_the_native_option_and_same_map_spell_destination(self):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()

        template = [0] * 82
        template[0], template[8], template[80] = 23411, "Spirit of Olum", "npc_spirit_of_olum"
        spawn = [0] * 32
        spawn[:6] = [85768, 23411, 564, 3959, 3959, 16]
        spawn[11:14], spawn[27] = [203.966, 999.811, -64.22], ""
        rows = export_gossip_portals([
            sql("creature_template", template), sql("creature", spawn),
            sql("spell_target_position", [41566, 0, 564, 702.22, 200.3, 125.01, 4.73]),
            sql("spell_target_position", [41566, 1, 564, 0, 0, 50, 0]),
            sql("spell_target_position", [41566, 0, 530, 0, 0, 50, 0]),
        ])
        checkpoint, = load_gossip_portals(rows, ())
        self.assertEqual((checkpoint.source_kind, checkpoint.spawn_id, checkpoint.entry), ("unit", 85768, 23411))
        self.assertEqual(checkpoint.choices, ((None, 0),))
        self.assertEqual(checkpoint.destination, (702.22, 200.3, 125.01))
        self.assertEqual(checkpoint.source_map, checkpoint.target_map)

    def test_icecrown_checkpoints_skip_the_current_pad_and_gm_destination(self):
        def sql(table, fields):
            return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()

        template = [0] * 50
        template[0], template[1], template[3], template[48] = 202242, 10, "Scourge Transporter", "icecrown_citadel_teleport"
        spawn = [0] * 23
        spawn[:6] = [53295, 202242, 631, 0, 0, 120]
        spawn[9:12] = [-17.0711, 2211.47, 30.0546]
        spawn[20] = ""
        rows = export_gossip_portals([
            sql("gameobject_template", template), sql("gameobject", spawn),
            sql("spell_target_position", [70781, 0, 631, -17.0711, 2211.47, 30.0546, 0]),
            sql("spell_target_position", [70856, 0, 631, -503.62, 2211.47, 62.8235, 0]),
            sql("spell_target_position", [70860, 0, 631, 529.302, -2124.49, 840.857, 0]),
        ])
        portal, = load_gossip_portals(rows, ())
        self.assertEqual(portal.choices, ((None, 1),))
        self.assertIsNone(portal.checkpoint_network)
        self.assertEqual(travel.describe_leg(portal)["choices"], [{"option_id": 1}])
        self.assertEqual(portal.destination, (-503.62, 2211.47, 62.8235))

    def test_icecrown_checkpoint_chooses_the_native_option_id_in_a_localized_menu(self):
        portal = GossipPortal("go", 53295, 202242, "Scourge Transporter", 631, (0, 0, 0),
                              ((None, 1),), 631, (-503.62, 2211.47, 62.8235))
        world = self.world
        world.map_id = 631
        world.play.teleport_arrival = None
        options = []
        world.gameobject_use = Mock(side_effect=lambda _: setattr(
            world, "gossip", {"guid": 19, "menu": 0, "options": options}))
        self.assertEqual(travel._cross_gossip(world, portal, lambda: 8)["offered_option_ids"], [])
        world.gossip_select.assert_not_called()
        options.append({"id": 1, "text": "传送到诅咒大厅。", "coded": False, "money": 0})

        def arrived(*_):
            world.play.teleport_arrival = {"map_id": 631, "kind": "same_map", "position": portal.destination}

        world.gossip_select.side_effect = arrived
        self.assertEqual(travel._cross_gossip(world, portal, lambda: 8)["status"], "arrived")
        world.gossip_select.assert_called_once_with(1, 19, 0)


    def test_icecrown_prefers_one_direct_checkpoint_over_two_instant_steps(self):
        start, intermediate, target = (0, 0, 0), (40, 0, 0), (100, 0, 0)
        direct = GossipPortal("go", 53295, 202242, "Scourge Transporter", 631, start,
                              ((None, 2),), 631, target)
        first = GossipPortal("go", 53295, 202242, "Scourge Transporter", 631, start,
                             ((None, 1),), 631, intermediate)
        second = GossipPortal("go", 53294, 202243, "Scourge Transporter", 631, intermediate,
                              ((None, 2),), 631, target)
        self.assertEqual(travel.plan_route([direct, first, second], 631, start, 631, target), [direct])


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
        self.assertEqual(travel.describe_leg(self.ship)["expected_arrival"], self.ship.destination)


    def test_default_budget_covers_the_long_departure_wait_and_counts_each_leg_once(self):
        origin = Dock(PathNode(5, 0, (0.0, 0.0, 0.0), 2, 60), 30_761, 90_761, 0.0)
        target = Dock(PathNode(36, 571, (5.0, 0.0, 0.0), 2, 60), 300_359, 360_359, 0.0)
        route = Route(20, 181688, "Northspear", "Northspear", 7446, 445_942, (origin, target))
        outbound, inbound = transport_ride.cross_map_legs([route])
        self.assertEqual(outbound.schedule_budget, 686)
        self.assertEqual(inbound.schedule_budget, 593)

        budget = travel.TravelDeadline(None)
        budget.include([outbound])
        budget.include([outbound])
        self.assertEqual(budget.seconds, 746)
        budget.include([inbound])
        self.assertEqual(budget.seconds, 1339)

        explicit = travel.TravelDeadline(20)
        explicit.include([outbound])
        self.assertEqual(explicit.seconds, 20)

        from wowcli.cli import _session_budget
        args = SimpleNamespace(hold=0, max_session=0)
        catalog = SimpleNamespace(transport_routes=[route])
        self.assertEqual(_session_budget(args, ["transport-take 181688 571"], catalog), 750)
        self.assertEqual(_session_budget(args, ["travel-to 571"], catalog), 1403)
        self.assertEqual(_session_budget(args, ["fly-travel 571 1,2"], catalog), 1523)
        self.assertEqual(_session_budget(args, ["transport-take 181688 571 timeout=9e2"], catalog), 964)
        args.max_session = 45
        self.assertEqual(_session_budget(args, ["travel-to 571"], catalog), 45)

    def test_unavailable_portal_reserves_time_for_the_fallback_ship(self):
        gate = edge(3, 1, 20, 0, 10)
        play = SimpleNamespace(pending_worldport=None, is_dead=lambda: False)
        world = SimpleNamespace(map_id=1, pos=self.ship.entrance, on_transport=False, play=play)
        budget = travel.TravelDeadline(None, default=80, allowance=30)
        initial_deadline = budget.expires

        def cross(world, leg, deadline):
            self.assertIs(leg, self.ship)
            self.assertGreater(deadline, initial_deadline)
            world.map_id, world.pos = leg.target_map, leg.destination
            return {"status": "arrived"}

        with patch.object(travel, "_cross", return_value={"status": "entrance_unreachable"}), \
                patch.object(travel, "_cross_transport", side_effect=cross):
            result = travel.follow_route(world, [self.ship, gate], 0, None, budget)
        self.assertEqual(result["status"], "arrived")
        self.assertEqual(budget.seconds, self.ship.schedule_budget + 30)
        self.assertEqual([leg["kind"] for leg in result["legs"]], ["area_trigger", "transport"])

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
            result = travel.follow_route(world, [self.ship, gate], 0, None, travel.TravelDeadline(300))
        self.assertEqual(result["status"], "arrived")
        self.assertEqual(result["unavailable_transport_spawns"], [7])
        self.assertEqual([leg["kind"] for leg in result["legs"]], ["transport", "area_trigger"])

    def test_elevator_planning_compares_walkable_paths_between_floors(self):
        lower = Dock(PathNode(0, 1, (1704.78, -4265.96, 34.88), 0, 4), 31400, 35533, 3.97628)
        upper = Dock(PathNode(1, 1, (1704.78, -4265.96, 101.34), 0, 4), 13967, 18833, 3.97628)
        elevator = Route(187462, 206608, "Orgrimmar Elevator", "Elevator", 9542, 33333, (lower, upper), local=True)
        outbound, inbound = tuple(transport_ride.ride_legs([elevator]))
        legs = [outbound, inbound]
        start, goal = outbound.entrance, outbound.destination
        nav_path = Mock(return_value=(None, "nopath"))
        world = SimpleNamespace(map_id=1, pos=start, play=SimpleNamespace(nav_path=nav_path, objs={}))

        self.assertEqual(travel.plan_ground_route(world, legs, 1, goal), [outbound])
        nav_path.assert_any_call(start, goal, allow_partial=False)

        nav_path.return_value = ([start, goal], "ok")
        self.assertEqual(travel.plan_ground_route(world, legs, 1, goal), [])

    def test_same_map_plan_prefers_the_airship_that_can_depart_sooner(self):
        low = (-3994.25, -6316.41, 87.88)
        high = (-2687.15, -6477.31, 307.77)
        after = Dock(PathNode(2, 0, low, 2, 15), 14_180, 29_180, 4.84)
        before = Dock(PathNode(13, 0, high, 2, 15), 117_643, 132_643, 1.068)
        eastbound = Route(13, 206329, "Dragonmaw and Krazzworks", "Zeppelin", 3031, 205_464, (after, before))
        other_high = Dock(PathNode(2, 0, high, 2, 15), 5_049, 20_049, 1.068)
        other_low = Dock(PathNode(8, 0, low, 2, 15), 107_051, 122_051, 4.84)
        westbound = Route(14, 206328, "Dragonmaw and Krazzworks", "Zeppelin", 3031, 205_464, (other_high, other_low))
        out, _, _, later = tuple(transport_ride.ride_legs([eastbound, westbound]))
        play = SimpleNamespace(nav_path=Mock(return_value=(None, "nopath")), run_speed=lambda: 7.0)
        world = SimpleNamespace(map_id=0, pos=out.entrance, play=play)
        phases = {206329: 12_000, 206328: 12_000}
        with patch.object(travel.transports, "_observation",
                          side_effect=lambda world, route, now: {"estimated_progress_ms": phases[route.entry]}):
            chosen = travel.plan_ground_route(world, [out, later], 0, out.destination)
            self.assertEqual(chosen, [out])
            phases[206329] = 26_000
            chosen = travel.plan_ground_route(world, [out, later], 0, out.destination)
            self.assertEqual(chosen, [later])

    def test_same_map_travel_uses_faster_transport_then_walks_to_coordinates(self):
        origin = Dock(PathNode(27, 1, (1700.0, -4200.0, 151.0), 2, 60), 347_605, 407_605, 0.76)
        target = Dock(PathNode(4, 1, (-1026.0, 376.0, 150.0), 2, 60), 40_192, 100_192, 0.13)
        route = Route(10, 190549, "Orgrimmar and Thunder Bluff", "The Zephyr", 3031, 598_857, (origin, target))
        legs = tuple(transport_ride.ride_legs([route]))
        outbound, inbound = legs
        start = outbound.entrance
        destination = tuple(value + offset for value, offset in zip(outbound.destination, (5, 0, 0)))
        self.assertEqual(travel.plan_route(legs, 1, start, 1, destination), [outbound])
        self.assertEqual(travel.plan_route(legs, 1, start, 1, start), [])
        self.assertEqual(travel.plan_route(legs, 1, start, 1), [])
        self.assertEqual(travel.plan_route(legs, 1, start, 1, destination, {outbound.key}), [])

        play = SimpleNamespace(pending_worldport=None, is_dead=lambda: False)
        world = SimpleNamespace(map_id=1, pos=start, on_transport=False, play=play)
        budget = travel.TravelDeadline(None)

        def ride(world, leg, deadline):
            self.assertIs(leg, outbound)
            self.assertEqual(deadline, budget.expires)
            world.pos = leg.destination
            return {"status": "arrived"}

        def walk(goal, *args, **options):
            self.assertEqual(world.pos, outbound.destination)
            self.assertTrue(options["require_path"])
            world.pos = goal()
            return "ok"

        play.walk_to = Mock(side_effect=walk)
        with patch.object(travel, "_cross_transport", side_effect=ride) as cross:
            result = travel.follow_route(world, legs, 1, destination, budget)
        cross.assert_called_once()
        self.assertEqual((result["status"], world.pos), ("arrived", destination))
        self.assertEqual(budget.seconds, outbound.schedule_budget + travel.GROUND_ALLOWANCE)

        from wowcli.cli import _session_budget
        args = SimpleNamespace(hold=0, max_session=0)
        catalog = SimpleNamespace(transport_routes=(route,))
        self.assertEqual(_session_budget(args, ["travel-to 1 -1026,376,133"], catalog),
                         outbound.schedule_budget + inbound.schedule_budget + travel.GROUND_ALLOWANCE + 64)
