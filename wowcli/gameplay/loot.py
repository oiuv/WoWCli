"""Observe active loot windows and confirm ordinary item and coin collection."""

import math
import struct
from collections import Counter, deque
from dataclasses import dataclass
from time import monotonic

from wowcli.gameplay import dialogue_text, inventory, loot_packets as packets, master_loot
from wowcli.gameplay.currencies import observed_balance
from wowcli.session import emit_data, recent_events


LOOTABLE = 0x02
CORPSE_LOOT = 1
HAS_LOOT = 0x04
COMMANDS = {"loot-nearby", "loot-open", "loot-state", "loot-take", "loot-money", "loot-close",
            "loot-assignments"} | master_loot.COMMANDS
REPLIES = {packets.ASSIGNMENT, packets.RESPONSE, packets.REMOVED, packets.RELEASED, packets.RELEASE_ALL,
           packets.MONEY_CLEARED, packets.MONEY_NOTIFY, packets.AREA_TARGETS, packets.MASTER_LIST, packets.ITEM_PUSH}


class LootSession:
    def __init__(self):
        self.windows = {}
        self.source_guid = None
        self.requested = None
        self.response = None
        self.pending_windows = 0
        self.payouts = deque(maxlen=512)
        self.item_flags = {}
        self.master = master_loot.MasterLoot()
        self.assignments = deque(maxlen=50)

    def receive_item_flags(self, reader):
        header = packets.decode_item_flags(reader)
        if header is not None:
            entry, flags = header
            self.item_flags[entry] = flags

    def clear_windows(self):
        self.windows.clear()
        self.source_guid = self.requested = self.response = None
        self.pending_windows = 0

    def leave_map(self):
        self.clear_windows()
        self.master.candidates.clear()
        self.assignments.clear()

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
        currencies = [dict(row, available=row["slot_type"] in packets.AVAILABLE,
                           name=world.currency_wallet.name(world, row["currency_id"])) for row in window["currencies"]]
        return {**{field: window[field] for field in ("loot_type", "personal", "area", "money_copper")},
                "source_guid": str(window["source_guid"]), "loot_guid": str(window["loot_guid"]),
                "items": items, "currencies": currencies}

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

    def _assignment(self, world, reader):
        source, looter, master = packets.decode_assignment(reader)
        roster_master, names = master_loot.roster(world)
        unit = world.play.objs.get(source)
        who = master or looter
        row = {"source_guid": str(source), "entry": unit.entry if unit else None,
               "looter_guid": str(looter) if looter else None, "master_guid": str(master) if master else None,
               "name": names.get(str(who)), "is_self": who == world.char_guid if who else None,
               "roster_master_guid": roster_master}
        self.assignments.append(row)
        emit_data(world, "loot_assignment", row)

    def receive(self, world, opcode, reader_type, body):
        if opcode == packets.RESPONSE:
            self._opened(world, packets.decode_response(reader_type, body))
            return
        reader = reader_type(body)
        if opcode == packets.ASSIGNMENT:
            self._assignment(world, reader)
        elif opcode in {packets.MASTER_LIST, packets.ITEM_PUSH}:
            self.master.receive(world, opcode, reader)
        elif opcode == packets.REMOVED:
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


def _history_sources(world, windows):
    if getattr(world, "instance_journal", None) is None:
        return None, set()
    sources = set()
    for window in windows:
        source = window["source_guid"]
        obj = world.play.objs.get(source)
        if window["loot_type"] == CORPSE_LOOT and obj is not None and obj.kind in {"unit", "go"}:
            sources.add(source)
    return world.instance_progress.visit_token, sources


def _drop(window, item):
    return {"loot_guid": str(window["loot_guid"]), "source_guid": str(window["source_guid"]),
            "slot": item["slot"], "entry": item["entry"], "count": item["count"]}


def _loot_error(world):
    failure = world.inventory_failure
    return failure[0] if failure and failure[0] and failure[1] == (0, 0) else None


