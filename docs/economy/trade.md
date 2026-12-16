# Player trading

Start with two nearby characters. Run `nearby 10 kind=player` to get the
other player's GUID.

1. Run `trade-open PARTNER_GUID`. The other player uses `trade-state` to read
   the invitation and `trade-begin PARTNER_GUID` to open the trade window.
2. Use `trade-item TRADE_SLOT BAG SLOT` to place an entire stack from the
   positions shown in `inventory-state`. Transfer slots are numbered 0 to 5.
   Slot 6 displays an item that stays with its owner. Use
   `trade-clear TRADE_SLOT` to remove an offered item and
   `trade-gold COPPER` to set the offered copper, including zero.
3. Run `trade-state` to review both offers. The player's selections appear
   under `own`. The realm's reported offer from the other player appears under
   `partner`. An incoming offer update also emits `trade_offer`.
4. Run `trade-accept REVISION` with the revision from the review. Both players
   must accept. If an item, the amount, or an offered spell changes, review the new revision.
   Until both players accept, use `trade-unaccept` to withdraw acceptance or
   `trade-cancel` to end the trade.

A `complete` phase reports the realm's completion message. The
`settlement.status` becomes `verified` when the wallet and carried quantities
match the offer. It includes the copper delta and the item deltas by entry.
`accept_sent` records the local confirmation request before completion.

## Check whether an item can transfer

Add `preview=1` to `trade-item TRADE_SLOT BAG SLO`T to check the item
without changing the offer. The `trade_item` event reports its binding and
whether the slot transfers ownership. Ordinary soulbound items are blocked
from slots 0 to 5, leaving the trade open. Slot 6 can still display a
soulbound item for enchanting.

For a temporarily tradeable soulbound drop, the preview estimates
`trade_seconds_remaining` from the owner's in-game played time. A null
value means the time could not be confirmed. `recipient_check=realm_on_accept`
means the realm checks the recipient's eligibility when the trade is accepted.
Before sending acceptance, WoWCli also checks that selected items still
have a transferable binding.

## Trade-slot enchanting

The owner puts the gear in slot 6 with `trade-item 6 BAG SLOT`. The enchanter uses `trade-enchant SPELL_ID` to offer a learned spell. Use `replace=1` when intentionally overwriting an enchantment, including an enchantment slot whose current value the partner's offer cannot display.

Review the enchantment and its current revision in `trade-state`. The preview uses the item owner's level when observed. Each player accepts that revision separately with `trade-accept REVISION`. The realm applies the spell at settlement. Any offered gold or other tradable items are exchanged as part of the same trade. The slot 6 item stays with its owner. The owner's `settlement.received_enchant` verifies the item GUID and the installed enchantment after completion.

Trade-slot enchanting uses learned spells. Enchanting scrolls can be applied to your own equipment with `enchant-scroll`.

## Protocol

The build 18414 client receives `SMSG_TRADE_STATUS` (0x1963) for invitations,
acceptance changes and terminal results. `SMSG_TRADE_STATUS_EXTENDED` (0x181E)
carries an offer's copper, items, stack counts, and item modifiers. The
realm's outgoing offer updates normally go to the other participant, so
the client keeps its own offered stacks by their inventory GUIDs.

## Live check

Two ordinary characters opened a trade in Stormwind and offered one
Refreshing Spring Water for seven copper. The seller sent acceptance,
withdrew it, and the buyer cancelled. Both inventories and balances stayed
at their starting values.

In a new trade the seller displayed the water in slot 6 and cleared that
slot before moving it into a transfer slot. The buyer raised the offer from
seven to eleven copper after the seller's first acceptance. The previous
revision was rejected. Both players accepted the revised offer. WoWCli
verified the water and copper deltas on both sides, and both changes
persisted after logging back in.

### Bound items and temporary trading

Two ordinary characters verified that offering a soulbound Hearthstone in
a transfer slot left the trade open. The same Hearthstone appeared in slot 6
and stayed with its owner. A Ravager with temporary trading enabled showed
a countdown based on played time. After the eligible recipient accepted,
both clients verified the inventory changes, and the server saved the new owner.

### Non-transfer slot enchanting

On an isolated build 18414 realm, two ordinary characters used a learned bracer enchant in slot 6. Cancelling the first proposal preserved the original enchant and the enchanter's reagents. In a second trade the owner reviewed the level-90 preview and accepted a revised offer of 2 gold. The item and materials stayed unchanged until the enchanter also accepted. Both balances changed as offered, one reagent was spent, and the owner's original item GUID carried the new enchant. A fresh login confirmed the enchant and ownership.
