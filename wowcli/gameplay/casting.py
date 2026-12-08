"""Match a 5.4.8 spell request to its actual server result."""

import math
import struct

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


def _guid(reader, order):
    guid = PacketGuid()
    guid.masks(reader, order)
    return guid


def _guids(reader, count, order):
    if count > reader.remaining() + 1:
        raise ValueError("invalid spell target count")
    return [_guid(reader, order) for _ in range(count)]


def decode_spell_go(reader):
    """Spell::SendSpellGo in the 18414 world server."""
    caster = _guid(reader, (2,))
    reader.read_bit()  # Reserved ammo display type
    has_source = reader.read_bit()
    cast_source = _guid(reader, (2,))
    source_transport = _guid(reader, (3, 7, 4, 2, 0, 6, 1, 5)) if has_source else None
    cast_source.masks(reader, (6,))
    has_destination_byte = not reader.read_bit()
    caster.masks(reader, (7,))
    extra_count = reader.read_bits(20)
    miss_type_count = reader.read_bits(25)
    miss_count = reader.read_bits(24)
    if extra_count or miss_type_count != miss_count:
        raise ValueError("unsupported spell target header")
    caster.masks(reader, (1,))
    cast_source.masks(reader, (0,))
    reader.read_bits(13)
    misses = _guids(reader, miss_count, (1, 3, 6, 4, 5, 2, 0, 7))

    caster.masks(reader, (5,))
    reader.read_bits(2)
    has_target_string = not reader.read_bit()
    item = _guid(reader, (7, 2, 1, 3, 6, 0, 5, 4))
    cast_source.masks(reader, (7,))
    target = _guid(reader, (0, 6, 5, 7, 4, 2, 3, 1))
    has_runes_before = not reader.read_bit()
    power_count = reader.read_bits(21)
    if power_count > 1:
        raise ValueError("unsupported predicted spell power count")
    cast_source.masks(reader, (1,))
    has_predicted_type = not reader.read_bit()
    has_target_mask = not reader.read_bit()
    caster.masks(reader, (3,))
    target_string_size = reader.read_bits(7) if has_target_string else 0
    reader.read_bits(3)
    caster.masks(reader, (6,))
    reader.read_bit()
    has_visual_chain = reader.read_bit()
    extra = _guid(reader, (7, 6, 1, 2, 0, 5, 3, 4))
    has_delay = not reader.read_bit()
    reader.read_bit()
    rune_cooldowns = reader.read_bits(3)
    caster.masks(reader, (0,))

    miss_codes = []
    for _ in range(miss_count):
        reason = reader.read_bits(4)
        reflected = reader.read_bits(4) if reason == 11 else None
        miss_codes.append((reason, reflected))
    if has_target_mask:
        reader.read_bits(20)
    has_elevation = not reader.read_bit()
    has_runes_after = not reader.read_bit()
    cast_source.masks(reader, (4,))
    reader.read_bit()  # Reserved ammo display ID
    has_destination = reader.read_bit()
    cast_source.masks(reader, (5,))
    hit_count = reader.read_bits(24)
    dest_transport = _guid(reader, (0, 3, 2, 1, 4, 5, 6, 7)) if has_destination else None
    caster.masks(reader, (4,))
    hits = _guids(reader, hit_count, (2, 7, 1, 6, 4, 5, 0, 3))
    cast_source.masks(reader, (3,))

    target.seqs(reader, (5, 2, 1, 6, 0, 3, 4, 7))
    item.seqs(reader, (5, 2, 0, 6, 7, 3, 1, 4))
    cast_source.seqs(reader, (2,))
    for hit in hits:
        hit.seqs(reader, (0, 6, 2, 7, 5, 4, 3, 1))
    extra.seqs(reader, (6, 2, 7, 1, 4, 3, 5, 0))
    if has_delay:
        reader.read_u32()
    timestamp = reader.read_u32()
    for miss in misses:
        miss.seqs(reader, (4, 2, 0, 6, 7, 5, 1, 3))

    if dest_transport is not None:
        reader.skip(8)  # Z, Y
        dest_transport.seqs(reader, (4, 5, 7, 6, 1, 2))
        reader.skip(4)  # X
        dest_transport.seqs(reader, (0, 3))
    cast_source.seqs(reader, (6,))
    caster.seqs(reader, (7,))
    cast_source.seqs(reader, (1,))
    if has_visual_chain:
        reader.skip(8)
    flags = reader.read_u32()
    if source_transport is not None:
        source_transport.seqs(reader, (2,))
        reader.skip(8)  # Y, X
        source_transport.seqs(reader, (6, 5, 1, 7))
        reader.skip(4)  # Z
        source_transport.seqs(reader, (3, 0, 4))

    caster.seqs(reader, (6,))
    if has_predicted_type:
        reader.read_u8()
    cast_source.seqs(reader, (4,))
    caster.seqs(reader, (1,))
    power = {"type": reader.read_u8(), "current": reader.read_i32()} if power_count else None
    if has_runes_after:
        reader.read_u8()
    reader.skip(rune_cooldowns)
    if has_runes_before:
        reader.read_u8()
    cast_source.seqs(reader, (0,))
    if has_destination_byte:
        reader.read_u8()
    sequence = reader.read_u8()
    cast_source.seqs(reader, (5,))
    caster.seqs(reader, (2, 3, 5))
    reader.skip(target_string_size)
    spell = reader.read_u32()
    if has_elevation:
        reader.read_f32()
    caster.seqs(reader, (0, 3, 4))
    cast_source.seqs(reader, (7,))
    if reader.remaining():
        raise ValueError("unexpected spell result trailer")
    return {
        "caster_guid": str(caster.value()), "target_guid": str(target.value()), "spell_id": spell,
        "cast_sequence": sequence, "server_time_ms": timestamp, "flags": flags, "power_after": power,
        "hits": [str(hit.value()) for hit in hits],
        "misses": [{"guid": str(miss.value()), "reason": reason, "reflected_result": reflected}
                   for miss, (reason, reflected) in zip(misses, miss_codes)],
    }