def _take(world, writer_type, selections, *, timeout=5.0):
    player = world.play
    visit_token, sources = _history_sources(world, [window for window, _ in selections])
    before = inventory.carried_counts(player)
    world.inventory_failure = None
    request = [(window["loot_guid"], item["slot"]) for window, item in selections]
    world.send_packet(packets.STORE, packets.take_packet(writer_type, request))

    def verified():
        removed = [(window, item) for window, item in selections if item["slot"] in window["removed"]]
        expected = Counter()
        for _, item in removed:
            expected[item["entry"]] += item["count"]
        current = inventory.carried_counts(player)
        return {(window["loot_guid"], item["slot"]) for window, item in removed
                if current[item["entry"]] - before[item["entry"]] == expected[item["entry"]]}

    # A bulk request can report a failed item before later successful bag updates.
    # The failure packet has no loot GUID or slot.
    player._wait(lambda: len(verified()) == len(selections) or (len(selections) == 1 and _loot_error(world)), timeout)
    confirmed = verified()
    code = _loot_error(world) if len(confirmed) < len(selections) else None
    error = inventory.failure_details(code) if code is not None else None
    outcome = []
    for window, item in selections:
        loot, slot = window["loot_guid"], item["slot"]
        result = _drop(window, item)
        if (loot, slot) in confirmed:
            result["status"] = "taken"
        elif error and len(selections) == 1:
            result.update(status="rejected", **error)
        else:
            result["status"] = "unconfirmed"
        outcome.append(result)
    if sources:
        recorded = [
            dict(row, name=inventory.describe_item(world, 0, row["entry"], row["count"])["name"])
            for row in outcome if row["status"] == "taken" and int(row["source_guid"]) in sources
        ]
        world.instance_progress.observe_loot(world, visit_token, "items", recorded)
    return outcome, error


def _currency_drop(window, row):
    return {"loot_guid": str(window["loot_guid"]), "source_guid": str(window["source_guid"]),
            "slot": row["slot"], "currency_id": row["currency_id"], "count": row["count"]}


def _take_currency(world, writer, window, row):
    loot_guid, slot, currency_id = window["loot_guid"], row["slot"], row["currency_id"]
    wallet = world.currency_wallet
    result = dict(_currency_drop(window, row), name=wallet.name(world, currency_id))
    if world.loot_state.windows.get(loot_guid) is not window or row not in window["currencies"]:
        return dict(result, status="not_available", request_sent=False, slot_removed=False, received_count=None)

    visit_token, sources = _history_sources(world, [window])
    before = observed_balance(wallet, currency_id)
    _, revision = wallet.observation(currency_id)
    world.inventory_failure = None
    world.send_packet(packets.STORE, packets.take_packet(writer, [(loot_guid, slot)]))

    def acknowledged():
        return slot in window["removed"] and wallet.observation(currency_id)[1] > revision

    world.play._wait(lambda: acknowledged() or _loot_error(world), 5.0)
    after, updated = wallet.observation(currency_id)
    removed = slot in window["removed"]
    received = after - before if removed and updated > revision and before is not None and after is not None else None
    error = _loot_error(world)
    if removed:
        status = "taken" if received is not None and received > 0 else "consumed"
    elif error:
        status = "rejected"
        result.update(inventory.failure_details(error))
    else:
        status = "unconfirmed"
    result.update(status=status, request_sent=True, slot_removed=removed, balance_before=before,
                  balance_after=observed_balance(wallet, currency_id), received_count=received)
    if status == "taken" and window["source_guid"] in sources:
        record = {field: result[field] for field in ("currency_id", "name", "source_guid", "loot_guid", "slot",
                                                     "received_count")}
        world.instance_progress.observe_loot(world, visit_token, "currencies", [record])
    return result


def _money(world, money_field):
    state = world.loot_state
    windows = [window for window in state.windows.values() if window["money_copper"]]
    offered = sum(window["money_copper"] for window in windows)
    if not offered:
        return {"status": "empty", "offered_copper": 0, "received_copper": 0}
    visit_token, sources = _history_sources(world, windows)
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
    result = {"status": "taken" if received else "unconfirmed", "offered_copper": offered,
              "received_copper": me.u64(money_field) - before, "payouts": list(state.payouts)}
    if sources and received and result["received_copper"] > 0 and sources == {
        window["source_guid"] for window in windows
    }:
        record = dict(result, source_guids=[str(guid) for guid in sorted(sources)])
        world.instance_progress.observe_loot(world, visit_token, "money", [record])
    return result


def _close(world, sources, *, timeout=5.0):
    state = world.loot_state
    for source in sorted(sources):
        world.loot_release(source)
    if not sources:
        return "already_closed"
    closed = world.play._wait(lambda: all(window["source_guid"] not in sources for window in state.windows.values()), timeout)
    return "closed" if closed else "unconfirmed"


def collect_processing_window(world, writer, window, deadline):
    """Collect one profession window and release it only after confirming its drops."""
    products, errors = [], []
    for item in window["items"][:]:
        wait = min(5.0, deadline - monotonic())
        if (wait <= 0 or not item["available"]
                or world.loot_state.windows.get(window["loot_guid"]) is not window):
            break
        rows, error = _take(world, writer, [(window, item)], timeout=wait)
        products.extend(dict(row, name=inventory.describe_item(world, 0, row["entry"], row["count"])["name"])
                        for row in rows)
        if error:
            errors.append(error)
        if rows[0]["status"] != "taken":
            break
    result = {"loot_status": "open", "products": products, "inventory_errors": errors}
    remaining = deadline - monotonic()
    complete = (not window["items"] and not window["money_copper"] and not window["currencies"]
                and all(row["status"] == "taken" for row in products))
    if world.loot_state.windows.get(window["loot_guid"]) is not window:
        # The realm releases a container immediately after storing its final product.
        result["loot_status"] = "closed" if complete else "unconfirmed"
    elif complete and remaining > 0:
        result["loot_status"] = _close(world, {window["source_guid"]}, timeout=min(5.0, remaining))
    return result


