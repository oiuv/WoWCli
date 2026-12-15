"""Match a 5.4.8 spell request to its actual server result."""

import math
import struct
from contextlib import contextmanager

from wowcli.gameplay.spell_overrides import spell_override
from wowcli.gameplay.spell_results import failure_details, miss_details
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


def decode_spell_start(reader):
    """Decode Spell::SendSpellStart for 18414."""
    if reader.read_bits(24):
        raise ValueError("unexpected miss targets in spell start")
    cast_source = _guid(reader, (5,))
    reader.read_bits(2)
    caster = _guid(reader, (4,))
    cast_source.masks(reader, (2,))
    rune_count = reader.read_bits(3)
    caster.masks(reader, (2, 6))
    if reader.read_bits(25):
        raise ValueError("unexpected miss types in spell start")
    reader.read_bits(13)
    cast_source.masks(reader, (4,))
    if reader.read_bits(24):
        raise ValueError("unexpected hit targets in spell start")
    caster.masks(reader, (7,))
    has_source = reader.read_bit()
    power_count = reader.read_bits(21)
    if power_count > 1:
        raise ValueError("unsupported spell start power count")
    item = _guid(reader, (3, 0, 1, 7, 2, 6, 4, 5))
    has_elevation = not reader.read_bit()
    has_target_string = not reader.read_bit()
    has_ammo_type = not reader.read_bit()
    has_destination = reader.read_bit()
    reader.read_bit()
    cast_source.masks(reader, (3,))
    dest = _guid(reader, (1, 6, 2, 7, 0, 3, 5, 4)) if has_destination else None
    has_ammo_display = not reader.read_bit()
    source = _guid(reader, (4, 3, 5, 1, 7, 0, 6, 2)) if has_source else None
    reader.read_bit()
    cast_source.masks(reader, (6,))
    extra = _guid(reader, (2, 1, 7, 6, 0, 5, 3, 4))
    if not reader.read_bit():
        reader.read_bits(20)  # target mask
    cast_source.masks(reader, (1,))
    has_predicted_heal = not reader.read_bit()
    reader.read_bit()
    has_school_immunities = not reader.read_bit()
    caster.masks(reader, (5,))
    reader.read_bit()
    if reader.read_bits(20):
        raise ValueError("unexpected extra targets in spell start")
    target = _guid(reader, (1, 4, 6, 7, 5, 3, 0, 2))
    cast_source.masks(reader, (0,))
    caster.masks(reader, (3,))
    reader.read_bit()
    target_string_size = reader.read_bits(7) if has_target_string else 0
    has_immunities = not reader.read_bit()
    caster.masks(reader, (1,))
    has_visual_chain = bool(reader.read_bit())
    cast_source.masks(reader, (7,))
    has_predicted_type = not reader.read_bit()
    caster.masks(reader, (0,))

    item.seqs(reader, (1, 7, 6, 0, 4, 2, 3, 5))
    target.seqs(reader, (4, 5, 1, 7, 6, 3, 2, 0))
    cast_time = reader.read_u32()
    extra.seqs(reader, (4, 5, 3, 2, 1, 6, 7, 0))
    if dest is not None:
        dest.seqs(reader, (4, 0, 5, 7, 1, 2, 3))
        reader.skip(8)  # Y, Z
        dest.seqs(reader, (6,))
        reader.skip(4)  # X
    if source is not None:
        source.seqs(reader, (0, 5, 4, 7, 3, 6))
        reader.skip(4)  # X
        source.seqs(reader, (2,))
        reader.skip(4)  # Z
        source.seqs(reader, (1,))
        reader.skip(4)  # Y
    cast_source.seqs(reader, (4,))
    if has_school_immunities:
        reader.skip(4)
    cast_source.seqs(reader, (2,))
    reader.skip(4 * has_immunities + 8 * has_visual_chain + 5 * power_count)
    flags = reader.read_u32()
    cast_source.seqs(reader, (5, 7, 1))
    sequence = reader.read_u8()
    caster.seqs(reader, (7, 0))
    cast_source.seqs(reader, (6, 0))
    caster.seqs(reader, (1,))
    reader.skip(has_ammo_type + 4 * has_predicted_heal)
    caster.seqs(reader, (6, 3))
    spell = reader.read_u32()
    if has_ammo_display:
        reader.skip(4)
    caster.seqs(reader, (4, 5, 2))
    reader.skip(target_string_size + has_predicted_type)
    cast_source.seqs(reader, (3,))
    reader.skip(4 * has_elevation + rune_count)
    if reader.remaining():
        raise ValueError("unexpected spell start trailer")
    return {
        "caster_guid": str(caster.value()), "target_guid": str(target.value()), "spell_id": spell,
        "cast_sequence": sequence, "flags": flags, "cast_time_ms": cast_time,
    }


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

    destination = None
    if dest_transport is not None:
        z, y = reader.read_f32(), reader.read_f32()
        dest_transport.seqs(reader, (4, 5, 7, 6, 1, 2))
        x = reader.read_f32()
        dest_transport.seqs(reader, (0, 3))
        destination = {"xyz": (x, y, z), "transport_guid": str(dest_transport.value())}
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
    after = reader.read_u8() if has_runes_after else None
    progress = [reader.read_u8() for _ in range(rune_cooldowns)]
    before = reader.read_u8() if has_runes_before else None
    cast_source.seqs(reader, (0,))
    if has_destination_byte:
        reader.read_u8()
    sequence = reader.read_u8()
    cast_source.seqs(reader, (5,))
    caster.seqs(reader, (2,))
    cast_source.seqs(reader, (3,))
    caster.seqs(reader, (5,))
    reader.skip(target_string_size)
    spell = reader.read_u32()
    if has_elevation:
        reader.read_f32()
    caster.seqs(reader, (0, 3, 4))
    cast_source.seqs(reader, (7,))
    if reader.remaining():
        raise ValueError("unexpected spell result trailer")
    reply = {
        "caster_guid": str(caster.value()), "cast_source_guid": str(cast_source.value()),
        "target_guid": str(target.value()), "spell_id": spell, "cast_sequence": sequence,
        "server_time_ms": timestamp, "flags": flags, "power_after": power,
        "hits": [str(hit.value()) for hit in hits],
        "misses": [miss_details(miss.value(), reason, reflected)
                   for miss, (reason, reflected) in zip(misses, miss_codes)],
    }
    if destination is not None:
        reply["destination"] = destination
    if has_runes_after or has_runes_before or rune_cooldowns:
        reply["runes"] = {"before_mask": before, "after_mask": after, "readiness": progress}
    return reply


