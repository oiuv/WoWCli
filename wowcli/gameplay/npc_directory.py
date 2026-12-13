"""Discover services from visible NPC flags before requesting creature names."""

import math

from wowcli.gameplay import auction, bank, black_market, item_upgrades, mail, merchant
from wowcli.gameplay import reforging, repair, transmog, transports, void_storage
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


def _query(args):
    radius = service = limit = None
    for arg in args:
        key, sep, value = arg.partition("=")
        if not sep and radius is None:
            try:
                radius = float(arg)
            except ValueError:
                raise ValueError(USAGE) from None
            if not math.isfinite(radius) or radius <= 0:
                raise ValueError("radius must be positive")
        elif sep and key == "service" and service is None:
            service = value.casefold().replace("-", "_")
            if service not in SERVICES:
                raise ValueError("choose a service from " + ", ".join(SERVICES))
        elif sep and key == "limit" and limit is None:
            if not value.isdecimal() or int(value) < 1:
                raise ValueError("limit must be a positive whole number")
            limit = int(value)
        else:
            raise ValueError(USAGE)
    return radius or 100.0, service, limit


def nearby(world, field, args):
    radius, service, limit = _query(args)
    frame = transports.passenger_frame(world)
    observer = frame.fields(world.transport_local) if frame else {}
    origin = observer.get("position", world.pos)
    matches = []
    for obj in world.play.objs.values():
        if obj.kind != "unit":
            continue
        flags = obj.u64(field)
        if not flags or (service and not flags & SERVICES[service]):
            continue
        available = {name: bool(flags & mask) for name, mask in SERVICES.items()}
        if not any(available.values()):
            continue
        projected = frame.project(obj) if frame else {}
        position = projected.get("position") or obj.position()
        if position is None:
            continue
        distance = math.dist(origin, position)
        if not math.isfinite(distance) or distance > radius:
            continue
        row = {"guid": str(obj.guid), "entry": obj.entry, "position": position, **projected,
               "distance": round(distance, 1), "alive": obj.alive(), **available}
        matches.append((distance, obj.guid, row))

    # Use full distances before rounding. Ask for each visible template at most once.
    matches.sort(key=lambda match: match[:2])
    rows = [row for _, _, row in matches[:limit]]
    discovery = world.quest_discovery
    discovery.prime_givers(world, dict.fromkeys(("unit", row["entry"]) for row in rows))
    for row in rows:
        row["name"] = (discovery.creatures.get(row["entry"]) or {}).get("name")
    return {"map": world.map_id, **observer, "radius": radius, "service": service,
            "matched": len(matches), "nearby": rows}
