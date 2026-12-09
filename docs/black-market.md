# Black market auctions

`npc-services` marks the nearby black market auctioneer with `black_market`. Run `black-market-list` to see the active auction ID, item entry, minimum bid, current bid and seconds remaining.

```text
black-market-list NPC_ENTRY
black-market-list NPC_ENTRY ITEM_ENTRY
black-market-list NPC_ENTRY mine=1
black-market-bid NPC_ENTRY AUCTION_ID ITEM_ENTRY AMOUNT_COPPER
```

The amount is the full bid in copper. One gold is 10000 copper. The bid command refreshes the market and verifies that the auction still lists the requested item, that the amount meets the minimum, and that the wallet can cover it.

`black_market_bid` reports `bid_accepted` after the matching realm reply and the exact wallet debit. A bid becomes the current highest bid until a higher bidder takes the lead or the auction concludes. An `unconfirmed` result can be checked with `black-market-list NPC_ENTRY mine=1`.

`black_market_outbid` and `black_market_won` report the item in the live notification. Use `mail-list MAILBOX_ENTRY` to see the auction ID and outcome in the mail's `black_market` field. `mail-money` claims an outbid refund and `mail-take` claims the winning attachment.

## Live verification

On an isolated build 18414 realm, two ordinary characters visited Madam Goya (62943) and bid 3 and 4 gold on the same auction. The first character received the outbid notification and claimed the full 3-gold refund from a mailbox. After the normal auction timer expired, the second character received the won notification and claimed the item by mail. A fresh login confirmed the item in the winner's bags and the 4-gold debit.
