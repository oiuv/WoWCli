import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from navpath import water
from wowcli import cli
from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import pvp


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
