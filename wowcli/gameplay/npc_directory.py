"""Discover services from visible NPC flags before requesting creature names."""

from wowcli.gameplay import auction, bank, black_market, item_upgrades, mail, merchant
from wowcli.gameplay import reforging, nearby_query, repair, transmog, void_storage
from wowcli.gameplay.pets import hunter


TRAINER_FLAG, FLIGHT_MASTER_FLAG, INNKEEPER_FLAG = 0x10, 0x2000, 0x10000

# UNIT_FIELD_NPC_FLAGS spans two words on 18414. Upgrade lives in the upper word.
SERVICES = {
    "trainer": TRAINER_FLAG, "flightmaster": FLIGHT_MASTER_FLAG, "innkeeper": INNKEEPER_FLAG,
    "vendor": merchant.VENDOR_FLAG, "repair": repair.REPAIR_FLAG, "banker": bank.BANKER_FLAG,
    "auctioneer": auction.AUCTIONEER_FLAG, "stable": hunter.STABLE_MASTER, "mailbox": mail.NPC_MAILBOX,
    "reforge": reforging.NPC_FLAG, "transmog": transmog.NPC_FLAG, "vault": void_storage.NPC_FLAG,
    "black_market": black_market.NPC_FLAG, "item_upgrade": item_upgrades.NPC_FLAG2 << 32,
}
USAGE = "usage: npc-services [RADIUS] [service=TYPE] [limit=N]"


def _candidates(world, field, service):
    for obj in world.play.objs.values():
        if obj.kind != "unit":
            continue
        flags = obj.u64(field)
        if not flags or (service and not flags & SERVICES[service]):
            continue
        available = {name: bool(flags & mask) for name, mask in SERVICES.items()}
        if any(available.values()):
            yield obj, {"alive": obj.alive(), **available}


def nearby(world, field, args):
    radius, service, limit = nearby_query.parse(args, USAGE, "service", SERVICES)
    summary, rows = nearby_query.closest(world, _candidates(world, field, service), radius, limit)
    return {**summary, "service": service, "nearby": rows}
