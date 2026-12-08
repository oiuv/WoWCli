# Arrange carried bags

Use `inventory-state` to find item positions. The backpack is bag 255 with
slots 23 through 38. Equipped bags use bag numbers 19 through 22. Their contents
start at slot 0, and the equipment rows show each bag's capacity.

- `item-move SOURCE_BAG SOURCE_SLOT DEST_BAG DEST_SLOT` moves an item to an
  empty position, swaps two items, or merges compatible stacks as space permits.
- `item-split SOURCE_BAG SOURCE_SLOT DEST_BAG DEST_SLOT COUNT` splits part of a
  stack into an empty slot or a compatible stack. The realm can place overflow
  in other carried slots if the requested destination has limited space.

For example, `item-split 255 32 255 33 2` splits two items out of backpack
slot 32. The `inventory_move` event reports what the realm actually changed,
including source and destination contents before and after. On a confirmed split,
`destinations` lists the positions and quantities that received items.

A realm rejection tied to the requested item includes `reason_code`.

## Live check

An ordinary character bought five Refreshing Spring Waters for 23 copper and
split them into stacks of three and two. Both stacks kept their positions and
counts after logging in again. Moving the smaller stack to an empty slot kept
its item GUID. Merging it back restored the original stack of five. The player
swapped it with a different item, swapped both items back to their original
positions, and logged out normally.
