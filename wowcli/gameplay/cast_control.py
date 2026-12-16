"""Track and interrupt the current player's spell in a build 18414 session."""

import struct
import time
from dataclasses import dataclass
from typing import Optional

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


CANCEL_CAST = 0x18C0
SPELL_FAILURE = 0x04AF
SPELL_DELAYED = 0x087A
CHANNEL_START = 0x10F9
CHANNEL_UPDATE = 0x11D9
RESUME_CAST_BAR = 0x01D2
CHANNEL_OBJECT_FIELD = 0x01A  # UNIT_FIELD_CHANNEL_OBJECT
CHANNEL_SPELL_FIELD = 0x01C   # UNIT_FIELD_CHANNEL_SPELL
REPLIES = {SPELL_FAILURE, SPELL_DELAYED, CHANNEL_START, CHANNEL_UPDATE, RESUME_CAST_BAR}


def encode_request(spell_id, sequence):
    # The first two bits indicate absent cast sequence and absent spell ID.
    if sequence is None:
        return struct.pack("<BI", 0x80, spell_id)
    return struct.pack("<BIB", 0, spell_id, sequence)


def _finish_decode(reader, guid, *values):
    if reader.remaining():
        raise ValueError("unexpected spell activity trailer")
    return (guid.value(), *values)


def decode_resume(reader):
    """Read Unit::SendResumeCastBar for a caster entering view mid-spell."""
    caster, target = PacketGuid(), PacketGuid()
    caster.masks(reader, (3,))
    target.masks(reader, (5, 6))
    caster.masks(reader, (0,))
    target.masks(reader, (2,))
    caster.masks(reader, (1, 4, 5))
    target.masks(reader, (0,))
    extended = reader.read_bit()
    caster.masks(reader, (7, 6))
    target.masks(reader, (4, 3, 1))
    caster.masks(reader, (2,))
    target.masks(reader, (7,))
    if extended:
        reader.skip(8)
    caster.seqs(reader, (6,))
    target.seqs(reader, (5, 7, 4))
    spell = reader.read_u32()
    target.seqs(reader, (0,))
    caster.seqs(reader, (0, 1))
    remaining = reader.read_u32()
    caster.seqs(reader, (2,))
    target.seqs(reader, (2,))
    caster.seqs(reader, (7,))
    target.seqs(reader, (6,))
    caster.seqs(reader, (4,))
    duration = reader.read_u32()
    caster.seqs(reader, (3, 5))
    target.seqs(reader, (3, 1))
    return _finish_decode(reader, caster, target.value(), spell, remaining, duration)


def decode_failure(reader):
    guid = PacketGuid()
    guid.masks(reader, (7, 3, 6, 2, 1, 5, 0, 4))
    guid.seqs(reader, (2, 6, 7, 0, 3, 1))
    reader.read_u8()  # The interrupt broadcast normally has result zero.
    spell_id = reader.read_u32()
    sequence = reader.read_u8()
    guid.seqs(reader, (4, 5))
    return _finish_decode(reader, guid, spell_id, sequence)


def decode_delay(reader):
    guid = PacketGuid()
    guid.masks(reader, (6, 7, 2, 0, 4, 3, 1, 5))
    guid.seqs(reader, (2, 6, 1, 7, 0, 5, 3))
    delay_ms = reader.read_u32()
    guid.seqs(reader, (4,))
    return _finish_decode(reader, guid, delay_ms)


def decode_channel_start(reader):
    guid = PacketGuid()
    guid.masks(reader, (7, 5, 4, 1))
    if reader.read_bit():
        raise ValueError("unexpected channel heal prediction")
    guid.masks(reader, (3, 2, 0, 6))
    if reader.read_bit():
        reader.skip(8)  # School and mechanic immunity masks.
    guid.seqs(reader, (6, 7, 3, 1, 0))
    duration = reader.read_u32()
    guid.seqs(reader, (5, 4, 2))
    return _finish_decode(reader, guid, reader.read_u32(), duration)


def decode_channel_update(reader):
    guid = PacketGuid()
    guid.masks(reader, (0, 3, 4, 1, 5, 2, 6, 7))
    guid.seqs(reader, (4, 7, 1, 2, 6, 5))
    remaining = reader.read_u32()
    guid.seqs(reader, (0, 3))
    return _finish_decode(reader, guid, remaining)


@dataclass
class SpellActivity:
    kind: str
    spell_id: int
    sequence: Optional[int]
    duration_ms: int
    ends_at: float
    outcome: Optional[str] = None
    target_guid: Optional[str] = None
    resumed: bool = False
    pushback_ms: int = 0

    def remaining_ms(self):
        return max(0, round((self.ends_at - time.monotonic()) * 1000))

    def matches(self, spell_id, sequence):
        return self.spell_id == spell_id and self.sequence in (None, sequence)

    def fields(self):
        result = {"kind": self.kind, "spell_id": self.spell_id,
                  "cast_sequence": self.sequence, "duration_ms": self.duration_ms,
                  "remaining_ms": self.remaining_ms()}
        if self.kind == "cast":
            result["pushback_ms"] = self.pushback_ms
        return result


