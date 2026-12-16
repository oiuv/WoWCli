# NPC services

Start a player session with `python -m wowcli`.

| Activity | Guides |
| --- | --- |
| Find a service | [Nearby NPCs](#find-the-nearest-service) · [Train a spell](#learn-a-spell-from-a-trainer) · [Flight masters](#flight-masters) · [Hearthstone](#hearthstone) |
| Ride and fly | <a name="mounts-and-riding"></a>[Mounts and riding](../travel/mounts.md#mounts-and-riding) · <a name="flying-mounts"></a>[Flying mounts](../travel/mounts.md#flying-mounts) · <a name="live-flight-checks"></a>[Flight checks](../travel/mounts.md#live-flight-checks) · <a name="live-riding-check"></a>[Riding check](../travel/mounts.md#live-riding-check) |
| Buy and sell | <a name="merchants"></a>[Merchants](../economy/merchants.md#merchants) · <a name="preview-a-purchase"></a>[Preview a purchase](../economy/merchants.md#preview-a-purchase) · <a name="return-an-extended-cost-purchase"></a>[Return a purchase](../economy/merchants.md#return-an-extended-cost-purchase) · <a name="selling-whole-stacks"></a>[Sell stacks](../economy/merchants.md#selling-whole-stacks) · <a name="live-merchant-transactions"></a>[Transaction checks](../economy/merchants.md#live-merchant-transactions) |

## Find the nearest service

Use `npc-services [RADIUS] [service=TYPE] [limit=N]` to list visible NPCs
within 100 yards or the radius you supply. For example, run the following
in a city or next to a service NPC.

```text
npc-services service=banker limit=1
npc-services 80 service=repair
npc-services 40 service=stable
npc-services service=mailbox
```

Choose `trainer`, `flightmaster`, `vendor`, `repair`, `innkeeper`, `banker`,
`auctioneer`, `stable`, `mailbox`, `reforge`, `transmog`, `item_upgrade`,
`vault` or `black_market`. These flags describe the NPC's services.
An NPC can offer more than one. Check the actual menu for options
available to your character. The mailbox filter covers [postal NPCs](../economy/mail.md#use-a-mailbox-npc).
Use `nearby 60 kind=go` for mailbox objects.

The `npc_services` event reports `matched` before applying the limit.
Rows in `nearby` are sorted by distance. Use `entry` for service commands
and `guid` to [talk to that particular NPC](gossip.md#talk-to-a-specific-npc-or-game-object).

On the isolated realm, `npc-services service=banker limit=1` found Newton
Burnside two yards away among seven bankers in Stormwind. Opening the bank
confirmed the same GUID. The mailbox and stable filters also found NPCs
73629 and 9987 and matched the windows they opened.

## Choose a specific service NPC

When two NPCs share an entry, pass the `guid` from the same
`npc-services` row to select one. For example, replace the final
number with the GUID of the trainer you want.

```text
npc-services 25 service=trainer
trainer-list 46741 state=available guid=17379591713089392423
```

`trainer-list`, `trainer-learn`, `bind-home`, `taxi-status`, `taxi-learn`,
`taxi-list`, `taxi-route` and `taxi-take` accept `guid=GUID`.
Leave the option out to use the nearest matching NPC. If you specify
a GUID and the NPC disappears, repeat the search before trying again.
`requested_guid` echoes the selection. Check the returned service result
to see whether the action succeeded. A `learn_command` from a targeted
`taxi-status` keeps that same GUID.

On the isolated realm, two copies of Muraga (46741) stood 1.8 and 11.3
yards from the character. The default command chose the nearer one.
With the second GUID, the character walked to the farther trainer, paid
9 copper for Herbalism and confirmed the known lesson on that NPC.

In Goldshire, passing an innkeeper's GUID to the flight master commands
returned `not_visible` without moving or trying an unlock. The warrior
bound the Hearthstone at that inn, then selected the flight master and
flew from node 582 to Stormwind (2). At Sentinel Hill, the generated
command learned the previously unknown node from Thor (523). A fresh
query for the same GUID confirmed the unlock.

## Learn a spell from a trainer

Use `trainer-list NPC_ENTRY` to approach a trainer and read the trainer's current spell
list. Prices are reported in copper. Spell state 0 means already known, 1 means
available, and 2 means unavailable. Names come from local `Spell.dbc` when present.
Use `trainer-learn NPC_ENTRY SPELL_ID` to buy one available offer, then read
the `trainer_learn` event for the result. `learned` confirms the offer became
known or the requested spell appeared in the spellbook. For profession offers
that grant a different spell ID, `observed_new_spells` shows the spellbook
additions seen during the purchase. `rejected` includes the server's numeric
reason. If the result is `unconfirmed`, check `trainer-list` before trying again.

### Find a lesson

```text
npc-services 100 service=trainer
trainer-list 514 state=available affordable=1
trainer-list 514 state=unavailable limit=5 page=2
trainer-list 2329 name=First Aid
trainer-list 2329 spell=3279
```

`state` filters the trainer's own labels. Choose `known`, `available`
or `unavailable`. An available lesson can cost more than you carry.
`affordable=1` keeps prices at or below your observed copper balance
and `affordable=0` shows the ones above it. If the balance is unknown,
`affordable` is null and neither filter matches. An available, affordable
offer can still be refused by the realm, for example at the limit on
primary professions. Check the result of `trainer-learn` before continuing.

Match the numeric offer with `spell=ID` or search by part of its name
with `name=TEXT`. As with [shops](../economy/merchants.md#find-an-offer),
`total` and `matched` count all offers and matching offers before paging.
Use `limit=N` to shorten the list and repeat the filters with the returned
`next_page` as `page=N`. Each query refreshes the trainer's list.

On the isolated realm, Smith Argus offered 250 lessons. One was available,
but its 9 copper price exceeded the warrior's balance of 7. At Michelle
Belle, the same warrior with exactly 95 copper learned offer 3279.
The spellbook gained 3273 and 3275. The next query showed 3279 as
known and the balance as zero.

## Flight masters

| Command | Effect |
| --- | --- |
| `taxi-status NPC_ENTRY` | Check whether a visible flight master's node is known. The character stays in place and keeps the menu closed. |
| `taxi-learn NPC_ENTRY` | Approach a visible flight master only if the node is unknown. Learn it without opening the flight map. |
| `taxi-list NPC_ENTRY` | Approach a flight master and list the current node and the character's known nodes. Visiting a new flight master may unlock its node. |
| `taxi-route NPC_ENTRY NODE_ID_OR_NAME` | Preview the route, transfer points, and base fare in copper. |
| `taxi-take NPC_ENTRY NODE_ID_OR_NAME` | Request the planned trip from the flight master. The realm handles connecting legs. |
| `taxi-wait [timeout=SECONDS]` | Wait for landing before starting the next ground action. |

Use `npc-services` to find a flight master. For example, `taxi-status 523`
at Sentinel Hill returns `taxi_status` with the NPC's GUID and `known`.
When `known` is false, run the returned `learn_command` (`taxi-learn 523`).
Read the `taxi_learn` event. `learned` requires a fresh positive node
status for the same flight master. `already_known` skips the walk and
the unlock request. `request_sent` refers to the unlock only. For
`not_visible`, get the flight master in view. For `unconfirmed`, check
`taxi-status` again before retrying.

The planner uses `TaxiPath.dbc` and routes through known nodes only.
It minimizes the base fare and prefers fewer legs when the fare is equal.
`TaxiNodes.dbc` supplies names and positions. A unique name fragment
can select a destination, for example `taxi-route 43000 Stormwind`.
A numeric destination can still request a direct flight if
`TaxiPath.dbc` is unavailable.

The realm determines the actual charge, including any reputation discount.
A `taxi_take` result of `accepted` (code 8) confirms that the realm accepted
the flight request. While flying, `state` and `location` report
`position_source: taxi_spline_estimate`, the estimated position and the
remaining time on the current segment. `last_known_position` keeps the
underlying movement position available. Between segments, the position
source is `last_known` until the next spline arrives.

From the flight master in Stormwind, request Sentinel Hill and wait for
landing before issuing the next ground command.

```text
taxi-take 352 4
taxi-wait timeout=120
```

`taxi_wait` reports `landed` when the character is off the flight and the
landing has been observed. It checks the final leg's path endpoint and
uses the flight node's coordinates when the path data is missing. Read
`destination_confirmed` before an action that depends on reaching that
node. `landed_elsewhere` supplies both locations. A ride resumed after
logging in can report a landing with no known destination.

The default wait is 900 seconds. A `timed_out` reply leaves the flight
running, and another `taxi-wait` can continue to wait. `landing_unconfirmed`
means the taxi state cleared without an observed completion. `goto-path`
reports `on_taxi` if requested before landing. Multi-leg requests use
`CMSG_ACTIVATE_TAXI_EXPRESS`.

On the isolated build 18414 realm, ordinary characters verified the direct
flight from Stormwind to Sentinel Hill and the connection through Goldshire
to Eastvale Logging Camp. A short wait timed out on each flight. Waiting
again confirmed both planned endpoints. After landing at Sentinel Hill,
the character immediately continued on foot.

## Hearthstone

Use `home-location` to see the map, coordinates, and area ID the realm
saved for the character. `AreaTable.dbc` adds an area name when available.

Find a nearby innkeeper with `npc-services` and run `bind-home NPC_ENTRY`.
WoWCli approaches the innkeeper and sends one bind request. The `bind_home`
event reports `bound` after the realm confirms the innkeeper and supplies
the new location. If it reports `unconfirmed`, check `home-location`.

To return, run `hearthstone [timeout=SECONDS]`. WoWCli finds the regular
Hearthstone (item 6948) in your carried bags. The command reports
`already_home` when you are within five yards of the bind point.

Read `hearthstone_result` for the outcome, including the cast result and
the position confirmed by the realm. `arrived` means WoWCli observed a
new teleport to the bind point after a matching Hearthstone cast. For a
cross-map return, it also waits for the character to load on the
destination map. `arrival_unconfirmed` means the cast finished and
WoWCli is still missing the expected arrival.

The 18414 protocol uses `CMSG_BINDER_ACTIVATE` for the request,
`SMSG_BIND_POINT_UPDATE` for the location, and `SMSG_PLAYERBOUND`
for the innkeeper confirmation.

## Live check

Reached Goldshire using the extracted navigation data and found Smith Argus using
`npc-services`. The realm returned 250 training entries, including requirements,
prices and trained state.

Verified flights between Stormwind and Goldshire in both directions. The client sent the
spline completion acknowledgment and the realm cleared the flight state at each
destination. Both sessions logged out normally.

Aldric previewed Stormwind to Darkshire through Goldshire for a base
fare of 110 copper. The server charged 105 copper and the client
acknowledged both splines. Logging back in confirmed the Darkshire
landing and the same remaining copper. A later direct request to
Goldshire returned result code 4 for insufficient funds and left
the wallet unchanged.

An ordinary test character bought Apprentice First Aid (offer 3279) from
Michelle Belle for 95 copper. The offer became known and spells 3273 and
3275 appeared in the spellbook. Repeating the request reported 'already_known'.
Both spells remained in the spellbook after logging out and back in.

An ordinary character used their Hearthstone in Stormwind and arrived at the
saved coordinates in Northshire Valley. At Innkeeper Farley (295) in Goldshire,
the realm confirmed the change to Lion's Pride Inn. That location was still present
after reconnecting. In Stormwind, Innkeeper Allison (6740) returned no binding
confirmation in this test and the saved location stayed the same.
