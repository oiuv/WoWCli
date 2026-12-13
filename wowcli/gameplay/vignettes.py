"""Realm-provided minimap vignettes for build 18414."""

import math
import struct
import time

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


UPDATE = 0x0CBE


def _headers(reader, count, order):
    # Each GUID needs eight mask bits even if its data bytes are absent.
    if count > reader.remaining():
        raise ValueError("inconsistent vignette count")
    result = []
    for _ in range(count):
        guid = PacketGuid()
        guid.masks(reader, order)
        result.append(guid)
    return result


def _ids(reader, headers, order):
    ids = set()
    for guid in headers:
        guid.seqs(reader, order)
        value = guid.value()
        if not value or value in ids:
            raise ValueError("invalid vignette GUID")
        ids.add(value)
    return ids


def _positions(reader, headers, moving):
    rows = {}
    for guid in headers:
        if moving:
            guid.seqs(reader, (5, 2))
            z, x = reader.read_f32(), reader.read_f32()
            guid.seqs(reader, (1, 4, 6, 0))
            entry, y = reader.read_u32(), reader.read_f32()
            guid.seqs(reader, (3, 7))
        else:
            guid.seqs(reader, (2, 5))
            z, entry, y = reader.read_f32(), reader.read_u32(), reader.read_f32()
            guid.seqs(reader, (1,))
            x = reader.read_f32()
            guid.seqs(reader, (6, 7, 4, 3, 0))
        key = guid.value()
        if not key or key in rows or not entry or not all(math.isfinite(v) for v in (x, y, z)):
            raise ValueError("invalid vignette position")
        rows[key] = {"guid": str(key), "vignette_id": entry, "position": [x, y, z]}
    return rows


def decode(reader):
    # Vignette::Manager encodes five sets of masks. The byte buffers
    # follow in a different order. A removed marker can lack a position.
    count = reader.read_bits(24)
    reset = bool(reader.read_bit())
    moving = _headers(reader, reader.read_bits(24), (4, 7, 3, 2, 6, 0, 5, 1))
    gone = _headers(reader, count, (5, 4, 1, 7, 0, 6, 2, 3))
    new = _headers(reader, reader.read_bits(24), (1, 4, 3, 6, 2, 0, 7, 5))
    added_rows = _headers(reader, reader.read_bits(20), (5, 3, 7, 4, 2, 0, 6, 1))
    moved_rows = _headers(reader, reader.read_bits(20), (3, 5, 2, 6, 4, 0, 1, 7))
    updated = _positions(reader, moved_rows, True)
    removed = _ids(reader, gone, (4, 0, 6, 7, 5, 3, 1, 2))
    added = _positions(reader, added_rows, False)
    new_ids = _ids(reader, new, (7, 1, 0, 6, 2, 3, 4, 5))
    moved_ids = _ids(reader, moving, (6, 2, 5, 0, 3, 4, 1, 7))
    if reader.remaining() or not added.keys() <= new_ids or not updated.keys() <= moved_ids:
        raise ValueError("inconsistent vignette positions")
    return reset, removed, added, updated


def receive(world, reader):
    reset, removed, added, updated = decode(reader)
    markers = world.vignettes
    if reset:
        markers.clear()
    markers.update(added)
    markers.update(updated)
    for key in removed:
        markers.pop(key, None)
    emit_data(world, "vignette_update", {
        "map_id": world.map_id, "reset": reset, "removed": [str(key) for key in sorted(removed)],
        "added": list(added.values()), "updated": list(updated.values()),
    })


def query(world, args):
    world.play.sync_driver_spline(time.time())
    if world.map_id is None or world.pos is None or world.play.pending_worldport is not None:
        raise ValueError("wait for the character's map and position")
    search = " ".join(args).strip().casefold()
    wanted_id = int(search) if search.isdecimal() else None
    markers = []
    for row in world.vignettes.values():
        entry = row["vignette_id"]
        if wanted_id is not None and entry != wanted_id:
            continue
        try:
            data = world.client_catalog.lookup("vignette", entry)
        except (OSError, ValueError, struct.error):
            data = None
        name = (data or {}).get("name")
        if wanted_id is None and search not in (name or "").casefold():
            continue
        markers.append(dict(row, name=name, distance=round(math.dist(world.pos, row["position"]), 2)))
    markers.sort(key=lambda row: (row["distance"], row["guid"]))
    return {"map_id": world.map_id, "markers": markers}
