"""Manage the current character's void storage through the 18414 vault service."""

from collections import Counter

from wowcli.gameplay import inventory, void_storage_packets as packets
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


QUERY = 0x0140
CONTENTS = 0x008B
NPC_FLAG = 0x20000000
UNLOCKED_FLAG = 0x20000000
TRANSMOG_FLAG = 0x10000000
CAPACITY = 80
UNLOCK_COST = 1_000_000
DEPOSIT_COST = 250_000
SOULBOUND = 0x1
ACCOUNT_BOUND = 0x08000000
CONJURED = 0x00000002
COMMANDS = {"void-storage-list", "void-storage-unlock", "void-storage-deposit", "void-storage-withdraw",
            "void-storage-move"}
TRANSFER_ERRORS = {
    1: "internal_error", 2: "internal_error", 3: "storage_full", 4: "internal_error", 5: "internal_error",
    6: "insufficient_money", 7: "inventory_full", 8: "ineligible_items", 9: "unknown",
}
_MASKS = (
    (0, 1), (0, 3), (1, 1), (0, 2), (1, 2), (0, 5), (0, 0), (1, 6),
    (1, 5), (0, 4), (1, 7), (1, 3), (1, 4), (1, 0), (0, 6), (0, 7),
)


def decode_contents(reader):
    count = reader.read_bits(7)
    if count > CAPACITY:
        raise ValueError("too many void storage items")
    guids = [(PacketGuid(), PacketGuid()) for _ in range(count)]
    for pair in guids:
        for which, index in _MASKS:
            pair[which].masks(reader, (index,))
    items = []
    for creator, item in guids:
        creator.seqs(reader, (4, 7))
        item.seqs(reader, (6,))
        creator.seqs(reader, (6,))
        item.seqs(reader, (2,))
        upgrade = reader.read_u32()
        item.seqs(reader, (7, 3))
        creator.seqs(reader, (0,))
        entry = reader.read_u32()
        item.seqs(reader, (0,))
        random_property = reader.read_i32()
        creator.seqs(reader, (2, 5, 3))
        slot = reader.read_u32()
        item.seqs(reader, (5, 1))
        suffix_factor = reader.read_u32()
        item.seqs(reader, (4,))
        creator.seqs(reader, (1,))
        items.append({"guid": str(item.value()), "entry": entry, "slot": slot, "upgrade_id": upgrade,
                      "creator_guid": str(creator.value()), "random_property_id": random_property,
                      "suffix_factor": suffix_factor})
    if reader.remaining():
        raise ValueError("unexpected void storage contents data")
    return items



def slot_number(value):
    if not value.isdecimal() or not 0 <= int(value) < CAPACITY:
        raise ValueError("void storage slots range from 0 to 79")
    return int(value)


def select_item(items, selector):
    if selector.startswith("void:"):
        row = next((item for item in items if item["guid"] == selector[5:]), None)
    else:
        slot = slot_number(selector)
        row = next((item for item in items if item["slot"] == slot), None)
    if row is None:
        raise ValueError(f"no void storage item at {selector}")
    return row


def describe(world, item):
    return dict(item, name=inventory.describe_item(world, int(item["guid"]), item["entry"], 1)["name"],
                selector=f"void:{item['guid']}")


def lost_enhancements(item, enchantments, dynamic_flags):
    losses = []
    if any(item.u32(enchantments + 3 * slot) for slot in range(8)):
        losses.append("enchants_or_gems")
    for index, name in ((0, "reforge"), (1, "transmog")):
        if item.item_modifier(index) is None:
            raise ValueError("the item's enhancement state has not arrived")
        if item.item_modifier(index):
            losses.append(name)
    if item.u32(dynamic_flags) & 0x100:
        losses.append("trade_window")
    if item.u32(dynamic_flags) & inventory.REFUNDABLE:
        losses.append("refund")
    return losses


def changes_match(changes, added, removed):
    if changes is None:
        return None
    deposits = changes["deposited"]
    withdrawals = changes["withdrawn_guids"]
    return (len(deposits) == len(added) and len(withdrawals) == len(removed)
            and {row["guid"]: row for row in deposits} == {row["guid"]: row for row in added}
            and set(withdrawals) == {row["guid"] for row in removed})