def record_spell_go(world, reply, size):
    """Expose the same decoded observation to scripts, plugins and the event log."""
    if reply is None:
        data = {"status": "undecoded", "spell_id": None}
        spell = "?"
    else:
        data = dict(reply, status="decoded")
        spell = str(reply["spell_id"])
    world.events.append(("spell_go", spell))
    emit_data(world, "spell_go", data, size=size, spell=spell)
    return spell


SPELL_INTERRUPT_LOG = 0x1851


def decode_interrupt_log(reader):
    caster, victim = PacketGuid(), PacketGuid()
    victim.masks(reader, (7, 2, 4, 6))
    caster.masks(reader, (0, 2, 5, 1, 4))
    victim.masks(reader, (0, 3))
    caster.masks(reader, (7, 6))
    victim.masks(reader, (1,))
    caster.masks(reader, (3,))
    victim.masks(reader, (5,))
    victim.seqs(reader, (0,))
    caster.seqs(reader, (2,))
    spell = reader.read_u32()
    caster.seqs(reader, (1,))
    victim.seqs(reader, (2,))
    caster.seqs(reader, (3,))
    interrupted = reader.read_u32()
    victim.seqs(reader, (4,))
    caster.seqs(reader, (4,))
    victim.seqs(reader, (3, 1))
    caster.seqs(reader, (5, 6, 7))
    victim.seqs(reader, (5, 6))
    caster.seqs(reader, (0,))
    victim.seqs(reader, (7,))
    if reader.remaining():
        raise ValueError("unexpected spell interrupt trailer")
    return {"caster_guid": str(caster.value()), "target_guid": str(victim.value()),
            "spell_id": spell, "interrupted_spell_id": interrupted}


