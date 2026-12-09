# Void storage

Use `npc-services` to find a vaultkeeper. These examples use Vaultkeeper Razhid in Stormwind (`54443`).

```text
void-storage-unlock 54443
void-storage-list 54443
void-storage-deposit 54443 ITEM_GUID [ITEM_GUID ...]
void-storage-move 54443 0 7
void-storage-withdraw 54443 7 [SLOT ...]
```

The vault has 80 slots numbered `0` to `79`. Unlocking costs 100 gold. Depositing costs 25 gold per item. Withdrawals and moves are free on the 18414 realm. A deposit or withdrawal accepts up to nine items. For moves and withdrawals, a `void:GUID` from the vault list can replace the source slot.

Use `inventory-state` to find the GUID of a carried, bound item. The CLI checks that the item is non-stackable and has no limited duration. Depositing removes enhancements such as gems, enchants, reforging, and transmog. If the CLI detects a loss, add `confirm=1` only when you intend to proceed. [Blizzard's Void Storage policy](https://worldofwarcraft.blizzard.com/en-gb/news/9999597)

`void_storage_result` reports the observed result together with changed items and any charge. A move to an occupied slot swaps the two items. Withdrawal creates a new carried item GUID. After a `partial` or `unconfirmed` transfer, check `void-storage-list` and `inventory-state` before retrying.

## Live verification

At Vaultkeeper Razhid on an isolated build 18414 realm, an ordinary level-90 character unlocked an empty vault for 100 gold. An enhanced item triggered the confirmation guard. With explicit confirmation, the character deposited two items for 50 gold, moved one to a vacant slot, and swapped the two occupied slots. A fresh login confirmed the positions and exposed both items as transmog sources. A mixed slot/GUID batch withdrawal returned the two items without a fee. Another login confirmed the empty vault, both returned items, and the final balance.
