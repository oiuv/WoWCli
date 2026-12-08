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

## Live check

An ordinary level 5 character walked from Goldshire to the Stormwind bank and
opened the bank through Newton Burnside (2456). One stack of Tough Jerky moved
from backpack slot 28 to bank slot 39. The same item was present in the bank after
logging out and back in. Withdrawing it restored the original carried and bank
quantities. Both sessions logged out normally.
