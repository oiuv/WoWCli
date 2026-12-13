"""Quote and confirm the currency rows of a build 18414 vendor page."""

from wowcli.gameplay import merchant
from wowcli.packet import BitWriter
from wowcli.session import emit_data


USAGE = "usage: vendor-exchange CURRENCY_ID [bundles=N] [slot=N] [revision=N confirm=1]"


def _parse(args):
    if not args or not args[0].isdecimal() or not 0 < int(args[0]) <= 0xFFFFFFFF:
        raise ValueError(USAGE)
    options = {}
    for arg in args[1:]:
        key, sep, value = arg.partition("=")
        if (not sep or key not in ("bundles", "slot", "revision", "confirm") or key in options
                or not value.isdecimal() or int(value) <= 0):
            raise ValueError(USAGE)
        options[key] = int(value)
    if options.get("bundles", 1) > 255 or options.get("confirm", 1) != 1:
        raise ValueError(USAGE)
    if "confirm" in options and "revision" not in options:
        raise ValueError("confirm=1 requires the vendor revision from the preview")
    return int(args[0]), options


def _balance(wallet, cid):
    # After a full login snapshot an absent currency has not been earned.
    # A cap-only row, by contrast, does not give us a starting balance.
    if cid not in wallet.currencies and wallet.received:
        return 0
    return wallet.observation(cid)[0]


def _quote(world, offer, bundles):
    wallet = world.currency_wallet
    cid = offer["entry"]
    target = merchant.client_record(world, "currency", cid)
    price = merchant.extended_price(world, offer["extended_cost"])
    count = offer["bundle_count"] * bundles
    before = _balance(wallet, cid)
    result = {"currency": cid, "name": target.get("name"), "slot": offer["slot"], "bundles": bundles,
              "balance_before": before, "raw_count": count, "extended_cost": offer["extended_cost"],
              "cost": price, "request_sent": False}
    precision = target.get("precision")
    if not precision or not price or "total_cap_raw" not in target or "week_cap_raw" not in target:
        return dict(result, reason="missing_currency_data")
    if not 0 < count <= 0x7FFFFFFF or count % precision or offer["price_copper"]:
        return dict(result, reason="unsupported_quantity")
    amount = count // precision
    total_cap = target["total_cap_raw"] // precision
    row = wallet.currencies.get(cid)
    weekly = row.week_limit if row and row.week_limit is not None else target["week_cap_raw"] // precision
    earned = row.week_earned if row else 0
    result.update(amount=amount, total_cap=total_cap, week_limit=weekly, week_earned=earned)
    if not wallet.received or before is None or (weekly and earned is None):
        return dict(result, reason="balance_unknown")
    # BuyCurrencyFromVendorSlot debits the full cost even if ModifyCurrency
    # clamps the gain. Refuse the whole transaction before sending it.
    if total_cap and before + amount > total_cap:
        return dict(result, reason="currency_cap")
    if weekly and earned + amount > weekly:
        return dict(result, reason="weekly_cap")
    if any(item["season_earned"] or item["id"] == cid for item in price["currencies"]):
        return dict(result, reason="unsupported_cost")
    if not (price["items"] or price["currencies"]):
        return dict(result, reason="missing_cost")

    items, currencies = merchant.spending_snapshot(world, price)
    result["materials"] = [{"id": item, "name": name, "need": cost * bundles, "have": have}
                           for item, (cost, have, name) in items.items()]
    result["currencies"] = []
    for key, (raw, _, _, scale, name) in currencies.items():
        if not scale:
            return dict(result, reason="missing_currency_data")
        result["currencies"].append({"id": key, "name": name, "need": raw * bundles / scale,
                                     "have": _balance(wallet, key)})
    for cost in result["materials"] + result["currencies"]:
        if cost["have"] is None:
            return dict(result, reason="balance_unknown")
        if cost["have"] < cost["need"]:
            return dict(result, reason="insufficient_payment")
    return result


def _submit(world, npc, result):
    wallet, services = world.currency_wallet, world.npc_services
    cid, before = result["currency"], result["balance_before"]
    _, revision = wallet.observation(cid)
    costs = merchant.spending_snapshot(world, result["cost"])
    bundles = result["bundles"]
    services.clear_vendor()
    services.replies.pop(merchant.BUY_FAILED, None)
    world.inventory_failure = None
    packet = merchant.buy_packet(BitWriter, npc.guid, world.char_guid, cid, result["slot"],
                                 result["raw_count"], offer_type=2)
    world.send_packet(merchant.BUY, packet)

    # Currency exchanges have no item purchase acknowledgment. Require a
    # fresh credit on the target and the corresponding item or wallet debits.
    def credited():
        balance, current = wallet.observation(cid)
        return balance is not None and current > revision and balance - before == result["amount"]

    def paid():
        return merchant.spending_result(world, costs, bundles)

    def failure():
        return merchant.purchase_failure(world, npc.guid, cid)

    world.play._wait(lambda: failure() or (credited() and paid()["cost_verified"]), 5.0)
    balance = _balance(wallet, cid)
    error, payment = failure(), paid()
    status = "rejected" if error else "exchanged" if credited() and payment["cost_verified"] else "unconfirmed"
    return dict(result, request_sent=True, status=status, balance_after=balance,
                gained=balance - before if balance is not None else None, **payment, **(error or {}))


def exchange(world, npc_flags, args):
    cid, options = _parse(args)
    npc, page = world.npc_services.current_vendor(world, npc_flags)
    if options.get("revision", page["revision"]) != page["revision"]:
        raise ValueError("vendor page changed. Run vendor-exchange again without confirmation")
    candidates = [row for row in page["offers"] if row["type"] == 2 and row["entry"] == cid
                  and row["slot"] == options.get("slot", row["slot"])]
    if len(candidates) != 1:
        raise ValueError("select one listed currency offer from vendor-list with slot=")
    bundles = options.get("bundles", 1)
    quote = _quote(world, candidates[0], bundles)
    quote.update(guid=str(npc.guid), vendor=npc.entry, revision=page["revision"])
    if "reason" in quote:
        return dict(quote, status="blocked")
    if "confirm" not in options:
        command = (f"vendor-exchange {cid} bundles={bundles} slot={quote['slot']} "
                   f"revision={page['revision']} confirm=1")
        return dict(quote, status="preview", confirm_command=command)
    return _submit(world, npc, quote)


def execute(world, npc_flags, args):
    emit_data(world, "vendor_exchange", exchange(world, npc_flags, args))
