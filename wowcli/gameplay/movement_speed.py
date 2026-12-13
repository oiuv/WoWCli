"""Build 18414 packets for the player-controlled movement speeds."""

import math

from wowcli.packet import PacketGuid


SET_WALK_SPEED = 0x0469
ACK_WALK_SPEED = 0x00DB
SET_RUN_SPEED = 0x184C
ACK_RUN_SPEED = 0x10F3
SET_RUN_BACK_SPEED = 0x0A83
ACK_RUN_BACK_SPEED = 0x0158
DEFAULT_RUN_BACK_SPEED = 4.5
SET_SWIM_SPEED = 0x0817
ACK_SWIM_SPEED = 0x1853
DEFAULT_SWIM_SPEED = 4.722222

# MovementStructures.cpp: MovementForceWalkSpeedChangeAck.
WALK_SPEED_ACK_FIELDS = (
    "Count", "ExtraElement", "PositionX", "PositionY", "PositionZ", "ZeroBit", "HasGuidByte0",
    "HasCounter", "HasOrientation", "HasSplineElevation", "HasPitch", "HasMovementFlags", "HasGuidByte3",
    "ForcesCount", "HasFallData", "HasMovementFlags2", "HasTimestamp", "HasGuidByte2", "HasGuidByte1",
    "HasGuidByte7", "HasGuidByte4", "ZeroBit", "ZeroBit", "HasTransportData", "HasGuidByte5",
    "HasGuidByte6", "MovementFlags2", "HasTransportGuidByte7", "HasTransportGuidByte3",
    "HasTransportTime3", "HasTransportGuidByte5", "HasTransportTime2", "HasTransportGuidByte2",
    "HasTransportGuidByte0", "HasTransportGuidByte4", "HasTransportGuidByte1", "HasTransportGuidByte6",
    "MovementFlags", "HasFallDirection", "GuidByte1", "GuidByte0", "GuidByte7", "GuidByte5", "GuidByte3",
    "GuidByte4", "Forces", "GuidByte2", "GuidByte6", "SplineElevation", "TransportGuidByte5",
    "TransportPositionX", "TransportGuidByte3", "TransportOrientation", "TransportSeat",
    "TransportPositionZ", "TransportGuidByte1", "TransportTime", "TransportGuidByte7",
    "TransportGuidByte2", "TransportGuidByte6", "TransportPositionY", "TransportGuidByte0",
    "TransportGuidByte4", "TransportTime2", "TransportTime3", "Timestamp", "FallHorizontalSpeed",
    "FallSinAngle", "FallCosAngle", "FallTime", "FallVerticalSpeed", "Orientation", "Counter", "Pitch",
)

# MovementStructures.cpp: MovementForceRunSpeedChangeAck. The optional
# transport and fall fields retain their positions in the shared encoder.
RUN_SPEED_ACK_FIELDS = (
    "Count", "PositionY", "PositionZ", "PositionX", "ExtraElement",
    "HasMovementFlags2", "HasCounter", "HasGuidByte6", "HasTimestamp",
    "HasFallData", "HasGuidByte5", "HasOrientation", "ZeroBit", "HasGuidByte3",
    "HasGuidByte2", "HasGuidByte1", "ZeroBit", "HasGuidByte4", "HasTransportData",
    "HasGuidByte7", "HasGuidByte0", "ForcesCount", "HasMovementFlags", "HasPitch",
    "HasSplineElevation", "ZeroBit", "HasTransportTime3", "HasTransportGuidByte1",
    "HasTransportGuidByte7", "HasTransportTime2", "HasTransportGuidByte0",
    "HasTransportGuidByte6", "HasTransportGuidByte4", "HasTransportGuidByte3",
    "HasTransportGuidByte2", "HasTransportGuidByte5", "HasFallDirection",
    "MovementFlags", "MovementFlags2", "GuidByte0", "GuidByte4", "GuidByte2",
    "GuidByte6", "GuidByte1", "GuidByte3", "GuidByte7", "GuidByte5", "Forces",
    "Counter", "SplineElevation", "TransportGuidByte2", "TransportSeat",
    "TransportTime3", "TransportGuidByte1", "TransportGuidByte6", "TransportGuidByte3",
    "TransportPositionZ", "TransportPositionX", "TransportGuidByte7",
    "TransportOrientation", "TransportGuidByte0", "TransportPositionY",
    "TransportTime2", "TransportGuidByte5", "TransportTime", "TransportGuidByte4",
    "FallSinAngle", "FallCosAngle", "FallHorizontalSpeed", "FallVerticalSpeed",
    "FallTime", "Orientation", "Timestamp", "Pitch",
)


