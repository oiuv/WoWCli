"""Select an offer from the ordinary shop or a specific observed vendor page."""

from dataclasses import dataclass
import math

from wowcli.gameplay import bag_space, merchant, npc_approach


USAGE = "usage: buy VENDOR_ENTRY ITEM_ID [guid=GUID] [slot=N] [count=N] [revision=N] [preview=1]"
OPTIONS = {"guid", "preview", "slot", "count", "revision", "wait", "near", "range", "deaths", "dry", "careful",
           "crowd", "within", "onlyif", "stuck", "timeout", "quest"}


@dataclass(frozen=True)
class Order:
    entry: int
    item: int
    count: int
    slot: int | None
    revision: int | None
    wait: float
    distance: float
    preview: bool = False
    guid: int | None = None


def parse(args, pos, options):
    if len(pos) != 2 or len(args) != len(pos) + len(options) or options.keys() - OPTIONS:
        raise ValueError(USAGE)
    entry, item = map(int, pos)
    count = int(options.get("count", 1))
    slot = int(options["slot"]) if "slot" in options else None
    revision = int(options["revision"]) if "revision" in options else None
    wait = float(options.get("wait", 5))
    distance = float(options.get("range", 3.5))
    if not 0 < count <= 255:
        raise ValueError("count must be between 1 and 255 items")
    if not 0 < entry <= 0xFFFFFFFF or not 0 < item <= 0xFFFFFFFF or (slot is not None and slot <= 0):
        raise ValueError("vendor entry, item and slot must be positive integers")
    if revision is not None and revision <= 0:
        raise ValueError("vendor revision must be positive")
    if not all(math.isfinite(value) and value > 0 for value in (distance, wait)):
        raise ValueError("purchase range and wait must be finite and positive")
    if options.get("preview", "0") not in ("0", "1"):
        raise ValueError(USAGE)
    return Order(entry, item, count, slot, revision, wait, distance, options.get("preview") == "1",
                 npc_approach.exact_guid(args, options))


def select(page, order):
    candidates = [offer for offer in page["offers"]
                  if offer["type"] == 1 and offer["entry"] == order.item
                  and (order.slot is None or offer["slot"] == order.slot)]
    if not candidates:
        raise ValueError("merchant does not list that item at the requested slot")
    if len(candidates) > 1:
        raise ValueError("merchant has multiple offers for this item. Use vendor-list and provide slot=")
    return candidates[0]


def _current(world, order, npc_flags):
    npc, page = world.npc_services.current_vendor(world, npc_flags, order.guid)
    if npc.entry != order.entry or (order.revision is not None and page["revision"] != order.revision):
        raise ValueError("vendor or page changed. Read vendor-list before buying")
    return npc, page


def preview(world, writer, order, npc_flags, first_slot):
    """Check the observed page without walking or sending a purchase."""
    npc, page = _current(world, order, npc_flags)
    offer = select(page, order)
    count, bundle = order.count, offer["bundle_count"]
    result = {"vendor": npc.entry, "guid": str(npc.guid), "revision": page["revision"],
              "item": order.item, "slot": offer["slot"], "requested_count": count,
              "bundle_count": bundle, "price_copper": offer["price_copper"], "stock": offer["stock"],
              "extended_cost": offer["extended_cost"], "request_sent": False}
    if bundle <= 0 or (offer["extended_cost"] and count % bundle):
        return dict(result, status="blocked", reason="whole_bundles_required")

    capacity = bag_space.estimate(world, writer, first_slot, order.item, count)
    # The inventory query can pump a new page or an out-of-range update.
    if _current(world, order, npc_flags)[1] is not page:
        raise ValueError("vendor page changed. Read vendor-list before buying")
    result.update(name=capacity["name"], carried=capacity["carried_count"],
                  additional_capacity=capacity["additional_capacity"], fits=capacity["fits"])
    copper = world.play.money_copper()
    price = offer["price_copper"]
    # The list rounds after applying discounts to one bundle. The purchase
    # rounds the entire order, so this estimate can differ by a few copper.
    estimate = max(1, price * count // bundle) if price else 0
    result.update(balance_copper=copper, estimated_copper=estimate, materials=[], currencies=[])
    problems = []
    if capacity["fits"] is not True:
        problems.append(capacity["reason"])
    if 0 <= offer["stock"] < count:
        problems.append("insufficient_stock")
    if copper is None:
        problems.append("balance_unknown")
    elif copper < estimate:
        problems.append("insufficient_money")
    if offer["extended_cost"]:
        cost = merchant.extended_price(world, offer["extended_cost"])
        if cost is None:
            problems.append("missing_cost")
        else:
            payment = merchant.payment_preview(world, cost, count // bundle)
            if "reason" in payment:
                problems.append(payment.pop("reason"))
            result.update(payment, requirements=cost.get("requirements", {}),
                          season_requirements=[row for row in cost["currencies"] if row["season_earned"]])
    if problems:
        return dict(result, status="blocked", reason=problems[0], problems=problems)
    command = (f"buy {order.entry} {order.item} slot={offer['slot']} count={count} "
               f"revision={page['revision']}")
    if order.guid is not None:
        command += f" guid={order.guid}"
    return dict(result, status="preview", buy_command=command)


def execute(world, writer, encode, order, args, npc_flags, money_field, timeout, stuck):
    if order.preview:
        raise ValueError("a preview cannot submit an order")
    services = world.npc_services
    if order.revision is not None:
        # A new inventory request resets the realm's gossip-selected vendor.
        npc, page = _current(world, order, npc_flags)
    else:
        npc = merchant.approach(world, npc_flags, "buy", args, order.entry, order.guid, order.distance, timeout, stuck)
        world.play.face(npc.position())
        page = services.open_vendor(world, encode, npc)
    offer = select(page, order)
    # Never reuse a submitted quote if the transaction times out. A new
    # vendor list received during the purchase has its own revision.
    services.clear_vendor()
    result = merchant.purchase(world, writer, npc, offer, order.count, money_field, order.wait)
    return dict(result, guid=str(npc.guid), revision=page["revision"])
