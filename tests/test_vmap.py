from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import unittest

from navpath.vmap import MAGIC, MAP_MIDPOINT, VMapCollision, _Hierarchy, _Placement


def _hierarchy(bounds):
    return pack("<6f6I", *bounds, 3, 3 << 30, 1, 0, 1, 0)


def _model():
    bounds = (0, -2, 0, 0, 2, 10)
    return b"".join((
        MAGIC, b"WMOD", pack("<2I", 8, 0), b"GMOD", pack("<I", 1),
        pack("<6f2I", *bounds, 0, 0),
        b"VERT", pack("<2I9f", 40, 3, 0, -2, 0, 0, 2, 0, 0, 0, 10),
        b"TRIM", pack("<5I", 16, 1, 0, 1, 2),
        b"MBIH", _hierarchy(bounds), b"LIQU", pack("<I", 0),
        b"GBIH", _hierarchy(bounds),
    ))


class VMapTests(unittest.TestCase):
    def test_nearby_cache_covers_neighbors_and_keeps_unbounded_models(self):
        collision = VMapCollision(".")
        collision._map = lambda m: (True, ())
        queries = []

        def placement(name, bounds):
            return _Placement(name, (0, 0, 0), (0, 0, 0), 1, bounds)

        # Start in x=[64,80) and z=[-16,0). The next segment in the
        # same cell can reach either side, regardless of the first ray.
        left = placement("left", (48, 70, -32, 50, 72, -31))
        right = placement("right", (94, 70, 15, 96, 72, 16))
        other = placement("other", (100, 70, -2, 101, 72, 0))
        unknown = placement("unbounded", None)

        def tile(m, x, y):
            queries.append((m, x, y))
            return (left, right, other, unknown) if m == 571 else (unknown,)

        collision._tile = tile
        first = list(collision._placements(571, (64, 71, -16), (-16, 0, -16)))
        self.assertEqual(first, [left, right, unknown])
        count = len(queries)
        self.assertEqual(list(collision._placements(571, (79, 71, -1), (16, 0, 16))), first)
        self.assertEqual(len(queries), count)
        self.assertEqual(list(collision._placements(0, (64, 71, -16), (1, 0, 0))), [unknown])
        self.assertIn(other, collision._placements(571, (90, 71, -1), (12, 0, 0)))
        self.assertIn(other, collision._placements(571, (64, 71, -1), (40, 0, 0)))

    def test_short_segments_crossing_a_tile_boundary_include_the_next_tile(self):
        collision = VMapCollision(".")
        collision._map = lambda m: (True, ())
        marker = _Placement("edge", (0, 0, 0), (0, 0, 0), 1, None)
        collision._tile = lambda m, x, y: (marker,) if x == 2 else ()
        self.assertEqual(list(collision._placements(1, (531, 70, 1), (1, 0, 0))), [])
        self.assertEqual(list(collision._placements(1, (531, 70, 1), (5, 0, 0))), [marker])

    def test_assembled_m2_without_vmo_suffix_is_used_for_collision(self):
        with TemporaryDirectory() as folder:
            data = Path(folder)
            name = b"pole.M2\x00"
            entry = pack("<IBI", 42, 0, len(name)) + name + pack("<6f", 0, -2, 0, 0, 2, 10)
            data.joinpath("GameObjectModels.dtree").write_bytes(MAGIC + entry)
            data.joinpath("pole.M2").write_bytes(_model())
            collision = VMapCollision(data)
            hit = collision.object_surface_hit(42, (0, 0, 0), 0, 1, (-4, 0, 2), (4, 0, 2))
            self.assertAlmostEqual(hit, 4)

    def test_bare_model_must_be_an_assembled_m2(self):
        with TemporaryDirectory() as folder:
            data = Path(folder)
            collision = VMapCollision(data)
            data.joinpath("pole.m2").write_bytes(b"MD20" + bytes(32))
            with self.assertRaisesRegex(ValueError, "expected VMAP chunk"):
                collision._read_model("pole.m2")
            data.joinpath("roof.wmo").write_bytes(_model())
            with self.assertRaises(FileNotFoundError):
                collision._read_model("roof.wmo")

    def test_bad_vmo_is_not_hidden_by_a_valid_bare_m2(self):
        with TemporaryDirectory() as folder:
            data = Path(folder)
            data.joinpath("pole.m2").write_bytes(_model())
            data.joinpath("pole.m2.vmo").write_bytes(b"invalid" + bytes(24))
            with self.assertRaisesRegex(ValueError, "expected VMAP chunk"):
                VMapCollision(data)._read_model("pole.m2")

    def test_right_only_native_node_can_store_its_own_index_for_the_empty_left_side(self):
        tree = pack("<I2f3I", 0, -float("inf"), 0.0, 3 << 30, 1, 0)
        tree = _Hierarchy((-3, -2, 0, 3, 2, 10), memoryview(tree), memoryview(pack("<I", 7)))
        self.assertEqual(list(tree.candidates((-2, 0, 2), (4, 0, 0), 1.0)), [7])
        self.assertEqual(list(tree.candidates((2, 0, 2), (-4, 0, 0), 1.0)), [7])
        self.assertEqual(list(tree.candidates((-2, 0, 2), (0, 1, 0), 1.0)), [])

    def test_nonempty_self_reference_still_fails(self):
        tree = pack("<I2f3I", 0, -1.0, 0.0, 3 << 30, 1, 0)
        tree = _Hierarchy((-3, -2, 0, 3, 2, 10), memoryview(tree), memoryview(pack("<I", 7)))
        with self.assertRaisesRegex(ValueError, "invalid VMAP mesh hierarchy branch"):
            list(tree.candidates((-2, 0, 2), (4, 0, 0), 1.0))

    def test_gameobject_surface_ray_applies_world_rotation_and_scale(self):
        with TemporaryDirectory() as folder:
            data = Path(folder)
            name = b"roof.wmo\x00"
            entry = pack("<IBI", 42, 1, len(name)) + name + pack("<6f", 0, -2, 0, 0, 2, 10)
            data.joinpath("GameObjectModels.dtree").write_bytes(MAGIC + entry)
            data.joinpath("roof.wmo.vmo").write_bytes(_model())
            collision = VMapCollision(data)
            start, end = (12.9, 12, 7), (12.9, 24, 7)
            yaw = 1.57079632679
            self.assertAlmostEqual(collision.object_surface_hit(42, (10, 20, 3), yaw, 2, start, end), 8)
            self.assertIsNone(collision.object_surface_hit(42, (10, 20, 3), yaw, 1, start, end))
            self.assertIsNone(collision.object_surface_hit(999, (10, 20, 3), yaw, 2, start, end))

    def test_queries_rotated_model_triangles_and_ignores_empty_space_inside_bounds(self):
        with TemporaryDirectory() as folder:
            data = Path(folder)
            data.joinpath("0000.vmtree").write_bytes(MAGIC + b"\x01NODE")
            name = b"roof.wmo\x00"
            mid = MAP_MIDPOINT
            placement = pack("<IHI7f6fI", 4, 0, 1, mid, mid, 0, 0, 90, 0, 1,
                             mid - 2, mid - 0.01, 0, mid + 2, mid + 0.01, 10, len(name))
            data.joinpath("0000_32_32.vmtile").write_bytes(MAGIC + pack("<I", 1) + placement + name + pack("<I", 0))
            data.joinpath("roof.wmo.vmo").write_bytes(_model())
            collision = VMapCollision(data)
            hit = collision.first_hit(0, (0, -4, 2), (0, 4, 2))
            self.assertEqual(hit.model, "roof.wmo")
            self.assertAlmostEqual(hit.point[1], 0.0, places=5)
            self.assertIsNone(collision.first_hit(0, (1.8, -4, 8), (1.8, 4, 8)))
