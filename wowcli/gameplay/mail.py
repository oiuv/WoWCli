"""Read personal mail and claim attachments from a mailbox on build 18414."""

import struct

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


MAILBOX_TYPE = 19
LIST_REQUEST, LIST_RESULT = 0x077A, 0x1C0B
TAKE_ITEM, RESULT = 0x1371, 0x1A9B
ITEM_TAKEN = 2
COMMANDS = {"mail-list", "mail-take"}


def _decode_attachment(reader, unlocked):
    attachment_id = reader.read_u32()
    modifier_size = reader.read_u32()
    if not 4 <= modifier_size <= 28 or modifier_size % 4 or modifier_size > reader.remaining():
        raise ValueError("invalid mail item modifier data")
    reader.skip(modifier_size)
    durability, suffix = reader.read_u32(), reader.read_u32()
    enchantments = []
    for slot in range(8):
        charges, duration, enchantment = reader.read_u32(), reader.read_u32(), reader.read_u32()
        if enchantment:
            enchantments.append({"slot": slot, "id": enchantment, "charges": charges, "duration": duration})
    property_id, spell_charges = reader.read_i32(), reader.read_i32()
    max_durability, count, slot, entry = reader.read_u32(), reader.read_u32(), reader.read_u8(), reader.read_u32()
    return {"attachment_id": attachment_id, "slot": slot, "entry": entry, "count": count,
            "unlocked": unlocked, "durability": durability, "max_durability": max_durability,
            "random_property_id": property_id, "suffix_factor": suffix,
            "spell_charges": spell_charges, "enchantments": enchantments}


def decode_list(reader):
    total, count = reader.read_u32(), reader.read_bits(18)
    if count > 50 or total < count:
        raise ValueError("invalid mailbox message count")
    headers = []
    for _ in range(count):
        numeric_sender = bool(reader.read_bit())
        subject_length, body_length = reader.read_bits(8), reader.read_bits(13)
        reader.read_bits(2)  # reserved
        attachments = reader.read_bits(17)
        if attachments > 12:
            raise ValueError("invalid mail attachment count")
        guid = PacketGuid()
        if reader.read_bit():
            guid.masks(reader, (2, 6, 7, 0, 5, 3, 1, 4))
        unlocked = [bool(reader.read_bit()) for _ in range(attachments)]
        headers.append((numeric_sender, subject_length, body_length, guid, unlocked))

    messages = []
    for numeric_sender, subject_length, body_length, guid, unlocked in headers:
        attachments = [_decode_attachment(reader, flag) for flag in unlocked]
        body = reader.read_string(body_length).decode("utf-8", errors="replace")
        mail_id = reader.read_u32()
        guid.seqs(reader, (4, 0, 5, 3, 1, 7, 2, 6))
        template, cod = reader.read_u32(), reader.read_u64()
        subject = reader.read_string(subject_length).decode("utf-8", errors="replace")
        stationery, days_left, money, flags = reader.read_u32(), reader.read_f32(), reader.read_u64(), reader.read_u32()
        sender_id = reader.read_u32() if numeric_sender else None
        message_type = reader.read_u8()
        reader.read_u32()  # reserved
        messages.append({
            "mail_id": mail_id, "type": message_type, "subject": subject, "body": body,
            "sender_guid": str(guid.value()) if guid.value() else None, "sender_id": sender_id,
            "template_id": template, "stationery": stationery, "flags": flags,
            "cod_copper": cod, "money_copper": money, "days_left": days_left, "attachments": attachments,
        })
    if reader.remaining():
        raise ValueError("invalid mailbox data trailer")
    return {"total": total, "returned": count, "messages": messages}


def decode_result(reader):
    if reader.remaining() != 24:
        raise ValueError("invalid mail action result size")
    mail_id, inventory_error, error, action, attachment_id, count = (reader.read_u32() for _ in range(6))
    return {"mail_id": mail_id, "inventory_error": inventory_error, "error_code": error,
            "action": action, "attachment_id": attachment_id, "count": count}