class CastConfirmation:
    def __init__(self):
        self.sequence = 1
        self.pending = None
        self.result = None

    def receive_failure(self, body):
        if self.pending is None or len(body) < 9:
            return
        spell, reason, sequence = struct.unpack_from("<IIB", body)
        if (spell, sequence) == self.pending:
            self.result = {"spell_id": spell, "cast_sequence": sequence,
                           "status": "rejected", "reason": reason}

    def receive_success(self, guid, reader):
        if self.pending is None:
            return
        reply = decode_spell_go(reader)
        if reply["caster_guid"] == str(guid) and (reply["spell_id"], reply["cast_sequence"]) == self.pending:
            self.result = dict(reply, status="executed")

    def run(self, world, spell, target, timeout):
        self.sequence = 2 if self.sequence == 255 else self.sequence + 1
        sequence = self.sequence
        self.pending = (spell, sequence)
        self.result = None
        try:
            world.cast(spell, target, sequence=sequence)
            world.play._wait(lambda: self.result is not None, timeout)
            return self.result or {"spell_id": spell, "cast_sequence": sequence, "status": "timed_out"}
        finally:
            self.pending = None

    def execute(self, world, args):
        timeout = 8.0
        if args and args[-1].startswith("timeout="):
            timeout = float(args[-1].split("=", 1)[1])
            args = args[:-1]
        if not 1 <= len(args) <= 2 or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("usage: cast-confirm SPELL_ID [GUID] [timeout=SECONDS]")
        spell = int(args[0])
        if not 0 < spell <= 0xFFFFFFFF:
            raise ValueError("spell ID is out of range")
        target = world.resolve_target(args[1]) if len(args) == 2 else None
        if len(args) == 2 and target is None:
            raise ValueError("could not resolve target")
        emit_data(world, "cast_result", self.run(world, spell, target, timeout))
