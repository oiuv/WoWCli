# NPC services

Start a player session with `python -m wowcli --cmd play --interactive`.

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
available to your character. The mailbox filter covers [postal NPCs](mail.md#use-a-mailbox-npc).
Use `nearby 60 kind=go` for mailbox objects.

The `npc_services` event reports `matched` before applying the limit.
Rows in `nearby` are sorted by distance. Use `entry` for service commands
and `guid` to [talk to that particular NPC](gossip.md#talk-to-a-specific-npc-or-game-object).

On the isolated realm, `npc-services service=banker limit=1` found Newton
Burnside two yards away among seven bankers in Stormwind. Opening the bank
confirmed the same GUID. The mailbox and stable filters also found NPCs
73629 and 9987 and matched the windows they opened.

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

## Flight masters

| Command | Effect |
| --- | --- |
| `taxi-status NPC_ENTRY` | Check whether a visible flight master's node is known. The character stays in place and keeps the menu closed. |
| `taxi-learn NPC_ENTRY` | Approach a visible flight master only if the node is unknown. Learn it without opening the flight map. |
| `taxi-list NPC_ENTRY` | Approach a flight master and list the current node and the character's known nodes. Visiting a new flight master may unlock its node. |
| `taxi-route NPC_ENTRY NODE_ID_OR_NAME` | Preview the route, transfer points, and base fare in copper. |
| `taxi-take NPC_ENTRY NODE_ID_OR_NAME` | Request the planned trip from the flight master. The realm handles connecting legs. |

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
A `taxi_take` result of `accepted` (code 8) confirms departure.
Check `state` for `on_taxi=false` and the destination position to
confirm arrival. Multi-leg requests use `CMSG_ACTIVATE_TAXI_EXPRESS`.

## Mounts and riding

| Command | Effect |
| --- | --- |
| `mounts [SPELL_ID_OR_NAME]` | List the current character's known mount spells. Filter by spell ID or part of the name. |
| `mount SPELL_ID_OR_NAME` | Summon a known mount. A name can include spaces. |
| `mount-state` | Read the current mounted flag, mount display ID, and taxi state. |
| `dismount` | Cancel the current mount and wait for the realm to clear the mounted flag. |

The mount collection joins the realm's initial and live spellbook with the
Mounts skill line in `SkillLineAbility.dbc`. Extracted `Spell.dbc` adds names.
A numeric spell ID can be used without the extracted catalog.

A `mount_result` reports `mounted` only when the realm sets the character's
mounted flag. It reports the server's cast failure reason for a rejected
cast. A `dismount_result` reports `dismounted` after the realm clears the flag.
Repeated mount and dismount requests report the current state. During a taxi
flight both commands return `on_taxi`.

`state` reports the character's running speed in yards per second.
`goto-path` uses that speed for each step. The `run_speed_changed` event
reports the speed and sequence from `SMSG_MOVE_SET_RUN_SPEED` after the
client sends `CMSG_MOVE_FORCE_RUN_SPEED_CHANGE_ACK`.

Use `trainer-learn` to train riding. Buy a mount item with `buy`,
locate it with `inventory-state`, and use it with `use-item BAG SLOT`.
The mount appears in `mounts` when the realm adds its spell to your spellbook.

## Flying mounts

| Command | Effect |
| --- | --- |
| `fly-state` | Read the realm's flight permission and speed and the client's current position and flight state. |
| `fly-takeoff [HEIGHT] [timeout=SECONDS]` | Climb above the local ground on a flight-authorized mount. The default height is 12 yards. |
| `fly-to X,Y,Z [timeout=SECONDS]` | Fly a straight segment to absolute coordinates on the current map. |
| `fly-land [timeout=SECONDS]` | Descend to the surface below and resume ground movement while mounted. |
| `fly-route [MAP_ID] X,Y` | Preview the local flight or list crossings and the estimated arrival flight for another map. |
| `fly-travel [MAP_ID] X,Y [mount=SPELL_ID] [timeout=SECONDS]` | Follow the route and land at the coordinates. Supply a known mount spell to summon it if unmounted at the destination. |

Summon your flying mount with `mount` and check `fly-state` for
`flight_authorized=true`. The realm determines flight permission and speed
from the mount, riding skill and location. Use extracted `mmaps/` for
takeoff height, landing height and terrain clearance. `fly-route` chooses
a cruise altitude at least 25 yards above the highest sampled surface.
A character already flying above that altitude keeps its height for the cruise.

With `AreaTrigger.dbc` installed, mounted flight reports trigger entries
and exits along the way. If the realm teleports you during `fly-takeoff`,
`fly-to` or `fly-land`, the old segment stops. Read `flight_result.arrival`
when the status is `teleported`. For `transfer_pending`, wait for the map
change before planning further movement.

On an isolated 5.4.8 realm, flights through Mount Hyjal (6215) and
Acherus (5128) stopped at their same-map destinations. Descending through
6215 also triggered the transfer. Entering the Halls of Stone (5010)
reported map 599 and the dungeon entrance coordinates.

At an inn, [preview a walk to an outdoor takeoff point](travel/indoor-takeoff.md).
Use `mount=SPELL_ID` to summon there. The preview shows `ground_distance`
and `ground_takeoff` when a walk is needed.

On map 0, [fly back to the roof of Acherus](travel/acherus.md) from
the four wings. `fly-route` includes the walk to an open balcony.

If a transfer leaves the mount airborne at floor level, use `fly-land`
before walking. The client checks for a walkable polygon and contact
with a static model (`vmaps/`) or the outdoor terrain (`maps/`). A floor
confirmed at the character's feet allows landing in place below a higher
platform. On the test realm both Acherus platforms (5128 and 5135) and
the outdoor exit (5138) returned `landed` without a position change.

For steep slopes and cliffs without a walkable polygon, the flight
planner and manual `fly-to` read the outdoor height tile in `maps/`.
This also works for a character already airborne above a gap. Takeoff
from the ground and landing still require a walkable surface. Missing
height data in both sources yields `terrain_unavailable`. Temporary
dungeon flight keeps its local floor checks.

On an isolated 5.4.8 realm, two characters flew from the Icecrown
airships back to Crusaders' Pinnacle. One used `fly-travel 6408,455`
and the other used `fly-to 6408,455,950` followed by `fly-land`.
Their direct paths crossed 34 and 83 samples without a walkable polygon.
Both landed at the same position and continued on foot.

With matching `vmaps/` in the same navigation data directory, WoWCli checks
static model geometry on the climb, cruise and descent. When a model blocks
the direct cruise, the planner looks for a route around or above it. The
preview and `flight_result` list the resulting waypoints and the detected
obstacle. A manual `fly-to` keeps the requested straight segment and reports
`model_clearance` if a model blocks it.

Some extractors leave assembled M2 collision files in `vmaps/` with the
extension `.m2`. WoWCli prefers `.m2.vmo`. Only when that file is missing
does it check the shorter filename. Both names require the assembled
`VMAP_4.3` model header and mesh data. Keep raw client models out of
`vmaps/`.

At Dragonmaw Port, `fly-route -3900,-6590` from the air near
`-3941.65,-6790.73,234.47` previously reported
`collision_data_unavailable` with this file layout. The same character
can now plan the route with `collision=vmaps`, land and walk on the dock.

A preview with `collision=terrain_only` uses terrain samples. Static model
checks cover the structures and objects stored in the extracted VMAP tiles.
Choose an open landing point, especially around moving objects or vehicles.

For a destination on another map, for example
`fly-travel 530 -248.113,1022.9 mount=32235 timeout=100`, the route uses the same
portals and scheduled transports as `travel-to`. The character can fly toward a
crossing when a reachable landing point is available, then uses the native
crossing on the ground. After crossing, the client checks the confirmed map
and flight permission. If the arrival is covered, it can walk to a nearby
takeoff point along a complete navmesh path. The in-game flying skill for the
destination is required. If the realm removes the mount in transit, the client
can summon the supplied spell or the mount it identified before departure.
Without `timeout=SECONDS`, cross-map flight adds the budget for scheduled
crossings to its normal 180-second flight allowance. The result reports
the effective `timeout_seconds`. After disembarking, the client can wait up
to 30 seconds for the mount confirmation within the journey's remaining time.

The cross-map `flight_plan` reports the crossings and an `arrival_preview`
based on the expected portal exit or pier. The `flight_result` includes the
confirmed `legs`, observed `flight_start`, any `ground_takeoff`,
and the recalculated `flight_plan`. A failed stage preserves the crossings
already observed. The command shares one timeout across crossings, mounting
and flight.

### Live flight checks

On an isolated 5.4.8 realm an ordinary character used a Golden Gryphon to
take off, fly to a waypoint, land and walk. A second ordinary session saw
the airborne and grounded coordinates from the realm. A ground mount could
not take off, and a waypoint below the required clearance was rejected.

For an automatic flight, the route preview selected a cruise height of
149.7 yards on the open terrain in Elwynn Forest. The second session observed
the planned height and the landing point. The return route started in the air,
kept its existing altitude on the cruise and landed at the original location.

Near Northshire, the static mesh of an Elwynn tree blocked a straight flight.
The client rejected that waypoint before sending movement. An ordinary
character then used `fly-travel` to detour and land, and a second session
observed the turn and final coordinates from the isolated realm.

At another Elwynn test point, two builds used the same extracted VMAP and
the same realm. The earlier build reported `collision_data_unavailable`
when it encountered a valid one-sided branch. The corrected build blocked
a route through `Elwynntreecanopy04.m2` and completed a nearby open route.
A second session observed the climb and landing.

During the 5.4.8 live check, an ordinary character crossed the Dark Portal
from the Eastern Kingdoms to Outland. The confirmed exit was under the portal
structure. The client navigated to open ground, flew at 109.7 yards and landed
at the requested coordinates. A second ordinary session independently saw the
flight and landing on map 530.
A second run confirmed flying to a reachable landing point before crossing.
The character also crossed on foot, summoned the Golden Gryphon in Outland,
and completed the destination flight.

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

## Preview a purchase

```text
vendor-list 295
buy 295 159 count=5 preview=1
```

Open the shop first. A preview checks the current page, asks for item
data if needed and keeps the character in place. It sends no purchase,
attack or resurrection request. `vendor_buy` reports the requested number
of items, displayed bundle price, estimated total in copper, stock,
trade-ins, currency costs and [remaining bag capacity](bags.md).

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

An ordinary test character listed Godric Rothgar's eight offers. The client rejected
an invalid slot and then used the listed slot to buy a Small Shield, quoted at 34 copper.
The backpack count increased by one.

An ordinary test character bought Apprentice First Aid (offer 3279) from
Michelle Belle for 95 copper. The offer became known and spells 3273 and
3275 appeared in the spellbook. Repeating the request reported 'already_known'.
Both spells remained in the spellbook after logging out and back in.

An ordinary character used their Hearthstone in Stormwind and arrived at the
saved coordinates in Northshire Valley. At Innkeeper Farley (295) in Goldshire,
the realm confirmed the change to Lion's Pride Inn. That location was still present
after reconnecting. In Stormwind, Innkeeper Allison (6740) returned no binding
confirmation in this test and the saved location stayed the same.

## Live merchant transactions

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

## Live riding check

A level 20 character walked to Eastvale Logging Camp, trained Apprentice
Riding from Randal Hunter for 950 copper, and bought a Brown Horse Bridle
from Katie Hunter for 9500 copper. Using the item from its bag slot added
Brown Horse to the spellbook and mount collection immediately. Summoning
it by name set the mounted flag and display ID 2404. The character rode a
short distance and dismounted, and the realm cleared both values. After
logging back in, the collection still listed Brown Horse and the character
summoned it by spell ID and dismounted again.

The realm sent 7.0 yards per second on foot and 11.2 while riding the
Brown Horse. Walking the same route through Eastvale Logging Camp
took 11.89 seconds on foot and 7.22 seconds mounted. Dismounting restored
7.0 yards per second. The destination was still the character's position
after reconnecting.