# MovementStructures.cpp: MovementForceRunBackSpeedChangeAck.
RUN_BACK_SPEED_ACK_FIELDS = (
    "ExtraElement", "Count", "PositionY", "PositionX", "PositionZ", "ZeroBit", "HasGuidByte7", "ZeroBit",
    "HasGuidByte1", "ForcesCount", "HasSplineElevation", "HasMovementFlags", "HasMovementFlags2",
    "HasGuidByte3", "HasGuidByte6", "HasGuidByte5", "HasGuidByte4", "ZeroBit", "HasOrientation", "HasFallData",
    "HasPitch", "HasCounter", "HasTimestamp", "HasTransportData", "HasGuidByte2", "HasGuidByte0",
    "HasTransportTime2", "HasTransportGuidByte5", "HasTransportGuidByte2", "HasTransportGuidByte1",
    "HasTransportGuidByte3", "HasTransportGuidByte4", "HasTransportGuidByte0", "HasTransportGuidByte6",
    "HasTransportGuidByte7", "HasTransportTime3", "MovementFlags", "MovementFlags2", "HasFallDirection",
    "GuidByte4", "Forces", "GuidByte2", "GuidByte0", "GuidByte7", "GuidByte5", "GuidByte1", "GuidByte3",
    "GuidByte6", "TransportTime2", "TransportPositionZ", "TransportGuidByte3", "TransportGuidByte6",
    "TransportGuidByte2", "TransportSeat", "TransportGuidByte7", "TransportTime", "TransportOrientation",
    "TransportGuidByte0", "TransportPositionX", "TransportGuidByte5", "TransportGuidByte4",
    "TransportPositionY", "TransportGuidByte1", "TransportTime3", "FallCosAngle", "FallSinAngle",
    "FallHorizontalSpeed", "FallVerticalSpeed", "FallTime", "Pitch", "SplineElevation", "Counter",
    "Orientation", "Timestamp",
)


# MovementStructures.cpp: MovementForceSwimSpeedChangeAck.
SWIM_SPEED_ACK_FIELDS = (
    "ExtraElement", "PositionY", "Count", "PositionZ", "PositionX", "HasGuidByte4", "ZeroBit",
    "HasSplineElevation", "HasGuidByte2", "HasMovementFlags2", "HasGuidByte5", "HasGuidByte3",
    "HasMovementFlags", "HasGuidByte0", "HasPitch", "HasCounter", "HasOrientation", "ZeroBit",
    "HasGuidByte1", "HasFallData", "ForcesCount", "HasTimestamp", "HasGuidByte7", "HasGuidByte6",
    "HasTransportData", "ZeroBit", "MovementFlags2", "HasFallDirection", "HasTransportGuidByte4",
    "HasTransportGuidByte2", "HasTransportGuidByte7", "HasTransportTime3", "HasTransportGuidByte1",
    "HasTransportGuidByte6", "HasTransportGuidByte3", "HasTransportGuidByte0", "HasTransportTime2",
    "HasTransportGuidByte5", "MovementFlags", "GuidByte0", "GuidByte4", "GuidByte5", "GuidByte6",
    "Forces", "GuidByte1", "GuidByte3", "GuidByte7", "GuidByte2", "TransportGuidByte7", "TransportTime2",
    "TransportSeat", "TransportTime3", "TransportGuidByte4", "TransportPositionY", "TransportPositionZ",
    "TransportGuidByte0", "TransportGuidByte6", "TransportGuidByte3", "TransportGuidByte2",
    "TransportOrientation", "TransportTime", "TransportGuidByte5", "TransportGuidByte1",
    "TransportPositionX", "FallHorizontalSpeed", "FallSinAngle", "FallCosAngle", "FallVerticalSpeed",
    "FallTime", "Timestamp", "SplineElevation", "Counter", "Pitch", "Orientation",
)


