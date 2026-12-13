"""Build 18414 dispel, spell steal and failure notifications."""

from wowcli.packet import PacketGuid


LOG = 0x0DF9
FAILED = 0x085B


def _success(reader, caster, target):
    target.masks(reader, (2,))
    caster.masks(reader, (4,))
    target.masks(reader, (6,))
    caster.masks(reader, (5,))
    broken, stolen = reader.read_bit(), reader.read_bit()
    target.masks(reader, (5, 7, 4, 0, 1))
    count = reader.read_bits(22)
    caster.masks(reader, (0,))
    if not count or (count + 1) * 4 > reader.remaining():
        raise ValueError("invalid dispel count")
    for _ in range(count):
        if reader.read_bits(2):
            raise ValueError("unsupported dispel details")
        reader.read_bit()  # The realm always sets the harmful bit to false.
    caster.masks(reader, (3, 2))
    target.masks(reader, (3,))
    caster.masks(reader, (1, 7, 6))
    spells = [reader.read_u32() for _ in range(count)]
    caster.seqs(reader, (4,))
    target.seqs(reader, (3,))
    caster.seqs(reader, (6, 0))
    target.seqs(reader, (5, 1))
    caster.seqs(reader, (3, 2, 1, 5))
    target.seqs(reader, (0,))
    ability = reader.read_u32()
    target.seqs(reader, (7, 6, 2))
    caster.seqs(reader, (7,))
    target.seqs(reader, (4,))
    return ability, spells, "broken" if broken else "stolen" if stolen else "dispelled"


def _failure(reader, caster, target):
    caster.masks(reader, (5, 0, 4))
    target.masks(reader, (4,))
    caster.masks(reader, (7,))
    target.masks(reader, (5, 0))
    caster.masks(reader, (3,))
    target.masks(reader, (7,))
    caster.masks(reader, (6,))
    target.masks(reader, (1,))
    caster.masks(reader, (1, 2))
    target.masks(reader, (3,))
    count = reader.read_bits(22)
    target.masks(reader, (2, 6))
    caster.seqs(reader, (2,))
    target.seqs(reader, (1,))
    caster.seqs(reader, (5,))
    target.seqs(reader, (2, 5, 3, 7))
    caster.seqs(reader, (4,))
    target.seqs(reader, (4,))
    caster.seqs(reader, (3, 0, 1))
    target.seqs(reader, (6, 0))
    caster.seqs(reader, (7, 6))
    if not count or (count + 1) * 4 != reader.remaining():
        raise ValueError("invalid failed dispel count")
    spells = [reader.read_u32() for _ in range(count)]
    return reader.read_u32(), spells, "failed"


def decode(opcode, reader):
    caster, target = PacketGuid(), PacketGuid()
    decode_body = _success if opcode == LOG else _failure
    ability, spells, status = decode_body(reader, caster, target)
    if reader.remaining() or not caster.value() or not target.value() or not ability or not all(spells):
        raise ValueError("invalid dispel log")
    return {"caster_guid": str(caster.value()), "target_guid": str(target.value()),
            "spell_id": ability, "aura_ids": spells, "status": status}
