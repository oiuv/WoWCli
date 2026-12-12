# Personal bank

Walk into a bank and run `npc-services` to get a nearby banker's entry. Run
`bank-list BANKER_ENTRY` to approach the banker and inspect the personal bank.
The bank list includes occupied slots in the main bank and in equipped bank bags.

To deposit a stack, run `inventory-state` and use the stack's bag and slot in
`bank-deposit BANKER_ENTRY BAG SLOT`. To withdraw a stack, use the coordinates
from `bank-list` in `bank-withdraw BANKER_ENTRY BAG SLOT`. Main backpack and
main bank positions both use bag 255. Each operation moves the whole stack.

Each command opens the bank before reading or moving items. The `bank_move`
event reports `moved` when the item count drops at the source and rises by the
same amount at the destination. A request without that confirmation produces
`unconfirmed`. Check both lists before retrying.

## Buy a bank bag slot

```text
bank-list 2456
bank-buy-slot 2456
bank-buy-slot 2456 67 1000
```

`bank_list.bag_slots` shows unlocked bank bag slots, equipped bags,
capacity and usage. The first two commands show the next slot and its
price in copper. This example buys the first slot only if the current
slot is 67 and the price in `BankBagSlotPrices.dbc` is 1,000 copper.
The build supports seven bag slots, numbered 67 through 73.

`bank_slot_purchase` reports `bought` after both the slot count and the
copper balance change as expected. A stale slot or price yields
`quote_changed`. Missing price data prevents a purchase. The wire request
contains only the banker's GUID, so use data matching the realm. If the
result is `unconfirmed`, inspect the bank and balance before retrying.

An ordinary character on an isolated build 18414 realm unlocked slot
67 for 10 silver. A mismatched price and a repeat of the initial request
both left the balance unchanged. After relogging, the slot was still
available and slot 68 cost 1 gold.

## Move to a specific slot

Use `bank-move BANKER_ENTRY FROM_BAG FROM_SLOT TO_BAG TO_SLOT [bind=1]`
when the destination matters. Choose a free slot. The command moves the
whole stack and checks that the same GUID and count arrived. Use
`bank-deposit` or `bank-withdraw` to let the server choose a slot.

| Location | Bag | Slot |
| --- | --- | --- |
| Backpack | 255 | 23–38 |
| Carried bag | 19–22 | Starts at 0 |
| Main bank | 255 | 39–66 |
| Unlocked bank bag mount | 255 | 67–73 |
| Inside an installed bank bag | 67–73 | Starts at 0 |

For example, with an empty bag at 19/4 and the first bank bag slot
unlocked, install the bag, store a stack, retrieve it and remove the bag.

```text
bank-move 2456 19 4 255 67
bank-move 2456 255 30 67 2
bank-list 2456
bank-move 2456 67 2 255 39
bank-move 2456 255 39 255 30
bank-move 2456 255 67 19 4
```

Empty the bag before removing it. If `bank_move.status` is `would_bind`,
review the item and repeat with `bind=1` only if you want it soulbound.
For `inventory_changed` or `unconfirmed`, check both lists again.

On the isolated realm a six-slot Linen Bag retained four Linen Cloth
in slot 2 across a relog. The client blocked removal until the bag was
empty. Installing a Netherweave Bag required confirmation the first
time. It provided 16 slots and stayed bound after removal. Reinstalling
it required no further confirmation.

## Live check

An ordinary level 5 character walked from Goldshire to the Stormwind bank and
opened the bank through Newton Burnside (2456). One stack of Tough Jerky moved
from backpack slot 28 to bank slot 39. The same item was present in the bank after
logging out and back in. Withdrawing it restored the original carried and bank
quantities. Both sessions logged out normally.
