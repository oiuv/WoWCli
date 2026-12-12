"""Move a stack to a specific empty position while a personal bank is open."""

from wowcli.gameplay import bank, inventory, item_info
from wowcli.session import emit_data


COMMANDS = {"bank-move"}
USAGE = "usage: bank-move BANKER_ENTRY FROM_BAG FROM_SLOT TO_BAG TO_SLOT [bind=1]"


def _bag_slot(pos):
    return pos[0] == inventory.BACKPACK and pos[1] in inventory.BANK_BAG_SLOTS


def _is_bank(pos):
    bag, slot = pos
    return (bag in inventory.BANK_BAG_SLOTS or _bag_slot(pos)
            or (bag == inventory.BACKPACK and slot in inventory.BANK_SLOTS))


def _contents(player, inventory_field):
    me = player.me()
    if me is None:
        return {}
    items = {(bag, slot): (guid, entry, count) for bag, slot, guid, entry, count
             in player.inventory() + player.bank_inventory()}
    for slot in inventory.BANK_BAG_SLOTS:
        guid = me.u64(inventory_field + 2 * slot)
        if guid:
            obj = player.objs.get(guid)
            items[inventory.BACKPACK, slot] = (guid, obj.entry if obj else 0, 1)
    return items


def _validate(world, fields, source, target):
    player = world.play
    bytes_field, inventory_field, size_field, _ = fields
    unlocked = inventory.BANK_BAG_SLOTS[:bank.unlocked_slots(player, bytes_field)]
    for pos in (source, target):
        bag, slot = pos
        if _bag_slot(pos):
            if slot not in unlocked:
                raise ValueError(f"bank bag slot {slot} is locked")
        elif bag in inventory.BANK_BAG_SLOTS:
            container = player.objs.get(player.me().u64(inventory_field + 2 * bag))
            if bag not in unlocked or not container or not 0 <= slot < container.u32(size_field):
                raise ValueError(f"no such position in bank bag {bag}")
        elif not _is_bank(pos) and slot not in player.carried_slot_range(bag):
            raise ValueError(f"invalid carried position {bag} {slot}")


def _move(world, writer, fields, source, target, bind):
    player = world.play
    _, inventory_field, size_field, flags_field = fields
    _validate(world, fields, source, target)
    before = _contents(player, inventory_field)
    if source not in before:
        raise ValueError("source position is empty")
    if target in before:
        raise ValueError("choose an empty destination")
    guid, entry, count = before[source]
    obj = player.objs.get(guid)
    if not entry or not obj:
        raise ValueError("wait for the source item")
    result = {"source": {"bag": source[0], "slot": source[1]},
              "destination": {"bag": target[0], "slot": target[1]},
              "item": inventory.describe_item(world, guid, entry, count)}
    if _bag_slot(source):
        if not obj.u32(size_field) or any(bag == source[1] for bag, _ in before):
            raise ValueError("empty the bank bag before moving it")
        if target[0] == source[1]:
            raise ValueError("cannot place a bank bag inside itself")

    binds = False
    if _bag_slot(target):
        if source[0] == target[1]:
            raise ValueError("cannot install a bag from inside itself")
        world.item_templates.fetch(world, writer, [(guid, entry)])
        template = world.item_templates.records[entry]
        if not template.container_slots or count != 1:
            raise ValueError("bank bag slots require a bag")
        binds = template.bonding == 2 and not obj.u32(flags_field) & item_info.SOULBOUND
        if binds and not bind:
            return dict(result, status="would_bind")
        after = _contents(player, inventory_field)
        if after.get(source) != before[source] or target in after:
            return dict(result, status="inventory_changed")

    def moved():
        after = _contents(player, inventory_field)
        if source in after or after.get(target) != before[source]:
            return False
        if _bag_slot(target):
            installed = player.objs.get(guid)
            if not installed or installed.u32(size_field) != template.container_slots:
                return False
            if binds and not installed.u32(flags_field) & item_info.SOULBOUND:
                return False
        return True

    status = inventory.send_move(world, inventory.SWAP_ITEM, inventory.swap_packet(source, target),
                                 guid, moved, 5.0, "moved")
    return dict(result, **status)


def execute(world, encode, writer, npc_flags, fields, args):
    if (len(args) not in (5, 6) or (len(args) == 6 and args[-1] != "bind=1")
            or not all(arg.isdecimal() for arg in args[:5])):
        raise ValueError(USAGE)
    entry, bag, slot, dest_bag, dest_slot = map(int, args[:5])
    source, target = (bag, slot), (dest_bag, dest_slot)
    if not 0 < entry <= 0xFFFFFFFF or max(*source, *target) > 255 or source == target:
        raise ValueError(USAGE)
    if not (_is_bank(source) or _is_bank(target)):
        raise ValueError("use item-move for carried items")
    bank.open_at(world, encode, npc_flags, "bank-move", args, entry)
    result = _move(world, writer, fields, source, target, len(args) == 6)
    emit_data(world, "bank_move", dict(result, banker_entry=entry, direction="move"))
