"""Battleground carrier positions broadcast in build 18414."""

from wowcli.packet import PacketGuid


CARRIER_POSITIONS = 0x060A
TEAMS = {1: "alliance", 2: "horde"}

def decode_carriers(reader, max_carriers):
    # SendClearFlagsPositions leaves the last four zero bits unflushed.
    if reader.remaining() == 2:
        if reader.read_u16() == 0:
            return []
        raise ValueError("invalid short battleground carrier snapshot")
    count = reader.read_bits(20)
    if count > max_carriers:
        raise ValueError("too many battleground carriers")
    guids = [PacketGuid() for _ in range(count)]
    for guid in guids:
        guid.masks(reader, (1, 5, 0, 4, 6, 3, 7, 2))
    carriers = []
    for guid in guids:
        guid.seqs(reader, (0, 3, 7))
        team = TEAMS.get(reader.read_u8())
        y = reader.read_f32()
        guid.seqs(reader, (4, 2, 1, 5))
        x = reader.read_f32()
        reader.read_u8()  # Minimap icon.
        guid.seqs(reader, (6,))
        carriers.append({"guid": str(guid.value()), "team": team, "position": [x, y]})
    if reader.remaining():
        raise ValueError("unexpected battleground carrier trailer")
    return carriers
