"""Merchant purchases, sales and buyback for build 18414."""

import struct

from wowcli.gameplay import inventory, npc_approach
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


BUY, SELL, BUYBACK = 0x02E2, 0x1358, 0x0661
BOUGHT, BUY_FAILED, SELL_FAILED = 0x101A, 0x1563, 0x048E
VENDOR_FLAG = 0x80
BUYBACK_SLOTS = range(74, 86)
COMMANDS = {"vendor-sell", "vendor-buyback-list", "vendor-buyback"}


def decode_purchase(reader):
    guid = PacketGuid()
    guid.masks(reader, (3, 4, 7, 6, 0, 2, 1, 5))
    guid.seqs(reader, (6, 7))
    count = reader.read_u32()
    guid.seqs(reader, (1, 3, 5, 2))
    stock = reader.read_i32()
    guid.seqs(reader, (0, 4))
    return guid.value(), reader.read_u32(), count, stock


def decode_buy_failure(reader):
    guid = PacketGuid()
    guid.masks(reader, (6, 3, 1, 2, 4, 5, 0, 7))
    reason = reader.read_u8()
    guid.seqs(reader, (2, 7))
    entry = reader.read_u32()
    guid.seqs(reader, (4, 5, 1, 3, 6, 0))
    return reason, guid.value(), entry


def decode_sell_failure(reader):
    vendor, item = PacketGuid(), PacketGuid()
    for guid, index in (
        (item, 2), (vendor, 4), (item, 5), (item, 4), (vendor, 3), (vendor, 5),
        (item, 3), (vendor, 6), (vendor, 0), (vendor, 2), (item, 1), (item, 7),
        (vendor, 1), (item, 0), (item, 6), (vendor, 7),
    ):
        guid.masks(reader, (index,))
    item.seqs(reader, (4, 1))
    reason = reader.read_u8()
    item.seqs(reader, (2,))
    vendor.seqs(reader, (4, 0, 5, 2))
    item.seqs(reader, (0,))
    vendor.seqs(reader, (3,))
    item.seqs(reader, (5, 6, 7))
    vendor.seqs(reader, (6, 1))
    item.seqs(reader, (3,))
    vendor.seqs(reader, (7,))
    return reason, vendor.value(), item.value()


DECODERS = {BOUGHT: decode_purchase, BUY_FAILED: decode_buy_failure, SELL_FAILED: decode_sell_failure}


