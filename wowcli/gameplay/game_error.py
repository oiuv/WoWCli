"""Decode SMSG_DISPLAY_GAME_ERROR for client build 18414."""

OPCODE = 0x181F

# Player::Satisfy and MapManager::CanPlayerEnter can send a game error
# instead of SMSG_TRANSFER_ABORTED. A game error carries no map ID.
ENTRY_ERRORS = {
    459: "level_required",
    460: "raid_group_required",
    462: "access_requirements_unmet",
}


def decode(reader):
    code = reader.read_u32()
    # With no arguments the server can omit the final, unflushed bits.
    mask = reader.read_u8() if reader.remaining() else 0
    first = reader.read_u32() if mask & 0x80 else None
    second = reader.read_u32() if mask & 0x40 else None
    if reader.remaining():
        raise ValueError("unexpected game error trailer")
    return {"error_code": code, "argument1": first, "argument2": second}