class CastControl:
    def __init__(self):
        self.active = None
        self.stopping = None
        self.ended_channel = None
        self.units = {}

    def is_casting(self):
        return self.active is not None and self.active.kind == "cast"

    def _finish(self, outcome):
        if self.active is not None:
            self.active.outcome = outcome
            self.active = None

    def reset(self):
        self._finish("context_changed")
        self.ended_channel = None
        self.units.clear()

    def _start(self, kind, spell_id, sequence, duration, other=None, target=None):
        activity = SpellActivity(kind, spell_id, sequence, duration,
                                 time.monotonic() + duration / 1000, target_guid=target)
        if other is None:
            self._finish("superseded")
            self.ended_channel = None
            self.active = activity
        else:
            self.units[other] = activity

    def observe_start(self, cast, other=None):
        if cast["cast_time_ms"] > 0 and not cast["flags"] & 1:  # CAST_FLAG_PENDING
            self._start("cast", cast["spell_id"], cast["cast_sequence"], cast["cast_time_ms"],
                        other, cast.get("target_guid"))

    def observe_success(self, player_guid, cast):
        if self.units:
            guid = int(cast["caster_guid"])
            unit = self.units.get(guid)
            if unit and unit.kind == "cast" and unit.matches(cast["spell_id"], cast["cast_sequence"]):
                del self.units[guid]
        if (self.is_casting() and cast["caster_guid"] == str(player_guid)
                and self.active.matches(cast["spell_id"], cast["cast_sequence"])):
            cast["cast_time_ms"] = self.active.duration_ms
            cast["pushback_ms"] = self.active.pushback_ms
            self._finish("completed")
            return True
        return False

    def receive(self, world, opcode, reader, *, channel_field=None):
        own = world.char_guid
        if opcode == RESUME_CAST_BAR:
            guid, target, spell_id, remaining, duration = decode_resume(reader)
            unit = world.play.objs.get(guid)
            if not unit or guid == own or not spell_id or not remaining:
                return
            # The resume message has no cast sequence or channel bit. The
            # unit's public channel field arrives in the initial object update.
            channel = channel_field is not None and unit.u32(channel_field) == spell_id
            self.units[guid] = SpellActivity(
                "channel" if channel else "cast", spell_id, None, duration,
                time.monotonic() + remaining / 1000,
                target_guid=str(target) if target else None, resumed=True)
        elif opcode == CHANNEL_START:
            guid, spell_id, duration = decode_channel_start(reader)
            if guid == own and duration:
                # SpellGo precedes ChannelStart for a confirmed local request.
                casts = getattr(world, "casts", None)
                result = casts.result if casts is not None and casts.pending else None
                sequence = (result["cast_sequence"] if result and result["status"] == "executed"
                            and result["spell_id"] == spell_id else None)
                self._start("channel", spell_id, sequence, duration)
                emit_data(world, "channel_start", self.active.fields())
            elif duration and guid in world.play.objs:
                self._start("channel", spell_id, None, duration, guid)
        elif opcode == CHANNEL_UPDATE:
            guid, remaining = decode_channel_update(reader)
            active = self.active if guid == own else self.units.get(guid)
            if active is not None and active.kind == "channel":
                if remaining:
                    active.ends_at = time.monotonic() + remaining / 1000
                elif guid == own:
                    self.ended_channel = active
                    self._finish("ended")
                    emit_data(world, "channel_end", {"spell_id": active.spell_id})
                else:
                    del self.units[guid]
        elif opcode == SPELL_DELAYED and (self.is_casting() or self.units):
            guid, delay = decode_delay(reader)
            active = self.active if guid == own else self.units.get(guid)
            if active and active.kind == "cast":
                active.ends_at += delay / 1000
                active.pushback_ms += delay
        elif opcode == SPELL_FAILURE and (self.is_casting() or self.stopping is not None
                                          or self.ended_channel is not None or self.units):
            guid, spell_id, sequence = decode_failure(reader)
            if guid != own:
                other = self.units.get(guid)
                if other and other.matches(spell_id, sequence):
                    del self.units[guid]
                return
            if self.is_casting() and self.active.matches(spell_id, sequence):
                self._finish("interrupted")
            channel = self.ended_channel
            if (channel is not None and channel.outcome == "ended"
                    and (channel.sequence is not None or channel is self.stopping)
                    and channel.matches(spell_id, sequence)):
                channel.outcome = "interrupted"

    def execute(self, world, verb, args):
        active = self.active
        if verb == "cast-state":
            if args:
                raise ValueError("usage: cast-state")
            view = {}
            status = "idle"
            if active is not None:
                view = active.fields()
                status = "casting" if active.kind == "cast" else "channeling"
                if not view["remaining_ms"]:
                    status = "awaiting_update"
            emit_data(world, "cast_state", dict(view, status=status))
            return

        if len(args) > 1:
            raise ValueError("usage: cast-stop [SPELL_ID]")
        requested = int(args[0]) if args else None
        if requested is not None and not 1 <= requested <= 0xFFFFFFFF:
            raise ValueError("spell ID is out of range")
        emit_data(world, "cast_stop_result", self.cancel(world, requested))

    def cancel(self, world, requested=None, *, timeout=2.0):
        active = self.active
        details = active.fields() if active is not None else {}
        if details:
            details["remaining_before_ms"] = details.pop("remaining_ms")
        sent = False
        if active is None:
            status = "idle"
        elif requested is not None and active.spell_id != requested:
            status = "different_spell"
        elif not details["remaining_before_ms"]:
            status = "awaiting_update"
        else:
            self.stopping = active
            try:
                world.send_packet(CANCEL_CAST, encode_request(active.spell_id, active.sequence))
                sent = True
                world.play._wait(lambda: active.outcome not in (None, "ended"), timeout)
                status = active.outcome or "unconfirmed"
            finally:
                self.stopping = None
        return dict(details, status=status, requested_spell_id=requested, request_sent=sent)
