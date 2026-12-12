"""Read static VMAP_4.3 meshes and test segments in game-world coordinates."""

from dataclasses import dataclass
from functools import lru_cache
import math
from pathlib import Path
import struct


MAGIC = b"VMAP_4.3"
TILE_SIZE = 1600 / 3
CELL_SIZE = 16.0
# The native VMAP coordinate conversion uses a single-precision midpoint.
MAP_MIDPOINT = struct.unpack("<f", struct.pack("<f", TILE_SIZE * 32))[0]
MOD_HAS_BOUND = 4
INF = math.inf
POINT = struct.Struct("<3f")
INDICES = struct.Struct("<3I")
UINT = struct.Struct("<I")


class _Reader:
    def __init__(self, path):
        self.data = memoryview(path.read_bytes())
        self.offset = 0

    def take(self, size):
        end = self.offset + size
        if end > len(self.data):
            raise ValueError("truncated VMAP record")
        data = self.data[self.offset:end]
        self.offset = end
        return data

    def read(self, format):
        return struct.unpack(format, self.take(struct.calcsize(format)))

    def uint(self):
        return UINT.unpack(self.take(4))[0]

    def tag(self, expected):
        if self.take(len(expected)) != expected:
            raise ValueError(f"expected VMAP chunk {expected.decode('ascii')}")

    def done(self):
        return self.offset == len(self.data)


def _clip(origin, delta, low, high, near, far):
    if not delta:
        return (near, far) if low <= origin <= high else None
    first, last = (low - origin) / delta, (high - origin) / delta
    if delta < 0:
        first, last = last, first
    near, far = max(near, first), min(far, last)
    return (near, far) if near <= far else None


def _box_interval(origin, delta, box, far):
    interval = (0.0, far)
    for axis in range(3):
        interval = _clip(origin[axis], delta[axis], box[axis], box[axis + 3], *interval)
        if interval is None:
            break
    return interval


@dataclass(frozen=True)
class _Hierarchy:
    bounds: tuple
    tree: memoryview
    indices: memoryview

    @classmethod
    def read(cls, reader):
        box = reader.read("<6f")
        tree = reader.take(reader.uint() * 4)
        indices = reader.take(reader.uint() * 4)
        return cls(box, tree, indices)

    def candidates(self, origin, delta, far):
        if not self.indices:
            return
        interval = _box_interval(origin, delta, self.bounds, far)
        if interval is None:
            return
        stack = [(0, interval)]
        while stack:
            node, interval = stack.pop()
            packed, first, second = INDICES.unpack_from(self.tree, node * 4)
            axis, offset = packed >> 30, packed & ((1 << 29) - 1)
            if axis == 3:
                end = offset + first
                if end * 4 > len(self.indices):
                    raise ValueError("invalid VMAP mesh hierarchy leaf")
                for index in range(offset, end):
                    yield UINT.unpack_from(self.indices, index * 4)[0]
                continue
            left, right = struct.unpack_from("<2f", self.tree, (node + 1) * 4)
            if packed & (1 << 29):  # A branch bounded by both clipping planes.
                children = ((offset, left, right),)
            else:
                children = ((offset + 3, right, INF), (offset, -INF, left))
            for child_node, low, high in children:
                # Native one-sided nodes clip the empty side to infinity. Its
                # unused offset can point at the parent rather than a child.
                if low == INF or high == -INF:
                    continue
                if child_node <= node or (child_node + 3) * 4 > len(self.tree):
                    raise ValueError("invalid VMAP mesh hierarchy branch")
                child = _clip(origin[axis], delta[axis], low, high, *interval)
                if child is not None:
                    stack.append((child_node, child))


