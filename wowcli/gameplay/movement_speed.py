"""Build 18414 packets for the player-controlled movement speeds."""

import math

from wowcli.packet import PacketGuid


SET_RUN_SPEED = 0x184C
ACK_RUN_SPEED = 0x10F3
SET_SWIM_SPEED = 0x0817
ACK_SWIM_SPEED = 0x1853
DEFAULT_SWIM_SPEED = 4.722222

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
