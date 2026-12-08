"""Compose and send player mail through a mailbox on build 18414."""

import shlex
import struct

from wowcli.gameplay import inventory, mail
from wowcli.session import emit_data


SEND, SENT = 0x1DBA, 0
MAX_ATTACHMENTS = 12
MAX_COPPER = 99_999_999_999
USAGE = 'mail-send MAILBOX_ENTRY RECIPIENT "SUBJECT" [body="TEXT"] [money=N] [items=BAG:SLOT,...] [cod=N]'


def _validate_text(value, name, limit, *, required=False):
    encoded = value.encode("utf-8")
    if (required and not value.strip()) or len(encoded) > limit or b"\x00" in encoded:
        raise ValueError(f"{name} must be at most {limit} UTF-8 bytes" +
                         (" and contain text" if required else ""))


def _options(tokens):
    options = {}
    for token in tokens:
        key, separator, value = token.partition("=")
        if not separator or key not in {"body", "money", "items", "cod"} or key in options:
            raise ValueError(f"usage: {USAGE}")
        options[key] = value
    return options


def _positions(value):
    positions = []
    for location in value.split(","):
        pair = location.split(":")
        if len(pair) != 2 or not all(part.isdecimal() for part in pair):
            raise ValueError("attachment positions must use items=BAG:SLOT[,BAG:SLOT]")
        positions.append(tuple(map(int, pair)))
    if len(positions) > MAX_ATTACHMENTS or len(set(positions)) != len(positions):
        raise ValueError("mail supports up to 12 distinct attachment slots")
    return positions


def _attachments(world, positions):
    carried = {(bag, slot): (guid, entry, count) for bag, slot, guid, entry, count in world.play.inventory()}
    result = []
    for bag, slot in positions:
        item = carried.get((bag, slot))
        if not item or not item[1]:
            raise ValueError(f"no loaded carried item at bag {bag}, slot {slot}")
        result.append(dict(inventory.describe_item(world, *item), bag=bag, slot=slot))
    return result


def send_packet(writer_type, mailbox, recipient, subject, body, money, cod, item_guids):
    mailbox = mailbox.to_bytes(8, "little")
    items = [guid.to_bytes(8, "little") for guid in item_guids]
    bits = writer_type()
    for index in (0, 6, 4, 1):
        bits.bit(bool(mailbox[index]))
    bits.bits(len(body), 11)
    bits.bit(bool(mailbox[3]))
    bits.bits(len(recipient), 9)
    for index in (7, 5):
        bits.bit(bool(mailbox[index]))
    bits.bits(len(items), 5)
    for item in items:
        for index in (1, 7, 2, 5, 0, 6, 3, 4):
            bits.bit(bool(item[index]))
    bits.bits(len(subject), 9)
    bits.bit(bool(mailbox[2]))

    def guid_bytes(raw, order):
        return bytes(raw[index] ^ 1 for index in order if raw[index])

    packet = bytearray(struct.pack("<IIQQ", 0, 0, cod, money) + bits.flush())
    for slot, item in enumerate(items):
        packet.append(slot)
        packet.extend(guid_bytes(item, (3, 0, 2, 1, 6, 5, 7, 4)))
    packet.extend(guid_bytes(mailbox, (1,)))
    packet.extend(body)
    packet.extend(guid_bytes(mailbox, (0,)))
    packet.extend(subject)
    packet.extend(guid_bytes(mailbox, (2, 6, 5, 7, 3, 4)))
    packet.extend(recipient)
    return bytes(packet)


def _send(world, writer_type, box, draft, money_field):
    player = world.play
    me = player.me()
    if me is None:
        raise ValueError("player state has not arrived yet")
    balance = me.u64(money_field)
    item_guids = [int(row["guid"]) for row in draft["attachments"]]
    guids = set(item_guids)
    if len(guids) != len(item_guids):
        raise ValueError("each item can be attached only once")
    postage = 30 * max(1, len(item_guids))
    total = postage + draft["money_copper"]
    if total > balance:
        raise ValueError(f"mail requires {total} copper including postage, but the player has {balance}")

    body = send_packet(writer_type, box.guid, draft["recipient"].encode("utf-8"),
                       draft["subject"].encode("utf-8"), draft["body"].encode("utf-8"),
                       draft["money_copper"], draft["cod_copper"], item_guids)
    reply = mail.request_result(world, SEND, body, 0, SENT)

    def observed():
        remaining = {row[2] for row in player.inventory()}
        return balance - me.u64(money_field) == total and not guids & remaining

    result = {key: value for key, value in draft.items() if key != "body"}
    result["postage_copper"] = postage
    if reply and reply["error_code"]:
        result.update(status="rejected", error_code=reply["error_code"], inventory_error=reply["inventory_error"])
    else:
        result["status"] = "sent" if reply and player._wait(observed, 5.0) else "unconfirmed"
    return dict(result, spent_copper=balance - me.u64(money_field))


def execute(world, writer_type, command_line, money_field):
    args = shlex.split(command_line)[1:]
    if len(args) < 3:
        raise ValueError(f"usage: {USAGE}")
    mailbox_entry, recipient, subject = args[:3]
    entry = int(mailbox_entry)
    if not 0 < entry <= 0xFFFFFFFF:
        raise ValueError("mailbox entry must be positive")
    options = _options(args[3:])
    text = options.get("body", "")
    _validate_text(recipient, "recipient", 511, required=True)
    if any(char.isspace() for char in recipient):
        raise ValueError("recipient must be a character name")
    _validate_text(subject, "subject", 255, required=True)
    _validate_text(text, "body", 2047)
    money, cod = int(options.get("money", "0")), int(options.get("cod", "0"))
    if not 0 <= money <= MAX_COPPER:
        raise ValueError(f"money must be between 0 and {MAX_COPPER} copper")
    if not 0 <= cod <= mail.MAX_COD_COPPER:
        raise ValueError(f"cod must be between 0 and {mail.MAX_COD_COPPER} copper")
    positions = _positions(options["items"]) if "items" in options else []
    if cod and (money or not positions):
        raise ValueError("cash-on-delivery requires an attachment and no enclosed money")

    before = _attachments(world, positions)
    box = mail.open_box(world, "mail-send", [mailbox_entry], entry)
    if _attachments(world, positions) != before:
        raise ValueError("attachments changed while approaching the mailbox")
    draft = {"recipient": recipient, "subject": subject, "body": text,
             "money_copper": money, "cod_copper": cod, "attachments": before}
    result = _send(world, writer_type, box, draft, money_field)
    emit_data(world, "mail_send", dict(result, mailbox_entry=entry))
