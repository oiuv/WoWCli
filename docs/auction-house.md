# Auction house search

Use `npc-services` near an auction house to get an auctioneer's entry number.
For example, `auction-search 8670 Copper Ore` approaches Auctioneer Chilton
in Stormwind and searches for names containing Copper Ore. Omit the name to
browse all listings.

The realm accepts `quality=N`, `item-class=N`, `item-subclass=N`,
`inventory-type=N` and `usable=1` filters. Use `min-level=N` to filter by
required level and add `max-level=N` for an upper bound.

The `auction_search` event includes the server's matching count and up to 50
listings, with stack sizes, bids, buyouts in copper, and remaining time in
milliseconds. A null buyout means the seller has set no buyout price.
Use the same search and pass `offset=NEXT_OFFSET` to request the next page.
The event's `next_offset` is null on the last page. The client observes the
search delay returned by the realm.

## Browse by server cursor

Run `auction-scan 8670 limit=50` at Auctioneer Chilton to read one batch
of public listings in auction ID order. The default is 50 lots. Choose
a limit from 1 to 100. Each lot includes its item GUID, stack size,
seller, bids, buyout, remaining time and expiration time.

- `more` includes a ready-to-run `next_command`. Use it with the same
  character and auction house. WoWCli observes the server delay.
- `complete` indicates the end of this scan. Listings can change
  between pages.
- `unavailable` means no scan ID was returned. The realm sends the
  same reply for an empty house and for a throttled request. Use
  `search_command` for a normal search. Wait before starting a new scan.
- For `rejected` or `unconfirmed`, check a normal search before retrying.

Scans are read-only. Run `auction-search` again before bidding or buying.

On an isolated 18414 realm, three lots of Refreshing Spring Water appeared
as two pages of two and one. The three unique IDs and prices matched
ordinary search. Another character received `unavailable` during the scan
cooldown and still saw all three lots through ordinary search.

## Live check

An ordinary character opened auction house 7 at Auctioneer Chilton (8670).
The realm returned the first page, a search with offset 50, and an item name
search with filters. All returned empty pages during the check. The realm
advertised a search delay of 300 milliseconds and the character's copper balance
stayed the same. A local packet test covers nonempty pages with 64-bit prices
and variable-length item fields.

## Your listings

- `auction-own AUCTIONEER_ENTRY` shows your auction IDs and current bids.
- `auction-post AUCTIONEER_ENTRY BAG SLOT COUNT START_BID [buyout=N] [hours=N]`
  lists the specified quantity from a carried stack. The bid and buyout are in
  copper for the whole lot. Use 12, 24 or 48 hours. The default is 12 hours.
- `auction-cancel AUCTIONEER_ENTRY AUCTION_ID` cancels one of your listings.
  The realm sends the item back as a [mail attachment](mail.md).

Posting and cancellation report the auction ID and the realm's confirmation or
error code. Use `auction-own` to check the current state before retrying.

## Live listing lifecycle

An ordinary test character listed one Refreshing Spring Water from a stack of
five. The realm charged a 100-copper deposit. The same auction ID, stack size,
starting bid and buyout appeared in the player's listings and the public search.
Cancellation removed the listing and returned the item by mail. The player
claimed the attachment and the original five-item stack persisted after login.

## Follow an auction while online

Use `auction-notices [AUCTION_ID] [limit=N]` anywhere. The client keeps
the latest 50 notices in this character session. The command returns up
to 10 in arrival order by default. Filtering by auction ID happens before
the limit. Each new packet also emits an `auction_notice` event.

- `outbid` identifies the replacement bidder. Search again for the
  current price before bidding. The bidder packet omits the amount.
- `won` identifies the winning bidder as your character. Look for the
  item in your mailbox.
- `sold` reports the seller's gross winning bid in copper. Check the
  actual mail for net proceeds and delivery time.
- `expired` is the seller notification with a zero bid. This realm
  reuses the same sold bit and 3,600-second delay for unsold expirations.

A notification invalidates that lot in the last search. It does not
confirm a refund, collection or deposit into your bags.

Three local characters used Auctioneer Beardo in Gadgetzan. One buyer
bid 220 copper, got outbid at 300, searched again and bought the lot
for 500. The seller saw `sold` for 500. Mail records showed refunds of
220 and 300, one item attachment and 525 copper pending for the seller
after deposit and fees. A second auction used a shortened timer. It
expired with no bids and immediately returned the item by mail, even
though the owner packet still had `reported_sold=true`.

## Pending proceeds

On this realm, check the seller's mailbox for the sale notice and later
payment. In an isolated test, a 207-copper buyout generated an immediate
notice and scheduled 276 copper including the returned deposit after fees.
The server's pending-sales handler returned zero while payment was pending.

## Bid and buyout

Run `auction-search` and use an auction ID from the latest page for that house.
All prices are in copper for the entire lot.

- `auction-bids AUCTIONEER_ENTRY` lists auctions you have bid on.
- `auction-bid AUCTIONEER_ENTRY AUCTION_ID AMOUNT` submits a new bid.
- `auction-buyout AUCTIONEER_ENTRY AUCTION_ID AMOUNT` pays the exact buyout price
  shown in the search.

The result event reports the realm's confirmation or rejection. The realm sends
purchased items and any refunded bids to the buyer by [mail](mail.md).

## Live buyer check

Two ordinary test accounts traded at Auctioneer Chilton. A 250-copper bid
appeared in the buyer's bidder list. The seller cancelled the listing and
recovered the item by mail. The buyer claimed the full refund and recovered
the starting balance.

A second listing sold for its 5002-copper buyout. The item stayed in the
buyer's mailbox when the backpack was full. After equipping a six-slot bag,
the buyer claimed the existing attachment. After logging in again, the buyer
still had the item and the exact post-purchase balance. The seller had no
remaining test listings and received a sale notice.
