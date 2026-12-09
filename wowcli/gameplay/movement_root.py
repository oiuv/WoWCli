"""Read build 18414 root and unroot notifications sent to nearby clients."""

from wowcli.packet import PacketGuid


ROOT = 0x15AE
UNROOT = 0x1FAE
UPDATES = {ROOT, UNROOT}
FLAG = 0x00000400


def target(reader, opcode):
    guid = PacketGuid()
    if opcode == ROOT:
        guid.masks(reader, (0, 3, 4, 1, 5, 2, 6, 7))
        guid.seqs(reader, (4, 7, 1, 2, 6, 5))
        reader.read_u32()
        guid.seqs(reader, (0, 3))
    else:
        guid.masks(reader, (3, 5, 7, 1, 0, 2, 4, 6))
        guid.seqs(reader, (0, 7))
        reader.read_u32()
        guid.seqs(reader, (5, 4, 2, 1, 3, 6))
    return guid.value()
