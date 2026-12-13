import json
import math
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.cli import (BitWriter, ByteReader, PlayState, SMSG_MONSTER_MOVE, SMSG_MOVE_TELEPORT,
                        SPLINEFLAG_TRANSPORT_ENTER,
                        SPLINEFLAG_TRANSPORT_EXIT, _MvSpline, packed_guid, run_play_verb)
from wowcli.client_data import ClientCatalog
from wowcli.gameplay import casting, control_bar, vehicles


GUID = 0xF130007068018012
TEAMMATE = 0x0700000000000051
SPELL = 60206


def bar_packet(guid, flags=0x800, spec=0):
    data = guid.to_bytes(8, "little")
    bits = BitWriter()
    for index in (7, 4):
        bits.bit(bool(data[index]))
    bits.bits(0, 21)
    bits.bits(1, 22)
    bits.bit(bool(data[2]))
    bits.bits(1, 20)
    for index in (5, 3, 6, 0, 1):
        bits.bit(bool(data[index]))

    def seq(*indices):
        return bytes(data[i] ^ 1 for i in indices if data[i])

    return (bits.flush() + struct.pack("<10I", 0, SPELL | 9 << 24, *([0] * 8))
            + struct.pack("<IIHI", 851, SPELL, 42, 300)
            + seq(2) + struct.pack("<I", 1234) + seq(7, 0, 3) + struct.pack("<HH", 5, spec)
            + seq(1, 4, 6) + bytes(4) + seq(5) + struct.pack("<BBH", 3, 1, flags))


