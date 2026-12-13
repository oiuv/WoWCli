"""Read personal mail and claim attachments from a mailbox on build 18414."""

import struct

from wowcli.gameplay.reading import LETTER_ENTRY
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


MAILBOX_TYPE = 19
NPC_MAILBOX = 0x04000000
PLAYER_MAIL, BLACK_MARKET_MAIL = 0, 6
GM_STATIONERY = 61
RETURN_MAIL, RETURNED = 0x1FA8, 3
DELETE_MAIL, DELETED = 0x14E2, 4
RETURNED_FLAGS, COD_PAYMENT_FLAG = 0x02 | 0x200, 0x08
UNREAD_REQUEST, UNREAD_RESULT, ARRIVAL, MARK_READ = 0x077B, 0x089B, 0x182B, 0x0241
COPY, MADE_PERMANENT = 0x1270, 5
READ_FLAG, COPIED_FLAG = 0x01, 0x04
LIST_REQUEST, LIST_RESULT = 0x077A, 0x1C0B
TAKE_ITEM, TAKE_MONEY, RESULT = 0x1371, 0x06FA, 0x1A9B
MONEY_TAKEN, ITEM_TAKEN = 1, 2
MAX_COD_COPPER = 2_147_483_647
CONFIRM_COMMANDS = {"mail-return", "mail-copy", "mail-delete"}
COMMANDS = CONFIRM_COMMANDS | {"mail-unread", "mail-mark-read", "mail-list", "mail-take", "mail-money"}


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


def decode_black_market_subject(subject):
    fields = subject.split(":")
    if len(fields) != 5 or not all(value.isdecimal() for value in fields):
        return None
    entry, unused, response, auction_id, count = map(int, fields)
    if unused or response not in (0, 1):
        return None
    return {"auction_id": auction_id, "entry": entry, "count": count,
            "status": "won" if response else "outbid"}


def decode_unread(reader):
    count = reader.read_bits(20)
    if count > 3:
        raise ValueError("invalid unread mail preview count")
    headers = []
    for _ in range(count):
        sender = PacketGuid()
        sender.masks(reader, (3,))
        virtual = reader.read_bit()
        sender.masks(reader, (2,))
        native = reader.read_bit()
        sender.masks(reader, (6, 1, 4, 0, 5, 7))
        headers.append((sender, native, virtual))
    rows = []
    for sender, native, virtual in headers:
        sender_id = reader.read_u32()
        sender.seqs(reader, (5, 4, 6, 1))
        kind = reader.read_u8()
        sender.seqs(reader, (0,))
        offset = reader.read_f32()
        if native:
            reader.read_u32()
        stationery = reader.read_u32()
        sender.seqs(reader, (3, 2))
        if virtual:
            reader.read_u32()
        sender.seqs(reader, (7,))
        rows.append({"type": kind, "sender_guid": str(sender.value()) if sender.value() else None,
                     "sender_id": sender_id or None, "stationery": stationery, "delivery_offset_seconds": offset})
    indicator = reader.read_f32()
    if reader.remaining() or indicator not in (-1.0, 0.0):
        raise ValueError("invalid unread mail trailer")
    return {"has_unread": indicator == 0, "preview": rows, "preview_full": count == 3}


def decode_arrival(reader):
    if reader.remaining() != 4:
        raise ValueError("invalid mail arrival")
    return {"delay_seconds": reader.read_f32()}


def query_unread(world):
    replies = world.npc_services.replies
    replies.pop(UNREAD_RESULT, None)
    world.send_packet(UNREAD_REQUEST)
    if not world.play._wait(lambda: UNREAD_RESULT in replies, 5.0):
        return {"status": "unconfirmed", "has_unread": None, "preview": None}
    return dict(replies[UNREAD_RESULT], status="received")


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
            "template_id": template, "stationery": stationery, "flags": flags, "read": bool(flags & READ_FLAG),
            "copied": bool(flags & COPIED_FLAG), "returned_to_sender": bool(flags & RETURNED_FLAGS),
            "cod_copper": cod, "money_copper": money, "days_left": days_left, "attachments": attachments,
        })
        if message_type == BLACK_MARKET_MAIL:
            notice = decode_black_market_subject(subject)
            if notice:
                messages[-1]["black_market"] = notice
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


