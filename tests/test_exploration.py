import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli
from wowcli.client_data import ClientCatalog, ClientTable


def table(rows):
    fields = len(rows[0])
    header = struct.pack("<4s4I", b"WDBC", len(rows), fields, 4 * fields, 1)
    return ClientTable(header + b"".join(struct.pack(f"<{fields}I", *r) for r in rows) + b"\0")


class ExplorationTests(unittest.TestCase):
    def setUp(self):
        catalog = ClientCatalog()
        catalog.tables["area"] = (table([[area, 0, 12, bit] + [0] * 26 for area, bit in
                                         ((12, 7), (87, 548), (57, 32), (63, 63), (91, 6400))]), "AreaTable.dbc")
        catalog.tables["world-map-overlay"] = (table([
            [122, 30, 87, 0, 0, 0] + [0] * 10, [124, 30, 57, 63, 0, 0] + [0] * 10,
            [3336, 31, 6374, 6374, 0, 0] + [0] * 10,
            [127, 30, 91, 0, 0, 0] + [0] * 10, [128, 30, 0, 0, 0, 0] + [0] * 10,
        ]), "WorldMapOverlay.dbc")
        catalog.zone_maps = {(12, 0): {"id": 12, "map_id": 0, "world_map_area_id": 30, "chart_ids": [30, 31]},
                             (1519, 0): {"id": 1519, "map_id": 0, "world_map_area_id": 301, "chart_ids": [301]}}
        self.player = cli.TrackedObject(1, 4)
        self.world = SimpleNamespace(client_catalog=catalog, map_id=0, zone_id=12, emit=Mock(),
                                     play=SimpleNamespace(me=lambda: self.player))

    def query(self, line):
        cli.run_verb(self.world, None, line, strict=True)
        self.assertEqual(self.world.emit.call_args.args, (line.split()[0].replace("-", "_"),))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_reads_character_flags_and_tracks_one_to_many_overlays(self):
        self.assertFalse(self.query("area-info 87")["explored"])
        self.player.fields[cli.UF_PLAYER_EXPLORED_ZONES + 17] = 16
        self.assertTrue(self.query("area-info 87")["explored"])
        self.player.fields[cli.UF_PLAYER_EXPLORED_ZONES + 1] = 0x80000000
        full = self.query("exploration 12")
        self.assertEqual((full["total"], full["revealed"], full["missing"], full["unknown"]), (3, 2, 0, 1))
        self.assertTrue(full["overlays"][1]["revealed"])
        self.assertEqual([a["explored"] for a in full["overlays"][1]["areas"]], [False, True])
        self.assertIsNone(full["overlays"][2]["revealed"])
        self.assertIsNone(self.query("area-info 91")["explored"])

    def test_missing_filter_preserves_totals_and_excludes_unknown(self):
        self.player.fields[cli.UF_PLAYER_EXPLORED_ZONES + 1] = 1
        result = self.query("exploration 12 missing=1 map=0")
        self.assertEqual((result["total"], result["missing"]), (3, 1))
        self.assertEqual([row["overlay_id"] for row in result["overlays"]], [122])
        self.assertEqual(self.query("exploration 1519")["status"], "no_overlays")

    def test_alternate_chart_and_absent_area_are_distinct_from_missing_fog(self):
        result = self.query("exploration 12 chart=31")
        self.assertEqual((result["world_map_area_id"], result["unknown"], result["missing"]), (31, 1, 0))
        self.assertEqual(result["available_charts"], [30, 31])
        self.assertIsNone(result["overlays"][0]["areas"][0]["explored"])
        self.assertEqual(self.world.client_catalog.zone_overlays[31], [(3336, (6374,))])
        with self.assertRaisesRegex(ValueError, "available charts"):
            self.query("exploration 12 chart=301")

    def test_invalid_requests(self):
        for line in ("area-info 0", "area-info", "area-info 57 87", "exploration 12 14",
                     "exploration missing=0", "exploration map=0", "exploration 12 map=1"):
            with self.assertRaises(ValueError):
                self.query(line)
        self.player = None
        with self.assertRaisesRegex(ValueError, "character"):
            self.query("exploration 12")
