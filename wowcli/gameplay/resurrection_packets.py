"""Read resurrection effects from the build 18414 spell execute log."""

from wowcli.packet import PacketGuid


EXECUTE_LOG = 0x00D8
RESURRECTION_EFFECTS = {18, 113, 172}


def _masked_bytes(reader, count, fields_per_target):
    if count > reader.remaining() + 1:
        raise ValueError("invalid spell execute GUID count")
    return count * fields_per_target + sum(reader.read_bits(8).bit_count() for _ in range(count))


def _targets(reader, count):
    if count > reader.remaining() + 1:
        raise ValueError("invalid spell execute target count")
    targets = [PacketGuid() for _ in range(count)]
    for guid in targets:
        guid.masks(reader, (6, 5, 1, 0, 3, 4, 7, 2))
    return targets


def execute_resurrections(reader):
    """Return the caster, spell, and owners for recorded resurrection effects."""
    caster = PacketGuid()
    caster.masks(reader, (0, 6, 5, 7, 2))
    count = reader.read_bits(19)
    caster.masks(reader, (4,))
    if not 0 < count <= 32:
        raise ValueError("invalid spell execute effect count")
    effects = []
    for _ in range(count):
        # Extra attacks and energizes carry one mask byte per GUID. Their
        # GUID bytes are interleaved with fixed-size fields in the data section.
        attack_bytes = _masked_bytes(reader, reader.read_bits(21), 4)
        energy_bytes = _masked_bytes(reader, reader.read_bits(20), 12)
        if reader.read_bits(21):
            raise ValueError("unknown spell execute effect block")
        feed = reader.read_bits(22)
        creates = reader.read_bits(22)
        targets = _targets(reader, reader.read_bits(24))
        effects.append((targets, attack_bytes + energy_bytes + 4 * feed, creates))
    caster.masks(reader, (1, 3))
    if reader.read_bit():
        unknown_bytes = 8 * reader.read_bits(21) + 12
        reader.skip(unknown_bytes)

    owners = set()
    for targets, other_bytes, creates in effects:
        for guid in targets:
            guid.seqs(reader, (7, 5, 1, 2, 6, 4, 0, 3))
        reader.skip(other_bytes)
        effect = reader.read_u32()
        reader.skip(4 * creates)
        if effect in RESURRECTION_EFFECTS:
            owners.update(guid.value() for guid in targets)
    spell = reader.read_u32()
    caster.seqs(reader, (5, 7, 1, 6, 2, 0, 4, 3))
    if reader.remaining():
        raise ValueError("unexpected spell execute log trailer")
    return caster.value(), spell, owners
