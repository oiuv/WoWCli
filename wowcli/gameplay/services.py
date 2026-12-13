"""Ordinary NPC service interactions."""

import math
import struct
import time

from wowcli.gameplay import auction, auction_buyer, auction_sales, auction_scan, bank, black_market, flight_routes, item_upgrades, mail, merchant, reforging, repair, transmog, vendor_refunds, void_storage
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


TRAINER_LIST_REQUEST, TRAINER_LIST = 0x034B, 0x189F
TRAINER_BUY, TRAINER_BUY_FAILED = 0x0352, 0x042E
TRAINER_KNOWN, TRAINER_AVAILABLE = 0, 1
TAXI_STATUS_REQUEST, TAXI_STATUS = 0x02E1, 0x169E
ENABLE_TAXI = 0x0741
TAXI_LIST_REQUEST, TAXI_LIST = 0x02E3, 0x1E1A
NEW_TAXI_PATH, TAXI_REPLY, TAXI_OK = 0x141B, 0x02A7, 8
VENDOR_LIST_REQUEST, VENDOR_LIST = 0x02D8, 0x1AAE
BINDER_ACTIVATE, BIND_POINT_UPDATE, PLAYER_BOUND = 0x1248, 0x0E3B, 0x088E
BINDER_CONFIRM, SHOW_MAILBOX = 0x1287, 0x1F13
TRAINER_FLAG, FLIGHT_MASTER_FLAG, INNKEEPER_FLAG = 0x10, 0x2000, 0x10000
COMMANDS = {"npc-services", "trainer-list", "trainer-learn", "taxi-status", "taxi-learn", "taxi-list",
            "taxi-route", "taxi-take", "vendor-list", "home-location", "bind-home"}


def decode_trainer(reader):
    guid = PacketGuid()
    guid.masks(reader, (4, 5))
    count, title_length = reader.read_bits(19), reader.read_bits(11)
    guid.masks(reader, (6, 2, 7, 1, 3, 0))
    guid.seqs(reader, (4,))
    if count * 30 + title_length + 8 > reader.remaining():
        raise ValueError("invalid trainer list size")
    spells = []
    for _ in range(count):
        level, price, spell = reader.read_u8(), reader.read_u32(), reader.read_u32()
        prerequisites = [reader.read_u32() for _ in range(3)]
        skill, rank, state = reader.read_u32(), reader.read_u32(), reader.read_u8()
        spells.append({"spell_id": spell, "cost_copper": price, "required_level": level,
                       "required_spells": [item for item in prerequisites if item],
                       "required_skill": skill, "required_rank": rank, "state": state})
    title = reader.read_string(title_length).decode("utf-8", errors="replace")
    guid.seqs(reader, (6, 7, 1, 3))
    entry = reader.read_u32()
    guid.seqs(reader, (5, 0, 2))
    return {"guid": str(guid.value()), "entry": entry, "title": title,
            "trainer_type": reader.read_u32(), "spells": spells}


def decode_trainer_failure(reader):
    guid = PacketGuid()
    guid.masks(reader, (3, 0, 4, 7, 6, 1, 5, 2))
    guid.seqs(reader, (1, 2, 0, 3, 4))
    reason = reader.read_u32()
    guid.seqs(reader, (5, 6, 7))
    spell_id = reader.read_u32()
    return {"guid": str(guid.value()), "spell_id": spell_id, "reason": reason}


def decode_taxi_status(reader):
    guid = PacketGuid()
    guid.masks(reader, (6, 2, 7, 5, 4, 1))
    code = reader.read_bits(2)
    guid.masks(reader, (3, 0))
    guid.seqs(reader, (0, 5, 2, 1, 4, 6, 7, 3))
    if not guid.value() or reader.remaining():
        raise ValueError("invalid flight master status")
    return {"guid": str(guid.value()), "code": code, "known": {1: True, 3: False}.get(code)}


def decode_taxi(reader):
    guid = PacketGuid()
    reader.read_bit()
    guid.masks(reader, (3, 0, 4, 2, 1, 7, 6, 5))
    size = reader.read_bits(24)
    guid.seqs(reader, (0, 3))
    source = reader.read_u32()
    guid.seqs(reader, (5, 2, 6, 1, 7, 4))
    if size != reader.remaining():
        raise ValueError("invalid taxi node mask size")
    nodes = [
        offset * 8 + bit + 1
        for offset, value in enumerate(reader.read_string(size))
        for bit in range(8) if value & (1 << bit)
    ]
    return {"guid": str(guid.value()), "source": source, "known_nodes": nodes}


