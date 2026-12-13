"""Build 18414 MovementStartBackward, MovementStartStrafeLeft/Right and MovementStopStrafe."""

START_BACK = 0x09D8
START_LEFT = 0x01F8
START_RIGHT = 0x1058
STOP_STRAFE = 0x0171

START_BACK_FIELDS = (
    "PositionY", "PositionZ", "PositionX", "HasTimestamp", "HasOrientation", "HasGuidByte7", "HasGuidByte2",
    "ForcesCount", "HasFallData", "ZeroBit", "HasGuidByte5", "HasGuidByte3", "HasGuidByte6",
    "HasSplineElevation", "HasGuidByte4", "HasTransportData", "HasGuidByte0", "HasMovementFlags", "HasPitch",
    "HasCounter", "HasMovementFlags2", "ZeroBit", "HasGuidByte1", "ZeroBit", "HasTransportGuidByte1",
    "HasTransportTime2", "HasTransportGuidByte0", "HasTransportGuidByte7", "HasTransportTime3",
    "HasTransportGuidByte3", "HasTransportGuidByte5", "HasTransportGuidByte6", "HasTransportGuidByte2",
    "HasTransportGuidByte4", "MovementFlags2", "MovementFlags", "HasFallDirection", "Forces", "GuidByte1",
    "GuidByte3", "GuidByte5", "GuidByte2", "GuidByte0", "GuidByte4", "GuidByte7", "GuidByte6", "Counter",
    "TransportTime", "TransportGuidByte4", "TransportGuidByte1", "TransportGuidByte5", "TransportGuidByte3",
    "TransportGuidByte6", "TransportSeat", "TransportOrientation", "TransportPositionX", "TransportGuidByte0",
    "TransportPositionY", "TransportTime3", "TransportGuidByte7", "TransportTime2", "TransportPositionZ",
    "TransportGuidByte2", "Orientation", "FallTime", "FallSinAngle", "FallCosAngle", "FallHorizontalSpeed",
    "FallVerticalSpeed", "Pitch", "Timestamp", "SplineElevation",
)

START_LEFT_FIELDS = (
    "PositionY", "PositionZ", "PositionX", "HasGuidByte0", "HasTimestamp", "HasGuidByte3", "HasMovementFlags2",
    "HasPitch", "ZeroBit", "HasGuidByte2", "ZeroBit", "HasTransportData", "HasFallData", "HasGuidByte5",
    "ForcesCount", "ZeroBit", "HasGuidByte4", "HasOrientation", "HasSplineElevation", "HasGuidByte7",
    "HasCounter", "HasGuidByte1", "HasGuidByte6", "HasMovementFlags", "HasTransportGuidByte0",
    "HasTransportGuidByte2", "HasTransportGuidByte1", "HasTransportGuidByte6", "HasTransportGuidByte7",
    "HasTransportGuidByte3", "HasTransportGuidByte5", "HasTransportTime3", "HasTransportTime2",
    "HasTransportGuidByte4", "MovementFlags", "HasFallDirection", "MovementFlags2", "GuidByte0", "GuidByte2",
    "Forces", "GuidByte3", "GuidByte5", "GuidByte1", "GuidByte7", "GuidByte4", "GuidByte6",
    "TransportGuidByte2", "TransportPositionZ", "TransportTime3", "TransportGuidByte6", "TransportGuidByte3",
    "TransportOrientation", "TransportGuidByte5", "TransportTime2", "TransportGuidByte1", "TransportPositionY",
    "TransportGuidByte4", "TransportTime", "TransportSeat", "TransportPositionX", "TransportGuidByte0",
    "TransportGuidByte7", "Pitch", "Timestamp", "FallTime", "FallCosAngle", "FallHorizontalSpeed",
    "FallSinAngle", "FallVerticalSpeed", "Counter", "SplineElevation", "Orientation",
)

