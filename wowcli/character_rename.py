"""Complete a realm-required character rename from the selection screen."""

from wowcli import characters
from wowcli.packet import BitWriter, ByteReader, PacketGuid, guid_byte_seq
from wowcli.session import emit_data


CMSG_CHAR_RENAME = 0x0963
SMSG_CHAR_RENAME = 0x0CBF


def validate(query, name):
    if not query or query in ("auto", "0", "first-ready"):
        raise ValueError("--cmd rename requires an explicit --char NAME_OR_GUID")
    if not name:
        raise ValueError("--cmd rename requires --new-name NAME")
    characters.validate_name(name)


def _request(guid, name):
    raw = name.encode("utf-8")
    parts = guid.to_bytes(8, "little")
    writer = BitWriter()
    for i in (6, 3, 0):
        writer.bit(parts[i])
    writer.bits(len(raw), 6)
    for i in (1, 5, 7, 2, 4):
        writer.bit(parts[i])
    return writer.flush() + guid_byte_seq(guid, (1, 6, 5)) + raw + guid_byte_seq(guid, (2, 4, 3, 7, 0))


def _reply(body):
    reader = ByteReader(body)
    code = reader.read_u8()
    length = 0 if reader.read_bit() else reader.read_bits(6)
    guid = None
    if reader.read_bit():
        packed = PacketGuid()
        packed.masks(reader, (6, 3, 4, 2, 0, 1, 7, 5))
        packed.seqs(reader, (5, 0, 4, 2, 1, 3, 6, 7))
        guid = packed.value()
    if reader.remaining() != length:
        raise ValueError("invalid rename reply size")
    name = reader.read_string(length).decode("utf-8") if length else None
    return code, guid, name


def rename(world, query, name):
    validate(query, name)
    if world.char_guid is not None:
        raise ValueError("rename requires character selection")
    target = characters.select(world.char_enum(), query)
    result = {"requested_name": name, "status": "not_sent", "code": None}
    if target is None:
        return dict(result, reason="not_found")
    guid = target["guid"]
    result.update(guid=str(guid), previous_name=target["name"])
    restrictions = characters.entry_restrictions(target)
    if "rename_required" not in restrictions:
        return dict(result, reason="rename_not_required")
    if len(restrictions) > 1:
        return dict(result, reason="unavailable", entry_restrictions=restrictions)
    if name.casefold() == target["name"].casefold():
        return dict(result, reason="same_name")

    world.send_packet(CMSG_CHAR_RENAME, _request(guid, name))
    result["status"] = "unconfirmed"
    body = world.character_reply(SMSG_CHAR_RENAME, 30)
    if body is None:
        return dict(result, reason="no_reply")
    try:
        code, returned_guid, returned_name = _reply(body)
    except (IndexError, ValueError):
        return dict(result, reason="invalid_reply")
    result["code"] = code
    if returned_guid is not None and returned_guid != guid:
        return dict(result, reason="different_character")
    if code:
        # The realm can use CHAR_CREATE_ERROR for several conditions, including a taken name.
        return dict(result, status="rejected", reason=characters.CHAR_CREATE_CODES.get(code, "unknown"))
    if returned_guid is None or not returned_name or returned_name.casefold() != name.casefold():
        return dict(result, reason="unexpected_confirmation")
    result.update(status="renamed", name=returned_name, reason="RESPONSE_SUCCESS", roster="unconfirmed")
    try:
        updated = characters.select(world.char_enum(timeout=8), str(guid))
    except (TimeoutError, ValueError):
        return result
    if updated and updated["name"] == returned_name and "rename_required" not in characters.entry_restrictions(updated):
        result.update(roster="confirmed", character=characters.describe(updated, None))
    return result


def run(world, query, name):
    result = rename(world, query, name)
    emit_data(world, "character_rename_result", result)
    return {"renamed": 0, "not_sent": 1, "rejected": 1, "unconfirmed": 2}[result["status"]]