def decode_vendor(reader):
    guid = PacketGuid()
    guid.masks(reader, (5, 7, 1, 3, 6))
    count = reader.read_bits(18)
    if count > 255:
        raise ValueError("invalid merchant item count")
    extended_costs = []
    for _ in range(count):
        reader.read_bit()  # Unfiltered flag
        extended_costs.append(not reader.read_bit())
        reader.read_bit()  # Condition indicator
    guid.masks(reader, (4, 0, 2))
    reason = reader.read_u8()
    offers = []
    for extended in extended_costs:
        stock, price, offer_type = reader.read_i32(), reader.read_u32(), reader.read_u32()
        durability, display, bundle, entry = reader.read_i32(), reader.read_u32(), reader.read_u32(), reader.read_u32()
        extended_cost = reader.read_u32() if extended else None
        upgrade, slot = reader.read_u32(), reader.read_u32()
        offers.append({"slot": slot, "type": offer_type, "entry": entry, "stock": stock,
                       "price_copper": price, "bundle_count": bundle, "extended_cost": extended_cost,
                       "durability": durability, "display_id": display, "upgrade_id": upgrade})
    guid.seqs(reader, (3, 7, 0, 6, 2, 1, 4, 5))
    if reader.remaining():
        raise ValueError("invalid merchant reply trailer")
    return {"guid": str(guid.value()), "reason": reason, "offers": offers}


def decode_taxi_result(reader):
    return reader.read_bits(4)


def decode_new_node(_reader):
    return True


def decode_innkeeper(reader):
    # WorldPackets::Misc::BinderConfirm::Write in build 18414.
    guid = PacketGuid()
    guid.masks(reader, (4, 6, 2, 1, 5, 3, 0, 7))
    guid.seqs(reader, (6, 2, 5, 0, 4, 7, 1, 3))
    if reader.remaining():
        raise ValueError("unexpected innkeeper confirmation trailer")
    return guid.value()


def decode_mailbox(reader):
    if reader.remaining() != 8:
        raise ValueError("invalid mailbox GUID")
    return reader.read_u64()


def decode_bind_point(reader):
    position = [reader.read_f32() for _ in range(3)]
    return {"position": position, "area_id": reader.read_u32(), "map_id": reader.read_u32()}


def decode_player_bound(reader):
    guid = PacketGuid()
    guid.masks(reader, (2, 4, 0, 3, 6, 7, 5, 1))
    guid.seqs(reader, (6, 1, 2, 3, 4, 5, 7, 0))
    return {"npc_guid": str(guid.value()), "area_id": reader.read_u32()}


DECODERS = {
    BIND_POINT_UPDATE: decode_bind_point, PLAYER_BOUND: decode_player_bound,
    BINDER_CONFIRM: decode_innkeeper, SHOW_MAILBOX: decode_mailbox,
    TRAINER_LIST: decode_trainer, TRAINER_BUY_FAILED: decode_trainer_failure,
    TAXI_STATUS: decode_taxi_status, TAXI_LIST: decode_taxi, TAXI_REPLY: decode_taxi_result, NEW_TAXI_PATH: decode_new_node,
    VENDOR_LIST: decode_vendor, bank.SHOW_BANK: bank.decode_open,
    auction.HELLO: auction.decode_hello, auction.SEARCH_RESULT: auction.decode_search,
    auction_sales.OWN_LIST: auction.decode_listings, auction_sales.COMMAND_RESULT: auction_sales.decode_result,
    auction_buyer.BIDS_RESULT: auction.decode_listings, auction_scan.RESULT: auction_scan.decode_page,
    mail.UNREAD_RESULT: mail.decode_unread, mail.ARRIVAL: mail.decode_arrival,
    mail.LIST_RESULT: mail.decode_list, mail.RESULT: mail.decode_result,
    **merchant.DECODERS,
    **vendor_refunds.DECODERS,
}


