"""Observe active loot windows and confirm ordinary item and coin collection."""

import math
from collections import Counter, deque

from wowcli.gameplay import inventory, loot_packets as packets
from wowcli.session import emit_data


LOOTABLE = 0x02
COMMANDS = {"loot-nearby", "loot-open", "loot-state", "loot-take", "loot-money", "loot-close"}
REPLIES = {packets.RESPONSE, packets.REMOVED, packets.RELEASED, packets.RELEASE_ALL,
           packets.MONEY_CLEARED, packets.MONEY_NOTIFY, packets.AREA_TARGETS}


class LootSession:
    def __init__(self):
        self.windows = {}
        self.source_guid = None
        self.requested = None
        self.response = None
        self.pending_windows = 0
        self.payouts = deque(maxlen=512)

    def clear_windows(self):
        self.windows.clear()
        self.source_guid = self.requested = self.response = None
        self.pending_windows = 0

    def request(self, source):
        self.requested = source
        self.response = None
        self.source_guid = source
        self.pending_windows = 0

    def _view(self, world, window):
        items = [
            dict(row, name=inventory.describe_item(world, 0, row["entry"], row["count"])["name"])
            for row in window["items"]
        ]
        return {**{field: window[field] for field in ("loot_type", "personal", "area", "money_copper", "currencies")},
                "source_guid": str(window["source_guid"]), "loot_guid": str(window["loot_guid"]), "items": items}

    def snapshot(self, world):
        return {"windows": [self._view(world, window) for window in self.windows.values()],
                "pending_windows": self.pending_windows}

    def _opened(self, world, window):
        if self.pending_windows:
            self.pending_windows -= 1
        source, loot = window["source_guid"], window["loot_guid"]
        if self.requested == source:
            self.response = "opened" if window["permitted"] else "rejected"
            self.requested = None
        if not window["permitted"]:
            if self.source_guid == source:
                self.source_guid = None
            world.emit("loot_response", ok=0, src=source, loot=loot)
            emit_data(world, "loot_window", {"status": "rejected", "source_guid": str(source)})
            return
        if not self.source_guid:
            self.source_guid = source
        self.windows[loot] = dict(window, removed=set())
        world.emit("loot_response", ok=1, src=source, loot=loot, items=len(window["items"]),
                   gold=window["money_copper"], ids=",".join(str(row["entry"]) for row in window["items"]) or "-")
        emit_data(world, "loot_window", {"status": "opened", **self._view(world, window)})

    def _released(self, source, loot):
        for key, window in list(self.windows.items()):
            if window["source_guid"] == source or key == loot:
                del self.windows[key]
        if self.requested == source:
            self.response = "rejected"
            self.requested = None
            self.pending_windows = 0
        if self.source_guid == source:
            self.source_guid = next((window["source_guid"] for window in self.windows.values()), None)

    def receive(self, world, opcode, reader_type, body):
        if opcode == packets.RESPONSE:
            self._opened(world, packets.decode_response(reader_type, body))
            return
        reader = reader_type(body)
        if opcode == packets.REMOVED:
            source, loot, slot = packets.decode_removed(reader)
            window = self.windows.get(loot)
            if window and window["source_guid"] == source:
                window["removed"].add(slot)
                for kind in ("items", "currencies"):
                    window[kind] = [row for row in window[kind] if row["slot"] != slot]
        elif opcode == packets.RELEASED:
            self._released(*packets.decode_released(reader))
        elif opcode == packets.RELEASE_ALL:
            self.clear_windows()
        elif opcode == packets.MONEY_CLEARED:
            window = self.windows.get(packets.decode_money_cleared(reader))
            if window:
                window["money_copper"] = 0
        elif opcode == packets.MONEY_NOTIFY:
            payment = packets.decode_money_notify(reader)
            self.payouts.append(payment)
            emit_data(world, "loot_money_received", payment)
        elif opcode == packets.AREA_TARGETS:
            self.pending_windows = packets.decode_area_count(reader) + 1


def _carried(player):
    counts = Counter()
    for _, _, _, entry, count in player.inventory():
        counts[entry] += count
    return counts


def _take(world, writer_type, selections):
    player = world.play
    before = _carried(player)
    world.inventory_failure = None
    request = [(window["loot_guid"], item["slot"]) for window, item in selections]
    world.send_packet(packets.STORE, packets.take_packet(writer_type, request))

    def verified():
        removed = [(window, item) for window, item in selections if item["slot"] in window["removed"]]
        expected = Counter()
        for _, item in removed:
            expected[item["entry"]] += item["count"]
        current = _carried(player)
        return {(window["loot_guid"], item["slot"]) for window, item in removed
                if current[item["entry"]] - before[item["entry"]] == expected[item["entry"]]}

    def finished():
        failure = world.inventory_failure
        return len(verified()) == len(selections) or (failure is not None and failure[0] != 0)

    player._wait(finished, 5.0)
    error = world.inventory_failure
    confirmed = verified()
    outcome = []
    for window, item in selections:
        loot, slot = window["loot_guid"], item["slot"]
        result = {"loot_guid": str(loot), "source_guid": str(window["source_guid"]), "slot": slot,
                  "entry": item["entry"], "count": item["count"]}
        if (loot, slot) in confirmed:
            result["status"] = "taken"
        elif error and error[0] and len(selections) == 1:
            result.update(status="rejected", **inventory.failure_details(error[0]))
        else:
            result["status"] = "unconfirmed"
        outcome.append(result)
    return outcome