def request_result(world, opcode, body, mail_id, action, attachment_id=None):
    replies = world.npc_services.replies
    replies.pop(RESULT, None)
    world.send_packet(opcode, body)

    def matching():
        reply = replies.get(RESULT)
        return (reply and reply["mail_id"] == mail_id and reply["action"] == action
                and (attachment_id is None or reply["attachment_id"] == attachment_id or reply["error_code"]))

    return replies[RESULT] if world.play._wait(matching, 5.0) else None


def _claim_status(world, reply, observed):
    if reply is None:
        return {"status": "unconfirmed"}
    if reply["error_code"]:
        return {"status": "rejected", "error_code": reply["error_code"], "inventory_error": reply["inventory_error"]}
    return {"status": "taken" if world.play._wait(observed, 5.0) else "unconfirmed"}


def _take(world, encode_guid, box, message, attachment, money_field):
    identifier, mail_id = attachment["attachment_id"], message["mail_id"]
    entry, count = attachment["entry"], attachment["count"]
    player = world.play
    cod = message["cod_copper"]
    if cod > MAX_COD_COPPER:
        raise ValueError("cash-on-delivery price exceeds the supported limit")
    me = player.me() if cod else None
    if cod and me is None:
        raise ValueError("player state has not arrived yet")
    balance = me.u64(money_field) if cod else 0
    before = player.item_count(entry)
    guid = encode_guid(box.guid, (6, 5, 2, 3, 0, 1, 4, 7), (0, 1, 4, 2, 5, 6, 3, 7))
    body = struct.pack("<II", mail_id, identifier) + guid
    reply = request_result(world, TAKE_ITEM, body, mail_id, ITEM_TAKEN, identifier)

    def observed():
        return (reply["count"] == count and player.item_count(entry) - before == count
                and (not cod or balance - me.u64(money_field) == cod))

    status = _claim_status(world, reply, observed)
    return {"mail_id": mail_id, "attachment_id": identifier, "entry": entry,
            "count": count, "cod_copper": cod, "spent_copper": balance - me.u64(money_field) if cod else 0,
            **status}


def take_money_packet(encode_guid, mailbox, mail_id, amount):
    guid = encode_guid(mailbox, (7, 6, 3, 2, 4, 5, 0, 1), (7, 1, 4, 0, 3, 2, 6, 5))
    return struct.pack("<IQ", mail_id, amount) + guid


def _take_money(world, encode_guid, box, message, money_field):
    amount, mail_id = message["money_copper"], message["mail_id"]
    if amount <= 0:
        raise ValueError("this message contains no money to collect")
    player = world.play.me()
    if player is None:
        raise ValueError("player state has not arrived yet")
    before = player.u64(money_field)
    body = take_money_packet(encode_guid, box.guid, mail_id, amount)
    reply = request_result(world, TAKE_MONEY, body, mail_id, MONEY_TAKEN)
    status = _claim_status(world, reply, lambda: player.u64(money_field) - before == amount)
    return {"mail_id": mail_id, "money_copper": amount, **status}


def _confirm_removal(world, encode_guid, box, result, opcode, payload, action, success):
    mail_id = result["mail_id"]
    reply = request_result(world, opcode, payload, mail_id, action)
    result = dict(result, request_sent=True, status="unconfirmed")
    if reply is None:
        return result
    if reply["error_code"]:
        return dict(result, status="rejected", error_code=reply["error_code"], inventory_error=reply["inventory_error"])
    try:
        inbox = _read(world, encode_guid, box)
    except ValueError:
        return result
    # Only the first 50 messages fit in one response. A missing ID in a
    # truncated list is not proof that the message left the inbox.
    if inbox["total"] == inbox["returned"] and all(row["mail_id"] != mail_id for row in inbox["messages"]):
        return dict(result, status=success)
    return result


def _preview(result, action, box):
    prefix = "npc:" if getattr(box, "kind", None) == "unit" else ""
    return dict(result, status="preview", command=f"{action} {prefix}{box.entry} {result['mail_id']} confirm=1")


