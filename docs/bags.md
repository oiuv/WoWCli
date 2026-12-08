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

## Check available bag slots

`inventory-state` includes `bag_space` with total capacity and slot counts.
Each row in `bag_space.containers` includes its own counts and
`empty_slots` for use with `item-move`. The slot counts describe physical
positions. The realm applies stack limits and bag restrictions when an item
is moved or received.

If an equipped container's size has yet to arrive, its capacity and the
aggregate counts are null. Counts for containers that have arrived are still
available separately.

Purchase, loot, and quest-reward rejections that report an inventory error
include its numeric `inventory_error` and a readable `inventory_reason`.
For example, `inventory_full` is the realm's code 50. Moves and equipping
use the existing `reason_code` with the same `inventory_reason` names.

## Live check

An ordinary character bought five Refreshing Spring Waters for 23 copper and
split them into stacks of three and two. Both stacks kept their positions and
counts after logging in again. Moving the smaller stack to an empty slot kept
its item GUID. Merging it back restored the original stack of five. The player
swapped it with a different item, swapped both items back to their original
positions, and logged out normally.

A second check started with all 16 backpack slots occupied. Both a boot
purchase and looting a Scorpid Worker Tail returned code 50
(`inventory_full`). Equipping a six-slot pouch raised the total capacity
to 22 and opened seven slots. The player then took the tail, moved it to
slot 0 of the pouch, and bought the boots for 56 copper. A fresh login
showed the tail in the same slot and 17 occupied slots out of 22.
