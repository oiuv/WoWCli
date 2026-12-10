# Loot and rewards

Use `loot-nearby [RADIUS]` to find nearby corpses that the realm has marked
lootable. Approach a corpse and use `loot-open SOURCE_GUID`. A single action
can open multiple corpse windows through area loot. Use `loot-state` to see
the open windows, copper, item names, stack counts and slot numbers.

- `loot-take LOOT_GUID SLOT` collects a whole item stack. Use the loot window
  GUID and the slot from its `items` list. The `loot_take` event reports
  `taken` after the slot is removed and the carried item count increases.
- `loot-money` collects copper across the open windows. The `loot_money`
  event reports both the offered total and the amount credited to this
  character. The realm can divide the copper among nearby party members.
- `loot-close [SOURCE_GUID]` closes one window by its source GUID, or closes
  all open windows when called without an argument.
- `loot-all [SECONDS]` collects available item stacks and copper, then closes
  the windows. The `loot_all_result` event reports the outcome for each stack,
  the amount received and the close result.

With `--instance-history` enabled, confirmed items and copper collected
directly from corpses and chests inside a dungeon or raid are saved with the
visit. See [Instance history](dungeon-finder.md#instance-history).

Check the current window and carried inventory before retrying an
`unconfirmed` claim. The realm reports roll, master loot and locked slots
through `slot_type`. Direct collection uses item slots marked
`available: true`. The `currencies` list shows currency drops alongside the
items and copper.

## Roll on group loot

```text
loot-rolls
loot-roll need LOOT_GUID SLOT
loot-roll greed LOOT_GUID SLOT
loot-roll pass LOOT_GUID SLOT
```

The list shows each affected item's loot GUID, slot, allowed choices, and
remaining time. With exactly one eligible item, you can omit the GUID and slot.
Choose `disenchant` when the realm offers it. The legacy `roll` command accepts
the same arguments.

`loot_roll_vote` reports whether the realm acknowledged your choice.
`loot_roll_result` reports the winner or an all-pass result. For a Need or Greed
win, `loot_roll_receipt` reports the matching increase in your bags. With
instance history enabled, that receipt is saved to the visit with its source.
Disenchant outcomes show the winner and mark the material receipt unconfirmed.

## Open a carried container

Find the container's bag and slot with `inventory-state`, then run
`open-item BAG SLOT [timeout=SECONDS]`. The `open_item` event contains the
matching loot window once the realm opens it. The client checks the realm's
item template and can read the extracted item table if the template reply is
unavailable. A wrapped gift reports `unwrapped` when the revealed item
appears.

Use the window's loot GUID and slot with `loot-take`, or collect its
contents with `loot-all`. To leave contents for later, use
`loot-close SOURCE_GUID`. The realm removes an emptied container from the
bag.

## Build 18414 protocol

The source GUID identifies a corpse or container. The loot GUID and slot
identify the selected item in `CMSG_AUTOSTORE_LOOT_ITEM`. Window and slot changes
arrive in `SMSG_LOOT_RESPONSE`, `SMSG_LOOT_REMOVED` and
`SMSG_LOOT_RELEASE_RESPONSE`. Copper collection uses
`SMSG_LOOT_CLEAR_MONEY` and `SMSG_LOOT_MONEY_NOTIFY` alongside the wallet
update.

## Live check

Two ordinary characters on an isolated 5.4.8 realm received three simultaneous
roll offers from Adarogg. They voted by slot, received one item each, and both
passed on the third. WoWCli confirmed the winning items in their bags and
preserved the encounter's receipt for a fresh login.

On an isolated 5.4.8 realm, an ordinary character defeated Adarogg in
Ragefire Chasm and collected two Linen Cloth and 53 copper. The visit
stored the boss's loot source and the amounts received. After starting
a new client session, the character could still query that visit.

An ordinary character defeated two Northwatch Scouts in Durotar. The first
loot window showed one Small Barnacled Clam and 10 copper. The character
took the item by slot, collected the copper separately, and closed the
window. The second window contained two items and 10 copper. The existing
`loot-all` command collected both stacks and the copper, then closed the
window. The three items and 20 copper were present after logging back in.

Two additional nearby corpses opened together in one area-loot action.
The client read both windows, claimed five stacks and collected the two
10-copper payouts. Both windows closed and all items and copper persisted
after logging back in.

In Northshire Valley, Aldric used the realm's item metadata to open
Imported Supplies with the extracted client data disabled. A second open
reported `already_open`. Closing the window left the supplies in the bag.
After signing back in, Aldric reopened the same container and took the same
seven Cocoa Beans by loot slot. The realm removed the empty container and
closed the window automatically. Another login preserved the seven Cocoa
Beans and the container's removal. Wrapped gifts and changed inventory slots
are covered by regression tests.