def _delete_mail(world, encode_guid, box, message, confirm):
    mail_id = message["mail_id"]
    result = {"mail_id": mail_id, "subject": message["subject"], "read": message["read"],
              "has_text": bool(message["body"] or message["template_id"]), "copied": message["copied"],
              "money_copper": message["money_copper"], "cod_copper": message["cod_copper"],
              "attachments": message["attachments"], "request_sent": False}
    # The realm only guards COD, so check the current contents even on confirm.
    if message["money_copper"] or message["cod_copper"] or message["attachments"]:
        return dict(result, status="has_contents")
    if not confirm:
        return _preview(result, "mail-delete", box)

    payload = struct.pack("<II", mail_id, message["template_id"])
    return _confirm_removal(world, encode_guid, box, result, DELETE_MAIL, payload, DELETED, "deleted")


def _return_mail(world, encode_guid, box, message, confirm):
    mail_id = message["mail_id"]
    sender = int(message["sender_guid"] or 0)
    result = {"mail_id": mail_id, "subject": message["subject"], "sender_guid": message["sender_guid"],
              "money_copper": message["money_copper"], "cod_copper": message["cod_copper"],
              "attachments": message["attachments"], "request_sent": False}
    if message["type"] != PLAYER_MAIL or not (sender & 0xFFFFFFFF) or message["stationery"] == GM_STATIONERY:
        return dict(result, status="not_player_mail")
    if message["flags"] & RETURNED_FLAGS:
        return dict(result, status="already_returned")
    if message["flags"] & COD_PAYMENT_FLAG:
        return dict(result, status="cod_payment")

    # Verify the original sender again before parting with items or money.
    world.social.names.pop(sender, None)
    world.social.resolve_names(world, [sender])
    result["sender"] = world.social.names.get(sender)
    if not result["sender"]:
        return dict(result, status="sender_unconfirmed")
    if not confirm:
        return _preview(result, "mail-return", box)

    guid = encode_guid(sender, (2, 0, 4, 6, 3, 1, 7, 5), (5, 6, 2, 0, 3, 1, 4, 7))
    payload = struct.pack("<I", mail_id) + guid
    return _confirm_removal(world, encode_guid, box, result, RETURN_MAIL, payload, RETURNED, "returned")


def _copy_letter(world, encode_guid, box, message, confirm):
    mail_id = message["mail_id"]
    result = {"mail_id": mail_id, "subject": message["subject"], "request_sent": False}
    if message["flags"] & COPIED_FLAG:
        return dict(result, status="already_copied")
    if not message["body"] and not message["template_id"]:
        return dict(result, status="no_text")
    if not confirm:
        return _preview(result, "mail-copy", box)

    def letters():
        return {guid for _, _, guid, entry, _ in world.play.inventory() if entry == LETTER_ENTRY}

    before = letters()
    guid = encode_guid(box.guid, (4, 1, 6, 2, 5, 3, 0, 7), (6, 5, 4, 3, 0, 7, 2, 1))
    reply = request_result(world, COPY, struct.pack("<I", mail_id) + guid, mail_id, MADE_PERMANENT)
    result["request_sent"] = True
    if reply is None:
        return dict(result, status="unconfirmed")
    if reply["error_code"]:
        return dict(result, status="rejected", error_code=reply["error_code"], inventory_error=reply["inventory_error"])
    world.play._wait(lambda: bool(letters() - before), 5.0)
    added = letters() - before
    if len(added) != 1:
        return dict(result, status="unconfirmed")
    letter = str(added.pop())
    return dict(result, status="copied", item_guid=letter, command=f"item-read {letter}")


def mark_read_packet(encode_guid, mailbox, mail_id):
    packed = encode_guid(mailbox, (0, 2, 3, 4, 6, 7, 1, 5), (1, 7, 2, 5, 6, 3, 4, 0))
    # The realm skips one bit between the third and fourth GUID mask bits.
    mask = packed[0]
    header = bytes([(mask & 0xE0) | ((mask & 0x1F) >> 1), (mask & 1) << 7])
    return struct.pack("<I", mail_id) + header + packed[1:]


