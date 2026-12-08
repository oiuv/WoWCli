"""Build 18414 packets for the player-controlled run speed."""

import math

from wowcli.packet import PacketGuid


SET_RUN_SPEED = 0x184C
ACK_RUN_SPEED = 0x10F3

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