def _read(world, encode_guid, box):
    replies = world.npc_services.replies
    replies.pop(LIST_RESULT, None)
    body = encode_guid(box.guid, (6, 3, 7, 5, 4, 1, 2, 0), (7, 1, 6, 5, 4, 2, 3, 0))
    world.send_packet(LIST_REQUEST, body)
    if not world.play._wait(lambda: LIST_RESULT in replies, 5.0):
        raise ValueError("the realm did not return mail from this mailbox")
    result = replies[LIST_RESULT]
    for message in result["messages"]:
        for attachment in message["attachments"]:
            item = world.npc_services.client_record(world, "item", attachment["entry"])
            attachment["name"] = item.get("name")
    return result


def _take(world, encode_guid, box, message, attachment):
    identifier, mail_id = attachment["attachment_id"], message["mail_id"]
    entry, count = attachment["entry"], attachment["count"]
    before = world.play.item_count(entry)
    replies = world.npc_services.replies
    replies.pop(RESULT, None)
    guid = encode_guid(box.guid, (6, 5, 2, 3, 0, 1, 4, 7), (0, 1, 4, 2, 5, 6, 3, 7))
    world.send_packet(TAKE_ITEM, struct.pack("<II", mail_id, identifier) + guid)

    def matching():
        reply = replies.get(RESULT)
        return (reply and reply["mail_id"] == mail_id and reply["action"] == ITEM_TAKEN
                and (reply["attachment_id"] == identifier or reply["error_code"]))

    outcome = {"mail_id": mail_id, "attachment_id": identifier, "entry": entry, "count": count,
               "cod_copper": message["cod_copper"]}
    if not world.play._wait(matching, 5.0):
        return dict(outcome, status="unconfirmed")
    reply = replies[RESULT]
    if reply["error_code"]:
        return dict(outcome, status="rejected", error_code=reply["error_code"], inventory_error=reply["inventory_error"])
    confirmed = reply["count"] == count and world.play._wait(lambda: world.play.item_count(entry) - before == count, 5.0)
    return dict(outcome, status="taken" if confirmed else "unconfirmed")


def execute(world, encode_guid, command, pos, options):
    listing = command == "mail-list"
    if len(pos) != (1 if listing else 3) or set(options) - (set() if listing else {"cod"}):
        raise ValueError(f"usage: {command} MAILBOX_ENTRY" + ("" if listing else " MAIL_ID ATTACHMENT_ID [cod=N]"))
    identifiers = [int(value) for value in pos]
    if any(not 0 < value <= 0xFFFFFFFF for value in identifiers):
        raise ValueError("mailbox, mail and attachment IDs must be positive")
    if world.play.is_dead():
        raise ValueError("the player must be alive")
    entry = identifiers[0]
    template = world.quest_discovery.game_object(world, entry)
    if not template or template.get("type") != MAILBOX_TYPE:
        raise ValueError("the realm has not identified that entry as a mailbox")
    box = world.play.goto_object(command, pos, entry, ("go",), 4.0, 90.0, 15.0)
    if box is None:
        raise ValueError("mailbox is no longer visible")
    result = _read(world, encode_guid, box)
    if not listing:
        mail_id, attachment_id = identifiers[1:]
        message = next((row for row in result["messages"] if row["mail_id"] == mail_id), None)
        attachment = next((row for row in message["attachments"] if row["attachment_id"] == attachment_id), None) if message else None
        if attachment is None:
            raise ValueError("attachment is not present in that message")
        if message["cod_copper"] != int(options.get("cod", 0)):
            raise ValueError(f"confirm the cash-on-delivery payment with cod={message['cod_copper']}")
        result = _take(world, encode_guid, box, message, attachment)

    emit_data(world, command.replace("-", "_"), dict(result, mailbox_entry=entry))
