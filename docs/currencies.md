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

## Live check

Aldric learned Apprentice Cooking, collected 12 Juicy Apples in Stormwind,
and turned in *The King's Cider* (26183). The reward offer listed one
Epicurean's Award. The realm then sent a live balance update for currency 81
with a balance of one. Both ID and name filters returned that balance. The
initial packet after relogging retained the balance and reported one earned
that week. Dedicated weekly cap updates are covered by regression tests.
