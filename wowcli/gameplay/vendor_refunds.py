"""Preview and confirm returns of extended-cost merchant purchases on build 18414."""

import struct

from wowcli.gameplay import character_stats, inventory
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


INFO_REQUEST, INFO = 0x1258, 0x1C9A
RETURN_REQUEST, RESULT = 0x074B, 0x049E
REFUND_SECONDS = 2 * 60 * 60
COMMANDS = {"vendor-refund"}


def _costs(reader, field):
    amounts = {}
    for _ in range(5):
        amount, entry = reader.read_u32(), reader.read_u32()
        if entry:
            amounts[entry] = amounts.get(entry, 0) + amount
    return [{"id": key, field: amount} for key, amount in amounts.items()]


def decode_info(reader):
    guid = PacketGuid()
    guid.masks(reader, (1, 5, 6, 0, 7, 2, 3, 4))
    money = reader.read_u32()
    items = _costs(reader, "count")
    guid.seqs(reader, (1, 6, 4))
    created = reader.read_u32()
    guid.seqs(reader, (5,))
    reader.skip(4)
    currencies = _costs(reader, "amount")
    guid.seqs(reader, (3, 7, 2, 0))
    if reader.remaining():
        raise ValueError("unexpected refund info length")
    return {"guid": str(guid.value()), "paid_copper": money, "items": items,
            "currencies": currencies, "purchase_played_seconds": created}


def decode_result(reader):
    guid = PacketGuid()
    guid.masks(reader, (3, 1, 5, 6, 4, 0, 7))
    has_cost = reader.read_bit()
    guid.masks(reader, (2,))
    error = reader.read_u8()
    guid.seqs(reader, (5, 3))
    if bool(has_cost) == bool(error):
        raise ValueError("inconsistent refund result")
    result = {"error": error}
    if has_cost:
        result["currencies"] = _costs(reader, "raw_amount")
        result["items"] = _costs(reader, "count")
        result["copper"] = reader.read_u32()
    guid.seqs(reader, (1, 7, 4, 6, 0, 2))
    if reader.remaining():
        raise ValueError("unexpected refund result length")
    return dict(result, guid=str(guid.value()))


DECODERS = {INFO: decode_info, RESULT: decode_result}


def _reply(world, opcode, guid):
    row = world.npc_services.replies.get(opcode)
    return row if row and row["guid"] == str(guid) else None


def _currency_precision(world, currency):
    try:
        record = world.client_catalog.lookup("currency", currency)
    except (OSError, ValueError, struct.error):
        return None
    return record.get("precision") if record else None


def _confirm(world, encode, item, quote):
    play = world.play
    _, _, guid, entry, count = item
    funds = play.money_copper()
    copies = play.item_count(entry)
    items = {row["id"]: play.item_count(row["id"]) for row in quote["items"]}
    currencies = {row["id"]: world.currency_wallet.observation(row["id"]) for row in quote["currencies"]}
    precision = {key: _currency_precision(world, key) for key in currencies}
    world.npc_services.replies.pop(RESULT, None)
    world.send_packet(RETURN_REQUEST, encode(guid, (2, 4, 1, 6, 3, 0, 5, 7), (3, 5, 6, 2, 7, 0, 1, 4)))

    def progress():
        receipt = _reply(world, RESULT, guid)
        if not receipt:
            return {"status": "unconfirmed"}
        if receipt["error"]:
            return {"status": "rejected", "reason_code": receipt["error"]}
        removed = not any(row[2] == guid for row in play.inventory()) and copies - play.item_count(entry) == count
        copper = play.money_copper() - funds
        materials = [{"id": key, "count": play.item_count(key) - before} for key, before in items.items()]
        verified = (removed and copper == quote["paid_copper"] == receipt["copper"]
                    and materials == quote["items"] == receipt["items"])
        # The quote uses visible units. The receipt carries unscaled DB2 quantities.
        raw = {row["id"]: row["raw_amount"] for row in receipt["currencies"]}
        verified &= raw.keys() == currencies.keys()
        gains = []
        for row in quote["currencies"]:
            key = row["id"]
            before, prior = currencies[key]
            after, updated = world.currency_wallet.observation(key)
            delta = after - before if before is not None and after is not None and prior != updated else None
            gains.append({"id": key, "amount": delta, "raw_amount": raw.get(key)})
            if not precision[key] or key not in raw or delta is None:
                verified = False
                continue
            # Packet balances omit fractions. A fractional refund can cross a whole point.
            whole, remainder = divmod(raw[key], precision[key])
            verified &= whole == row["amount"] and whole <= delta <= whole + bool(remainder)
        return {"status": "refunded" if verified else "unverified", "item_removed": removed,
                "received_copper": copper, "received_items": materials, "received_currencies": gains,
                "receipt": receipt}

    play._wait(lambda: progress()["status"] in ("refunded", "rejected"), 5.0)
    return progress()


def _return_item(world, encode, flags_field, item, confirm):
    play = world.play
    _, _, guid, entry, count = item
    if count != 1:
        return {"status": "not_refundable"}

    def eligible():
        obj = play.objs.get(guid)
        return (obj is not None and obj.entry == entry and obj.u32(flags_field) & inventory.REFUNDABLE
                and item in play.inventory())

    if not eligible():
        return {"status": "not_refundable"}
    world.npc_services.replies.pop(INFO, None)
    world.send_packet(INFO_REQUEST, encode(guid, (1, 0, 3, 2, 7, 4, 5, 6), (3, 7, 5, 1, 0, 6, 4, 2)))
    play._wait(lambda: _reply(world, INFO, guid) or not eligible(), 5.0)
    quote = _reply(world, INFO, guid)
    if not quote:
        return {"status": "unconfirmed" if eligible() else "not_refundable", "stage": "quote"}
    elapsed = character_stats.played_time(world)["total_seconds"] - quote["purchase_played_seconds"]
    result = {"quote": quote, "remaining_seconds": max(0, REFUND_SECONDS - elapsed) if elapsed >= 0 else None}
    if elapsed < 0:
        return dict(result, status="unconfirmed", stage="played_time")
    if elapsed > REFUND_SECONDS:
        return dict(result, status="expired")
    if not eligible():
        return dict(result, status="inventory_changed")
    if not confirm:
        return dict(result, status="preview")
    return dict(result, stage="refund", **_confirm(world, encode, item, quote))


def execute(world, encode, flags_field, args):
    if len(args) not in (1, 2) or (len(args) == 2 and args[1] != "confirm=1"):
        raise ValueError("usage: vendor-refund ITEM_GUID [confirm=1]")
    item = inventory.find_carried(world.play, args[:1])
    result = _return_item(world, encode, flags_field, item, len(args) == 2)
    emit_data(world, "vendor_refund", dict(result, entry=item[3], guid=str(item[2])))
