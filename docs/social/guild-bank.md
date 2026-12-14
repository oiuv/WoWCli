# Guild bank

Join a guild and stand near an in-world guild vault. Use `nearby 60 kind=go` to find the vault's game object entry and pass that number as `BANK_ENTRY`. Run `guild-bank BANK_ENTRY` to see the balance, unlocked tabs and your permissions.

| Command | Effect |
| --- | --- |
| `guild-bank BANK_ENTRY [TAB]` | Show the vault balance, labels, and items in the selected tab. Defaults to tab 1. |
| `guild-bank-buy-tab BANK_ENTRY confirm=1` | Buy the next tab with the guild leader's own gold. |
| `guild-bank-redeem-voucher BANK_ENTRY TAB confirm=1` | Redeem a matching voucher from the guild leader's carried bags for tab 7 or 8. |
| `guild-bank-deposit-money BANK_ENTRY COPPER` | Move money from your wallet to the vault. |
| `guild-bank-withdraw-money BANK_ENTRY COPPER` | Move money to your wallet, subject to guild rank and remaining allowance. |
| `guild-bank-deposit BANK_ENTRY BAG BAG_SLOT TAB BANK_SLOT [count=N]` | Deposit an item stack or part of it into an empty slot or a compatible stack with enough space. |
| `guild-bank-withdraw BANK_ENTRY TAB BANK_SLOT [count=N]` | Take all or part of a bank stack. The realm chooses a spot in your carried bags. |
| `guild-bank-move BANK_ENTRY FROM_TAB FROM_SLOT TO_TAB TO_SLOT [count=N]` | Move a stack or part of it within the bank. Compatible stacks merge when there is room. Two different items can exchange slots when moving the whole stack. |
| `guild-bank-tab BANK_ENTRY TAB "NAME" ICON` | Change a tab's name and icon. The name can use up to 16 UTF-8 bytes. |
| `guild-bank-note BANK_ENTRY TAB ["TEXT"]` | Read or edit the tab note. Pass `""` to clear it. |
| `guild-bank-log BANK_ENTRY TAB\|money` | Read the item ledger for a visible tab or the guild money ledger. Cross-tab moves are logged in the item's source tab. |

Bank tabs and slots start at 1. Use the `bag` and `bag_slot` values from `inventory-state` as shown. One gold is 10,000 copper. Tabs 1–6 use gold and tabs 7–8 use guild bank vouchers. Unlock the tabs in order.

The command picks the matching voucher from your carried bags. Tab 7 uses item 62286 and tab 8 accepts item 62287 or 68136. The vouchers share a five-second cooldown. If the command returns `cooldown`, wait for it to expire before trying again. WoWCli reports `redeemed` when it sees the new tab and one voucher removed from the bags. After an `unconfirmed` result, check `guild-bank BANK_ENTRY` and `inventory-state` before retrying.

Each operation emits `guild_bank_result` with its server-observed status. A transfer reports `moved` after both the source and destination reflect the amount. If the result is `unconfirmed`, refresh the tab and your inventory before sending another transfer. Loading the extracted 18414 item catalog adds item names and enables safe merging into an occupied slot.

## Live check

On an isolated 5.4.8 realm, two ordinary accounts used a guild leader and a
member. The leader purchased tabs 1–2, edited the first tab's label and note,
moved copper between the vault and wallet, deposited and withdrew partial stacks,
merged a stack and swapped items across tabs. Both tab ledgers and the money
ledger reflected the transfers. The member could deposit money and received
permission denials for restricted actions. The realm rejected a bound item
and the client preserved an occupied slot when depositing a different item.
After the leader logged out and back in, the balances, tab settings and item
stacks matched the final state before logout.

Two guild leaders on the isolated realm also bought tabs 1–6 with gold, then
redeemed vouchers for tabs 7 and 8. Both tab-8 item variants were verified.
An attempt during the shared cooldown left the voucher in the player's bags.
The new tabs persisted in the database and after a player relogged.
