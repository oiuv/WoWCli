# Equipment

Run `inventory-state` to see the contents of your bags, your equipment, and the bags
you have equipped. Equipment rows include slot names and the durability reported by
the realm for items with durability.

- `equip ITEM_ENTRY` equips the first matching item in your bags.
- `equip-from BAG SLOT` equips the item in a specific bag position. Add
  `to=EQUIPMENT_SLOT` to choose the target, for example `equip-from 255 26 to=waist`.
- `unequip EQUIPMENT_SLOT` returns the item to your bags. Add `bag=255` for the
  backpack or use an equipped bag number from 19 to 22.

Use the numeric equipment slot or its name from `inventory-state`. The
`equipment_move` event identifies the item and observed slot after the server update.
For an unequip, it includes the item's destination bag and slot. If the realm
explicitly refuses the move, the result includes `rejected` and its `reason_code`.
A move with neither confirmation nor a matching refusal remains `unconfirmed`.

## Slot names

| Slots | Names in order |
| --- | --- |
| 0-9 | `head`, `neck`, `shoulders`, `shirt`, `chest`, `waist`, `legs`, `feet`, `wrists`, `hands` |
| 10-14 | `finger1`, `finger2`, `trinket1`, `trinket2`, `back` |
| 15-18 | `main-hand`, `off-hand`, `ranged`, `tabard` |
| 19-22 | `bag1`, `bag2`, `bag3`, `bag4` |

## Live check

An ordinary level 5 paladin equipped a belt in the specified waist slot and
auto-equipped gloves. The original `equip` command also put the character's vest
back on and reported the chest slot. The client displayed each item's durability.
The realm rejected an attempt to equip a shield while the character held a
two-handed hammer, and the client reported reason code 13.

The belt and gloves were still equipped after login. The player removed them
with automatic placement and an explicit backpack destination, restoring the
original equipment, items, and bag positions before logging out.
