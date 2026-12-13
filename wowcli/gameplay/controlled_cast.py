"""The 18414 counted spell request shared by combat pets and Karazhan chess."""

import struct


PET_CAST_SPELL = 0x044D
_TARGET_UNIT = 0x02
_TARGET_DESTINATION = 0x40


def pet_cast(writer, byte_seq, caster, spell, sequence, *, target=None, destination=None):
    """Encode the native packet without movement, source, or transport fields."""
    pet = caster.to_bytes(8, "little")
    unit = (target or 0).to_bytes(8, "little")
    mask = (_TARGET_UNIT if target else 0) | (_TARGET_DESTINATION if destination is not None else 0)
    bits = writer()
    for flag in (destination is not None, pet[7], True, False, pet[1]):
        bits.bit(bool(flag))
    bits.bits(0, 2)  # No archaeology payload.
    for flag in (not mask, pet[4], False, pet[6], True, False, False,
                 False, False, pet[0], pet[5], pet[2], pet[3], True, False, True):
        bits.bit(bool(flag))
    if destination is not None:
        bits.bits(0, 8)  # No destination transport GUID.
    bits.bits(0, 5)  # No cast flags.
    bits.bits(0, 8)  # No item target.
    if mask:
        bits.bits(mask, 20)
    for index in (6, 0, 3, 4, 2, 1, 5, 7):
        bits.bit(bool(unit[index]))
    payload = bits.flush() + byte_seq(caster, (2, 6, 3, 1, 7, 0, 4, 5))
    if destination is not None:
        x, y, z = destination
        payload += struct.pack("<fff", z, y, x)
    if target:
        payload += byte_seq(target, (1, 5, 7, 3, 0, 2, 4, 6))
    return payload + struct.pack("<BI", sequence, spell)