def _mark_read(world, encode_guid, box, message):
    mail_id = message["mail_id"]
    if message["read"]:
        return {"mail_id": mail_id, "status": "already_read", "request_sent": False}
    world.send_packet(MARK_READ, mark_read_packet(encode_guid, box.guid, mail_id))
    # No action reply. Only the same ID's checked bit confirms the update.
    try:
        messages = _read(world, encode_guid, box)["messages"]
    except ValueError:
        messages = []
    read = any(row["mail_id"] == mail_id and row["read"] for row in messages)
    return {"mail_id": mail_id, "status": "read" if read else "unconfirmed", "request_sent": True}


def address(value):
    npc = value.startswith("npc:")
    entry = int(value[4:] if npc else value)
    if not 0 < entry <= 0xFFFFFFFF:
        raise ValueError("mailbox entry must be positive")
    return entry, npc


def open_box(world, command, args, entry, *, npc=False):
    if world.play.is_dead():
        raise ValueError("the player must be alive")
    if not npc:
        template = world.quest_discovery.game_object(world, entry)
        if not template or template.get("type") != MAILBOX_TYPE:
            raise ValueError("the realm has not identified that entry as a mailbox")
    kinds = ("unit",) if npc else ("go",)
    box = world.play.goto_object(command, args, entry, kinds, 4.0, 90.0, 15.0)
    if box is None:
        raise ValueError("mailbox is no longer visible")
    if npc and (not box.alive() or not box.npc_flags & NPC_MAILBOX):
        raise ValueError("choose a living NPC with the mailbox service")
    return box


def execute(world, encode_guid, command, pos, options, money_field):
    if command == "mail-unread":
        if pos or options:
            raise ValueError("usage: mail-unread")
        emit_data(world, "mail_unread", query_unread(world))
        return
    listing = command == "mail-list"
    taking_item = command == "mail-take"
    suffix = "" if listing else " MAIL_ID ATTACHMENT_ID [cod=N]" if taking_item else " MAIL_ID"
    count = 1 if listing else 3 if taking_item else 2
    if command in CONFIRM_COMMANDS:
        suffix += " [confirm=1]"
        invalid = options not in ({}, {"confirm": "1"})
    else:
        invalid = set(options) - ({"cod"} if taking_item else set())
    if len(pos) != count or invalid:
        raise ValueError(f"usage: {command} MAILBOX_ENTRY|npc:ENTRY{suffix}")
    entry, npc = address(pos[0])
    identifiers = [int(value) for value in pos[1:]]
    if any(not 0 < value <= 0xFFFFFFFF for value in identifiers):
        raise ValueError("mail and attachment IDs must be positive")
    box = open_box(world, command, pos, entry, npc=npc)
    result = _read(world, encode_guid, box)
    if not listing:
        mail_id = identifiers[0]
        message = next((row for row in result["messages"] if row["mail_id"] == mail_id), None)
        if message is None and command == "mail-delete":
            result = {"mail_id": mail_id, "status": "not_listed", "request_sent": False}
        elif message is None:
            raise ValueError("the message is not present in the mailbox")
        elif command == "mail-delete":
            result = _delete_mail(world, encode_guid, box, message, bool(options))
        elif command == "mail-return":
            result = _return_mail(world, encode_guid, box, message, bool(options))
        elif command == "mail-copy":
            result = _copy_letter(world, encode_guid, box, message, bool(options))
        elif command == "mail-mark-read":
            result = _mark_read(world, encode_guid, box, message)
        elif taking_item:
            attachment_id = identifiers[1]
            attachment = next((row for row in message["attachments"] if row["attachment_id"] == attachment_id), None)
            if attachment is None:
                raise ValueError("attachment is not present in that message")
            if message["cod_copper"] != int(options.get("cod", 0)):
                raise ValueError(f"confirm the cash-on-delivery payment with cod={message['cod_copper']}")
            result = _take(world, encode_guid, box, message, attachment, money_field)
        else:
            result = _take_money(world, encode_guid, box, message, money_field)

    result = dict(result, mailbox_entry=entry, mailbox_kind="npc" if npc else "go")
    emit_data(world, command.replace("-", "_"), result)
