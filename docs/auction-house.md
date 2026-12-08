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
