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

Names are optional and come from extracted build 18414 client data. Look up
static currency metadata offline with `python -m wowcli data lookup currency 81`.
Balances and cap changes come from the live realm.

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