def _select(state, loot, slot):
    window = state.windows.get(loot)
    if window is None:
        raise ValueError("loot-take requires a loot GUID from an open window")
    for row in window["items"]:
        if row["slot"] == slot and row["available"]:
            return window, row
    for row in window["currencies"]:
        if row["slot"] == slot and row["slot_type"] in packets.AVAILABLE:
            return window, row
    raise ValueError("that slot has no directly available item or currency")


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


def _collect_items(world, writer_type, selections, priority_entry):
    # Inventory failures carry no loot slot. Isolate each requested drop so a rejection
    # for an incidental item cannot end collection or consume the last free slot first.
    if priority_entry is None:
        rows, error = _take(world, writer_type, selections) if selections else ([], None)
        return rows, [error] if error else []
    results, errors, other = [], [], []
    for window, item in selections:
        if item["entry"] != priority_entry:
            other.append((window, item))
            continue
        rows, error = _take(world, writer_type, [(window, item)])
        results.extend(rows)
        if error:
            errors.append(error)
            if _capacity_error(error):
                return results, errors
    if other:
        rows, error = _take(world, writer_type, other)
        results.extend(rows)
        if error:
            errors.append(error)
    return results, errors


def _capacity_error(row):
    return row.get("inventory_reason") in ("inventory_full", "bag_full", "item_limit", "carried_category_limit")


@dataclass(frozen=True)
class CollectionLoot:
    entry: int
    policy: str = "all"

    def __post_init__(self):
        if self.policy not in ("all", "target"):
            raise ValueError("collect loot must be all or target")


class CollectionBlocked(Exception):
    def __init__(self, item):
        self.item = item
        super().__init__(item["inventory_reason"])


def collect_all(world, writer_type, wait, money_field, *, keep_incomplete=False, collection=None):
    state = world.loot_state
    if not math.isfinite(wait) or wait < 0:
        raise ValueError("loot wait must be finite and non-negative")
    world.play._wait(lambda: bool(state.windows) and not state.pending_windows, wait)
    windows = list(state.windows.values())
    selections, skipped = [], []
    currency_slots, skipped_currencies = [], []
    target_only = collection is not None and collection.policy == "target"
    for window in windows:
        for item in window["items"]:
            if not item["available"]:
                continue
            if target_only and item["entry"] != collection.entry:
                skipped.append(_drop(window, item))
            else:
                selections.append((window, item))
        for row in window.get("currencies", ()):
            if row["slot_type"] in packets.AVAILABLE:
                if target_only:
                    skipped_currencies.append(_currency_drop(window, row))
                else:
                    currency_slots.append((window, row))

    items, errors = _collect_items(world, writer_type, selections, collection.entry if collection else None)
    currency_results = []
    for window, row in currency_slots:
        result = _take_currency(world, writer_type, window, row)
        currency_results.append(result)
        if result["status"] == "unconfirmed":
            break
    money = _money(world, money_field)
    count = sum(row["status"] == "taken" for row in items)
    received = count > 0 or money["status"] == "taken" or any(row["status"] == "taken" for row in currency_results)
    retry = (count < len(items) or money["status"] == "unconfirmed"
             or any(not row["slot_removed"] for row in currency_results))
    incomplete = retry or any(row["received_count"] is None or row["received_count"] < row["count"]
                              for row in currency_results)
    if incomplete:
        status = "partial" if received else "rejected" if errors else "unconfirmed"
    else:
        status = "taken" if received else "empty"
    close_status = "open" if keep_incomplete and retry and state.windows else _close(
        world, {window["source_guid"] for window in state.windows.values()}
    )
    result = {"status": status, "items": items, "currencies": currency_results, "money": money,
              "inventory_errors": errors, "close_status": close_status}
    if collection:
        result.update(loot_policy=collection.policy, collection_entry=collection.entry, skipped_items=skipped,
                      skipped_currencies=skipped_currencies)
    emit_data(world, "loot_all_result", result)
    world.emit("loot_all", windows=len(windows), items=count, gold=money["received_copper"])
    return result


