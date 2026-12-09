"""Operate the 18414 guild bank through the character's normal world session."""

from collections import deque
import shlex
import struct

from wowcli.gameplay import guild_bank_packets as wire, inventory, item_use
from wowcli.gameplay.guild import membership
from wowcli.session import emit_data


USAGE = {
    "guild-bank": "BANK_ENTRY [TAB]",
    "guild-bank-buy-tab": "BANK_ENTRY confirm=1",
    "guild-bank-redeem-voucher": "BANK_ENTRY TAB confirm=1",
    "guild-bank-deposit-money": "BANK_ENTRY COPPER",
    "guild-bank-withdraw-money": "BANK_ENTRY COPPER",
    "guild-bank-deposit": "BANK_ENTRY BAG BAG_SLOT TAB BANK_SLOT [count=N]",
    "guild-bank-withdraw": "BANK_ENTRY TAB BANK_SLOT [count=N]",
    "guild-bank-move": "BANK_ENTRY FROM_TAB FROM_SLOT TO_TAB TO_SLOT [count=N]",
    "guild-bank-tab": "BANK_ENTRY TAB NAME ICON",
    "guild-bank-note": "BANK_ENTRY TAB [TEXT]",
    "guild-bank-log": "BANK_ENTRY TAB|money",
}
COMMANDS = USAGE.keys()
VIEW, PUT, MODIFY_TAB, WITHDRAW_GOLD = 0x01, 0x02, 0x00400000, 0x00080000
GO_TYPE = 34
MAX_MONEY = 99999999999
TAB_PRICES = (1000000, 2500000, 5000000, 10000000, 25000000, 50000000)
# The two tab-8 items share the same unlock spell in build 18414.
TAB_VOUCHERS = {7: (62286,), 8: (62287, 68136)}
SPELL_FAILED_NOT_READY = 70


def _position(text, limit, label):
    number = int(text)
    if not 1 <= number <= limit:
        raise ValueError(f"{label} must be between 1 and {limit}")
    return number - 1


def _bank_slot(tab, slot):
    return _position(tab, wire.TABS, "tab"), _position(slot, wire.SLOTS, "bank slot")


def _count(item):
    return item["count"] if item else 0


def _entry(item):
    return item["entry"] if item else 0


def _identity(item):
    return {key: value for key, value in item.items() if key not in {"count", "locked"}}


def _allows(permissions, tab, right=VIEW):
    return tab < permissions["purchased_tabs"] and permissions["bank_tabs"][tab]["rights"] & right == right


