"""Select an offer from the ordinary shop or a specific observed vendor page."""

from dataclasses import dataclass
import math

from wowcli.gameplay import merchant


USAGE = "usage: buy VENDOR_ENTRY ITEM_ID [slot=N] [count=N] [revision=N]"
OPTIONS = {"slot", "count", "revision", "wait", "near", "range", "deaths", "dry", "careful",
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
    return Order(entry, item, count, slot, revision, wait, distance)


def select(page, order):
    candidates = [offer for offer in page["offers"]
                  if offer["type"] == 1 and offer["entry"] == order.item
                  and (order.slot is None or offer["slot"] == order.slot)]
    if not candidates:
        raise ValueError("merchant does not list that item at the requested slot")
    if len(candidates) > 1:
        raise ValueError("merchant has multiple offers for this item. Use vendor-list and provide slot=")
    return candidates[0]


def execute(world, writer, encode, order, args, npc_flags, money_field, timeout, stuck):
    services = world.npc_services
    if order.revision is not None:
        # A new inventory request resets the realm's gossip-selected vendor.
        npc, page = services.current_vendor(world, npc_flags)
        if page["revision"] != order.revision or npc.entry != order.entry:
            raise ValueError("vendor or page changed. Read vendor-list before buying")
    else:
        npc = world.play.goto_object("buy", args, order.entry, ("unit",), order.distance, timeout, stuck,
                                     pred=lambda obj: obj.alive() and bool(obj.u32(npc_flags) & merchant.VENDOR_FLAG))
        world.play.face(npc.position())
        page = services.open_vendor(world, encode, npc)
    offer = select(page, order)
    # Never reuse a submitted quote if the transaction times out. A new
    # vendor list received during the purchase has its own revision.
    services.clear_vendor()
    result = merchant.purchase(world, writer, npc, offer, order.count, money_field, order.wait)
    return dict(result, guid=str(npc.guid), revision=page["revision"])