def take_all(world, writer_type, wait, money_field, *, collection=None):
    result = collect_all(world, writer_type, wait, money_field, collection=collection)
    for row in result["items"]:
        if collection and row["entry"] == collection.entry and _capacity_error(row):
            raise CollectionBlocked(row)
    return sum(row["status"] == "taken" for row in result["items"])


def _carried_at(player, bag, slot):
    return next((item for item in player.inventory() if item[:2] == (bag, slot)), None)


def _wrapped(world, guid, field):
    item = world.play.objs.get(guid)
    return bool(item and item.u32(field) & inventory.WRAPPED)


def _openable(world, writer_type, guid, entry):
    state = world.loot_state
    if entry not in state.item_flags:
        world.send_packet(dialogue_text.REQUEST_HOTFIX,
                          dialogue_text.encode_hotfix(writer_type, guid, entry, packets.ITEM_SPARSE_HASH))
        world.play._wait(lambda: entry in state.item_flags, 3.0)
    if entry in state.item_flags:
        return bool(state.item_flags[entry] & HAS_LOOT)
    try:
        record = world.client_catalog.lookup("item", entry)
    except (OSError, ValueError, struct.error):
        record = None
    if record is None:
        raise ValueError("item template flags unavailable from realm and client data")
    return record["opens_loot"]


def open_item(world, writer_type, dynamic_field, args, options):
    if len(args) != 2 or options.keys() - {"timeout"}:
        raise ValueError("usage: open-item BAG SLOT [timeout=SECONDS]")
    bag, slot = map(int, args)
    if not 0 <= bag <= 255 or not 0 <= slot <= 255:
        raise ValueError("bag and slot must fit in one byte")
    timeout = float(options.get("timeout", 5))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("open-item timeout must be finite and positive")
    player, state = world.play, world.loot_state
    carried = _carried_at(player, bag, slot)
    if carried is None or not carried[3]:
        raise ValueError("no loaded item at the requested bag and slot")
    _, _, guid, entry, _ = carried
    identity = {"item_id": entry, "item_guid": str(guid), "bag": bag, "slot": slot}

    def windows():
        return [state._view(world, row) for row in state.windows.values() if row["source_guid"] == guid]

    if windows():
        emit_data(world, "open_item", dict(identity, status="already_open", windows=windows()))
        return
    wrapped = _wrapped(world, guid, dynamic_field)
    if not wrapped:
        if not _openable(world, writer_type, guid, entry):
            raise ValueError("this item does not open a loot window")
        closed = _close(world, {window["source_guid"] for window in state.windows.values()})
        if closed == "unconfirmed":
            raise ValueError("the previous loot window is still open")
    current = _carried_at(player, bag, slot)
    if current is None or current[2:4] != (guid, entry) or _wrapped(world, guid, dynamic_field) != wrapped:
        raise ValueError("the item in the requested slot changed")

    def rejection():
        failure = world.inventory_failure
        if failure and failure[0] and (guid in failure[1] or failure[1] == (0, 0)):
            return inventory.failure_details(failure[0])
        return None

    def unwrapped():
        item = player.objs.get(guid)
        return item if wrapped and item and item.entry and not item.u32(dynamic_field) & inventory.WRAPPED else None

    world.inventory_failure = None
    if not wrapped:
        state.request(guid)
    world.send_packet(packets.OPEN_ITEM, bytes((bag, slot)))
    player._wait(lambda: (not wrapped and state.response is not None) or rejection() or unwrapped(), timeout)
    error, gift = rejection(), unwrapped()
    if gift is not None:
        result = {"status": "unwrapped", "unwrapped_item_id": gift.entry}
    elif error:
        result = dict(error, status="rejected")
    else:
        result = {"status": state.response if not wrapped and state.response else "unconfirmed"}
    if state.requested == guid:
        state.requested = None
        if state.source_guid == guid:
            state.source_guid = None
    emit_data(world, "open_item", dict(identity, **result, windows=windows()))


def execute(world, writer_type, command, args, money_field):
    state = world.loot_state
    if command == "loot-assignments":
        rows = state.assignments
        if args and not args[0].startswith("limit="):
            if not args[0].isdecimal() or not 0 < int(args[0]) < 1 << 64:
                raise ValueError("loot-assignments requires a valid source GUID")
            source = str(int(args[0]))
            rows = deque((row for row in rows if row["source_guid"] == source), maxlen=rows.maxlen)
            args = args[1:]
        emit_data(world, "loot_assignments", {"assignments": recent_events(rows, command, args)})
        return
    if command in master_loot.COMMANDS:
        state.master.execute(world, writer_type, command, args)
        return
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
        window, row = _select(state, int(args[0]), int(args[1]))
        if "currency_id" in row:
            result = _take_currency(world, writer_type, window, row)
        else:
            (result,), _ = _take(world, writer_type, [(window, row)])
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
