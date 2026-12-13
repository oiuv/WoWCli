# Character currencies

Run `currencies` in an authenticated session to list the realm's observed
currency balances. Filter by ID with `currencies 81` or by part of a name with
`currencies Epicurean`. Use `state` for gold, silver, and copper.

The response includes `received` so consumers can distinguish an empty wallet
from a session that has not received the initial packet. Reported values use the
realm's visible units. The fields `week_earned`, `week_limit`, and
`season_earned` expose the fields sent by the realm when available. A null
balance indicates that we received a cap for an ID before receiving its balance.

The client receives `currency_changed` with the new balance and the difference
from the last observed balance. The difference is null when the prior balance
was unavailable. The `currency_week_limit` event reports a weekly cap change.

## Watch for a weekly reset

When the realm sends `currency_week_reset`, run `currencies 396` to check
the new week. The event's `cleared_ids` lists currencies whose observed
weekly totals were positive. An empty list still confirms the reset.
A reset clears `week_earned` even for currencies without a cap. It leaves
balances, weekly limits, season totals and tracking flags unchanged.
A reset cannot confirm an exchange. Check the credit and payment separately.

On the isolated realm, a warrior stayed online through a scheduled reset.
The weekly Valor Points counter fell from 300 to zero. The balance stayed
at 875, the weekly limit at 1,000 and the season total at 1,137. The
backpack tracker remained enabled. Epicurean's Awards went from two earned
to zero with nine still held. Both results persisted after login.

Names are optional and come from extracted build 18414 client data. Look up
static currency metadata offline with `python -m wowcli data lookup currency 81`.
Balances and cap changes come from the live realm.

## Exchange currency at a vendor

```text
vendor-list 73305
currencies 777
vendor-exchange 752
```

Add [`guid=GUID`](gameplay/merchants.md#choose-a-specific-merchant) to
`vendor-exchange` to verify the merchant before confirming the exchange.
Find a type 2 offer on the current [vendor page](gameplay/merchants.md#merchants).
The Timeless Isle merchant 73305 offers one Mogu Rune of Fate (752)
for 1,000 Timeless Coins (777). Use `bundles=N` to request multiple
bundles and `slot=N` to select one of several offers.

Check the `vendor_exchange` preview for the gain, balances, costs and
any limits. Only send its `confirm_command` if you accept the price.
This command includes `revision=N confirm=1` and checks the same page
and current balances again. Opening another page invalidates the number.
The check needs `CurrencyTypes.dbc` and `ItemExtendedCost.db2`.

A blocked exchange sends no purchase. The client checks the total and
weekly limits before spending anything. Currency data lookups expose
`total_cap_raw` and `week_cap_raw` in client table units. Divide by
`precision` for displayed units. Zero means no cap in that table.
A realm can override those limits.

The realm sends wallet changes separately. Only `exchanged` confirms
both the credit and payment. After an `unconfirmed` result, check the
two balances and inventory before considering another exchange.

On the isolated realm, a paladin started with 3,000 test coins and
exchanged 2,000 at vendor 73305 for two runes. Both balances persisted
after login. With two runes held and a cap of 20, a request for 19 more
stopped locally with `currency_cap`. Neither wallet changed.

## Track a currency

```text
currencies Justice
currency-flag Justice Points backpack on
currency-flag 395 inactive off
currencies 395
```

Choose a single wallet entry by ID or an unambiguous name. Use `backpack` to
track a balance or `inactive` to mark it unused. To free a slot after
`backpack_full`, turn off an existing tracker. The client follows the
[three-currency backpack limit](https://warcraft.wiki.gg/wiki/API_GetBackpackCurrencyInfo).
The bit names follow [CurrencyDbFlags](https://github.com/TrinityCore/TrinityCore/blob/cata_classic/src/server/game/Miscellaneous/SharedDefines.h#L6678-L6691).

The realm accepts the whole mask without an immediate reply. After
`currency_flag` returns `requested`, `currencies` shows `pending_flags`
separately from the last observed `flags`, `backpack` and `inactive`.
Further changes preserve other bits, including pending edits. A repeated
setting returns `pending` or `unchanged` without another request. Log in
again to verify the saved values. A balance update alone cannot confirm them.

On an isolated build 18414 realm, a character with four test currencies
tracked three, marked two inactive and hit the limit on the fourth.
The next login returned masks 4, 4, 12 and 8 for IDs 390, 392, 395 and 81.
Freeing a slot allowed a different tracker. After clearing all flags and
logging in again, every balance and mask matched the starting wallet.

## Live check

Aldric learned Apprentice Cooking, collected 12 Juicy Apples in Stormwind,
and turned in *The King's Cider* (26183). The reward offer listed one
Epicurean's Award. The realm then sent a live balance update for currency 81
with a balance of one. Both ID and name filters returned that balance. The
initial packet after relogging retained the balance and reported one earned
that week. Dedicated weekly cap updates are covered by regression tests.