# MovementStructures.cpp: MovementSetRunMode and MovementSetWalkMode, build 18414.
WALKING = 0x100
DEFAULT_WALK_SPEED = 2.5
SET_RUN_MODE = 0x0979
RUN_MODE_FIELDS = (
    "PositionZ", "PositionY", "PositionX", "HasPitch", "HasSplineElevation", "ForcesCount", "HasOrientation",
    "HasGuidByte1", "HasGuidByte4", "HasGuidByte0", "HasGuidByte3", "HasCounter", "HasGuidByte6",
    "HasTimestamp", "HasGuidByte2", "HasGuidByte5", "HasMovementFlags2", "HasFallData", "HasGuidByte7",
    "ZeroBit", "ZeroBit", "ZeroBit", "HasMovementFlags", "HasTransportData", "HasTransportGuidByte7",
    "HasTransportGuidByte4", "HasTransportGuidByte5", "HasTransportTime3", "HasTransportGuidByte3",
    "HasTransportTime2", "HasTransportGuidByte6", "HasTransportGuidByte1", "HasTransportGuidByte2",
    "HasTransportGuidByte0", "HasFallDirection", "MovementFlags", "MovementFlags2", "GuidByte5", "GuidByte6",
    "GuidByte3", "GuidByte7", "GuidByte1", "GuidByte0", "Forces", "GuidByte4", "GuidByte2",
    "TransportPositionZ", "TransportGuidByte3", "TransportTime3", "TransportGuidByte0", "TransportGuidByte1",
    "TransportGuidByte7", "TransportOrientation", "TransportSeat", "TransportPositionX", "TransportTime",
    "TransportTime2", "TransportGuidByte4", "TransportGuidByte6", "TransportGuidByte2", "TransportGuidByte5",
    "TransportPositionY", "FallCosAngle", "FallHorizontalSpeed", "FallSinAngle", "FallTime",
    "FallVerticalSpeed", "Pitch", "Orientation", "SplineElevation", "Timestamp", "Counter",
)

SET_WALK_MODE = 0x08D1
WALK_MODE_FIELDS = (
    "PositionY", "PositionX", "PositionZ", "HasSplineElevation", "ZeroBit", "ForcesCount", "HasMovementFlags",
    "HasGuidByte2", "HasGuidByte4", "HasGuidByte5", "HasGuidByte1", "HasGuidByte0", "HasFallData",
    "HasMovementFlags2", "HasPitch", "HasTimestamp", "ZeroBit", "HasGuidByte7", "HasGuidByte3", "HasCounter",
    "HasGuidByte6", "ZeroBit", "HasOrientation", "HasTransportData", "HasTransportGuidByte6",
    "HasTransportGuidByte0", "HasTransportTime3", "HasTransportGuidByte4", "HasTransportGuidByte5",
    "HasTransportGuidByte1", "HasTransportGuidByte7", "HasTransportGuidByte3", "HasTransportTime2",
    "HasTransportGuidByte2", "MovementFlags2", "MovementFlags", "HasFallDirection", "GuidByte4", "GuidByte3",
    "GuidByte7", "GuidByte2", "GuidByte1", "GuidByte0", "GuidByte6", "Forces", "GuidByte5",
    "TransportPositionX", "TransportGuidByte6", "TransportPositionZ", "TransportGuidByte0",
    "TransportGuidByte1", "TransportGuidByte4", "TransportSeat", "TransportGuidByte7", "TransportPositionY",
    "TransportGuidByte5", "TransportTime", "TransportGuidByte2", "TransportOrientation", "TransportGuidByte3",
    "TransportTime2", "TransportTime3", "FallHorizontalSpeed", "FallCosAngle", "FallSinAngle",
    "FallVerticalSpeed", "FallTime", "Orientation", "Pitch", "Timestamp", "SplineElevation", "Counter",
)


