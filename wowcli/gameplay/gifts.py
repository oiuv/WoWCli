"""Wrap one carried item as a gift and verify the resulting inventory change."""

import math

from wowcli.gameplay import inventory
from wowcli.session import emit_data


WRAP_ITEM = 0x02DF
_WRAPPING_PAPER = 0x200
_SOULBOUND = 0x01
_BAG_TYPE = 18
_USAGE = "usage: wrap-gift PAPER_GUID ITEM_GUID [timeout=SECONDS]"


def execute(world, writer, flags_field, gift_field, args, tokens, options):
    if len(tokens) != 2 or len(args) != len(tokens) + len(options) or options.keys() - {"timeout"}:
        raise ValueError(_USAGE)
    timeout = float(options.get("timeout", "5"))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")

    player = world.play
    paper = inventory.find_carried(player, tokens[:1])
    item = inventory.find_carried(player, tokens[1:])
    paper_bag, paper_slot, paper_guid, paper_entry, paper_count = paper
    bag, slot, guid, entry, count = item
    if paper_guid == guid:
        raise ValueError("choose separate wrapping paper and gift item GUIDs")
    if paper_count < 1 or count != 1:
        raise ValueError("choose a loaded stack of wrapping paper and a single item")

    templates = world.item_templates
    templates.fetch(world, writer, [(paper_guid, paper_entry), (guid, entry)])
    if paper not in player.inventory() or item not in player.inventory():
        raise ValueError("the selected inventory slots changed while checking the items")

    if not templates.records[paper_entry].flags & _WRAPPING_PAPER:
        raise ValueError("the selected paper GUID is not wrapping paper")
    template = templates.records[entry]
    obj = player.objs.get(guid)
    if obj is None or obj.entry != entry:
        raise ValueError("wait for the selected item to load")
    flags = obj.u32(flags_field)
    if flags & inventory.WRAPPED or obj.u64(gift_field):
        raise ValueError("the selected item is already wrapped")
    if flags & _SOULBOUND or template.inventory_type == _BAG_TYPE or template.stack_size != 1 or template.max_count > 0:
        raise ValueError("choose an unbound, non-stackable item without a unique limit or bag type")

    def observe():
        carried = {row[2]: row for row in player.inventory()}
        current_paper = carried.get(paper_guid)
        remaining = current_paper[4] if current_paper else 0
        wrapped = player.objs.get(guid)
        wrapped_entry = None
        if (wrapped is not None and guid in carried and wrapped.entry
                and wrapped.u32(flags_field) & inventory.WRAPPED and wrapped.u64(gift_field) == world.char_guid):
            wrapped_entry = wrapped.entry
        return wrapped_entry, remaining

    def confirmed():
        wrapped_entry, remaining = observe()
        return wrapped_entry is not None and remaining == paper_count - 1

    # Two positional records, with both bag and slot present for each record.
    payload = bytes((0x80, paper_slot, paper_bag, slot, bag))
    result = inventory.send_move(world, WRAP_ITEM, payload, guid, confirmed, timeout, "wrapped",
                                 related_guids=(paper_guid,))
    wrapped_entry, remaining = observe()
    emit_data(world, "wrap_gift", {
        **result,
        "item_guid": str(guid), "item_id": entry, "bag": bag, "slot": slot,
        "wrapped_item_id": wrapped_entry, "paper_guid": str(paper_guid), "paper_id": paper_entry,
        "paper_count_before": paper_count, "paper_count_after": remaining,
    })
