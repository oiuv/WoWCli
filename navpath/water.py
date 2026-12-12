"""Read the terrain and liquid ranges used by 5.4.8 outdoor maps."""

from functools import lru_cache
import math
from pathlib import Path
import struct


GRID_SIZE = 1600 / 3
GRID_RESOLUTION = 128
FILE_HEADER = struct.Struct("<4sII8I")
AREA_HEADER = struct.Struct("<4sHH")
HEIGHT_HEADER = struct.Struct("<4sIff")
LIQUID_HEADER = struct.Struct("<4sHHBBBBf")
HEIGHT_FLAT, HEIGHT_UINT16, HEIGHT_UINT8 = 1, 2, 4
LIQUID_DEFAULT_TYPE, LIQUID_FLAT = 1, 2
WATER_OR_OCEAN = 3


class WaterTile:
    def __init__(self, data):
        magic, version, _, a_offset, a_size, h_offset, h_size, l_offset, l_size, o_offset, o_size = FILE_HEADER.unpack_from(data)
        if magic != b"MAPS" or version != 10:
            raise ValueError("unsupported terrain map version")
        self.area = self._section(data, a_offset, a_size)
        self.height = self._section(data, h_offset, h_size)
        self.liquid = self._section(data, l_offset, l_size)
        self.holes = self._section(data, o_offset, o_size)

    @staticmethod
    def _section(data, offset, size):
        if not size:
            return memoryview(data)[:0]
        if offset < FILE_HEADER.size or offset + size > len(data):
            raise ValueError("invalid terrain map section")
        return memoryview(data)[offset:offset + size]

    def area_id(self, x, y):
        if not self.area:
            return None
        magic, flags, default = AREA_HEADER.unpack_from(self.area)
        if magic != b"AREA":
            raise ValueError("invalid area map")
        if flags & 1:
            return default or None
        # The area grid has 16 by 16 cells, eight height samples per cell.
        index = (int(x) // 8) * 16 + int(y) // 8
        return struct.unpack_from("<H", self.area, AREA_HEADER.size + 2 * index)[0] or None

    def _ground_height(self, row, column, x, y):
        if not self.height:
            return None
        if self.holes:
            tile_cell = (row // 8) * 16 + column // 8
            mask = struct.unpack_from("<H", self.holes, tile_cell * 2)[0]
            bit = (row % 8 // 2) * 4 + column % 8 // 2
            if mask & (1 << bit):
                return None
        magic, flags, base, maximum = HEIGHT_HEADER.unpack_from(self.height)
        if magic != b"MHGT":
            raise ValueError("invalid height map")
        if flags & HEIGHT_FLAT:
            return base
        if flags & HEIGHT_UINT16:
            kind, scale = "<H", (maximum - base) / 65535
        elif flags & HEIGHT_UINT8:
            kind, scale = "<B", (maximum - base) / 255
        else:
            kind, scale, base = "<f", 1.0, 0.0
        height = struct.Struct(kind)

        def read(index):
            offset = HEIGHT_HEADER.size + index * height.size
            return base + height.unpack_from(self.height, offset)[0] * scale

        back_left = read(row * 129 + column)
        front_left = read((row + 1) * 129 + column)
        back_right = read(row * 129 + column + 1)
        front_right = read((row + 1) * 129 + column + 1)
        center = read(129 * 129 + row * 128 + column)
        # Each square is split into four triangles that meet at its center.
        if x + y < 1:
            if x > y:
                return (1 - x - y) * back_left + (x - y) * front_left + 2 * y * center
            return (1 - x - y) * back_left + (y - x) * back_right + 2 * x * center
        if x > y:
            return (x + y - 1) * front_right + (x - y) * front_left + 2 * (1 - x) * center
        return (x + y - 1) * front_right + (y - x) * back_right + 2 * (1 - y) * center

    def water_column(self, x, y):
        if not self.liquid:
            return None
        magic, flags, kind, offset_x, offset_y, width, height, level = LIQUID_HEADER.unpack_from(self.liquid)
        if magic != b"MLIQ":
            raise ValueError("invalid liquid map")
        row, column = int(x), int(y)
        layer_row, layer_column = row - offset_y, column - offset_x
        if not (0 <= layer_row < height and 0 <= layer_column < width):
            return None
        cursor = LIQUID_HEADER.size
        if not flags & LIQUID_DEFAULT_TYPE:
            kind = self.liquid[cursor + 512 + (row // 8) * 16 + column // 8]
            cursor += 768
        if not kind & WATER_OR_OCEAN:
            return None
        if not flags & LIQUID_FLAT:
            cursor += 4 * (layer_row * width + layer_column)
            level = struct.unpack_from("<f", self.liquid, cursor)[0]
        ground = self._ground_height(row, column, x - row, y - column)
        if ground is None or not math.isfinite(ground) or not math.isfinite(level) or ground >= level:
            return None
        return ground, level


@lru_cache(maxsize=64)
def _read_tile(directory, map_id, row, column):
    path = Path(directory) / "maps" / f"{map_id:04}_{row:02}_{column:02}.map"
    try:
        return WaterTile(path.read_bytes())
    except FileNotFoundError:
        return None


def _tile_sample(directory, map_id, x, y):
    tile_x = 32 - x / GRID_SIZE
    tile_y = 32 - y / GRID_SIZE
    if not (0 <= tile_x < 64 and 0 <= tile_y < 64):
        return None
    row, column = int(tile_x), int(tile_y)
    tile = _read_tile(directory, map_id, row, column)
    if tile is None:
        return None
    return tile, (tile_x - row) * GRID_RESOLUTION, (tile_y - column) * GRID_RESOLUTION


def area_at(directory, map_id, x, y):
    """Outdoor area from the terrain tile, before indoor or phase overrides."""
    sample = _tile_sample(directory, map_id, x, y)
    if sample is None:
        return None
    tile, x, y = sample
    return tile.area_id(x, y)


def ground_at(directory, map_id, x, y):
    sample = _tile_sample(directory, map_id, x, y)
    if sample is None:
        return None
    tile, x, y = sample
    row, column = int(x), int(y)
    return tile._ground_height(row, column, x - row, y - column)


def column_at(directory, map_id, x, y):
    sample = _tile_sample(directory, map_id, x, y)
    if sample is None:
        return None
    tile, x, y = sample
    return tile.water_column(x, y)
