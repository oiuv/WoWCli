import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from navpath import water
from wowcli import cli
from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import location, pvp


def table(rows, strings=b"\0"):
    width = len(rows[0])
    return ClientTable(struct.pack("<4s4I", b"WDBC", len(rows), width // 4, width, len(strings))
                       + b"".join(rows) + strings)


def bounds(identifier, map_id, zone):
    return struct.pack("<4I4f6i", identifier, map_id, zone, 0, 80, -120, 60, -40, -1, 0, 0, 0, 1, 10)


def tile(flags, default, cells=b""):
    area = struct.pack("<4sHH", b"AREA", flags, default) + cells
    height = struct.pack("<4sIff", b"MHGT", 1, 10, 10)
    start = water.FILE_HEADER.size
    return water.FILE_HEADER.pack(b"MAPS", 10, 18414, start, len(area), start + len(area), len(height),
                                  0, 0, 0, 0) + area + height


class LocationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.catalog = ClientCatalog(temp.name)
        self.catalog.tables["world-map-area"] = (table([
            bounds(30, 0, 12), bounds(31, 0, 12), bounds(40, 1, 14), bounds(41, 2, 14)
        ]), "WorldMapArea.dbc")
        areas = [struct.pack("<3I40xI64x", key, 0, parent, offset)
                 for key, parent, offset in ((12, 0, 1), (87, 12, 8), (14, 0, 18))]
        self.catalog.tables["area"] = (table(areas, b"\0Elwynn\0Goldshire\0Durotar\0"), "AreaTable.dbc")
        self.path = Path(temp.name) / "maps" / "0000_32_32.map"
        self.path.parent.mkdir()
        self.path.write_bytes(tile(1, 87))
        with patch("wowcli.cli.socket.create_connection"):
            self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        self.world.client_catalog = self.catalog
        self.world.emit = Mock()
        self.world.map_id = 0
        self.world.pos = (-15, -20, 10)

    def command(self, line, event):
        cli.run_verb(self.world, None, line, strict=True)
        self.assertEqual(self.world.emit.call_args.args, (event,))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_taxi_position_is_estimated_for_display_and_cleared_at_handoff(self):
        world, play = self.world, self.world.play
        world.npc_services.taxi_next_spline_by = 99.0
        with patch("wowcli.cli.time.monotonic", return_value=10.0) as now:
            play._own_spline({"flags": cli.SPLINEFLAG_FLYING, "transport": None, "duration": 10000,
                              "id": 70, "pts": [world.pos, (-5, -20, 10), (-5, -10, 10)]})
            now.return_value = 15.0
            result = self.command("location", "location")
            self.assertEqual(result["position"], [-5, -20, 10])
            self.assertEqual(result["position_source"], "taxi_spline_estimate")
            self.assertEqual(result["last_known_position"], [-15, -20, 10])
            self.assertEqual(result["taxi"]["segment_remaining_seconds"], 5.0)
            self.assertEqual(world.pos, (-15, -20, 10))

            play._on_packet(cli.SMSG_NEW_WORLD, struct.pack("<fIfff", 7., 1, 8., 9., 0.))
            world.map_id = 1
            play.pending_worldport = None
            current = self.command("location", "location")
            self.assertEqual(current["position"], [7., 8., 9.])
            self.assertEqual(current["position_source"], "last_known")
            self.assertEqual(current["taxi"]["status"], "awaiting_spline")

    def test_phase_shift_replaces_the_current_map_snapshot(self):
        self.world.char_guid = 0x0807060504030201
        self.assertIsNone(self.command("location", "location")["phase_shift"])

        def ids(*values):
            return struct.pack("<I" + "H" * len(values), 2 * len(values), *values)

        def update(phases, inactive, areas, swaps):
            return (bytes([255, 4, 5, 2]) + phases + bytes([0, 6]) + inactive + bytes([3, 9])
                    + areas + swaps + bytes([7]) + struct.pack("<I", 31))

        payload = update(ids(169, 1663), ids(655), ids(71), ids(719, 1074))
        self.world.auto(location.PHASE_SHIFT, payload)
        self.assertEqual(self.world.emit.call_args.args, ("phase_shift",))
        observed = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual(observed, {"character_guid": str(self.world.char_guid), "phase_ids": [169, 1663],
                                    "inactive_terrain_swaps": [655], "world_map_area_ids": [71],
                                    "terrain_swaps": [719, 1074], "flags": 31})
        self.assertEqual(self.command("location", "location")["phase_shift"], observed)
        self.world.auto(location.PHASE_SHIFT, update(ids(), ids(), ids(), ids()))
        self.assertEqual(self.world.phase_shift["phase_ids"], [])
        self.assertEqual(self.world.phase_shift["terrain_swaps"], [])
        self.world.send_packet = Mock()
        self.world.auto(cli.SMSG_NEW_WORLD, struct.pack("<fIfff", 0, 1, 1, 2, 3))
        self.assertIsNone(self.world.phase_shift)
        self.world.auto(location.PHASE_SHIFT, payload)
        self.world.auto(cli.SMSG_LOGOUT_COMPLETE, b"")
        self.assertIsNone(self.world.phase_shift)

    def test_foreign_or_malformed_phase_updates_do_not_overwrite_state(self):
        self.world.char_guid = 1
        # Only the first GUID byte is present, between the first two arrays.
        payload = bytes([128]) + struct.pack("<IB4I", 0, 0, 0, 0, 0, 31)
        self.world.auto(location.PHASE_SHIFT, payload)
        self.assertEqual(self.world.phase_shift["character_guid"], "1")
        self.world.emit.reset_mock()
        self.world.auto(location.PHASE_SHIFT, payload[:5] + bytes([3]) + payload[6:])
        for bad in (payload[:1] + struct.pack("<I", 1) + payload[5:], payload[:-1], payload + b"x"):
            with self.assertRaises((struct.error, ValueError)):
                self.world.play._on_packet(location.PHASE_SHIFT, bad)
        self.world.emit.assert_not_called()
        self.assertEqual(self.world.phase_shift["character_guid"], "1")

    def test_server_zone_and_terrain_round_trip(self):
        location = self.command("location", "location")
        self.assertEqual(location["zone_source"], "terrain")
        self.assertEqual(location["terrain_area"]["name"], "Goldshire")
        self.assertEqual(location["percent"], [50, 75])
        self.world.auto(pvp.INIT_STATES, struct.pack("<III3x", 0, 12, 87))
        self.world.auto(pvp.INIT_STATES, struct.pack("<III3x", 1, 14, 99))
        location = self.command("location", "location")
        self.assertEqual((location["zone_id"], location["zone_source"]), (12, "realm"))
        point = self.command("map-point 12 50,75", "map_point")
        self.assertEqual(point["world_xy"], list(self.world.pos[:2]))
        self.assertEqual(point["terrain_z"], 10)
        self.assertEqual(point["terrain_area"]["id"], 87)
        self.world.auto(cli.SMSG_LOGOUT_COMPLETE, b"")
        self.assertIsNone(self.world.zone_id)

    def test_area_indices_and_uniform_grid(self):
        cells = bytearray(512)
        struct.pack_into("<H", cells, 2 * (3 * 16 + 5), 987)
        grid = water.WaterTile(tile(0, 12, cells))
        self.assertEqual(grid.area_id(24.1, 47.9), 987)
        self.assertIsNone(grid.area_id(40.0, 24.0))
        self.assertEqual(water.WaterTile(tile(1, 87)).area_id(23, 11), 87)

    def test_zone_listing_deduplicates_phases_and_supports_other_maps(self):
        rows = self.command("map-zones", "map_zones")["zones"]
        self.assertEqual([(r["zone_id"], r["map_id"]) for r in rows], [(12, 0)])
        self.assertEqual(len(self.command("map-zones uroTar", "map_zones")["zones"]), 2)
        self.assertEqual(self.command("map-zones 12", "map_zones")["zones"], rows)
        with self.assertRaisesRegex(ValueError, "map=1 or map=2"):
            self.command("map-point 14 10,90", "map_point")
        remote = self.command("map-point 14 10,90 map=2", "map_point")
        self.assertEqual((remote["map_id"], remote["world_xy"]), (2, [-30, 60]))
        self.assertIsNone(remote["terrain_z"])
        self.world.map_id = 1
        self.assertEqual(self.command("map-point 14 10,90", "map_point")["map_id"], 1)

    def test_map_go_uses_the_same_pin_for_preview_and_walking(self):
        world = self.world
        world.play.nav_path = Mock(side_effect=lambda start, end: ([start, end], "ok"))
        world.play.walk_to = Mock(return_value="ok")
        world.play.ok = Mock()
        world.play.is_dead = Mock(return_value=False)
        world.send_packet = Mock()
        preview = self.command("map-go 12 45,70 preview=1", "map_go")
        self.assertEqual(preview["status"], "route_available")
        self.assertEqual(preview["destination"], [-10, -10, 10])
        self.assertEqual(preview["height_source"], "terrain")
        self.assertEqual(preview["position"], [-15, -20, 10])
        world.play.walk_to.assert_not_called()
        world.send_packet.assert_not_called()

        walked = self.command("map-go 12 45,70", "map_go")
        self.assertEqual(walked["status"], "arrived")
        self.assertEqual(walked["destination"], preview["destination"])
        self.assertEqual(world.play.walk_to.call_args.args[0](), tuple(preview["destination"]))
        self.assertEqual(world.play.walk_to.call_args.args[2], "map-go")

    def test_map_go_reports_wrong_map_and_has_an_explicit_height_fallback(self):
        world = self.world
        world.play.walk_to = Mock()
        world.play.nav_path = Mock(side_effect=lambda start, end: ([start, end], "ok"))
        remote = self.command("map-go 14 45,70 map=2", "map_go")
        self.assertEqual(remote["status"], "wrong_map")
        self.assertEqual(remote["pin"]["map_id"], 2)
        self.path.unlink()
        missing = self.command("map-go 12 45,70 preview=1", "map_go")
        self.assertEqual(missing["status"], "terrain_unavailable")
        world.play.nav_path.assert_not_called()
        specified = self.command("map-go 12 45,70 preview=1 z=12", "map_go")
        self.assertEqual(specified["destination"], [-10, -10, 12])
        self.assertEqual(specified["height_source"], "specified")
        world.play.walk_to.assert_not_called()
        for option in ("preview=yes", "range=-1", "timeout=0", "z=nan", "z=3 z=4", "fly=1"):
            with self.subTest(option=option), self.assertRaises(ValueError):
                self.command("map-go 12 45,70 " + option, "map_go")

    def test_missing_data_and_nonlocal_positions_do_not_invent_a_pin(self):
        self.world.zone_id = 12
        self.world.pos = (555, 555, 23)
        self.assertIsNone(self.command("location", "location")["percent"])
        self.world.client_catalog = ClientCatalog(self.path.parent)
        result = self.command("location", "location")
        self.assertEqual(result["zone_id"], 12)
        self.assertIsNone(result["terrain_area"])
        self.assertIsNone(result["percent"])

    def test_rejects_invalid_or_ambiguous_input(self):
        for args in ("12 1,2,3", "12 NaN,5", "12 5,101", "12 -1,1", "12 0,0 map=4", "99 0,0", "no"):
            with self.assertRaises(ValueError):
                self.command("map-point " + args, "map_point")
        self.world.play.pending_worldport = 1
        with self.assertRaises(ValueError):
            self.command("location", "location")