def set_walk_mode(world, encode, walking):
    opcode, fields = (SET_WALK_MODE, WALK_MODE_FIELDS) if walking else (SET_RUN_MODE, RUN_MODE_FIELDS)
    world.send_packet(opcode, encode(fields, world.char_guid, *world.pos, world.orientation,
                                     movement_flags=WALKING if walking else 0, timestamp_ms=world._move_ts()))


def decode_run_speed(reader):
    """Read MovementStructures.cpp's MoveSetRunSpeed sequence."""
    guid = PacketGuid()
    guid.masks(reader, (1, 7, 4, 2, 5, 3, 6, 0))
    guid.seqs(reader, (1,))
    counter = reader.read_u32()
    guid.seqs(reader, (7, 3, 0))
    speed = reader.read_f32()
    guid.seqs(reader, (2, 4, 6, 5))
    if reader.remaining() or not math.isfinite(speed) or speed < 0:
        raise ValueError("invalid run speed update")
    return guid.value(), counter, speed


def decode_run_back_speed(reader):
    """Read MovementStructures.cpp's MoveSetRunBackSpeed sequence."""
    guid = PacketGuid()
    guid.masks(reader, (7, 1, 0, 2, 4, 3, 6, 5))
    counter = reader.read_u32()
    guid.seqs(reader, (0, 3, 7, 5, 2, 4, 1))
    speed = reader.read_f32()
    guid.seqs(reader, (6,))
    if reader.remaining() or not math.isfinite(speed) or speed < 0:
        raise ValueError("invalid backward speed update")
    return guid.value(), counter, speed


def decode_swim_speed(reader):
    """Read MovementStructures.cpp's MoveSetSwimSpeed sequence."""
    guid = PacketGuid()
    guid.masks(reader, (5, 0, 6, 3, 7, 2, 4, 1))
    counter = reader.read_u32()
    guid.seqs(reader, (1, 3))
    speed = reader.read_f32()
    guid.seqs(reader, (6, 7, 0, 5, 2, 4))
    if reader.remaining() or not math.isfinite(speed) or speed < 0:
        raise ValueError("invalid swim speed update")
    return guid.value(), counter, speed


def decode_walk_speed(reader):
    """Read MovementStructures.cpp's MoveSetWalkSpeed sequence."""
    guid = PacketGuid()
    guid.masks(reader, (6, 7, 3, 1, 2, 0, 4, 5))
    guid.seqs(reader, (5, 6))
    counter = reader.read_u32()
    guid.seqs(reader, (4,))
    speed = reader.read_f32()
    guid.seqs(reader, (2, 3, 0, 1, 7))
    if reader.remaining() or not math.isfinite(speed) or speed < 0:
        raise ValueError("invalid walk speed update")
    return guid.value(), counter, speed


# Keep the matching acknowledgement with each incoming packet layout.
UPDATES = {
    SET_WALK_SPEED: ("walk", ACK_WALK_SPEED, WALK_SPEED_ACK_FIELDS, decode_walk_speed),
    SET_RUN_SPEED: ("run", ACK_RUN_SPEED, RUN_SPEED_ACK_FIELDS, decode_run_speed),
    SET_RUN_BACK_SPEED: ("runback", ACK_RUN_BACK_SPEED, RUN_BACK_SPEED_ACK_FIELDS, decode_run_back_speed),
    SET_SWIM_SPEED: ("swim", ACK_SWIM_SPEED, SWIM_SPEED_ACK_FIELDS, decode_swim_speed),
}