def ground_destination(coordinates):
    point = tuple(map(float, coordinates.split(",")))
    if len(point) != 3 or not all(math.isfinite(value) for value in point):
        raise ValueError("expected finite X,Y,Z coordinates")
    return point


class CastConfirmation:
    def __init__(self):
        self.sequence = 1
        self.pending = None
        self.item_guid = None
        self.caster_guid = None
        self.result = None
        self.override = None
        self.pet_only = False

    def _match_spell(self, spell):
        requested, _ = self.pending
        if self.item_guid is not None or requested == spell:
            return {}
        if self.override and self.override["spell_id"] == spell:
            return dict(self.override, requested_spell_id=requested)
        return None

    def receive_failure(self, body, *, pet=False):
        if self.pending is None or self.result is not None or len(body) < 9 or (self.pet_only and not pet):
            return
        spell, reason, sequence = struct.unpack_from("<IIB", body)
        if pet:
            if self.caster_guid is None:
                return
            spell, reason = reason, spell
        details = self._match_spell(spell)
        if sequence == self.pending[1] and details is not None:
            self.result = {"spell_id": spell, "cast_sequence": sequence, **details,
                           "status": "rejected", "reason": reason, **failure_details(reason, body[9:])}

    def receive_success(self, guid, reader):
        if self.pending is not None and self.result is None:
            self.match_success(guid, decode_spell_go(reader))

    def match_success(self, guid, reply):
        if self.pending is None or self.result is not None:
            return
        _, sequence = self.pending
        caster = self.caster_guid if self.caster_guid is not None else guid
        if reply["caster_guid"] != str(caster) or reply["cast_sequence"] != sequence:
            return
        if self.item_guid is not None and reply["cast_source_guid"] != str(self.item_guid):
            return
        details = self._match_spell(reply["spell_id"])
        if details is not None:
            self.result = dict(reply, status="executed", **details)

    @contextmanager
    def expect(self, spell=None, item_guid=None, *, caster_guid=None, pet_only=False):
        self.sequence = 2 if self.sequence == 255 else self.sequence + 1
        self.pending = (spell, self.sequence)
        self.item_guid = item_guid
        self.caster_guid = caster_guid
        self.pet_only = pet_only
        self.result = None
        try:
            yield self.sequence
        finally:
            self.pending = None
            self.item_guid = None
            self.caster_guid = None
            self.override = None
            self.pet_only = False

    def run(self, world, spell, target, timeout, *, destination=None, item_target=None, check_cooldown=False,
            fallback_override=None):
        override = spell_override(world, spell) or fallback_override
        if check_cooldown:
            effective = override["spell_id"] if override else spell
            cooldown = world.play.combat.blocking_cooldown(
                world.char_guid, spell_id=effective, catalog=getattr(world, "client_catalog", None))
            if cooldown is not None:
                ids = dict(override, requested_spell_id=spell) if override else {"spell_id": spell}
                return dict(ids, status="cooldown", cast_sequence=None, cooldown=cooldown)
        with self.expect(spell=spell) as sequence:
            self.override = override
            if item_target is not None:
                world.cast(spell, item_guid=item_target, sequence=sequence)
            elif destination is None:
                world.cast(spell, target, sequence=sequence)
            else:
                world.cast(spell, target, dest=destination, sequence=sequence)
            world.play._wait(lambda: self.result is not None, timeout)
            return self.result or {"spell_id": spell, "cast_sequence": sequence, "status": "timed_out"}

    def execute(self, world, args):
        timeout = 8.0
        if args and args[-1].startswith("timeout="):
            timeout = float(args[-1].split("=", 1)[1])
            args = args[:-1]
        if not 1 <= len(args) <= 2 or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("usage: cast-confirm SPELL_ID [GUID|at=X,Y,Z] [timeout=SECONDS]")
        spell = int(args[0])
        if not 0 < spell <= 0xFFFFFFFF:
            raise ValueError("spell ID is out of range")
        argument = args[1] if len(args) == 2 else None
        target = destination = None
        if argument is not None and argument.startswith("at="):
            destination = ground_destination(argument[3:])
        elif argument is not None:
            target = world.resolve_target(argument)
            if target is None:
                raise ValueError("could not resolve target")
        result = self.run(world, spell, target, timeout, destination=destination, check_cooldown=True)
        emit_data(world, "cast_result", result)