class NpcServices:
    def __init__(self):
        self.replies = {}
        self.taxi_arrival = None
        self.taxi_legs_remaining = 0
        self.taxi_next_spline_by = 0.0
        self.auction_search_ready_at = 0.0
        self.latest_auction_search = None
        self.buyback_counts = {}

    def receive(self, opcode, reader):
        self.replies[opcode] = DECODERS[opcode](reader)
        if opcode == TAXI_REPLY:
            if self.replies[opcode] == TAXI_OK:
                self.taxi_next_spline_by = time.monotonic() + 8.0
            else:
                self.taxi_arrival = None
                self.taxi_legs_remaining = 0
                self.taxi_next_spline_by = 0.0
        elif opcode == auction_scan.RESULT:
            self.auction_search_ready_at = time.monotonic() + self.replies[opcode]["delay_ms"] / 1000
        elif opcode == auction.SEARCH_RESULT:
            self.auction_search_ready_at = time.monotonic() + self.replies[opcode]["search_delay_ms"] / 1000

    def list_nearby(self, world, field, radius):
        service_flags = (TRAINER_FLAG | FLIGHT_MASTER_FLAG | INNKEEPER_FLAG | merchant.VENDOR_FLAG
                         | bank.BANKER_FLAG | auction.AUCTIONEER_FLAG | repair.REPAIR_FLAG | reforging.NPC_FLAG
                         | transmog.NPC_FLAG | void_storage.NPC_FLAG | black_market.NPC_FLAG)
        found = []
        for obj in world.play.objs.values():
            if obj.kind != "unit" or not obj.position():
                continue
            flags = obj.u32(field)
            item_upgrade = bool(obj.u32(field + 1) & item_upgrades.NPC_FLAG2)
            distance = math.dist(world.pos, obj.position())
            if distance > radius or not (flags & service_flags or item_upgrade):
                continue
            found.append({"guid": str(obj.guid), "entry": obj.entry, "position": obj.position(),
                          "distance": round(distance, 1), "trainer": bool(flags & TRAINER_FLAG),
                          "flightmaster": bool(flags & FLIGHT_MASTER_FLAG),
                          "repair": bool(flags & repair.REPAIR_FLAG), "reforge": bool(flags & reforging.NPC_FLAG),
                          "transmog": bool(flags & transmog.NPC_FLAG), "item_upgrade": item_upgrade,
                          "vault": bool(flags & void_storage.NPC_FLAG), "black_market": bool(flags & black_market.NPC_FLAG),
                          "vendor": bool(flags & merchant.VENDOR_FLAG), "banker": bool(flags & bank.BANKER_FLAG),
                          "auctioneer": bool(flags & auction.AUCTIONEER_FLAG), "innkeeper": bool(flags & INNKEEPER_FLAG)})
        for item in found:
            item["name"] = (world.quest_discovery.creature(world, item["entry"]) or {}).get("name")
        return sorted(found, key=lambda item: item["distance"])

    def open_trainer(self, world, encode, npc):
        self.replies.pop(TRAINER_LIST, None)
        request = encode(npc.guid, (0, 2, 7, 6, 1, 4, 5, 3), (3, 6, 7, 5, 1, 0, 2, 4))
        world.send_packet(TRAINER_LIST_REQUEST, request)
        if not world.play._wait(lambda: self.replies.get(TRAINER_LIST, {}).get("guid") == str(npc.guid), 5.0):
            raise ValueError("trainer list not received")
        return self.replies[TRAINER_LIST]

    def learn(self, world, encode, npc, menu, spell_id):
        offer = next((row for row in menu["spells"] if row["spell_id"] == spell_id), None)
        result = {"trainer": menu["entry"], "spell_id": spell_id}
        if offer is None:
            return dict(result, status="not_offered")
        result["cost_copper"] = offer["cost_copper"]
        if offer["state"] == TRAINER_KNOWN:
            return dict(result, status="already_known")
        if offer["state"] != TRAINER_AVAILABLE:
            return dict(result, status="unavailable")

        known_before = world.play.known_spells.copy()
        self.replies.pop(TRAINER_BUY_FAILED, None)
        guid = encode(npc.guid, (1, 4, 0, 6, 3, 2, 5, 7), (3, 1, 4, 7, 0, 5, 6, 2))
        world.send_packet(TRAINER_BUY, struct.pack("<II", spell_id, menu["entry"]) + guid)
        try:
            updated = self.open_trainer(world, encode, npc)
        except ValueError:
            updated = None

        failed = self.replies.get(TRAINER_BUY_FAILED)
        if failed and failed["guid"] == str(npc.guid) and failed["spell_id"] == spell_id:
            return dict(result, status="rejected", reason=failed["reason"])

        learned_spells = world.play.known_spells - known_before
        learned_offer = updated and any(
            row["spell_id"] == spell_id and row["state"] == TRAINER_KNOWN for row in updated["spells"]
        )
        if learned_offer or spell_id in learned_spells:
            return dict(result, status="learned", observed_new_spells=sorted(learned_spells))
        return dict(result, status="unconfirmed")

    def open_vendor(self, world, encode, npc):
        self.replies.pop(VENDOR_LIST, None)
        request = encode(npc.guid, (6, 7, 3, 1, 2, 0, 4, 5), (0, 7, 1, 6, 4, 3, 5, 2))
        world.send_packet(VENDOR_LIST_REQUEST, request)
        if not world.play._wait(lambda: self.replies.get(VENDOR_LIST, {}).get("guid") == str(npc.guid), 5.0):
            raise ValueError("merchant list not received")
        return self.replies[VENDOR_LIST]

    def purchase_offer(self, world, encode, npc, item, slot=None):
        offers = self.open_vendor(world, encode, npc)["offers"]
        candidates = [offer for offer in offers if offer["type"] == 1 and offer["entry"] == item]
        if slot is not None:
            candidates = [offer for offer in candidates if offer["slot"] == slot]
        if not candidates:
            raise ValueError("merchant does not list that item at the requested slot")
        if len(candidates) > 1:
            raise ValueError("merchant has multiple offers for this item; use vendor-list and provide slot=")
        return candidates[0]

    def taxi_status(self, world, encode, npc_flags, entry):
        # Opening the ordinary taxi menu can learn a node. Query the visible
        # flight master directly, without walking up or opening the menu.
        npc = world.play.nearest(entry, ("unit",), pred=lambda obj: bool(obj.u32(npc_flags) & FLIGHT_MASTER_FLAG))
        if not npc:
            return {"status": "not_visible", "entry": entry, "known": None}
        self.replies.pop(TAXI_STATUS, None)
        request = encode(npc.guid, (7, 4, 1, 3, 0, 5, 2, 6), (7, 1, 5, 2, 4, 0, 6, 3))
        world.send_packet(TAXI_STATUS_REQUEST, request)
        if not world.play._wait(lambda: self.replies.get(TAXI_STATUS, {}).get("guid") == str(npc.guid), 5.0):
            return {"status": "unconfirmed", "entry": entry, "guid": str(npc.guid), "known": None}
        result = dict(self.replies[TAXI_STATUS], status="received", entry=entry)
        if result["known"] is False:
            result["learn_command"] = f"taxi-learn {entry}"
        return result

    def learn_taxi(self, world, encode, npc_flags, entry):
        before = self.taxi_status(world, encode, npc_flags, entry)
        result = {"entry": entry, "guid": before.get("guid"), "known": before["known"], "request_sent": False}
        if before["known"] is True:
            return dict(result, status="already_known")
        if before["known"] is None:
            return dict(result, status="not_visible" if before["status"] == "not_visible" else "unconfirmed")

        guid = int(before["guid"])
        npc = world.play.goto_object("taxi-learn", [str(entry)], entry, ("unit",), 3.5, 90.0, 15.0,
                                     pred=lambda obj: obj.guid == guid and bool(obj.u32(npc_flags) & FLIGHT_MASTER_FLAG))
        if not npc or npc.guid != guid:
            return dict(result, status="not_visible")
        self.replies.pop(TAXI_STATUS, None)
        self.replies.pop(NEW_TAXI_PATH, None)
        world.send_packet(ENABLE_TAXI, encode(guid, (3, 1, 6, 0, 4, 7, 2, 5), (1, 6, 3, 0, 4, 5, 7, 2)))

        # SMSG_NEW_TAXI_PATH has no GUID. Only the matching node status proves the unlock.
        def received():
            return self.replies.get(TAXI_STATUS, {}).get("guid") == before["guid"]

        matched = world.play._wait(received, 5.0)
        known = self.replies[TAXI_STATUS]["known"] if matched else None
        result.update(request_sent=True, known=known, new_path=NEW_TAXI_PATH in self.replies)
        return dict(result, status="learned" if known else "unconfirmed")

    def open_taxi(self, world, encode, npc):
        self.replies.pop(TAXI_LIST, None)
        self.replies.pop(NEW_TAXI_PATH, None)
        request = encode(npc.guid, (7, 1, 0, 4, 2, 5, 6, 3), (0, 3, 7, 5, 2, 6, 4, 1))
        world.send_packet(TAXI_LIST_REQUEST, request)
        world.play._wait(lambda: TAXI_LIST in self.replies or NEW_TAXI_PATH in self.replies, 5.0)
        if NEW_TAXI_PATH in self.replies and TAXI_LIST not in self.replies:
            world.send_packet(TAXI_LIST_REQUEST, request)
            world.play._wait(lambda: TAXI_LIST in self.replies, 5.0)
        result = self.replies.get(TAXI_LIST)
        if not result or result["guid"] != str(npc.guid):
            raise ValueError("flight map not received")
        return dict(result, discovered=NEW_TAXI_PATH in self.replies)

    def taxi_nodes(self, world, known):
        return [{"id": node, **self.client_record(world, "taxi-node", node)} for node in known]

    def taxi_route(self, world, menu, requested, *, allow_direct=False):
        numeric = requested.isdecimal()
        source = menu["source"]
        known = menu["known_nodes"]
        nodes = self.taxi_nodes(world, known)
        destination = int(requested) if numeric else flight_routes.resolve_destination(nodes, requested)
        if destination == source or destination not in known:
            raise ValueError("destination must be a different known flight node")
        try:
            edges = world.client_catalog.taxi_edges()
        except FileNotFoundError as exc:
            if not (allow_direct and numeric):
                raise ValueError("flight routing requires the extracted TaxiPath.dbc") from exc
            path, price = [source, destination], None
        except (OSError, struct.error) as exc:
            raise ValueError(f"cannot read TaxiPath.dbc: {exc}") from exc
        else:
            route = flight_routes.cheapest_route(edges, known, source, destination)
            if route is None:
                raise ValueError("no route through known flight nodes")
            path, price = route
        names = {row["id"]: row.get("name") for row in nodes}
        return {"source": source, "destination": destination, "path": path,
                "nodes": [{"id": node, "name": names[node]} for node in path],
                "base_fare_copper": price}

    def awaiting_taxi_spline(self):
        return time.monotonic() < self.taxi_next_spline_by

    def finish_taxi_spline(self, map_id, position):
        self.taxi_legs_remaining -= 1
        if self.taxi_arrival:
            # A cross-map leg can have more than one spline. Compare the
            # actual endpoint to the destination instead of counting splines.
            arrival = self.taxi_arrival
            continues = map_id != arrival["map"] or math.dist(position, arrival["position"]) > 35
        else:
            continues = self.taxi_legs_remaining > 0
        if continues:
            self.taxi_next_spline_by = time.monotonic() + 8.0
        else:
            self.taxi_next_spline_by = 0.0
            self.taxi_arrival = None
            self.taxi_legs_remaining = 0

    def take_taxi(self, world, npc, route):
        self.replies.pop(TAXI_REPLY, None)
        path = route["path"]
        self.taxi_legs_remaining = len(path) - 1
        self.taxi_arrival = None
        if len(path) > 2:
            arrival = self.client_record(world, "taxi-node", path[-1])
            if "map" in arrival and "position" in arrival:
                self.taxi_arrival = arrival
        if len(path) == 2:
            world.taxi(*path, npc.guid)
        else:
            world.taxi_express(path, npc.guid)
        if not world.play._wait(lambda: TAXI_REPLY in self.replies, 5.0):
            return dict(route, status="unconfirmed", result=None)
        result = self.replies[TAXI_REPLY]
        return dict(route, status="accepted" if result == TAXI_OK else "rejected", result=result)

    def home_location(self, world):
        location = self.replies.get(BIND_POINT_UPDATE)
        if location is None:
            return {"status": "unknown"}
        area = self.client_record(world, "area", location["area_id"])
        return dict(location, status="known", area_name=area.get("name"))

    def bind_home(self, world, encode, npc):
        previous = self.replies.get(BIND_POINT_UPDATE)
        self.replies.pop(PLAYER_BOUND, None)
        guid = str(npc.guid)
        request = encode(npc.guid, (0, 5, 4, 7, 6, 2, 1, 3), (0, 4, 2, 3, 7, 1, 5, 6))

        def confirmed():
            location = self.replies.get(BIND_POINT_UPDATE)
            bound = self.replies.get(PLAYER_BOUND)
            return (location is not None and location is not previous and bound is not None
                    and bound["npc_guid"] == guid and bound["area_id"] == location["area_id"])

        world.send_packet(BINDER_ACTIVATE, request)
        result = {"npc_entry": npc.entry, "npc_guid": guid}
        if not world.play._wait(confirmed, 5.0):
            return dict(result, status="unconfirmed")
        return dict(result, status="bound", home=self.home_location(world))

    def client_record(self, world, kind, record_id):
        try:
            return world.client_catalog.lookup(kind, record_id) or {}
        except (OSError, ValueError, struct.error):
            return {}

    def execute(self, world, encode, npc_flags, command, args):
        if command == "home-location":
            if args:
                raise ValueError("usage: home-location")
            data = self.home_location(world)
        elif command in ("taxi-status", "taxi-learn"):
            if len(args) != 1 or not args[0].isdecimal() or not 0 < int(args[0]) <= 0xFFFFFFFF:
                raise ValueError(f"usage: {command} NPC_ENTRY")
            action = self.taxi_status if command == "taxi-status" else self.learn_taxi
            data = action(world, encode, npc_flags, int(args[0]))
        elif command == "npc-services":
            if len(args) > 1:
                raise ValueError("usage: npc-services [RADIUS]")
            radius = float(args[0]) if args else 100.0
            if not math.isfinite(radius) or radius <= 0:
                raise ValueError("radius must be positive")
            data = {"nearby": self.list_nearby(world, npc_flags, radius)}
        else:
            if command in {"taxi-route", "taxi-take"}:
                if len(args) < 2:
                    raise ValueError(f"usage: {command} NPC_ENTRY NODE_ID_OR_NAME")
                requested_node = " ".join(args[1:])
                if len(requested_node) > 1 and requested_node[0] == requested_node[-1] == '"':
                    requested_node = requested_node[1:-1].strip()
                if not requested_node:
                    raise ValueError("flight destination is required")
            elif len(args) != (2 if command == "trainer-learn" else 1):
                suffix = " and a spell ID" if command == "trainer-learn" else ""
                raise ValueError(f"{command} requires an NPC entry{suffix}")
            entry = int(args[0])
            target = int(args[1]) if command == "trainer-learn" else None
            if entry <= 0 or (target is not None and not 0 < target <= 0xFFFFFFFF):
                raise ValueError("NPC entry and target ID must be positive IDs")
            flag = {"trainer-list": TRAINER_FLAG, "trainer-learn": TRAINER_FLAG,
                    "vendor-list": merchant.VENDOR_FLAG, "taxi-list": FLIGHT_MASTER_FLAG,
                    "taxi-route": FLIGHT_MASTER_FLAG, "taxi-take": FLIGHT_MASTER_FLAG,
                    "bind-home": INNKEEPER_FLAG}[command]
            npc = world.play.goto_object(command, args, entry, ("unit",), 3.5, 90.0, 15.0,
                                         pred=lambda obj: bool(obj.u32(npc_flags) & flag))
            if flag == INNKEEPER_FLAG:
                data = self.bind_home(world, encode, npc)
            elif flag == TRAINER_FLAG:
                data = self.open_trainer(world, encode, npc)
                if command == "trainer-learn":
                    data = self.learn(world, encode, npc, data, target)
                else:
                    for spell in data["spells"]:
                        record = self.client_record(world, "spell", spell["spell_id"])
                        spell["name"] = record.get("name")
            elif flag == merchant.VENDOR_FLAG:
                data = dict(self.open_vendor(world, encode, npc), entry=npc.entry)
                data["offers"] = [merchant.describe_offer(world, offer) for offer in data["offers"]]
            else:
                data = self.open_taxi(world, encode, npc)
                if command == "taxi-list":
                    data["nodes"] = self.taxi_nodes(world, data["known_nodes"])
                else:
                    route = self.taxi_route(world, data, requested_node, allow_direct=command == "taxi-take")
                    data = self.take_taxi(world, npc, route) if command == "taxi-take" else route
        emit_data(world, command.replace("-", "_"), data)