def _minus(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _triangle(origin, delta, a, b, c, near, far):
    ab, ac = _minus(b, a), _minus(c, a)
    p = _cross(delta, ac)
    det = _dot(ab, p)
    if abs(det) < 1e-9:
        return None
    offset = _minus(origin, a)
    u = _dot(offset, p) / det
    if not 0 <= u <= 1:
        return None
    q = _cross(offset, ab)
    v = _dot(delta, q) / det
    if not 0 <= v <= 1 - u:
        return None
    distance = _dot(ac, q) / det
    return distance if near < distance <= far else None


def _records(reader, record, tag):
    reader.tag(tag)
    size, count = reader.read("<II")
    if size != 4 + count * record.size:
        raise ValueError("invalid VMAP mesh chunk size")
    return reader.take(size - 4)


@dataclass(frozen=True)
class _Mesh:
    vertices: memoryview
    triangles: memoryview
    hierarchy: _Hierarchy

    @classmethod
    def read(cls, reader):
        reader.take(32)  # Group bounding box, flags and ID.
        vertices = _records(reader, POINT, b"VERT")
        if not vertices:
            return None
        triangles = _records(reader, INDICES, b"TRIM")
        reader.tag(b"MBIH")
        hierarchy = _Hierarchy.read(reader)
        reader.tag(b"LIQU")
        reader.take(reader.uint())
        return cls(vertices, triangles, hierarchy)

    def hit(self, origin, delta, near, far):
        result = None
        for index in self.hierarchy.candidates(origin, delta, far):
            ids = INDICES.unpack_from(self.triangles, index * INDICES.size)
            a, b, c = (POINT.unpack_from(self.vertices, i * POINT.size) for i in ids)
            fraction = _triangle(origin, delta, a, b, c, near, far)
            if fraction is not None:
                result = far = fraction
        return result


def _inverse_point(point, placement):
    px, py, pz = ((v - base) / placement.scale for v, base in zip(point, placement.position))
    pitch, yaw, roll = map(math.radians, placement.rotation)
    c, s = math.cos(yaw), math.sin(yaw)
    px, py = c * px + s * py, -s * px + c * py
    c, s = math.cos(pitch), math.sin(pitch)
    px, pz = c * px - s * pz, s * px + c * pz
    c, s = math.cos(roll), math.sin(roll)
    return px, c * py + s * pz, -s * py + c * pz


def _map_point(point):
    x, y, z = point
    return MAP_MIDPOINT - x, MAP_MIDPOINT - y, z


@dataclass(frozen=True)
class _Placement:
    name: str
    position: tuple
    rotation: tuple
    scale: float
    bounds: tuple | None

    @classmethod
    def read(cls, reader):
        flags, _, _ = reader.read("<IHI")
        position, rotation = reader.read("<3f"), reader.read("<3f")
        scale = reader.read("<f")[0]
        bounds = reader.read("<6f") if flags & MOD_HAS_BOUND else None
        size = reader.uint()
        if not 1 <= size <= 500 or not math.isfinite(scale) or scale <= 0:
            raise ValueError("invalid VMAP placement size or scale")
        name = bytes(reader.take(size)).rstrip(b"\x00").decode()
        if any(char in name for char in ("/", "\\", ":", "\x00")) or name in (".", ".."):
            raise ValueError("invalid VMAP model name")
        return cls(name, position, rotation, scale, bounds)


@dataclass(frozen=True)
class VMapHit:
    model: str
    point: tuple
    bounds: tuple | None


class VMapCollision:
    """Query map collision and gameobject models from one extracted VMAP directory."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self._map = lru_cache(maxsize=8)(self._read_map)
        self._tile = lru_cache(maxsize=96)(self._read_tile)
        self._nearby = lru_cache(maxsize=96)(self._cell_placements)
        self._model = lru_cache(maxsize=64)(self._read_model)
        self._objects = lru_cache(maxsize=1)(self._read_objects)

    def _read_objects(self):
        reader = _Reader(self.directory / "GameObjectModels.dtree")
        reader.tag(MAGIC)
        models = {}
        while not reader.done():
            display_id, _, length = reader.read("<IBI")
            if not 1 <= length <= 500:
                raise ValueError("invalid VMAP gameobject model name length")
            name = bytes(reader.take(length)).rstrip(b"\x00").decode()
            if not name or any(char in name for char in ("/", "\\", ":", "\x00")) or name in (".", ".."):
                raise ValueError("invalid VMAP gameobject model name")
            reader.take(24)  # Local bounding box.
            models[display_id] = name
        return models

    def object_surface_hit(self, display_id, position, yaw, scale, start, end):
        if not math.isfinite(scale) or scale <= 0:
            return None
        name = self._objects().get(display_id)
        if name is None:
            return None
        placement = _Placement(name, position, (0, math.degrees(yaw), 0), scale, None)
        origin = _inverse_point(start, placement)
        delta = _minus(_inverse_point(end, placement), origin)
        far = 1.0
        for group in self._model(name):
            if (fraction := group.hit(origin, delta, 0.0, far)) is not None:
                far = fraction
        return math.dist(start, end) * far if far < 1.0 else None

    def _read_map(self, map_id):
        path = self.directory / f"{map_id:04}.vmtree"
        with path.open("rb") as file:
            header = file.read(13)
        if header not in (MAGIC + b"\x01NODE", MAGIC + b"\x00NODE"):
            raise ValueError("invalid VMAP map header")
        if header[8]:
            return True, ()
        reader = _Reader(path)
        reader.take(13)
        _Hierarchy.read(reader)
        reader.tag(b"GOBJ")
        placement = () if reader.done() else (_Placement.read(reader),)
        if not reader.done():
            raise ValueError("unexpected VMAP map trailer")
        return False, placement

    def _read_tile(self, map_id, x, y):
        try:
            reader = _Reader(self.directory / f"{map_id:04}_{y:02}_{x:02}.vmtile")
        except FileNotFoundError:
            return ()
        reader.tag(MAGIC)
        placements = []
        for _ in range(reader.uint()):
            placements.append(_Placement.read(reader))
            reader.take(4)  # Map tree node index.
        if not reader.done():
            raise ValueError("unexpected VMAP tile trailer")
        return tuple(placements)

    def _read_model(self, name):
        try:
            reader = _Reader(self.directory / (name + ".vmo"))
        except FileNotFoundError:
            # Some assembled M2 collision models keep their original filename.
            if not name.lower().endswith(".m2"):
                raise
            reader = _Reader(self.directory / name)
        reader.tag(MAGIC + b"WMOD")
        if reader.uint() != 8:
            raise ValueError("invalid VMAP model header")
        reader.take(4)  # Root model ID.
        if reader.done():
            return ()
        reader.tag(b"GMOD")
        groups = tuple(_Mesh.read(reader) for _ in range(reader.uint()))
        reader.tag(b"GBIH")
        _Hierarchy.read(reader)
        if not reader.done():
            raise ValueError("unexpected VMAP model trailer")
        return tuple(group for group in groups if group is not None)

    def _placements(self, map_id, origin, delta):
        tiled, placements = self._map(map_id)
        if not tiled:
            yield from placements
            return
        steps = max(1, math.ceil(math.hypot(*delta[:2]) / (TILE_SIZE / 2)))
        tiles = set()
        for index in range(steps + 1):
            x, y = (math.floor((origin[axis] + delta[axis] * index / steps) / TILE_SIZE) for axis in range(2))
            for tx in range(max(0, x - 1), min(64, x + 2)):
                for ty in range(max(0, y - 1), min(64, y + 2)):
                    tiles.add((tx, ty))
        tiles = tuple(sorted(tiles))
        if max(map(abs, delta)) <= CELL_SIZE:
            cell = tuple(math.floor(v / CELL_SIZE) for v in origin)
            yield from self._nearby(map_id, tiles, cell)
        else:
            yield from self._tile_placements(map_id, tiles)

    def _cell_placements(self, map_id, tiles, cell):
        # A short segment from anywhere in this cell stays within the cell
        # and its immediate neighbors. Keep unbounded models for exact tests.
        low = tuple((i - 1) * CELL_SIZE for i in cell)
        high = tuple((i + 2) * CELL_SIZE for i in cell)
        return tuple(p for p in self._tile_placements(map_id, tiles)
                     if p.bounds is None or all(p.bounds[k] <= high[k] and p.bounds[k + 3] >= low[k]
                                               for k in range(3)))

    def _tile_placements(self, map_id, tiles):
        seen = set()
        for x, y in tiles:
            for placement in self._tile(map_id, x, y):
                if placement not in seen:
                    seen.add(placement)
                    yield placement

    def first_hit(self, map_id, start, end):
        distance = math.dist(start, end)
        if distance <= 0.02:
            return None
        origin, target = _map_point(start), _map_point(end)
        delta = _minus(target, origin)
        best = 1.0
        hit = None
        for placement in self._placements(map_id, origin, delta):
            bounds = placement.bounds
            if bounds is not None and _box_interval(origin, delta, bounds, best) is None:
                continue
            local = _inverse_point(origin, placement)
            local_delta = _minus(_inverse_point(target, placement), local)
            for group in self._model(placement.name):
                fraction = group.hit(local, local_delta, 0.02 / distance, best)
                if fraction is None:
                    continue
                best = fraction
                point = tuple(a + (b - a) * fraction for a, b in zip(start, end))
                box = (*_map_point((bounds[3], bounds[4], bounds[2])),
                       *_map_point((bounds[0], bounds[1], bounds[5]))) if bounds is not None else None
                hit = VMapHit(placement.name, point, box)
        return hit
