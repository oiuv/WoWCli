import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import ByteReader, TrackedObject, UF_PLAYER_BYTES, UF_PLAYER_SELF_RES_SPELL
from wowcli.gameplay import death_recovery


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
