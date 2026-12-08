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
   must accept. If an item or the amount changes, review the new revision.
   Until both players accept, use `trade-unaccept` to withdraw acceptance or
   `trade-cancel` to end the trade.

A `complete` phase reports the realm's completion message. The
`settlement.status` becomes `verified` when the wallet and carried quantities
match the offer. It includes the copper delta and the item deltas by entry.
`accept_sent` records the local confirmation request before completion.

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
