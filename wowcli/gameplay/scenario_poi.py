"""Scenario point-of-interest queries and replies in build 18414."""

import struct

REQUEST, REPLY = 0x1A22, 0x020A
BATCH_SIZE = 35


def encode_query(writer, tree_ids):
    bits = writer()
    bits.bits(len(tree_ids), 22)
    return bits.flush() + struct.pack(f"<{len(tree_ids)}I", *tree_ids)


def decode_reply(reader):
    size = reader.read_bits(21)
    if size > BATCH_SIZE:
        raise ValueError("invalid scenario marker group count")
    headers = []
    required_bytes = size * 4
    for _ in range(size):
        markers = reader.read_bits(19)
        required_bytes += markers * 32
        if required_bytes > reader.remaining():
            raise ValueError("invalid scenario marker count")
        sizes = []
        for _ in range(markers):
            points = reader.read_bits(21)
            required_bytes += points * 8
            if required_bytes > reader.remaining():
                raise ValueError("invalid scenario marker point count")
            sizes.append(points)
        headers.append(sizes)
    if required_bytes != reader.remaining():
        raise ValueError("invalid scenario marker payload size")

    rows = {}
    for sizes in headers:
        markers = []
        for points in sizes:
            index, floor, effect = reader.read_i32(), reader.read_i32(), reader.read_i32()
            locations = [{"x": reader.read_i32(), "y": reader.read_i32()} for _ in range(points)]
            reader.skip(4)
            condition, map_id = reader.read_i32(), reader.read_i32()
            reader.skip(4)
            area = reader.read_i32()
            markers.append({"blob_index": index, "floor": floor, "world_effect_id": effect,
                            "points": locations, "player_condition_id": condition, "map_id": map_id,
                            "world_map_area_id": area})
        tree_id = reader.read_i32()
        if tree_id in rows:
            raise ValueError("duplicate scenario marker group")
        rows[tree_id] = markers
    return rows