def _money(world, money_field):
    state = world.loot_state
    windows = [window for window in state.windows.values() if window["money_copper"]]
    offered = sum(window["money_copper"] for window in windows)
    if not offered:
        return {"status": "empty", "offered_copper": 0, "received_copper": 0}
    player = world.play
    me = player.me()
    if me is None:
        raise ValueError("player state has not arrived yet")
    before = me.u64(money_field)
    state.payouts.clear()
    world.send_packet(packets.MONEY)

    def confirmed():
        return (state.payouts and all(window["money_copper"] == 0 for window in windows)
                and me.u64(money_field) - before == sum(row["received_copper"] for row in state.payouts))

    received = player._wait(confirmed, 5.0)
    return {"status": "taken" if received else "unconfirmed", "offered_copper": offered,
            "received_copper": me.u64(money_field) - before, "payouts": list(state.payouts)}


def _close(world, sources):
    state = world.loot_state
    for source in sorted(sources):
        world.loot_release(source)
    if not sources:
        return "already_closed"
    closed = world.play._wait(lambda: all(window["source_guid"] not in sources for window in state.windows.values()), 5.0)
    return "closed" if closed else "unconfirmed"


def _select(state, loot, slot):
    window = state.windows.get(loot)
    if window is None:
        raise ValueError("loot-take requires a loot GUID from an open window")
    item = next((row for row in window["items"] if row["slot"] == slot), None)
    if not item or not item["available"]:
        raise ValueError("that slot has no directly available item")
    return window, item


def _nearby(world, args):
    radius = float(args[0]) if args else 40.0
    if not math.isfinite(radius) or radius <= 0:
        raise ValueError("radius must be positive")
    sources = []
    for obj in world.play.objs.values():
        if obj.kind != "unit" or not obj.dynflags & LOOTABLE or not obj.position():
            continue
        distance = math.dist(world.pos, obj.position())
        if distance <= radius:
            sources.append({"source_guid": str(obj.guid), "entry": obj.entry,
                            "distance": round(distance, 2), "position": obj.position()})
    return {"sources": sorted(sources, key=lambda source: source["distance"])}


def collect_all(world, writer_type, wait, money_field, *, keep_incomplete=False):
    state = world.loot_state
    if not math.isfinite(wait) or wait < 0:
        raise ValueError("loot wait must be finite and non-negative")
    world.play._wait(lambda: bool(state.windows) and not state.pending_windows, wait)
    windows = list(state.windows.values())
    selections = [(window, item) for window in windows for item in window["items"] if item["available"]]
    items = _take(world, writer_type, selections) if selections else []
    money = _money(world, money_field)
    incomplete = any(row["status"] != "taken" for row in items) or money["status"] == "unconfirmed"
    status = "open" if keep_incomplete and incomplete else _close(
        world, {window["source_guid"] for window in state.windows.values()}
    )
    result = {"items": items, "money": money, "close_status": status}
    emit_data(world, "loot_all_result", result)
    count = sum(row["status"] == "taken" for row in items)
    world.emit("loot_all", windows=len(windows), items=count, gold=money["received_copper"])
    return result


def take_all(world, writer_type, wait, money_field):
    result = collect_all(world, writer_type, wait, money_field)
    return sum(row["status"] == "taken" for row in result["items"])


def execute(world, writer_type, command, args, money_field):
    state = world.loot_state
    if command in {"loot-nearby", "loot-close"}:
        valid = len(args) <= 1
    else:
        valid = len(args) == {"loot-open": 1, "loot-take": 2, "loot-state": 0, "loot-money": 0}[command]
    if not valid:
        raise ValueError(f"invalid arguments for {command}. Use help for the command syntax.")

    if command == "loot-nearby":
        result = _nearby(world, args)
    elif command == "loot-open":
        source = int(args[0])
        if not 0 < source <= 0xFFFFFFFFFFFFFFFF:
            raise ValueError("loot-open requires a valid source GUID")
        if world.play.is_dead():
            raise ValueError("the player must be alive")
        closed = _close(world, {window["source_guid"] for window in state.windows.values()})
        if closed == "unconfirmed":
            raise ValueError("the previous loot window is still open")
        world.loot_open(source)
        world.play._wait(lambda: state.response is not None and state.pending_windows == 0, 5.0)
        result = {"status": state.response or "unconfirmed", "source_guid": str(source), **state.snapshot(world)}
    elif command == "loot-take":
        selection = _select(state, int(args[0]), int(args[1]))
        result = _take(world, writer_type, [selection])[0]
    elif command == "loot-close":
        sources = {window["source_guid"] for window in state.windows.values()}
        if args:
            source = int(args[0])
            sources.intersection_update({source})
        result = {"status": _close(world, sources), **state.snapshot(world)}
    elif command == "loot-money":
        result = _money(world, money_field)
    else:
        result = state.snapshot(world)
    emit_data(world, command.replace("-", "_"), result)