class VehicleTests(unittest.TestCase):
    def setUp(self):
        self.world = SimpleNamespace(char_guid=1, move_guid=None, emit=Mock(), client_catalog=SimpleNamespace(
            lookup=lambda kind, spell: {"name": "Ram"} if spell == SPELL else None))
        self.play = self.world.play = PlayState(self.world)

    def test_cooldowns_use_new_vehicle_bar_and_filter_by_spell(self):
        self.world.send_packet = Mock()
        self.play.vehicle, self.play.vehicle_guid, self.play.vehicle_seat = True, GUID, 0
        self.play.control_bar = vehicles.ControlBar(GUID, (), 0x800)

        def ready(predicate, timeout):
            self.play.control_bar = vehicles.decode_control_bar(ByteReader(bar_packet(GUID)))
            return predicate()

        self.play._wait = ready
        result = vehicles.cooldowns(self.world, [str(SPELL)])
        self.world.send_packet.assert_called_once_with(control_bar.REQUEST_PET_INFO, b"")
        self.assertEqual(result, {"status": "ok", "vehicle_guid": str(GUID), "spell_id": SPELL,
                                  "request_sent": True, "estimated_spells": [], "cooldowns": [
                                      {"spell_id": SPELL, "category": 42, "spell_remaining_ms": 300,
                                       "category_remaining_ms": 851, "remaining_ms": 851, "name": "Ram"}]})
        self.assertEqual(vehicles.cooldowns(self.world, ["42"])["cooldowns"], [])
        self.play._wait = lambda predicate, timeout: predicate()
        stale = vehicles.cooldowns(self.world, [])
        self.assertEqual(stale["status"], "unconfirmed")
        self.assertIsNone(stale["cooldowns"])

    def test_vehicle_cooldowns_require_matching_bar_and_same_seat(self):
        self.world.send_packet = Mock()
        self.assertEqual(vehicles.cooldowns(self.world, [])["status"], "no_vehicle")
        self.play.vehicle, self.play.vehicle_guid, self.play.vehicle_seat = True, GUID, 0
        self.play.control_bar = vehicles.ControlBar(GUID + 1, (), 0x800)
        self.assertEqual(vehicles.cooldowns(self.world, [])["status"], "no_bar")
        for args in (["0"], ["-1"], ["1", "2"]):
            with self.assertRaises(ValueError):
                vehicles.cooldowns(self.world, args)
        self.world.send_packet.assert_not_called()

        def changed(predicate, timeout):
            self.play.vehicle_seat = 2
            self.play.control_bar = vehicles.decode_control_bar(ByteReader(bar_packet(GUID)))
            return predicate()

        self.play.control_bar = vehicles.ControlBar(GUID, (), 0x800)
        self.play._wait = changed
        self.assertEqual(vehicles.cooldowns(self.world, [])["status"], "vehicle_changed")

    def test_vehicle_vitals_belong_to_the_current_vehicle_only(self):
        def vitals():
            return vehicles.state(self.world, cli.UF_OBJECT_END)["vitals"]

        self.play.vehicle, self.play.vehicle_guid = True, GUID
        self.assertIsNone(vitals())
        unit = self.play.objs[GUID] = cli.TrackedObject(GUID, 3)
        unit.fields.update({cli.UF_OBJECT_END + 0x017: 3,
                            cli.UF_UNIT_HEALTH: 447, cli.UF_UNIT_MAX_HEALTH: 500,
                            cli.UF_UNIT_POWER: 0, cli.UF_UNIT_MAX_POWER: 100})
        self.assertEqual(vitals(), {
            "health": 447, "max_health": 500, "display_power_type": 3, "display_resource": "energy",
            "power_slots": [0, None, None, None, None], "max_power_slots": [100, None, None, None, None],
        })
        before = vehicles.snapshot(self.world)
        unit.fields[cli.UF_UNIT_POWER] = 35
        self.assertEqual(vitals()["power_slots"][0], 35)
        self.assertEqual(before, vehicles.snapshot(self.world))
        self.play.vehicle = False
        self.assertIsNone(vitals())

    def test_bar_identifies_owner_across_cooldown_and_spell_lists(self):
        bar = vehicles.decode_control_bar(ByteReader(bar_packet(GUID, spec=81)))
        self.assertEqual(bar.specialization_id, 81)
        self.assertEqual((bar.reaction, bar.command), (3, 1))
        self.assertEqual(bar.cooldowns, ((851, SPELL, 42, 300),))
        self.assertEqual(bar.spells, ((1234, 0),))
        self.assertEqual((bar.owner, bar.buttons[1], bar.flags), (GUID, (SPELL, 9), 0x800))
        self.assertIsNone(vehicles.decode_control_bar(ByteReader(bytes(17))))
        with self.assertRaisesRegex(ValueError, "size"):
            vehicles.decode_control_bar(ByteReader(bar_packet(GUID)[:-1]))

    def test_only_matching_bar_is_exposed_and_exit_clears_seat_and_control(self):
        movement = {"flags": SPLINEFLAG_TRANSPORT_ENTER, "transport": GUID, "seat": 0, "pts": []}
        self.play._own_spline(movement)
        self.play.control_bar = vehicles.decode_control_bar(ByteReader(bar_packet(GUID + 1)))
        self.assertEqual(vehicles.snapshot(self.world)["status"], "passenger")
        self.assertFalse(vehicles.snapshot(self.world)["action_bar_received"])
        with self.assertRaisesRegex(ValueError, "has not arrived"):
            vehicles.resolve_spell(self.play, "2")
        self.play.control_bar = vehicles.decode_control_bar(ByteReader(bar_packet(GUID)))
        self.play.vehicle_control_guid = self.world.move_guid = GUID
        status = vehicles.snapshot(self.world)
        self.assertEqual((status["status"], status["seat"], status["can_drive"]), ("driver", 0, True))
        self.assertEqual(status["actions"], [{"slot": 2, "spell_id": SPELL, "name": "Ram"}])
        self.assertEqual(vehicles.resolve_spell(self.play, "2"), (SPELL, 2))
        self.play._own_spline(dict(movement, flags=SPLINEFLAG_TRANSPORT_EXIT))
        self.assertEqual(vehicles.snapshot(self.world)["status"], "off")
        self.assertIsNone(self.play.control_bar)
        self.assertIsNone(self.world.move_guid)

    def test_personal_teleport_supersedes_a_pending_vehicle_exit_spline(self):
        self.world.map_id = 654
        self.world._at_inside = set()
        self.world._walk_trigger_tracker = None
        self.play._own_spline({"flags": SPLINEFLAG_TRANSPORT_EXIT, "duration": 0, "pts": [(4., 5., 6.)]})
        self.assertIsNotNone(self.play.own_spline)
        body = b"\x80\x00" + struct.pack("<fffIBf", 191., 3256., -1465., 0, 0, 2.)
        self.play.on_packet(SMSG_MOVE_TELEPORT, body)
        self.assertFalse(self.play.errors)
        self.assertIsNone(self.play.own_spline)
        self.assertEqual(self.world.pos, (-1465., 3256., 191.))
        self.assertEqual(self.play.teleport_arrival["position"], self.world.pos)

    def dispatch(self, *args, destination_only=True):
        self.world.client_catalog.destination_only_spell = Mock(return_value=destination_only)
        self.world.pos = (1., 2., 3.)
        self.world.move_guid = GUID
        self.play.vehicle, self.play.vehicle_guid = True, GUID
        self.play.objs[GUID] = SimpleNamespace(deck_attachment=None, spline=object())
        self.play.nearest = Mock(return_value=SimpleNamespace(guid=42, position=lambda: (12., 8., 2.)))
        self.play.face = Mock()
        self.play.ok = Mock()
        with patch.object(vehicles, "cast", return_value={"status": "executed"}) as cast:
            run_play_verb(self.world, None, "vehicle-cast", ["133556", *args])
        self.play.face.assert_not_called()
        return cast.call_args

    def test_destination_only_action_uses_the_ground_point_and_keeps_server_flight(self):
        for choice in ("at=12,8,2", "target=67279"):
            with self.subTest(choice=choice):
                call = self.dispatch(choice)
                self.assertIsNone(call.args[4])
                self.assertEqual(call.kwargs["destination"], (12., 8., 2.))
                self.assertIsNone(call.kwargs["elevation"])
                self.assertIsNone(call.kwargs["speed"])

    def test_vehicle_self_cast_keeps_heading_and_does_not_search_for_another_unit(self):
        call = self.dispatch("target=vehicle", destination_only=False)
        self.play.nearest.assert_not_called()
        self.assertEqual((call.args[3], call.args[4]), (GUID, GUID))
        self.assertIsNone(call.kwargs["destination"])

    def test_vehicle_self_cast_rejects_ground_spells_and_search_options(self):
        with self.assertRaisesRegex(ValueError, "unit spell"):
            self.dispatch("target=vehicle")
        for option in ("at=1,2,3", "cluster=2", "fresh=1", "ground=1", "aim=0.2"):
            with self.subTest(option=option), self.assertRaisesRegex(ValueError, "target=vehicle"):
                self.dispatch("target=vehicle", option, destination_only=False)

    def test_other_vehicle_casts_keep_explicit_options_and_unit_targets(self):
        call = self.dispatch("at=12,8,2", "aim=0.4", "speed=16", "face=0")
        self.assertEqual((call.kwargs["elevation"], call.kwargs["speed"]), (.4, 16.))
        call = self.dispatch("target=67279", "face=0", destination_only=False)
        self.assertEqual(call.args[4], 42)
        self.assertIsNone(call.kwargs["destination"])
        call = self.dispatch("at=12,8,2", "face=0", destination_only=False)
        self.assertIsNotNone(call.kwargs["elevation"])

    def test_vehicle_action_can_confirm_a_spell_cast_by_the_rider(self):
        self.play.vehicle = True
        self.play.vehicle_guid = GUID
        self.world.casts = casting.CastConfirmation()

        def cast(spell, target, *, sequence, **kwargs):
            packet = {"spell_id": spell, "cast_sequence": sequence}
            self.world.casts.match_success(self.world.char_guid, dict(packet, caster_guid=str(GUID)))
            self.assertIsNone(self.world.casts.result)
            self.world.casts.match_success(self.world.char_guid, dict(packet, caster_guid=str(self.world.char_guid)))

        self.world.cast = cast
        self.play._wait = lambda check, _: check()
        result = vehicles.cast(self.world, 62544, 1, GUID, TEAMMATE, destination=None,
                               elevation=None, speed=None, timeout=3, caster_guid=self.world.char_guid)
        self.assertEqual((result["status"], result["vehicle_guid"], result["caster_guid"]),
                         ("executed", str(GUID), str(self.world.char_guid)))

    def test_a_non_seated_transport_spline_is_not_a_vehicle(self):
        self.play._own_spline({"flags": 0, "transport": GUID, "seat": None, "pts": []})
        self.assertEqual(vehicles.snapshot(self.world)["status"], "off")

    def test_driver_tracks_server_spline_then_keeps_local_movement(self):
        carrier = SimpleNamespace(o=0.0, pos=(12, 26, 5), spline=_MvSpline(
            100, [(12, 20, 5), (12, 26, 5)], 1000, facing=math.pi))
        self.play.objs[GUID] = carrier
        self.play.vehicle = True
        self.play.vehicle_guid = GUID
        self.play.vehicle_control_guid = self.world.move_guid = GUID

        self.assertTrue(self.play.sync_driver_spline(100.5))
        self.assertEqual(self.world.pos, (12, 23, 5))
        self.assertAlmostEqual(self.world.orientation, math.pi / 2)
        self.assertFalse(self.play.sync_driver_spline(101))
        self.assertEqual(self.world.pos, (12, 26, 5))
        self.assertEqual(self.world.orientation, math.pi)
        self.assertIsNone(carrier.spline)
        self.assertEqual(self.play.pos_corrected, 1)

        self.world.pos = (11, 26, 5)
        self.assertFalse(self.play.sync_driver_spline(102))
        self.assertEqual(self.world.pos, (11, 26, 5))

    def test_walk_waits_for_server_displacement_even_if_initially_at_goal(self):
        self.play.vehicle = True
        self.play.vehicle_guid = GUID
        self.play.vehicle_control_guid = self.world.move_guid = GUID
        self.play.objs[GUID] = SimpleNamespace(
            o=0.0, pos=(8, 0, 0), spline=_MvSpline(100, [(0, 0, 0), (8, 0, 0)], 1000))
        self.world.pos = (0, 0, 0)
        self.world.map_id = 571
        self.world.move_stop = Mock()
        self.world._observe_walk_area_triggers = Mock()
        self.play.is_dead = lambda: False
        self.play.nav_path = lambda start, end: ([start, end], "ok")
        clock = 100.0
        started = []

        def pump(duration):
            nonlocal clock
            clock += duration

        def forward(position, orientation, *, start=False):
            if start:
                started.append((clock, position))
            self.world.pos = position

        self.world.pump = pump
        self.world.move_forward = forward
        with patch("wowcli.cli.time.time", side_effect=lambda: clock):
            result = self.play.walk_to(lambda: (0, 0, 0), 1, "goto-path", [], timeout=6, fail="return")
        self.assertEqual(result, "ok")
        self.assertEqual(started, [(101.0, (8, 0, 0))])

    def test_server_stop_packet_replaces_a_driven_spline(self):
        self.play._on_create(GUID, 3, {"pos": (10, 10, 5), "orient": 0.0}, {})
        self.play.vehicle = True
        self.play.vehicle_guid = GUID
        self.play.vehicle_control_guid = self.world.move_guid = GUID

        path = dict(guid=GUID, pts=[(10, 10, 5), (20, 10, 5)], flags=0, seat=None,
                    transport=None, duration=1000, facing=None)
        stop = dict(path, pts=[(15, 10, 5)], duration=0)
        with patch("wowcli.cli.mv_read_monster_move", side_effect=[path, stop]),                 patch("wowcli.cli.time.time", side_effect=[100, 100.5]):
            self.play._on_packet(SMSG_MONSTER_MOVE, b"")
            self.play._on_packet(SMSG_MONSTER_MOVE, b"")

        self.assertFalse(self.play.sync_driver_spline(100.5))
        self.assertEqual(self.world.pos, (15, 10, 5))
        self.assertFalse(self.play.sync_driver_spline(101))
        self.assertEqual(self.world.pos, (15, 10, 5))

    def test_passenger_uses_the_observed_seat_offset_with_rotating_carrier_pose(self):
        self.play._on_create(GUID, 3, {"pos": (100, 200, 5), "orient": math.pi / 2}, {})
        movement = {"flags": SPLINEFLAG_TRANSPORT_ENTER, "transport": GUID, "seat": 1,
                    "pts": [(2, 3, 4)], "facing": math.pi / 2}
        self.play._own_spline(movement)
        self.assertEqual(self.world.pos, (97, 202, 9))
        self.assertAlmostEqual(self.world.orientation, math.pi)

        carrier = self.play.objs[GUID]
        carrier.spline = _MvSpline(10, [(100, 200, 5), (112, 200, 8)], 2000, facing=math.pi)
        self.play._sync_passenger_pose(11)
        self.assertEqual(self.world.pos, (108, 203, 10.5))
        self.assertAlmostEqual(self.world.orientation, math.pi / 2)
        self.play._sync_passenger_pose(12)
        self.assertEqual(self.world.pos, (110, 197, 12))
        self.assertAlmostEqual(self.world.orientation, 3 * math.pi / 2)

        self.play._own_spline(dict(movement, seat=2, pts=[(-1, 0, 2)], facing=0.0))
        self.assertEqual(self.world.pos, (113, 200, 10))
        self.play._own_spline(dict(movement, flags=SPLINEFLAG_TRANSPORT_EXIT, pts=[]))
        self.world.pos = (0, 0, 0)
        self.play._sync_passenger_pose(13)
        self.assertEqual(self.world.pos, (0, 0, 0))

    def _own_mount(self, ejectable=True):
        self.world.send_packet = Mock()
        self.world.resolve_target = Mock(return_value=TEAMMATE)
        self.play._on_create(1, 4, {"vehicle_id": 315}, {})
        self.play._on_create(TEAMMATE, 4, {"transport": 1, "transport_seat": 0}, {})
        row = {"seat": 0, "seat_id": 2772, "flags": 0x06000000, "flags_b": 0x20 if ejectable else 0}
        self.world.client_catalog.vehicle_seats = lambda _: ([row], [])
        return self.play.objs[TEAMMATE]

    def _eject(self, target="Sky", confirm=True):
        vehicles.eject_passenger(self.world, packed_guid, [target], {"confirm": "1"} if confirm else {})
        event = self.world.emit.call_args
        self.assertEqual(event.args[0], "vehicle_eject_result")
        return json.loads(event.kwargs["data"])

    def test_host_can_preview_and_eject_a_confirmed_rider(self):
        rider = self._own_mount()
        preview = self._eject(confirm=False)
        self.assertEqual((preview["status"], preview["seat"]), ("preview", 0))
        self.assertEqual(preview["command"], f"vehicle-eject {TEAMMATE} confirm=1")
        self.world.send_packet.assert_not_called()

        def detach(done, timeout):
            self.assertFalse(done())
            rider.seated_transport = None
            return done()

        self.play._wait = detach
        self.assertEqual(self._eject(str(TEAMMATE))["status"], "ejected")
        self.assertEqual(self._eject()["status"], "not_passenger")
        self.world.send_packet.assert_called_once_with(0x06E7, bytes.fromhex("06 06 50"))

    def test_ejection_guards_host_seat_and_passenger(self):
        rider = self._own_mount(ejectable=False)
        self.assertEqual(self._eject()["status"], "not_ejectable")
        self.world.client_catalog.vehicle_seats = lambda _: None
        self.assertEqual(self._eject()["status"], "layout_unavailable")
        rider.seated_transport = (2, 0)
        self.assertEqual(self._eject()["status"], "not_passenger")
        self.play.objs[1].vehicle_id = None
        self.assertEqual(self._eject()["status"], "not_host")
        with self.assertRaises(ValueError):
            vehicles.eject_passenger(self.world, packed_guid, ["Sky"], {"confirm": "yes"})
        self.world.send_packet.assert_not_called()

    def test_visibility_loss_and_dismount_are_not_ejection_confirmation(self):
        for dismount in (True, False):
            rider = self._own_mount()

            def lost(done, timeout):
                if dismount:
                    self.play.objs[1].vehicle_id = None
                    rider.seated_transport = None
                else:
                    del self.play.objs[TEAMMATE]
                return done()

            self.play._wait = lost
            self.assertEqual(self._eject()["status"], "unconfirmed")

    def test_switch_seat_confirms_the_requested_seat_on_the_same_vehicle(self):
        self.world.send_packet = Mock()
        start = {"flags": SPLINEFLAG_TRANSPORT_ENTER, "transport": GUID, "seat": 0, "pts": []}
        self.play._own_spline(start)

        def receive_updates(confirm, timeout):
            self.assertEqual(timeout, 2.0)
            self.assertFalse(confirm())
            self.play._own_spline(dict(start, transport=GUID + 1, seat=2))
            self.assertFalse(confirm())
            self.play._own_spline(dict(start, seat=2))
            return confirm()

        self.play._wait = receive_updates
        vehicles.switch_seat(self.world, packed_guid, ["2", "timeout=2"])
        self.world.send_packet.assert_called_once_with(0x1143, bytes.fromhex("02fd130069f0713181"))
        event = self.world.emit.call_args
        self.assertEqual(event.args, ("vehicle_seat_result",))
        self.assertIn('"status":"switched"', event.kwargs["data"])
        self.assertIn('"seat":2', event.kwargs["data"])

    def test_relative_seats_skip_gaps_occupied_and_unusable_seats_and_wrap(self):
        self.world.send_packet = Mock()
        self.play._on_create(GUID, 3, {"vehicle_id": 509}, {})
        self.play._on_create(2, 4, {"transport": GUID, "transport_seat": 2}, {})
        start = {"flags": SPLINEFLAG_TRANSPORT_ENTER, "transport": GUID, "seat": 0, "pts": []}
        self.play._own_spline(start)
        seats = [{"seat": seat, "seat_id": 100 + seat, "flags": flags, "flags_b": flags_b}
                 for seat, flags, flags_b in [(0, 0x06000000, 0), (2, 0x06000000, 0), (3, 0, 0),
                                              (4, 0x04000000, 2), (7, 0x06000000, 0)]]
        self.world.client_catalog.vehicle_seats = lambda _: (seats, [])
        for direction, expected in [("next", 4), ("next", 7), ("next", 0), ("prev", 7), ("prev", 4), ("prev", 0)]:
            def confirm_switch(confirm, timeout):
                self.assertFalse(confirm())
                self.play._own_spline(dict(start, seat=expected))
                return confirm()

            self.play._wait = confirm_switch
            self.world.send_packet.reset_mock()
            vehicles.switch_seat(self.world, packed_guid, [direction])
            data = json.loads(self.world.emit.call_args.kwargs["data"])
            self.assertEqual((data["direction"], data["requested_seat"], data["status"]),
                             (direction, expected, "switched"))
            self.world.send_packet.assert_called_once_with(0x1143, bytes([expected]) + bytes.fromhex("fd130069f0713181"))

    def test_relative_seats_require_layout_permission_and_an_open_seat(self):
        self.world.send_packet = Mock()
        self.play._on_create(GUID, 3, {"vehicle_id": 509}, {})
        self.play._own_spline({"flags": SPLINEFLAG_TRANSPORT_ENTER, "transport": GUID, "seat": 0, "pts": []})
        for flags, expected in [(None, "layout_unavailable"), (0, "cannot_switch"), (0x06000000, "no_open_seat")]:
            row = {"seat": 0, "seat_id": 1, "flags": flags, "flags_b": 0}
            self.world.client_catalog.vehicle_seats = lambda _: ([row], [])
            vehicles.switch_seat(self.world, packed_guid, ["next"])
            data = json.loads(self.world.emit.call_args.kwargs["data"])
            self.assertEqual(data["status"], expected)
            self.assertIsNone(data["requested_seat"])
        for args in [["forward"], ["prev", "timeout=nan"], ["next", "2"]]:
            with self.assertRaises(ValueError):
                vehicles.switch_seat(self.world, packed_guid, args)
        self.world.send_packet.assert_not_called()

    def test_switch_seat_does_not_assume_server_acceptance(self):
        self.world.send_packet = Mock()
        self.play._wait = lambda confirm, timeout: confirm()
        vehicles.switch_seat(self.world, packed_guid, ["2"])
        self.world.send_packet.assert_not_called()
        self.assertIn('"status":"not_seated"', self.world.emit.call_args.kwargs["data"])

        self.play._own_spline({"flags": SPLINEFLAG_TRANSPORT_ENTER, "transport": GUID, "seat": 2, "pts": []})
        vehicles.switch_seat(self.world, packed_guid, ["2"])
        self.world.send_packet.assert_not_called()
        self.assertIn('"status":"already_in_seat"', self.world.emit.call_args.kwargs["data"])
        vehicles.switch_seat(self.world, packed_guid, ["0"])
        self.assertIn('"status":"timed_out"', self.world.emit.call_args.kwargs["data"])
        self.assertEqual(self.play.vehicle_seat, 2)

    def test_layout_joins_sparse_client_seats_and_live_passenger_observations(self):
        def write_dbc(directory, name, *rows):
            width = len(rows[0])
            payload = b"".join(struct.pack(f"<{width}I", *row) for row in rows)
            (directory / name).write_bytes(struct.pack("<4s4I", b"WDBC", len(rows), width, width * 4, 0) + payload)

        with TemporaryDirectory() as folder:
            dbc = Path(folder) / "dbc"
            dbc.mkdir()
            write_dbc(dbc, "Vehicle.dbc", (509, 0, 0, 0, 0, 0, 0, 5766, 0, 5767, 0, 0, 0, 0, 0))
            write_dbc(dbc, "VehicleSeat.dbc", (5766, 0x06000800, *([0] * 42), 0), (5767, 0x06000000, *([0] * 42), 0x20))
            self.world.client_catalog = ClientCatalog(folder)
            self.play._on_create(GUID, 3, {"vehicle_id": 509}, {})
            self.play._on_create(2, 4, {"transport": GUID, "transport_seat": 2}, {})

            def inspect():
                vehicles.seat_layout(self.world, [str(GUID)])
                return json.loads(self.world.emit.call_args.kwargs["data"])

            initial = inspect()
            self.assertEqual(initial["status"], "ok")
            self.assertEqual([seat["can_eject"] for seat in initial["seats"]], [False, True])
            self.assertEqual(initial["layout_sources"], ["dbc/Vehicle.dbc", "dbc/VehicleSeat.dbc"])
            self.assertEqual([(seat["seat"], seat["can_control"]) for seat in initial["seats"]], [(0, True), (2, False)])
            self.assertEqual(initial["passengers"], [{"seat": 2, "guid": "2", "kind": "player", "is_self": False}])

            move = {"guid": 2, "flags": SPLINEFLAG_TRANSPORT_ENTER, "transport": GUID, "seat": 0, "pts": [(0, 0, 0)]}
            with patch("wowcli.cli.mv_read_monster_move", return_value=move):
                self.play._on_packet(SMSG_MONSTER_MOVE, b"")
                self.assertEqual(inspect()["passengers"][0]["seat"], 0)
                move.update(flags=0, seat=None)
                self.play._on_packet(SMSG_MONSTER_MOVE, b"")
                self.assertEqual(inspect()["passengers"][0]["seat"], 0)
                move.update(flags=SPLINEFLAG_TRANSPORT_EXIT)
                self.play._on_packet(SMSG_MONSTER_MOVE, b"")
                self.assertEqual(inspect()["passengers"], [])

    def test_reports_seen_passengers_when_layout_is_unavailable(self):
        self.play._on_create(GUID, 3, {}, {})
        self.play._on_create(2, 4, {"transport": GUID, "transport_seat": 2}, {})
        vehicles.seat_layout(self.world, [str(GUID)])
        observed = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual(observed["status"], "layout_unavailable")
        self.assertEqual(observed["passengers"][0]["seat"], 2)
        self.assertEqual(observed["seats"], [])

    def test_boards_a_teammate_after_approach_and_matching_seat_update(self):
        world = self.world
        world.resolve_target = Mock(return_value=TEAMMATE)
        world.group_members = {"rider": TEAMMATE}
        world.map_id = 0
        world.pos = (0, 0, 0)
        world.send_packet = Mock()
        self.play.on_taxi = lambda: False
        self.play._on_create(TEAMMATE, 4, {"vehicle_id": 312, "pos": (12, 0, 0)}, {})

        def approach(target, reach, *args, **options):
            self.assertEqual(target(), (12, 0, 0))
            self.assertEqual(reach, 3.0)
            self.assertTrue(options["require_path"])
            world.send_packet.assert_not_called()
            world.pos = (10, 0, 0)
            return "ok"

        def receive_updates(confirm, _timeout):
            self.assertFalse(confirm())
            self.play._own_spline({"flags": SPLINEFLAG_TRANSPORT_ENTER, "transport": TEAMMATE + 1,
                                   "seat": 1, "pts": []})
            self.assertFalse(confirm())
            self.play._own_spline({"flags": SPLINEFLAG_TRANSPORT_ENTER, "transport": TEAMMATE,
                                   "seat": 2, "pts": []})
            return confirm()

        self.play.walk_to = approach
        self.play._wait = receive_updates
        vehicles.board_player(world, packed_guid, 0x80000, ["Rider"])
        world.send_packet.assert_called_once_with(0x0277, bytes.fromhex("500650"))
        observed = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(observed["status"], "boarded")
        self.assertEqual(observed["vehicle"]["seat"], 2)

    def test_leaves_the_vehicle_request_unsent_when_the_target_dismounts_during_approach(self):
        world = self.world
        world.resolve_target = Mock(return_value=TEAMMATE)
        world.group_members = {"rider": TEAMMATE}
        world.map_id = 0
        world.pos = (0, 0, 0)
        world.send_packet = Mock()
        self.play.on_taxi = lambda: False
        self.play._on_create(TEAMMATE, 4, {"vehicle_id": 312, "pos": (12, 0, 0)}, {})

        def approach(target, *args, **kwargs):
            self.play.objs[TEAMMATE].vehicle_id = None
            self.assertIsNone(target())
            return "gone"

        self.play.walk_to = approach
        vehicles.board_player(world, packed_guid, 0x80000, ["Rider"])
        world.send_packet.assert_not_called()
        observed = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(observed["status"], "target_not_a_vehicle")

    def test_vehicle_cast_confirmation_checks_caster_and_pet_failure_layout(self):
        casts = casting.CastConfirmation()
        with casts.expect(spell=SPELL, caster_guid=GUID) as sequence:
            reply = {"spell_id": SPELL, "cast_sequence": sequence, "caster_guid": "1"}
            casts.match_success(1, reply)
            self.assertIsNone(casts.result)
            casts.match_success(1, dict(reply, caster_guid=str(GUID)))
            self.assertEqual(casts.result["status"], "executed")
        with casts.expect(spell=SPELL, caster_guid=GUID) as sequence:
            casts.receive_failure(struct.pack("<IIB", 13, SPELL, sequence), pet=True)
            self.assertEqual(casts.result, {"spell_id": SPELL, "cast_sequence": sequence, "status": "rejected",
                                            "reason": 13, "reason_name": "BAD_TARGETS"})
