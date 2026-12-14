# Buying, selling and refunds

Find a shop with [`npc-services 100 service=vendor`](../gameplay/npc-services.md#find-the-nearest-service).
Use [`gossip-open`](../gameplay/gossip.md) to see whether the merchant has more than one page.

## Merchants

After choosing a shop with `gossip-choose`, run `vendor-list` with **no
arguments** to read the very same page. Some merchants have different
stock behind different options. `vendor-list NPC_ENTRY` opens the default
shop and replaces the current page.

```text
gossip-open 295
gossip-choose 2
vendor-list
buy 295 159 count=5 revision=3
```

Use an option from your menu and replace `3` with the `revision` from
`vendor_list` or `gossip_choose.service`. This number identifies the
**shop page** within the session. The menu's own revision is separate.
With a page revision, `buy` requires the same visible NPC within five
yards, checks the item and slot, and sends no request for a new list.
A different page, a new conversation or a purchase invalidates the old
page. Reopen it before ordering again. Without a revision, `buy` requests
the default shop as usual.

On the isolated realm, a temporary option on Farley (295) used the
realm's VendorTest 465 list. The alternate page had 22 entries and
the default page had 12. The selected page delivered item 2723 for
47 copper. Reusing the revision or replacing it with the default page
blocked the stale order. A regular purchase delivered five waters for
23 copper. The temporary option was removed after the test.

- `vendor-list NPC_ENTRY` shows item IDs, copper prices, stock, and bundle
  sizes. Extended prices list currency amounts, trade-in items and eligibility
  requirements when `ItemExtendedCost.db2` is available. A stock value of
  `-1` means unlimited stock. Inspect a record offline with
  `python -m wowcli data lookup item-extended-cost 3934`.
- `buy NPC_ENTRY ITEM_ID [slot=N] [count=N] [revision=N] [preview=1]` buys the number of individual
  items specified by `count`, which defaults to one. The listed price is for
  the displayed bundle. Choose a whole number of bundles for extended prices.
  Use `slot=N` if the same item has multiple offers. The `vendor_buy` event
  reports received items, copper spent and the realm's rejection reason when
  supplied. For extended prices, `cost_verified` confirms that observed
  item and currency deductions agree with the quote at the realm's displayed
  precision. A completed purchase can have an unverified cost when the price
  table or debit observation is unavailable.
- For currency offers (type 2), use [vendor-exchange](currencies.md#exchange-currency-at-a-vendor)
  to check costs and caps before confirming an exchange.
- `vendor-sell NPC_ENTRY BAG SLOT COUNT` sells the specified quantity from
  one carried stack. Use `inventory-state` to find its bag and slot. A
  confirmed sale reports the copper received and the buyback slot.
- `vendor-buyback-list NPC_ENTRY` shows recent sales and their buyback
  prices. Use `vendor-buyback NPC_ENTRY SLOT` with a reported slot to restore
  the sold stack. Check `vendor_buyback` for the result, received count and
  copper spent. Some buyback entries have an unknown count until collected
  when the realm omits the stack size.

If a transaction reports `unconfirmed`, review the bag, wallet and buyback
state before retrying.

### Return an extended-cost purchase

Use `inventory-state` to find the purchased item's GUID. Check
`item-info ITEM_GUID` for `instance.refundable`. Only single carried
purchases with the refund flag qualify.

```text
vendor-refund ITEM_GUID
vendor-refund ITEM_GUID confirm=1
```

The first command requests the original payment and estimates the time left
in the two-hour window using the character's played time. Logging out pauses
that clock. Confirmation repeats the quote and checks the same bag slot,
GUID and refund flag before sending a single return request.

The `vendor_refund` event reports `refunded` after the receipt, removal of
the purchased item, and all item, copper and currency changes agree. A
currency receipt uses raw units. The client uses the local currency table
to compare these with the displayed quote and wallet balance. Missing
precision or an incomplete change yields `unverified`. For either
`unverified` or `unconfirmed`, check the bag and balance before trying
again. `rejected` includes the realm's reason code.

On build 18414 an ordinary character returned item 76985 for token 78178.
After separate relogs, returning 77088 restored 1,250 Justice Points and
returning 93896 restored both item 42991 and 1,090 Justice Points. The
character's hearthstone was ineligible.

### Selling whole stacks

Start with a preview. The command reads item records from the realm and
does not approach a vendor or send a sale when `preview=1` is set.

```text
sell 58154 junk preview=1
sell 58154 junk except=7074
vendor-buyback-list 58154
```

- `junk` selects priced grey items in the backpack and carried bags. It skips
  quest-class and quest-bound items, active quest source items and item
  objectives. Missing active quest data stops the selection.
- `items=7073,7074` selects specific entries of any quality.
- `all` selects every eligible stack, including valuable items. Only use
  this mode after checking the list. Use `except=ENTRY,...` with any mode.
  All modes skip zero-price, wrapped, refundable and broken items.

The `vendor_sales` event lists the stacks and `estimated_copper`. Running
without `preview=1` builds a fresh selection. Each confirmed sale needs a
matching count decrease, a new buyback entry and an equal copper gain.
Check `sold_stacks`, `sold_count`, `received_copper` and individual `sales`.
A changed stack or price, rejection or missing confirmation stops the batch.
Previous sales stand. The realm has 12 buyback slots, so older sales may
disappear during a large batch.

On a local build 18414 realm, excluding Chipped Claw left two Broken Fang
stacks (20 and 4) worth 144 copper. The player sold both, kept Linen Cloth
and the claws, then bought the two stacks back for the same amount.
Separate entry and exclusion checks sold and recovered three claws and four
pieces of cloth. Final counts and the copper balance matched the initial state.

## Choose a specific merchant

Use `npc-services 30 service=vendor` to find the entry and GUID of the
merchant you want. Two nearby vendors can share the same entry. Replace
the sample GUID below with the one in your chosen row.

```text
vendor-list 47858 guid=17379596510567808188 item=159
buy 47858 159 count=5 guid=17379596510567808188 preview=1
```

With an entry, `vendor-list` walks to that spawn and opens its default
shop. Without an entry, `guid=` checks the current shop without moving.
`buy` and `vendor-exchange` preserve an explicit GUID in the suggested
command. The GUID selects the merchant and `revision` selects the
specific shop page. Keep both when confirming the purchase.

`sell`, `vendor-sell`, `vendor-buyback-list` and `vendor-buyback` also
accept `guid=`. The seller is checked before any transaction. The
`sell` preview only checks your items. It echoes `requested_guid` without
trying to contact that seller.

On the isolated realm, two copies of Albert Garner (47858) were visible.
Selecting the second rejected the first one's suggested purchase without
a debit. A new preview at the second vendor led to five waters for 25
copper. The hunter sold and bought back one water there and then a whole
stack at the other vendor. The balance returned to 146 copper with all
five waters present. On the Timeless Isle, a separate exchange kept
the merchant GUID and credited one Mogu Rune of Fate.

## Find an offer

```text
vendor-list 295 limit=5
vendor-list limit=5 page=2
vendor-list name=Spring Water
vendor-list item=159
```

Include the vendor entry once to open a shop. Leave it out to search
the current list without walking or opening a different shop. Use
`item=ID` for items or `currency=ID` for a currency sold by the vendor.
For example, `vendor-list 73305 currency=752` looks for a Mogu Rune of
Fate. A name matches part of the local name, ignoring case. Missing
names are skipped and counted in `unnamed` during a text search. Use
an ID to find those offers.

`total` counts the whole shop and `matched` counts all matches before
pagination. With no pagination options you get all matches. Pages
start at 1 and use 20 results when only `page` is set. Repeat your
filters and limit with `page` set to `next_page` until it is null.
Filtering preserves the original `slot`, `revision` and full offer list
used by `buy` and `vendor-exchange`.

On the isolated realm, three pages of 5, 5 and 2 offers reproduced all
12 slots in Farley's shop. Searching by name and by item 159 returned
the same water. On the Timeless Isle, currency 752 was in slot 13 of 24
and `item=752` matched nothing. The exchange preview still used slot 13.

## Preview a purchase

```text
vendor-list 295
buy 295 159 count=5 preview=1
```

Open the shop first. A preview checks the current page, asks for item
data if needed and keeps the character in place. It sends no purchase,
attack or resurrection request. `vendor_buy` reports the requested number
of items, displayed bundle price, estimated total in copper, stock,
trade-ins, currency costs and [remaining bag capacity](../items/bags.md).

If the result is `blocked`, read `reason` and `problems` when supplied.
Otherwise inspect the price and any eligibility requirements, then run
the returned `buy_command` to order from that specific page. The realm
checks eligibility, stock and funds again. The listed price rounds one
bundle after discounts. Partial and multiple bundles can round differently
at checkout. Use `spent_copper` on the actual transaction for the debit.

On the isolated realm, a warrior with 30 copper previewed ten waters and
saw insufficient funds. The suggested command for five charged the
predicted 23 copper and added five waters. A second warrior with no free
slots could add 19 items to a stack of one. The previews for 20 items
and for a new stack both reported `inventory_full`, leaving 460 copper
untouched. A Timeless Isle offer required 10,000 coins against a balance
of 1,000 and returned `insufficient_payment`.

## Live merchant transactions

An ordinary test character listed Godric Rothgar's eight offers. The client rejected
an invalid slot and then used the listed slot to buy a Small Shield, quoted at 34 copper.
The backpack count increased by one.

At Innkeeper Allison (6740) in Stormwind, an ordinary character bought five
Refreshing Spring Water for the advertised 23 copper. A separate purchase
with insufficient funds returned inventory error 29 and changed neither the
wallet nor the inventory.

The character sold two waters from a carried stack and separately sold
a full stack of nine. Both transactions added an item to the buyback list
and credited one copper per water. Buying both stacks back cleared their
buyback slots and restored their quantities and cost. The final balance and
inventory persisted after logging back in.

Aldric traded one Epicurean's Award to Bario Matalli (49701) for Imported
Supplies (68689). The purchase receipt and inventory showed one item received,
and the currency update showed a debit of one. Both values persisted after
reconnecting. A repeat attempt with an empty currency balance returned
`missing_vendor_requirements` and left the item count at one. The same build
also bought five Refreshing Spring Water from Innkeeper Allison for 23 copper.
Material deductions and fractional currency costs are covered by regression
tests.
