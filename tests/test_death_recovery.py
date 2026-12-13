import json
import struct
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import ByteReader, TrackedObject, UF_PLAYER_BYTES, UF_PLAYER_SELF_RES_SPELL, WorldClient
from wowcli.gameplay import death_recovery
from wowcli.gameplay.area_triggers import AreaTrigger, AreaTriggerTracker
from wowcli.portal_data import Portal


def corpse_reply(map_id=0, corpse_map_id=0):
    return ByteReader(b"\x10\x00" + struct.pack("<fIfif", 17.0, map_id, 100.0, corpse_map_id, -24.0))


class DeathRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.recovery = death_recovery.DeathRecovery()
        self.me = TrackedObject(123, 4)
        self.play = SimpleNamespace(
            teleport_arrival=None, pending_worldport=None,
            me=Mock(return_value=self.me), is_ghost=Mock(return_value=True), is_dead=Mock(return_value=True),
            corpse_query=Mock(), _wait=lambda predicate, timeout: predicate(), walk_to=Mock(),
        )
        self.world = SimpleNamespace(play=self.play, char_guid=123, map_id=0, pos=(100.0, -24.0, 17.0),
                                     send_packet=Mock(), emit=Mock(), release_spirit=Mock(), reclaim_corpse=Mock())

    def instance_gate(self):
        play, world = self.play, self.world
        play.corpse_query.side_effect = lambda: self.recovery.receive(
            world, death_recovery.CORPSE_QUERY_REPLY, corpse_reply(corpse_map_id=34))
        play.transfer_aborts, play.cross_map_arrival, play.rooted = {}, None, False
        world._observe_walk_area_triggers = Mock()
        world.char_race, world.pos = 1, (150., -24., 17.)
        trigger = AreaTrigger(101, 0, (103., -24., 17.), 0, 4., (0, 0, 0), 0)
        gate = Portal(trigger, "Stockade", 34, (49., .5, -16.))
        world.client_catalog = SimpleNamespace(travel_portals=[replace(gate, target_map=36), gate])
        play.nav_path = Mock(return_value=([trigger.center], "ok"))
        return gate

    def enter(self, **options):
        self.recovery.execute(self.world, "corpse-return", [], dict(options, via="entrance"))
        self.assertEqual(self.world.emit.call_args.args, ("corpse_return_result",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_entrance_preview_refreshes_the_marker_without_walking_or_reclaiming(self):
        gate = self.instance_gate()
        self.recovery.corpse = death_recovery.CorpseLocation(0, 36, (10, 20, 30))
        row = self.enter(preview="1")
        self.assertEqual((row["status"], row["corpse_map_id"]), ("route_available", 34))
        self.assertEqual(row["entrance"]["trigger_id"], 101)
        self.assertEqual(row["entrance"]["walk_to"], list(gate.entrance))
        self.assertNotEqual(row["marker_position"], row["entrance"]["walk_to"])
        self.play.walk_to.assert_not_called()
        self.world._observe_walk_area_triggers.assert_not_called()
        self.world.reclaim_corpse.assert_not_called()
        self.world.send_packet.assert_not_called()

    def test_only_the_requested_ghost_gate_fires_after_walking_inside(self):
        gate = self.instance_gate()
        world = self.world
        world.move_guid, world.on_transport = None, False
        world.areatrigger = Mock()
        self.play.on_taxi = Mock(return_value=False)
        world._walk_trigger_tracker = AreaTriggerTracker([gate.trigger, replace(gate.trigger, id=200)])
        observe = WorldClient._observe_walk_area_triggers
        self.assertFalse(observe(world, ghost_entrance=101))
        world.pos = gate.entrance
        self.assertFalse(observe(world))
        self.play.is_ghost.return_value = False
        self.assertFalse(observe(world, ghost_entrance=101))
        self.play.is_ghost.return_value = True
        world.areatrigger.assert_not_called()
        self.assertTrue(observe(world, ghost_entrance=101))
        self.assertFalse(observe(world, ghost_entrance=101))
        world.areatrigger.assert_called_once_with(101, entered=True)
        world.pos = (150, -24, 17)
        self.assertTrue(observe(world, ghost_entrance=101))
        world.areatrigger.assert_called_with(101, entered=False)

    def test_entrance_needs_both_cross_map_arrival_and_a_living_character(self):
        gate = self.instance_gate()
        play, world = self.play, self.world

        def walk(goal, radius, verb, args, **options):
            self.assertFalse(options["abort_fn"]())
            self.assertTrue(options["require_path"])
            self.assertEqual(verb, "corpse-return")
            world.pos = goal()
            return "ok"

        def arrive(*, ghost_entrance):
            self.assertEqual(ghost_entrance, 101)
            play.cross_map_arrival = {"map_id": 34, "position": gate.destination, "kind": "cross_map"}
            world.map_id, world.pos = 34, gate.destination

        play.walk_to.side_effect = walk
        world._observe_walk_area_triggers.side_effect = arrive
        self.assertEqual(self.enter()["status"], "resurrection_unconfirmed")
        world.map_id, world.pos = 0, (150., -24., 17.)

        def rez(**kwargs):
            arrive(**kwargs)
            play.is_dead.return_value = play.is_ghost.return_value = False

        world._observe_walk_area_triggers.side_effect = rez
        row = self.enter()
        self.assertEqual((row["status"], row["state"]), ("resurrected", "alive"))
        self.assertEqual(row["entrance"]["arrival"]["map_id"], 34)
        self.assertEqual(self.enter()["status"], "alive")
        self.world.reclaim_corpse.assert_not_called()

    def test_entrance_refuses_other_destinations_partial_paths_and_unsafe_previews(self):
        gate = self.instance_gate()
        self.play.nav_path.return_value = (None, "no_path")
        self.assertEqual(self.enter()["status"], "entrance_unreachable")
        self.world.client_catalog.travel_portals = [replace(gate, target_map=36), replace(gate, spell_id=100)]
        self.assertEqual(self.enter()["status"], "no_local_entrance")
        self.world.client_catalog.travel_portals = []
        self.assertEqual(self.enter()["status"], "portal_data_unavailable")
        for options in ({"preview": "1"}, {"via": "water", "preview": "1"}, {"via": "entrance", "preview": "0"}):
            with self.assertRaises(ValueError):
                self.recovery.execute(self.world, "corpse-return", [], options)
        self.play.walk_to.assert_not_called()

    def test_query_distinguishes_an_entrance_from_an_absent_corpse(self):
        self.play.corpse_query.side_effect = lambda: self.recovery.receive(
            self.world, death_recovery.CORPSE_QUERY_REPLY, corpse_reply(corpse_map_id=30))
        self.recovery.execute(self.world, "corpse-location", [], {})
        fields = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual(fields["corpse"], {"map_id": 0, "corpse_map_id": 30, "position": [100.0, -24.0, 17.0]})
        self.assertIsNone(fields["distance_yards"])
        self.assertEqual(self.recovery.return_or_reclaim(self.world, "corpse-return", 30), "corpse_on_other_map")
        self.play.walk_to.assert_not_called()

        self.play.corpse_query.side_effect = lambda: self.recovery.receive(
            self.world, death_recovery.CORPSE_QUERY_REPLY, ByteReader(bytes(22)))
        self.assertEqual(self.recovery.query(self.world), "not_found")
        self.assertIsNone(self.recovery.corpse)

    def test_durability_notice_preserves_reported_zero_and_original_map(self):
        self.assertIsNone(self.recovery.snapshot(self.world)["last_durability_notice"])
        with patch.object(death_recovery.time, "monotonic", return_value=30) as clock:
            self.recovery.receive(self.world, 0x1E3E, ByteReader(bytes(4)))
            self.assertEqual(self.world.emit.call_args.args, ("death_durability",))
            data = json.loads(self.world.emit.call_args.kwargs["data"])
            self.assertEqual(data, {"map_id": 0, "reported_percent": 0})
            clock.return_value = 33.25
            self.world.map_id = 1
            self.recovery.execute(self.world, "death-state", [], {})
            row = json.loads(self.world.emit.call_args.kwargs["data"])
            self.assertEqual(row["last_durability_notice"], dict(data, age_ms=3250))
            self.recovery.receive(self.world, 0x1E3E, ByteReader(struct.pack("<I", 10)))
            with self.assertRaises(ValueError):
                self.recovery.receive(self.world, 0x1E3E, ByteReader(bytes(5)))
            self.assertEqual(self.recovery.snapshot(self.world)["last_durability_notice"],
                             {"map_id": 1, "reported_percent": 10, "age_ms": 0})

    def test_reclaim_requires_ghost_range_and_an_elapsed_server_delay(self):
        self.recovery.receive(self.world, death_recovery.CORPSE_QUERY_REPLY, corpse_reply())
        self.world.pos = (141.0, -24.0, 17.0)
        self.assertEqual(self.recovery.return_or_reclaim(self.world, "corpse-reclaim", 30), "too_far")
        self.world.pos = (100.0, -24.0, 17.0)

        with patch.object(death_recovery.time, "monotonic", return_value=10):
            self.recovery.receive(self.world, death_recovery.CORPSE_RECLAIM_DELAY,
                                  ByteReader(b"\x00" + struct.pack("<I", 30000)))
            self.assertEqual(self.recovery.remaining_ms(), 30000)
            self.assertEqual(self.recovery.return_or_reclaim(self.world, "corpse-reclaim", 30), "waiting")
        self.world.reclaim_corpse.assert_not_called()

        def server_resurrect(guid):
            self.play.is_ghost.return_value = False
            self.play.is_dead.return_value = False
            self.recovery.receive(self.world, death_recovery.DEATH_RELEASE_LOCATION,
                                  ByteReader(struct.pack("<Ifff", 0xFFFFFFFF, 0, 0, 0)))

        self.world.reclaim_corpse.side_effect = server_resurrect
        with patch.object(death_recovery.time, "monotonic", return_value=41):
            self.assertEqual(self.recovery.return_or_reclaim(self.world, "corpse-reclaim", 30), "resurrected")
        self.world.reclaim_corpse.assert_called_once_with(123)
        self.assertIsNone(self.recovery.corpse)
        self.assertIsNone(self.recovery.remaining_ms())

    def test_disconnected_deck_reports_no_path_without_reclaiming(self):
        self.recovery.receive(self.world, death_recovery.CORPSE_QUERY_REPLY, corpse_reply())
        self.world.pos = (240., -24., 17.)
        self.play.walk_to.return_value = "no_path"
        self.assertEqual(self.recovery.return_or_reclaim(self.world, "corpse-return", 20), "no_path")
        self.world.reclaim_corpse.assert_not_called()

    def test_self_res_preview_and_mismatched_confirmation_never_cast(self):
        self.play.is_ghost.return_value = False
        self.assertEqual(self.recovery.self_res(self.world, None), "unavailable")
        self.me.fields[UF_PLAYER_SELF_RES_SPELL] = 3026
        self.recovery.execute(self.world, "self-res", [], {})
        result = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["self_res_spell_id"]), ("available", 3026))
        self.assertEqual(self.recovery.self_res(self.world, 21169), "spell_changed")
        for args in (["0"], ["1", "2"], ["auto"], ["4294967296"]):
            with self.assertRaisesRegex(ValueError, "usage"):
                self.recovery.execute(self.world, "self-res", args, {})
        with self.assertRaisesRegex(ValueError, "usage"):
            self.recovery.execute(self.world, "self-res", [], {"force": "1"})
        self.world.send_packet.assert_not_called()

    def test_self_res_requires_unreleased_death(self):
        self.me.fields[UF_PLAYER_SELF_RES_SPELL] = 21169
        self.assertIsNone(self.recovery.snapshot(self.world)["self_res_spell_id"])
        self.assertEqual(self.recovery.self_res(self.world, 21169), "ghost")
        self.play.is_ghost.return_value = self.play.is_dead.return_value = False
        self.assertEqual(self.recovery.self_res(self.world, 21169), "alive")
        self.play.me.return_value = None
        self.assertEqual(self.recovery.self_res(self.world, 21169), "unknown")
        self.world.send_packet.assert_not_called()

    def test_self_res_needs_a_living_player_even_if_spell_is_cleared(self):
        self.play.is_ghost.return_value = False
        self.me.fields[UF_PLAYER_SELF_RES_SPELL] = 21169
        self.world.send_packet.side_effect = lambda *_: self.me.fields.pop(UF_PLAYER_SELF_RES_SPELL)
        self.assertEqual(self.recovery.self_res(self.world, 21169), "unconfirmed")
        self.world.send_packet.assert_called_once_with(0x0360, b"")
        self.assertEqual(self.recovery.self_res(self.world, 21169), "unavailable")
        self.world.send_packet.assert_called_once()

    def test_self_res_with_current_offer(self):
        self.play.is_ghost.return_value = False
        self.me.fields[UF_PLAYER_SELF_RES_SPELL] = 3026
        self.world.send_packet.side_effect = lambda *_: setattr(self.play.is_dead, "return_value", False)
        self.recovery.execute(self.world, "self-res", ["3026"], {})
        result = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["state"]), ("resurrected", "alive"))
        self.assertEqual(result["requested_spell_id"], 3026)
        self.assertIsNone(result["self_res_spell_id"])
        self.world.release_spirit.assert_not_called()

    def test_graveyard_return_requires_a_ghost(self):
        self.play.is_ghost.return_value = False
        for dead, expected in ((False, "alive"), (True, "dead")):
            self.play.is_dead.return_value = dead
            self.assertEqual(self.recovery.return_to_graveyard(self.world), expected)
        with self.assertRaises(ValueError):
            self.recovery.execute(self.world, "graveyard-return", ["123"], {})
        self.world.send_packet.assert_not_called()
        self.world.reclaim_corpse.assert_not_called()

    def marker(self):
        self.recovery.receive(self.world, death_recovery.DEATH_RELEASE_LOCATION,
                              ByteReader(struct.pack("<Ifff", 0, -24, 100, 17)))

    def test_graveyard_return_needs_a_fresh_marker_and_arrival_at_the_destination(self):
        self.marker()
        self.assertEqual(self.recovery.return_to_graveyard(self.world), "unconfirmed")
        self.world.send_packet.side_effect = lambda *_: self.marker()
        self.assertEqual(self.recovery.return_to_graveyard(self.world), "unconfirmed")

        def teleport(*_):
            self.play.teleport_arrival = {"map_id": 0}
            self.marker()

        self.world.send_packet.side_effect = teleport
        self.world.map_id = 1
        self.assertEqual(self.recovery.return_to_graveyard(self.world), "unconfirmed")
        self.world.map_id = 0
        self.world.pos = (50.0, -24.0, 17.0)
        self.assertEqual(self.recovery.return_to_graveyard(self.world), "unconfirmed")
        self.world.pos = (100.0, -24.0, 17.0)
        self.play.pending_worldport = (0, self.world.pos)
        self.assertEqual(self.recovery.return_to_graveyard(self.world), "unconfirmed")
        self.play.pending_worldport = None
        self.recovery.execute(self.world, "graveyard-return", [], {})
        self.world.send_packet.assert_called_with(0x12EA, b"")
        data = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual((data["status"], data["state"]), ("returned", "ghost"))
        self.assertEqual(data["graveyard"], {"map_id": 0, "position": [100.0, -24.0, 17.0]})
        self.world.reclaim_corpse.assert_not_called()

    def test_graveyard_return_detects_automatic_resurrection(self):
        def revive(*_):
            self.play.is_ghost.return_value = False
            self.play.is_dead.return_value = False

        self.world.send_packet.side_effect = revive
        self.assertEqual(self.recovery.return_to_graveyard(self.world), "resurrected")

    def test_zero_delay_replaces_an_active_reclaim_timer(self):
        for payload in (b"", b"\x80"):
            with self.subTest(payload=payload), patch.object(death_recovery.time, "monotonic", return_value=10):
                self.recovery.receive(self.world, death_recovery.CORPSE_RECLAIM_DELAY,
                                      ByteReader(b"\x00" + struct.pack("<I", 30000)))
                self.assertEqual(self.recovery.remaining_ms(), 30000)
                self.recovery.receive(self.world, death_recovery.CORPSE_RECLAIM_DELAY, ByteReader(payload))
                self.assertEqual(self.recovery.remaining_ms(), 0)
                self.assertEqual(self.world.emit.call_args.args, ("corpse_reclaim_delay",))
                self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"]), {"remaining_ms": 0})

    def test_observed_timer_pauses_and_never_guesses_a_login_death_time(self):
        self.play.is_ghost.return_value = False

        def update(active, died=False):
            self.me.fields[UF_PLAYER_BYTES] = 8 if active else 0
            self.recovery.observe_life(unreleased=True, timer_flag=self.me.release_timer_visible, died_now=died)
            return self.recovery.snapshot(self.world)["auto_release"]

        with patch.object(death_recovery.time, "monotonic", return_value=1) as clock:
            self.assertEqual(update(True), {"timer_visible": True, "estimated_remaining_ms": None})
            self.assertEqual(update(True, died=True)["estimated_remaining_ms"], 360000)
            clock.return_value = 31
            self.assertEqual(update(True)["estimated_remaining_ms"], 330000)
            self.assertEqual(update(False), {"timer_visible": False, "estimated_remaining_ms": None})
            clock.return_value = 101
            self.assertEqual(update(True)["estimated_remaining_ms"], 330000)
            clock.return_value = 440
            self.assertEqual(update(True)["estimated_remaining_ms"], 0)
            self.recovery.observe_life(unreleased=False, timer_flag=True, died_now=False)
            self.play.is_ghost.return_value = True
            self.assertIsNone(self.recovery.snapshot(self.world)["auto_release"])
        self.world.release_spirit.assert_not_called()

    def test_release_start_captures_source_position_without_confirming_a_ghost(self):
        self.play.is_ghost.return_value = False
        with patch.object(death_recovery.time, "monotonic", return_value=30) as clock:
            self.recovery.requested_at = 29.75
            self.recovery.receive(self.world, 0x19C0, ByteReader(b"\0"))
            self.assertEqual(self.world.emit.call_args.args, ("spirit_release_started",))
            data = json.loads(self.world.emit.call_args.kwargs["data"])
            self.assertEqual(data["request_age_ms"], 250)
            self.assertEqual(data["position"], list(self.world.pos))
            self.world.pos = (1., 2., 3.)
            clock.return_value = 33
            with self.assertRaises(ValueError):
                self.recovery.receive(self.world, 0x19C0, ByteReader(bytes(2)))
            row = self.recovery.snapshot(self.world)
            self.assertEqual(row["state"], "dead")
            self.assertEqual(row["last_spirit_release"]["age_ms"], 3000)
            self.assertEqual(list(row["last_spirit_release"]["position"]), data["position"])
            self.recovery.receive(self.world, 0x19C0, ByteReader(bytes(1)))
            self.assertIsNone(self.recovery.snapshot(self.world)["last_spirit_release"]["request_age_ms"])

    def test_release_reports_the_change_observed_on_the_character(self):
        self.play.is_ghost.return_value = False
        self.world.release_spirit.side_effect = lambda: setattr(self.play.is_ghost, "return_value", True)
        self.assertEqual(self.recovery.release(self.world), "released")
        self.assertEqual(self.recovery.release(self.world), "already_released")
        self.world.release_spirit.assert_called_once_with()