def _guid_order(vendor, other, order):
    # Indices 0 to 7 refer to the vendor and 8 to 15 to the item or bag.
    guids = (vendor.to_bytes(8, "little"), other.to_bytes(8, "little"))
    return [guids[index // 8][index % 8] for index in order]


def buy_packet(writer_type, vendor, backpack, entry, slot, count, *, offer_type=1):
    bits = writer_type()
    for value in _guid_order(vendor, backpack, (6, 14, 12, 4)):
        bits.bit(bool(value))
    bits.bits(offer_type, 2)  # 1 item, 2 currency
    for value in _guid_order(vendor, backpack, (0, 3, 11, 7, 5, 10, 1, 15, 2, 9, 8, 13)):
        bits.bit(bool(value))
    seq = _guid_order(vendor, backpack, (5, 0, 11, 9, 14, 2, 7, 6, 8, 13, 4, 10, 3, 15, 1, 12))
    return struct.pack("<IIII", 255, count, entry, slot) + bits.flush() + bytes(v ^ 1 for v in seq if v)


def sell_packet(writer_type, vendor, item, count):
    bits = writer_type()
    for value in _guid_order(vendor, item, (12, 11, 15, 6, 5, 1, 13, 10, 9, 2, 14, 4, 0, 7, 3, 8)):
        bits.bit(bool(value))
    seq = _guid_order(vendor, item, (6, 3, 1, 9, 2, 15, 13, 7, 10, 0, 5, 11, 14, 4, 12, 8))
    return struct.pack("<I", count) + bits.flush() + bytes(v ^ 1 for v in seq if v)


def _matching_failure(world, opcode, vendor, item):
    reply = world.npc_services.replies.get(opcode)
    if reply and reply[0] and reply[1] in (0, vendor) and reply[2] in (0, item):
        return {"reason_code": reply[0]}
    return None


def _inventory_error(world, guid=0):
    failure = world.inventory_failure
    if failure and failure[0] and (guid in failure[1] or failure[1] == (0, 0)):
        return inventory.failure_details(failure[0])
    return None


def client_record(world, kind, entry):
    try:
        return world.client_catalog.lookup(kind, entry) or {}
    except (OSError, ValueError, struct.error):
        return {}


def extended_price(world, entry):
    if not entry:
        return None
    price = client_record(world, "item-extended-cost", entry)
    if not price:
        return None
    items = [dict(row, name=client_record(world, "item", row["id"]).get("name")) for row in price["items"]]
    currencies = []
    for row in price["currencies"]:
        currency = client_record(world, "currency", row["id"])
        precision = currency.get("precision")
        amount = row["raw_amount"] / precision if precision else None
        currencies.append(dict(row, name=currency.get("name"), amount=amount, precision=precision))
    return dict(price, items=items, currencies=currencies)


def offer_name(world, offer):
    kind = {1: "item", 2: "currency"}.get(offer["type"])
    return client_record(world, kind, offer["entry"]).get("name") if kind else None


def describe_offer(world, offer):
    return dict(offer, name=offer_name(world, offer), cost=extended_price(world, offer.get("extended_cost")))


def spending_snapshot(world, price):
    items, currencies = {}, {}
    for row in price["items"]:
        item_id = row["id"]
        required, _, name = items.get(item_id, (0, 0, row["name"]))
        items[item_id] = (required + row["count"], world.play.item_count(item_id), name)
    for row in price["currencies"]:
        if row["season_earned"]:
            continue
        currency_id = row["id"]
        required, *_ = currencies.get(currency_id, (0,))
        balance, revision = world.currency_wallet.observation(currency_id)
        currencies[currency_id] = (required + row["raw_amount"], balance, revision, row["precision"], row["name"])
    return items, currencies


def spending_result(world, snapshot, bundles):
    materials, currencies, verified = [], [], True
    for item_id, (per_bundle, before, name) in snapshot[0].items():
        spent = before - world.play.item_count(item_id)
        materials.append({"id": item_id, "name": name, "count": spent})
        verified &= spent == per_bundle * bundles
    for currency_id, (per_bundle, before, revision, precision, name) in snapshot[1].items():
        balance, updated_revision = world.currency_wallet.observation(currency_id)
        spent = before - balance if before is not None and balance is not None and updated_revision != revision else None
        currencies.append({"id": currency_id, "name": name, "amount": spent})
        if spent is None or precision is None:
            verified = False
            continue
        # Currency packets expose the integer part of the balance. Allow either
        # rounded difference for costs that include a fraction of a visible unit.
        raw = per_bundle * bundles
        verified &= raw // precision <= spent <= (raw + precision - 1) // precision
    return {"spent_materials": materials, "spent_currencies": currencies, "cost_verified": verified}


def currency_balance(wallet, cid):
    # After a full login snapshot an absent currency has not been earned.
    # A cap-only row, by contrast, does not give us a starting balance.
    if cid not in wallet.currencies and wallet.received:
        return 0
    return wallet.observation(cid)[0]


def payment_preview(world, price, bundles):
    result = {}
    items, currencies = spending_snapshot(world, price)
    result["materials"] = [{"id": item, "name": name, "need": cost * bundles, "have": have}
                           for item, (cost, have, name) in items.items()]
    result["currencies"] = []
    for key, (raw, _, _, scale, name) in currencies.items():
        if not scale:
            return dict(result, reason="missing_currency_data")
        result["currencies"].append({"id": key, "name": name, "need": raw * bundles / scale,
                                     "have": currency_balance(world.currency_wallet, key)})
    for cost in result["materials"] + result["currencies"]:
        if cost["have"] is None:
            return dict(result, reason="balance_unknown")
        if cost["have"] < cost["need"]:
            return dict(result, reason="insufficient_payment")
    return result


def purchase_failure(world, vendor_guid, entry):
    return _matching_failure(world, BUY_FAILED, vendor_guid, entry) or _inventory_error(world)


def purchase(world, writer_type, npc, offer, count, money_field, timeout):
    player = world.play
    entry, slot = offer["entry"], offer["slot"]
    extended = offer.get("extended_cost")
    bundle = offer.get("bundle_count", 1)
    if extended and (bundle <= 0 or count % bundle):
        raise ValueError(f"this offer requires a whole bundle of {bundle} items")
    quote = extended_price(world, extended)
    payment = spending_snapshot(world, quote) if quote is not None else None
    before, balance = player.item_count(entry), player.me().u64(money_field)
    replies = world.npc_services.replies
    for opcode in (BOUGHT, BUY_FAILED):
        replies.pop(opcode, None)
    world.inventory_failure = None
    world.send_packet(BUY, buy_packet(writer_type, npc.guid, world.char_guid, entry, slot, count))

    def received():
        reply = replies.get(BOUGHT)
        return (reply and reply[:2] == (npc.guid, slot) and reply[2] > 0
                and player.item_count(entry) - before == reply[2]
                and (offer["price_copper"] == 0 or player.me().u64(money_field) < balance))

    def confirmed():
        return received() and (payment is None or spending_result(world, payment, replies[BOUGHT][2] // bundle)["cost_verified"])

    def failure():
        return purchase_failure(world, npc.guid, entry)

    player._wait(lambda: confirmed() or failure(), timeout)
    result = {"vendor": npc.entry, "item": entry, "slot": slot, "requested_count": count,
              "gained": player.item_count(entry) - before, "total": player.item_count(entry),
              "spent_copper": balance - player.me().u64(money_field)}
    if received():
        reply = replies[BOUGHT]
        if extended:
            spending = (spending_result(world, payment, reply[2] // bundle) if payment is not None else
                        {"spent_materials": None, "spent_currencies": None, "cost_verified": False})
            result.update(spending, extended_cost=extended)
        status = "bought" if count == reply[2] else "partially_bought"
        return dict(result, status=status, server_count=reply[2], stock=reply[3])
    error = failure()
    return dict(result, status="rejected", **error) if error else dict(result, status="unconfirmed")


def _buyback_rows(world, price_field):
    player = world.play
    me = player.me()
    items = player.buyback_inventory()
    counts = world.npc_services.buyback_counts
    for guid in counts.keys() - {row[2] for row in items}:
        del counts[guid]
    return [
        dict(inventory.describe_item(world, guid, entry, count if count is not None else counts.get(guid)),
             slot=slot, price_copper=me.u32(price_field + slot - BUYBACK_SLOTS.start))
        for _, slot, guid, entry, count in items
    ]


def sell_stack(world, writer_type, npc, bag, slot, count, money_field, price_field):
    player = world.play
    carried = next((item for item in player.inventory() if item[:2] == (bag, slot)), None)
    if carried is None:
        raise ValueError(f"no item at bag {bag}, slot {slot}")
    _, _, guid, entry, available = carried
    if not entry or count > available:
        raise ValueError("sale requires a loaded item stack with at least COUNT items")

    before = player.item_count(entry)
    balance = player.me().u64(money_field)
    prior = {row[2] for row in player.buyback_inventory()}
    world.npc_services.replies.pop(SELL_FAILED, None)
    world.send_packet(SELL, sell_packet(writer_type, npc.guid, guid, count))

    def confirmation():
        if before - player.item_count(entry) != count:
            return None
        return next((row for row in _buyback_rows(world, price_field)
                     if int(row["guid"]) not in prior and row["entry"] == entry
                     and row["count"] in (None, count) and row["price_copper"] > 0
                     and player.me().u64(money_field) - balance == row["price_copper"]), None)

    def failure():
        return _matching_failure(world, SELL_FAILED, npc.guid, guid)

    player._wait(lambda: confirmation() or failure(), 5.0)
    result = {"vendor": npc.entry, "bag": bag, "slot": slot,
              "item": inventory.describe_item(world, guid, entry, count),
              "received_copper": player.me().u64(money_field) - balance}
    recovered = confirmation()
    if recovered:
        # The realm can omit stack size on the new buyback item. The carried
        # stack decrease and newly priced instance establish its quantity.
        world.npc_services.buyback_counts[int(recovered["guid"])] = count
        return dict(result, status="sold", buyback_slot=recovered["slot"])
    error = failure()
    return dict(result, status="rejected", **error) if error else dict(result, status="unconfirmed")


def _buyback(world, encode, npc, item, money_field):
    player = world.play
    slot, entry, count = item["slot"], item["entry"], item["count"]
    guid, price = int(item["guid"]), item["price_copper"]
    before, balance = player.item_count(entry), player.me().u64(money_field)
    for opcode in (BUY_FAILED, SELL_FAILED):
        world.npc_services.replies.pop(opcode, None)
    world.inventory_failure = None
    packet = encode(npc.guid, (2, 3, 0, 4, 1, 7, 5, 6), (0, 6, 1, 7, 5, 2, 3, 4))
    world.send_packet(BUYBACK, struct.pack("<I", slot) + packet)

    def confirmed():
        added = player.item_count(entry) - before
        return (added > 0 and count in (None, added)
                and balance - player.me().u64(money_field) == price
                and not any(row[1] == slot for row in player.buyback_inventory()))

    def failure():
        return (_matching_failure(world, BUY_FAILED, npc.guid, entry)
                or _matching_failure(world, SELL_FAILED, npc.guid, guid)
                or _inventory_error(world, guid))

    player._wait(lambda: confirmed() or failure(), 5.0)
    result = {"vendor": npc.entry, "item": item, "spent_copper": balance - player.me().u64(money_field),
              "received_count": player.item_count(entry) - before}
    if confirmed():
        world.npc_services.buyback_counts.pop(guid, None)
        return dict(result, status="bought_back", item=dict(item, count=result["received_count"]))
    error = failure()
    return dict(result, status="rejected", **error) if error else dict(result, status="unconfirmed")


def approach(world, npc_flags, command, args, entry, guid, distance=3.5, timeout=90.0, stuck=15.0):
    """Apply the same vendor and spawn checks to each command that can walk to a shop."""
    npc = world.play.goto_object(command, args, entry, ("unit",), distance, timeout, stuck,
                                 pred=lambda obj: obj.alive() and bool(obj.u32(npc_flags) & VENDOR_FLAG),
                                 target_guid=guid)
    if npc is None or npc.entry != entry or (guid is not None and npc.guid != guid):
        raise ValueError("selected merchant is no longer visible")
    return npc


def execute(world, encode, writer_type, npc_flags, money_field, price_field, command, args):
    args, requested = npc_approach.split_guid(args)
    forms = {"vendor-sell": "NPC_ENTRY BAG SLOT COUNT",
             "vendor-buyback-list": "NPC_ENTRY", "vendor-buyback": "NPC_ENTRY SLOT"}
    if len(args) != len(forms[command].split()):
        raise ValueError(f"usage: {command} {forms[command]} [guid=GUID]")
    entry, *parameters = map(int, args)
    if not 0 < entry <= 0xFFFFFFFF:
        raise ValueError("vendor entry must be a positive template ID")
    if command == "vendor-sell":
        bag, slot, count = parameters
        if not 0 < count <= 0xFFFFFFFF or slot not in world.play.carried_slot_range(bag):
            raise ValueError("sale requires a carried bag slot and a positive count")
    if command == "vendor-buyback" and parameters[0] not in BUYBACK_SLOTS:
        raise ValueError("use a slot reported by vendor-buyback-list (74 to 85)")
    if world.play.is_dead():
        raise ValueError("the player must be alive")
    npc = approach(world, npc_flags, command, args, entry, requested)
    world.npc_services.open_vendor(world, encode, npc)
    if command == "vendor-sell":
        result = sell_stack(world, writer_type, npc, *parameters, money_field, price_field)
    else:
        rows = _buyback_rows(world, price_field)
        if command == "vendor-buyback-list":
            result = {"vendor": npc.entry, "items": rows}
        else:
            item = next((row for row in rows if row["slot"] == parameters[0]), None)
            if item is None or not item["entry"] or not item["price_copper"]:
                raise ValueError("the buyback slot has no priced item")
            result = _buyback(world, encode, npc, item, money_field)
    emit_data(world, command.replace("-", "_"), dict(result, guid=str(npc.guid)))