class GuildBank:
    def __init__(self):
        self.frames = deque(maxlen=128)
        self.money = None
        self.money_limit = None
        self.note = None
        self.ledger = None

    def receive(self, opcode, reader):
        if opcode == wire.LIST:
            self.frames.append(wire.decode_list(reader))
        elif opcode == wire.MONEY_CHANGED:
            self.money = reader.read_u64()
        elif opcode == wire.MONEY_LIMIT_REPLY:
            self.money_limit = reader.read_u64()
        elif opcode == wire.TEXT:
            self.note = wire.decode_text(reader)
        else:
            self.ledger = wire.decode_log(reader)

    def _list(self, world, writer, pack, guid, tab=None):
        self.frames.clear()
        opcode, payload = wire.request_list(writer, pack, guid, tab)
        world.send_packet(opcode, payload)

        def responses():
            if tab is None:
                return [frame for frame in self.frames if frame["tab"] == 0 and frame["full"]]
            return [frame for frame in self.frames if frame["tab"] == tab and None not in frame["items"].values()]

        world.play._wait(responses, 5.0)
        replies = responses()
        return replies[-1] if replies else None

    @staticmethod
    def _failure(world):
        for code in (21, 22):
            result = world.guild_members.results.get(code)
            if result and result["result_code"]:
                return {"status": "rejected", **result}
        failure = world.inventory_failure
        if failure and failure[0]:
            return {"status": "rejected", **inventory.failure_details(failure[0])}
        return None

    def _begin(self, world, opcode, payload):
        self.frames.clear()
        self.money = None
        world.inventory_failure = None
        for code in (21, 22):
            world.guild_members.results.pop(code, None)
        world.send_packet(opcode, payload)

    def _slot(self, tab, slot, old):
        for frame in reversed(self.frames):
            if frame["tab"] == tab and slot in frame["items"]:
                return frame["items"][slot]
        return old

    def _balance(self, world, verb, pack, guid, wallet_field, bank, permissions, arg):
        amount = int(arg)
        if not 0 < amount <= MAX_MONEY:
            raise ValueError("copper amount must fit in the game wallet")
        withdraw = verb == "guild-bank-withdraw-money"
        before = world.play.me().u64(wallet_field)
        old = bank["money_copper"]
        if withdraw:
            if permissions["rank_id"] != 0 and not permissions["rights"] & WITHDRAW_GOLD:
                return {"status": "permission_denied"}
            if amount > old:
                return {"status": "insufficient_bank_money", "money_copper": old}
            if before + amount > MAX_MONEY:
                return {"status": "wallet_limit"}
            self.money_limit = None
            world.send_packet(wire.MONEY_LIMIT)
            if not world.play._wait(lambda: self.money_limit is not None, 5.0):
                return {"status": "unconfirmed_allowance"}
            if self.money_limit != 0xFFFFFFFFFFFFFFFF and amount > self.money_limit:
                return {"status": "withdrawal_limit", "allowance_copper": self.money_limit}
        elif amount > before:
            return {"status": "insufficient_money", "wallet_copper": before}

        signed = amount if withdraw else -amount
        opcode = wire.WITHDRAW_MONEY if withdraw else wire.DEPOSIT_MONEY
        self._begin(world, opcode, wire.money_packet(pack, guid, amount, withdraw))

        def arrived():
            return world.play.me().u64(wallet_field) == before + signed and self.money == old - signed

        world.play._wait(lambda: arrived() or self._failure(world), 6.0)
        result = {"status": "moved" if arrived() else "unconfirmed", "amount_copper": amount,
                  "wallet_copper": world.play.me().u64(wallet_field), "money_copper": self.money}
        return result if arrived() else result | (self._failure(world) or {})

    def _buy(self, world, writer, pack, guid, bank, permissions, wallet_field):
        tab = permissions["purchased_tabs"]
        if permissions["rank_id"] != 0:
            return {"status": "permission_denied"}
        if tab >= wire.TABS:
            return {"status": "all_tabs_unlocked"}
        if tab >= len(TAB_PRICES):
            return {"status": "voucher_required", "tab": tab + 1, "voucher_item_ids": TAB_VOUCHERS[tab + 1]}
        price, before = TAB_PRICES[tab], world.play.me().u64(wallet_field)
        if before < price:
            return {"status": "insufficient_money", "price_copper": price}
        payload = bytes([tab]) + pack(guid, (0, 1, 3, 7, 2, 6, 5, 4), (1, 4, 6, 7, 3, 5, 2, 0))
        self._begin(world, wire.BUY_TAB, payload)
        world.play._wait(lambda: world.play.me().u64(wallet_field) != before or self._failure(world), 5.0)
        current = self._list(world, writer, pack, guid)
        spent = before - world.play.me().u64(wallet_field)
        purchased = current is not None and len(current["tabs"]) == len(bank["tabs"]) + 1 and spent == price
        result = {"status": "purchased" if purchased else "unconfirmed", "tab": tab + 1,
                  "price_copper": price, "spent_copper": spent, "tabs": current["tabs"] if current else None}
        return result if purchased else result | (self._failure(world) or {})

    def _redeem(self, world, writer, pack, guid, bank, permissions, guild_field, guild_guid, tab):
        next_tab = permissions["purchased_tabs"] + 1
        result = {"tab": tab, "voucher_item_ids": TAB_VOUCHERS[tab]}
        if permissions["rank_id"] != 0:
            return dict(result, status="permission_denied")
        if tab < next_tab:
            return dict(result, status="tab_already_unlocked")
        if tab > next_tab:
            return dict(result, status="previous_tabs_locked", next_tab=next_tab)
        if len(bank["tabs"]) != next_tab - 1:
            return dict(result, status="unconfirmed")

        items = world.play.inventory()
        voucher = next((row for row in items if row[3] in TAB_VOUCHERS[tab] and row[4] > 0), None)
        if voucher is None:
            return dict(result, status="voucher_required")
        bag, slot, item_guid, entry, _ = voucher
        before = sum(count for _, _, _, item, count in items if item == entry)
        use = item_use.confirm(world, bag, slot, item_guid, entry, timeout=12.0)
        current = self._list(world, writer, pack, guid)
        consumed = before - world.play.item_count(entry)
        same_guild = membership(world, guild_field) == guild_guid
        unlocked = current is not None and same_guild and len(current["tabs"]) == tab
        status = "unconfirmed"
        if unlocked and consumed == 1:
            status = "redeemed"
        elif not unlocked and consumed == 0 and use["status"] in {"cooldown", "rejected"}:
            status = "cooldown" if use.get("reason") == SPELL_FAILED_NOT_READY else use["status"]
        return dict(result, status=status, voucher_item_id=entry, consumed=consumed, item_use=use,
                    tabs=current["tabs"] if current is not None and same_guild else None)

    def _state(self, world, writer, pack, guid, tab, bank):
        return bank if tab == 0 else self._list(world, writer, pack, guid, tab)

    def _transfer(self, world, writer, pack, guid, bank, permissions, verb, args):
        quantity = None
        if args[-1].startswith("count="):
            quantity = int(args[-1][6:])
            args = args[:-1]
        move = verb == "guild-bank-move"
        withdraw = verb == "guild-bank-withdraw"
        if len(args) != (2 if withdraw else 4):
            raise ValueError(f"usage: {verb} {USAGE[verb]}")

        bag, source = None, None
        if move or withdraw:
            from_tab, from_slot = _bank_slot(*args[:2])
        else:
            bag = (int(args[0]), int(args[1]))
            if bag[1] not in world.play.carried_slot_range(bag[0]):
                raise ValueError("choose a slot in the carried bags")
            from_tab, from_slot = _bank_slot(*args[2:])
        to_tab, to_slot = _bank_slot(*args[2:]) if move else (from_tab, from_slot)
        if move and (from_tab, from_slot) == (to_tab, to_slot):
            raise ValueError("choose a different bank slot")

        if not _allows(permissions, from_tab):
            return {"status": "permission_denied", "tab": from_tab + 1}
        if not withdraw and not _allows(permissions, to_tab, VIEW | PUT):
            return {"status": "permission_denied", "tab": to_tab + 1}
        old_source = self._state(world, writer, pack, guid, from_tab, bank)
        old_dest = old_source if to_tab == from_tab else self._state(world, writer, pack, guid, to_tab, bank)
        if old_source is None or old_dest is None:
            return {"status": "unconfirmed"}
        if (withdraw or (move and from_tab != to_tab)) and old_source["remaining_slots"] == 0:
            return {"status": "withdrawal_limit", "tab": from_tab + 1}

        source_bank = old_source["items"].get(from_slot)
        dest_bank = old_dest["items"].get(to_slot)
        item = source_bank
        if bag is not None:
            carried = next((row for row in world.play.inventory() if row[:2] == bag), None)
            item = {"entry": carried[3], "count": carried[4]} if carried and carried[3] else None
        if not _count(item):
            raise ValueError("the source slot is empty or its item count is unavailable")
        quantity = _count(item) if quantity is None else quantity
        if not 0 < quantity <= _count(item):
            raise ValueError("count must be positive and fit in the observed source stack")

        entry = _entry(item)
        details = world.npc_services.client_record(world, "item", entry)
        swap = move and dest_bank is not None and _entry(dest_bank) != entry
        if dest_bank and not withdraw and _entry(dest_bank) == entry:
            limit = details.get("max_stack")
            if limit is None or limit <= 0:
                return {"status": "stack_capacity_unconfirmed"}
            if _count(dest_bank) + quantity > limit:
                swap = move and limit == 1 and _identity(item) != _identity(dest_bank)
                if not swap:
                    return {"status": "stack_does_not_fit"}
        if bag is not None and dest_bank and _entry(dest_bank) != entry:
            return {"status": "destination_occupied"}
        if swap and quantity != _count(item):
            return {"status": "destination_occupied"}
        if swap and not _allows(permissions, from_tab, VIEW | PUT):
            return {"status": "permission_denied", "tab": from_tab + 1}
        if swap and from_tab != to_tab and old_dest["remaining_slots"] == 0:
            return {"status": "withdrawal_limit", "tab": to_tab + 1}
        if any(row and row["locked"] for row in (source_bank, dest_bank)):
            return {"status": "slot_locked"}

        if move:
            source = (from_tab, from_slot, _entry(source_bank))
        carried_before = world.play.item_count(entry)
        count = 0 if quantity == _count(item) else quantity
        payload = wire.swap_packet(writer, pack, guid, (to_tab, to_slot, _entry(dest_bank)), count,
                                   withdraw=withdraw, bag=bag, source=source)
        self._begin(world, wire.SWAP, payload)

        def observed():
            new_src = self._slot(from_tab, from_slot, source_bank)
            new_dst = self._slot(to_tab, to_slot, dest_bank)
            delta = world.play.item_count(entry) - carried_before
            removed = _count(source_bank) - _count(new_src) == quantity
            added = _entry(new_dst) == entry and _count(new_dst) - _count(dest_bank) == quantity
            if swap:
                return new_src == dest_bank and new_dst == source_bank
            if move:
                return removed and added
            return delta == quantity and removed if withdraw else delta == -quantity and added

        world.play._wait(lambda: observed() or self._failure(world), 6.0)
        success = observed()
        result = {"status": ("swapped" if swap else "moved") if success else "unconfirmed",
                  "item_id": entry, "name": details.get("name"), "count": quantity}
        if withdraw or move:
            result.update(source_tab=from_tab + 1, source_slot=from_slot + 1)
        if bag is not None:
            result.update(source_bag=bag[0], source_bag_slot=bag[1])
        if not withdraw:
            result.update(destination_tab=to_tab + 1, destination_slot=to_slot + 1)
        return result if success else result | (self._failure(world) or {})

    def _log(self, world, tab):
        self.ledger = None
        world.send_packet(wire.QUERY_LOG, struct.pack("<I", tab))
        if not world.play._wait(lambda: self.ledger is not None and self.ledger["tab"] == tab, 5.0):
            return {"status": "unconfirmed"}
        return dict(self.ledger, tab="money" if tab == wire.TABS else tab + 1, status="confirmed")

    def _tab(self, world, writer, pack, guid, permissions, verb, args):
        tab = _position(args[0], wire.TABS, "tab")
        if not _allows(permissions, tab):
            return {"status": "permission_denied", "tab": tab + 1}
        writing = verb == "guild-bank-tab" or len(args) == 2
        if writing and not permissions["rights"] & MODIFY_TAB and permissions["rank_id"] != 0:
            return {"status": "permission_denied", "tab": tab + 1}
        if verb == "guild-bank-tab":
            name, icon = [value.encode("utf-8") for value in args[1:]]
            if not (0 < len(name) <= 16 and 0 < len(icon) <= 128 and all(x.isprintable() for x in args[1:])):
                raise ValueError("use a printable tab name up to 16 bytes and icon up to 128 bytes")
            self._begin(world, wire.SET_TAB, wire.edit_tab_packet(writer, pack, guid, tab, name, icon))
            response = self._list(world, writer, pack, guid)
            label = next((row for row in response["tabs"] if row["tab"] == tab + 1), None) if response else None
            changed = label and (label["name"], label["icon"]) == tuple(args[1:])
            return {"status": "updated" if changed else "unconfirmed", "label": label, "tab": tab + 1}

        if writing:
            value = args[1]
            if len(value) > 500 or (value and not value.isprintable()):
                raise ValueError("a tab note must be printable and at most 500 characters")
            encoded = value.encode("utf-8")
            bits = writer()
            bits.bits(len(encoded), 14)
            self._begin(world, wire.SET_TEXT, struct.pack("<I", tab) + bits.flush() + encoded)
        self.note = None
        world.send_packet(wire.QUERY_TEXT, struct.pack("<I", tab))
        received = world.play._wait(lambda: self.note is not None and self.note[0] == tab, 5.0)
        actual = self.note[1] if received else None
        status = "updated" if writing and actual == args[1] else "confirmed" if received and not writing else "unconfirmed"
        return {"status": status, "tab": tab + 1, "note": actual}

    def _overview(self, world, writer, pack, guid, bank, permissions, args):
        tab = _position(args[0], wire.TABS, "tab") if args else 0
        result = {"status": "confirmed", "money_copper": bank["money_copper"], "tabs": bank["tabs"],
                  "permissions": permissions, "tab": tab + 1, "items": []}
        if tab >= permissions["purchased_tabs"]:
            return dict(result, status="tab_not_purchased") if args else result
        if not _allows(permissions, tab):
            return dict(result, status="permission_denied")

        current = self._state(world, writer, pack, guid, tab, bank)
        if current is None:
            return dict(result, status="unconfirmed")
        items = [dict(row, slot=slot + 1, name=world.npc_services.client_record(world, "item", row["entry"]).get("name"))
                 for slot, row in sorted(current["items"].items()) if row is not None]
        return dict(result, items=items, remaining_slots=current["remaining_slots"])

    def execute(self, world, writer, pack, fields, wallet_field, verb, line):
        args = shlex.split(line)[1:]
        limits = {"guild-bank": (1, 2), "guild-bank-buy-tab": (2,), "guild-bank-deposit-money": (2,),
                  "guild-bank-redeem-voucher": (3,), "guild-bank-withdraw-money": (2,),
                  "guild-bank-deposit": (5, 6), "guild-bank-withdraw": (3, 4),
                  "guild-bank-move": (5, 6), "guild-bank-tab": (4,), "guild-bank-note": (2, 3), "guild-bank-log": (2,)}
        confirmation_required = verb in {"guild-bank-buy-tab", "guild-bank-redeem-voucher"}
        if len(args) not in limits[verb] or (confirmation_required and args[-1] != "confirm=1"):
            raise ValueError(f"usage: {verb} {USAGE[verb]}")
        entry = int(args[0])
        if not 0 < entry <= 0xFFFFFFFF or world.play.is_dead():
            raise ValueError("a living character and positive bank entry are required")

        tab = None
        if verb == "guild-bank-redeem-voucher":
            tab = int(args[1])
            if tab not in TAB_VOUCHERS:
                raise ValueError("choose voucher tab 7 or 8")

        guild_guid = membership(world, fields[0])
        if not guild_guid:
            emit_data(world, "guild_bank_result", {"command": verb, "status": "not_in_guild"})
            return
        obj = world.play.goto_object(verb, args, entry, ("go",), 3.5, 90, 15)
        record = world.quest_discovery.game_object(world, entry)
        if not record or record.get("type") != GO_TYPE:
            raise ValueError("choose a visible guild bank game object")

        bank = self._list(world, writer, pack, obj.guid)
        permissions = world.guild.read_permissions(world, fields) if bank is not None else None
        result = {"status": "unconfirmed"}
        if permissions is not None and membership(world, fields[0]) == guild_guid:
            if verb == "guild-bank":
                result = self._overview(world, writer, pack, obj.guid, bank, permissions, args[1:])
            elif verb == "guild-bank-buy-tab":
                result = self._buy(world, writer, pack, obj.guid, bank, permissions, wallet_field)
            elif verb == "guild-bank-redeem-voucher":
                result = self._redeem(world, writer, pack, obj.guid, bank, permissions,
                                      fields[0], guild_guid, tab)
            elif verb in {"guild-bank-deposit-money", "guild-bank-withdraw-money"}:
                result = self._balance(world, verb, pack, obj.guid, wallet_field, bank, permissions, args[1])
            elif verb in {"guild-bank-tab", "guild-bank-note"}:
                result = self._tab(world, writer, pack, obj.guid, permissions, verb, args[1:])
            elif verb == "guild-bank-log":
                tab = wire.TABS if args[1] == "money" else _position(args[1], wire.TABS, "tab")
                result = (self._log(world, tab) if tab == wire.TABS or _allows(permissions, tab)
                          else {"status": "permission_denied"})
            else:
                result = self._transfer(world, writer, pack, obj.guid, bank, permissions, verb, args[1:])
        emit_data(world, "guild_bank_result", dict(result, command=verb, bank_entry=entry, guild_guid=str(guild_guid)))
