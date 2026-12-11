"""Decode shared 18414 initial world-state snapshots."""


def decode_initial(reader, current_map):
    map_id = reader.read_u32()
    if map_id != current_map:
        return None
    zone_id = reader.read_u32()
    reader.read_u32()  # area
    count = reader.read_bits(21)
    if reader.remaining() != count * 8:
        raise ValueError("incorrect initial world state length")
    states = {}
    for _ in range(count):
        value = reader.read_i32()
        states[reader.read_u32()] = value
    return zone_id, states