def link_items(changes, sources, deposits, withdrawals, pushes, bags):
    """The server processes valid requests and sends item receipts in the original request order."""
    stored = changes["deposited"]
    if [row["entry"] for row in stored] == [row["entry"] for row in sources]:
        by_id = {row["guid"]: row for row in deposits}
        for old, new in zip(sources, stored):
            by_id[new["guid"]]["source_guid"] = old["guid"]

    ids = changes["withdrawn_guids"]
    if not ids or len(pushes) != len(ids):
        return
    items = {row["guid"]: row for row in withdrawals}
    carried = {(bag, slot): (guid, entry) for bag, slot, guid, entry, _ in bags}
    links = {}
    for stored_id, receipt in zip(ids, pushes):
        bag, slot = receipt["bag"], receipt["slot"]
        guid, entry = carried.get((bag, slot), (None, None))
        if not guid or receipt["count"] != 1 or entry != receipt["entry"] or entry != items[stored_id]["entry"]:
            return
        links[stored_id] = {"guid": str(guid), "bag": bag, "slot": slot}
    if len({row["guid"] for row in links.values()}) == len(ids):
        for stored_id, link in links.items():
            items[stored_id]["returned_item"] = link


class VoidStorage:
    def __init__(self):
        self.items = None
        self.received = 0
        self.transfer_changes = None
        self.transfer_result = None
        self.swap_result = None

    def receive(self, reader):
        self.items = decode_contents(reader)
        self.received += 1

    def receive_changes(self, world, reader):
        self.transfer_changes = packets.decode_transfer_changes(reader)
        emit_data(world, "void_storage_changes", self.transfer_changes)

    def receive_transfer(self, reader):
        if reader.remaining() != 4:
            raise ValueError("invalid void storage transfer result")
        self.transfer_result = reader.read_u32()

    def receive_swap(self, reader):
        self.swap_result = packets.decode_swap_result(reader)

    def unlocked(self, world, player_flags):
        player = world.play.me()
        return player is not None and bool(player.u32(player_flags) & UNLOCKED_FLAG)

    def refresh(self, world, encode_guid, npc, player_flags):
        if not self.unlocked(world, player_flags):
            raise ValueError("the character's void storage is locked")
        received = self.received
        body = encode_guid(npc.guid, (1, 5, 6, 0, 7, 2, 3, 4), (1, 6, 4, 3, 7, 0, 2, 5))
        world.send_packet(QUERY, body)
        world.play._wait(lambda: self.received != received, 5.0)
        if self.received == received:
            raise ValueError("the realm did not return void storage contents")
        return self.items

    def unlock(self, world, encode_guid, npc, player_flags):
        if self.unlocked(world, player_flags):
            return {"status": "already_unlocked", "cost_copper": 0}
        money = world.play.money_copper()
        if money is None or money < UNLOCK_COST:
            return balance_error(money, UNLOCK_COST)
        body = encode_guid(npc.guid, (3, 1, 5, 6, 4, 0, 7, 2), (4, 3, 6, 2, 1, 5, 7, 0))
        world.send_packet(packets.UNLOCK, body)

        def confirmed():
            balance = world.play.money_copper()
            return self.unlocked(world, player_flags) and balance is not None and money - balance == UNLOCK_COST

        world.play._wait(confirmed, 5.0)
        return {"status": "unlocked" if confirmed() else "unconfirmed", "cost_copper": UNLOCK_COST,
                "unlocked": self.unlocked(world, player_flags), "balance_copper": world.play.money_copper()}

    def deposit_items(self, world, writer, tokens, enchantments, dynamic_flags, expiration, confirmed):
        ids = [int(token, 16 if token.lower().startswith("0x") else 10) for token in tokens]
        if len(set(ids)) != len(ids):
            raise ValueError("select each item only once")
        carried = {guid: (entry, count) for _, _, guid, entry, count in world.play.inventory()}
        if not set(ids) <= carried.keys():
            raise ValueError("each deposit GUID must be an item in your carried bags")
        world.item_templates.fetch(world, writer, [(guid, carried[guid][0]) for guid in ids])
        deposits = []
        for guid in ids:
            entry, count = carried[guid]
            item = world.play.objs.get(guid)
            template = world.item_templates.records[entry]
            if item is None or item.typeid == 2 or item.u32(expiration) or template.flags & CONJURED:
                raise ValueError(f"item {guid} is a container, limited-duration item, or no longer available")
            if count != 1 or template.stack_size != 1:
                raise ValueError(f"item {guid} must be non-stackable")
            if not (item.u32(dynamic_flags) & SOULBOUND or template.flags & ACCOUNT_BOUND):
                raise ValueError(f"item {guid} must be soulbound or account-bound")
            losses = lost_enhancements(item, enchantments, dynamic_flags)
            if losses and not confirmed:
                raise ValueError(f"deposit removes {', '.join(losses)} from item {guid}; use confirm=1 to proceed")
            deposits.append({"guid": str(guid), "entry": entry, "removed_modifications": losses})
        current = {guid for _, _, guid, _, _ in world.play.inventory()}
        if not set(ids) <= current:
            raise ValueError("the selected items are no longer in your bags")
        return deposits

    def transfer(self, world, writer, encode_guid, npc, player_flags, contents, deposits, withdrawals):
        money = world.play.money_copper()
        cost = len(deposits) * DEPOSIT_COST
        if money is None or money < cost:
            return balance_error(money, cost)
        bag_before = carried_counts(world.play)
        before = {row["guid"]: row for row in contents}
        depositing = Counter(row["entry"] for row in deposits)
        withdrawing = Counter(row["entry"] for row in withdrawals)
        deposit_guids = {int(row["guid"]) for row in deposits}
        withdraw_guids = {row["guid"] for row in withdrawals}
        requested = {"requested_deposits": deposits, "requested_withdrawals": withdrawals}
        self.transfer_result = None
        self.transfer_changes = None
        previous = tuple(world.loot_state.master.pushes) if withdrawals else ()
        old_items = {guid for _, _, guid, _, _ in world.play.inventory()} if withdrawals else set()
        body = packets.encode_transfer(writer, npc.guid, [int(row["guid"]) for row in deposits],
                                       [int(row["guid"]) for row in withdrawals])
        world.send_packet(packets.TRANSFER, body)
        world.play._wait(lambda: self.transfer_result is not None, 5.0)
        try:
            after = {row["guid"]: row for row in self.refresh(world, encode_guid, npc, player_flags)}
        except ValueError:
            return dict(requested, status="unconfirmed", result_code=self.transfer_result)
        added = [row for guid, row in after.items() if guid not in before]
        removed = [row for guid, row in before.items() if guid not in after]
        verified = changes_match(self.transfer_changes, added, removed)

        def confirmed():
            balance = world.play.money_copper()
            bag_after = carried_counts(world.play)
            still_carried = {guid for _, _, guid, _, _ in world.play.inventory()}
            return (self.transfer_result == 0 and not (deposit_guids & still_carried)
                    and Counter(row["entry"] for row in added) == depositing
                    and {row["guid"] for row in removed} == withdraw_guids
                    and all(bag_after[entry] - bag_before[entry] == withdrawing[entry] - depositing[entry]
                            for entry in withdrawing.keys() | depositing.keys())
                    and balance is not None and money - balance == cost)

        world.play._wait(confirmed, 3.0 if self.transfer_result == 0 else 0.0)
        if confirmed() and verified is not False:
            status = "transferred"
        elif added or removed:
            status = "partial" if self.transfer_result not in (0, None) else "unconfirmed"
        else:
            status = "rejected" if self.transfer_result not in (0, None) else "unconfirmed"
        balance = world.play.money_copper()
        deposited = [describe(world, row) for row in added]
        withdrawn = [describe(world, row) for row in removed]
        if verified and status == "transferred":
            pushes = [row for row in world.loot_state.master.pushes
                      if row["recipient_guid"] == str(world.char_guid) and not any(row is old for old in previous)]
            new_items = [item for item in world.play.inventory() if item[2] not in old_items]
            link_items(self.transfer_changes, deposits, deposited, withdrawn, pushes, new_items)
        return dict(requested, status=status, result_code=self.transfer_result,
                    reason=TRANSFER_ERRORS.get(self.transfer_result), changes_verified=verified,
                    deposited=deposited, withdrawn=withdrawn,
                    observed_cost_copper=money - balance if balance is not None else None)

    def move(self, world, writer, encode_guid, npc, player_flags, contents, source, destination):
        old_slot = source["slot"]
        displaced = next((row for row in contents if row["slot"] == destination), None)
        details = {"item_guid": source["guid"], "from_slot": old_slot, "to_slot": destination,
                   "displaced_guid": displaced["guid"] if displaced and old_slot != destination else None}
        if old_slot == destination:
            return dict(details, status="already_there")
        self.swap_result = None
        self.transfer_result = None
        world.send_packet(packets.SWAP, packets.encode_swap(writer, npc.guid, int(source["guid"]), destination))
        world.play._wait(lambda: self.swap_result is not None or self.transfer_result is not None, 5.0)
        expected = (int(source["guid"]), destination, int(displaced["guid"]) if displaced else 0,
                    old_slot if displaced else None)
        if self.swap_result != expected:
            return dict(details, status="rejected" if self.transfer_result else "unconfirmed",
                        result_code=self.transfer_result)
        try:
            updated = {row["slot"]: row["guid"] for row in self.refresh(world, encode_guid, npc, player_flags)}
        except ValueError:
            return dict(details, status="unconfirmed")
        if updated.get(destination) != source["guid"] or updated.get(old_slot) != details["displaced_guid"]:
            return dict(details, status="unconfirmed")
        return dict(details, status="swapped" if displaced else "moved")

    def execute(self, world, writer, encode_guid, fields, command, args):
        player_flags, npc_flags, enchantments, dynamic_flags, expiration = fields
        usage = {
            "void-storage-list": "NPC_ENTRY",
            "void-storage-unlock": "NPC_ENTRY",
            "void-storage-deposit": "NPC_ENTRY ITEM_GUID [ITEM_GUID ...] [confirm=1]",
            "void-storage-withdraw": "NPC_ENTRY SLOT|void:GUID [SLOT|void:GUID ...]",
            "void-storage-move": "NPC_ENTRY SLOT|void:GUID DESTINATION_SLOT",
        }
        tokens = args[1:]
        confirm = command == "void-storage-deposit" and tokens[-1:] == ["confirm=1"]
        if confirm:
            tokens = tokens[:-1]
        if not args or (
            (command in {"void-storage-unlock", "void-storage-list"} and tokens)
            or (command == "void-storage-move" and len(tokens) != 2)
            or (command in {"void-storage-deposit", "void-storage-withdraw"} and not 1 <= len(tokens) <= packets.MAX_TRANSFER)
        ):
            raise ValueError(f"usage: {command} {usage[command]}")
        npc_entry = int(args[0])
        if not 0 < npc_entry <= 0xFFFFFFFF:
            raise ValueError("NPC entry must be a positive ID")
        if world.play.me() is None or world.play.is_dead():
            raise ValueError("the player must be alive and in the world")
        if command != "void-storage-unlock" and not self.unlocked(world, player_flags):
            raise ValueError("the character's void storage is locked; use void-storage-unlock")

        mask = NPC_FLAG | TRANSMOG_FLAG if command == "void-storage-list" else NPC_FLAG
        npc = world.play.goto_object(command, args, npc_entry, ("unit",), 3.5, 90.0, 15.0,
                                     pred=lambda obj: bool(obj.u32(npc_flags) & mask))
        if command == "void-storage-unlock":
            result = self.unlock(world, encode_guid, npc, player_flags)
        else:
            contents = self.refresh(world, encode_guid, npc, player_flags)
            if command == "void-storage-list":
                result = {"capacity": CAPACITY, "free_slots": CAPACITY - len(contents),
                          "items": [describe(world, row) for row in contents]}
            elif command == "void-storage-move":
                source = select_item(contents, tokens[0])
                result = self.move(world, writer, encode_guid, npc, player_flags, contents, source, slot_number(tokens[1]))
            elif command == "void-storage-deposit":
                if len(contents) + len(tokens) > CAPACITY:
                    raise ValueError("there is not enough room in void storage")
                deposits = self.deposit_items(world, writer, tokens, enchantments, dynamic_flags, expiration, confirm)
                result = self.transfer(world, writer, encode_guid, npc, player_flags, contents, deposits, [])
            else:
                withdrawals = [select_item(contents, token) for token in tokens]
                if len({row["guid"] for row in withdrawals}) != len(withdrawals):
                    raise ValueError("select each stored item only once")
                result = self.transfer(world, writer, encode_guid, npc, player_flags, contents, [], withdrawals)
        event = "void_storage_result" if command != "void-storage-list" else "void_storage_list"
        emit_data(world, event, dict(result, npc_entry=npc.entry, action=command.removeprefix("void-storage-")))


def carried_counts(player):
    counts = Counter()
    for _, _, _, entry, count in player.inventory():
        counts[entry] += count
    return counts


def balance_error(money, cost):
    return {"status": "balance_unavailable" if money is None else "insufficient_money",
            "balance_copper": money, "quoted_cost_copper": cost}
