# NPC services

Start a player session with `python -m wowcli --cmd play --interactive`.

Use `npc-services [RADIUS]` to find visible trainers, flight masters, vendors, bankers, and auctioneers. Use
`trainer-list NPC_ENTRY` to approach a trainer and read the trainer's current spell
list. Prices are reported in copper. Spell state 0 means already known, 1 means
available, and 2 means unavailable. Names come from local `Spell.dbc` when present.
Use `trainer-learn NPC_ENTRY SPELL_ID` to buy one available offer, then read
the `trainer_learn` event for the result. `learned` confirms the offer became
known or the requested spell appeared in the spellbook. For profession offers
that grant a different spell ID, `observed_new_spells` shows the spellbook
additions seen during the purchase. `rejected` includes the server's numeric
reason. If the result is `unconfirmed`, check `trainer-list` before trying again.

Use `taxi-list NPC_ENTRY` to approach a flight master and read the current node and
the character's known nodes. Visiting a new flight master may unlock its node. Local
`TaxiNodes.dbc` supplies names and positions.

Use `taxi-take NPC_ENTRY NODE_ID` for a direct flight to a known node. The `taxi_take`
event reports the start result. A result code of 8 means the realm accepted the flight.
Wait for `state` to report `on_taxi=false` at the destination to verify arrival.

Use `vendor-list NPC_ENTRY` to read item IDs, copper prices, stock, bundle sizes,
and any extended-cost IDs. Unlimited stock is reported as -1. The ordinary `buy
NPC_ENTRY ITEM_ID` command chooses the slot from the vendor's reply. Specify
`slot=N` when the same item appears in more than one offer. `vendor_buy` reports
how many items were added to the bags.

## Live check

Reached Goldshire using the extracted navigation data and found Smith Argus using
`npc-services`. The realm returned 250 training entries, including requirements,
prices and trained state.

Verified flights between Stormwind and Goldshire in both directions. The client sent the
spline completion acknowledgment and the realm cleared the flight state at each
destination. Both sessions logged out normally.

An ordinary test character listed Godric Rothgar's eight offers. The client rejected
an invalid slot and then used the listed slot to buy a Small Shield, quoted at 34 copper.
The backpack count increased by one.

An ordinary test character bought Apprentice First Aid (offer 3279) from
Michelle Belle for 95 copper. The offer became known and spells 3273 and
3275 appeared in the spellbook. Repeating the request reported 'already_known'.
Both spells remained in the spellbook after logging out and back in.
