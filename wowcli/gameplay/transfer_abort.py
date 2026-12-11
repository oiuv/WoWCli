"""5.4.8 server transfer-abort results."""


OPCODE = 0x0C8F
REASONS = {
    0x00: "instance_not_found",
    0x04: "too_many_instances",
    0x05: "error",
    0x06: "encounter_already_completed",
    0x0A: "instance_not_found",
    0x0C: "instance_not_found",
    0x0D: "map_not_allowed",
    0x0E: "unique_message",
    0x0F: "raid_group_required",
    0x11: "cross_realm_unavailable",
    0x12: "instance_not_found",
    0x13: "difficulty_not_found",
    0x14: "difficulty_not_available",
    0x16: "locked_to_other_instance",
    0x17: "instance_full",
    0x18: "too_many_realm_instances",
    0x19: "expansion_required",
    0x1C: "difficulty_change_requires_instance",
    0x1D: "encounter_in_progress",
    0x1F: "same_realm_required",
}


def decode(reader):
    has_argument = not reader.read_bit()
    code = reader.read_bits(5)
    argument = reader.read_u8() if has_argument else None
    map_id = reader.read_u32()
    if reader.remaining():
        raise ValueError("unexpected transfer-abort trailer")
    return {"map_id": map_id, "reason_code": code, "reason": REASONS.get(code, "unknown"),
            "argument": argument}