START_RIGHT_FIELDS = (
    "PositionY", "PositionX", "PositionZ", "HasGuidByte0", "HasFallData", "ForcesCount", "HasGuidByte7",
    "HasGuidByte6", "HasGuidByte4", "HasMovementFlags", "HasGuidByte5", "HasSplineElevation", "HasGuidByte3",
    "ZeroBit", "HasTransportData", "HasCounter", "HasGuidByte1", "ZeroBit", "HasGuidByte2", "HasPitch",
    "HasMovementFlags2", "HasOrientation", "ZeroBit", "HasTimestamp", "HasFallDirection",
    "HasTransportGuidByte1", "HasTransportGuidByte6", "HasTransportGuidByte3", "HasTransportGuidByte5",
    "HasTransportGuidByte2", "HasTransportGuidByte0", "HasTransportGuidByte4", "HasTransportTime3",
    "HasTransportGuidByte7", "HasTransportTime2", "MovementFlags", "MovementFlags2", "GuidByte6", "GuidByte7",
    "GuidByte0", "GuidByte4", "GuidByte1", "Forces", "GuidByte2", "GuidByte3", "GuidByte5", "Pitch",
    "TransportGuidByte1", "TransportSeat", "TransportGuidByte3", "TransportTime2", "TransportGuidByte7",
    "TransportTime3", "TransportGuidByte5", "TransportGuidByte6", "TransportGuidByte2", "TransportGuidByte0",
    "TransportTime", "TransportOrientation", "TransportPositionY", "TransportPositionZ", "TransportGuidByte4",
    "TransportPositionX", "Timestamp", "FallVerticalSpeed", "FallCosAngle", "FallHorizontalSpeed",
    "FallSinAngle", "FallTime", "Orientation", "Counter", "SplineElevation",
)

STOP_STRAFE_FIELDS = (
    "PositionZ", "PositionX", "PositionY", "HasFallData", "HasOrientation", "HasSplineElevation",
    "HasTimestamp", "HasMovementFlags", "HasCounter", "HasGuidByte6", "HasTransportData", "ZeroBit",
    "HasMovementFlags2", "HasGuidByte4", "HasPitch", "HasGuidByte5", "HasGuidByte3", "HasGuidByte2",
    "ForcesCount", "ZeroBit", "HasGuidByte7", "HasGuidByte0", "ZeroBit", "HasGuidByte1",
    "HasTransportGuidByte7", "HasTransportTime3", "HasTransportGuidByte3", "HasTransportGuidByte1",
    "HasTransportGuidByte6", "HasTransportTime2", "HasTransportGuidByte2", "HasTransportGuidByte5",
    "HasTransportGuidByte4", "HasTransportGuidByte0", "MovementFlags2", "HasFallDirection", "MovementFlags",
    "GuidByte5", "GuidByte3", "Forces", "GuidByte2", "GuidByte0", "GuidByte1", "GuidByte6", "GuidByte4",
    "GuidByte7", "TransportGuidByte0", "TransportTime3", "TransportGuidByte1", "TransportGuidByte6",
    "TransportTime", "TransportPositionY", "TransportPositionZ", "TransportGuidByte4", "TransportTime2",
    "TransportGuidByte3", "TransportSeat", "TransportPositionX", "TransportGuidByte2", "TransportGuidByte7",
    "TransportGuidByte5", "TransportOrientation", "Orientation", "SplineElevation", "Timestamp",
    "FallCosAngle", "FallSinAngle", "FallHorizontalSpeed", "FallTime", "FallVerticalSpeed", "Pitch", "Counter",
)

# Opcode, MovementStructures.cpp layout, UnitDefines.h movement flag.
STARTS = {
    "back": (START_BACK, START_BACK_FIELDS, 0x02),
    "left": (START_LEFT, START_LEFT_FIELDS, 0x04),
    "right": (START_RIGHT, START_RIGHT_FIELDS, 0x08),
}
