# Arrange carried bags

Use `inventory-state` to find item positions. The backpack is bag 255 with
slots 23 through 38. Equipped bags use bag numbers 19 through 22. Their contents
start at slot 0, and the equipment rows show each bag's capacity.

- `item-move SOURCE_BAG SOURCE_SLOT DEST_BAG DEST_SLOT` moves an item to an
  empty position, swaps two items, or merges compatible stacks as space permits.
- `item-split SOURCE_BAG SOURCE_SLOT DEST_BAG DEST_SLOT COUNT` splits part of a
  stack into an empty slot or a compatible stack. The realm can place overflow
  in other carried slots if the requested destination has limited space.

For example, `item-split 255 32 255 33 2` splits two items out of backpack
slot 32. The `inventory_move` event reports what the realm actually changed,
including source and destination contents before and after. On a confirmed split,
`destinations` lists the positions and quantities that received items.

## Consolidate stacks of one item

Run `item-stack 2447` to see which stacks of Peacebloom can be combined.
Add `confirm=1` to calculate the plan from the current bags and apply it.
The command fills larger partial stacks using smaller ones. It combines
stacks with the same binding status and skips expiring items and items with
special flags. It uses the backpack and equipped bags.

The `item_stack` event lists source and destination GUIDs, amounts to move,
and `planned_freed_slots`. On confirmation, `freed_slots` and
`moved_count` count the moves verified by the realm. If a slot changes,
the realm rejects a move, or the result is uncertain, the client stops.
The event retains the confirmed moves so you can inspect the bags and
preview again. `nothing_to_merge` means the selected entry has no
compatible partial stacks to combine.

On an isolated build 18414 realm, an ordinary character consolidated three
Peacebloom stacks of 12, 9 and 5 into stacks of 20 and 6, freeing one bag slot.
The preview left the bags untouched. Relogging preserved both stacks and
the free slot.

## Check expiring items

`inventory-state` includes `expiration_seconds` on items with a positive
remaining lifetime. Run `inventory-state expiring` to see only those items,
soonest first within `bags`, `equipped` and `equipped_bags`. The `bag_space`
totals still cover the entire inventory. Compare copies by GUID across moves.

The realm sends `item_time_update` with the item GUID and remaining seconds
when it starts or resends a timer. This event can precede the item itself.
The snapshot reads the current item fields as the realm updates them. It
never removes items based on a local clock. Check the snapshot again before
using a short-lived item.

On an isolated 18414 realm, the character received timers of 9 seconds
for item 36748 and 30 seconds for item 38340. Moving the second item from
slot 24 to 38 kept its GUID and the timer continued from 27 to 24 seconds.
The first item disappeared while the other had 16 seconds left. Once both
were gone, the original bag space was restored.

## Read a book or letter

Use `item-read 889` to read a carried copy of A Dusty Unsent Letter.
When several copies have the same entry, give the item GUID from
`inventory-state` or use a position such as `item-read 255 27`.
[Item details](equipment.md#inspect-an-item) includes `first_page` for
readable templates and `starts_quest` for items that offer a quest.

The client requests permission for that exact item, then follows the
realm's sequence of pages. Read `item_read.pages` in order. Each row has
`id`, `next` and the original `text`, including line breaks and formatting
tokens. A final `next` of zero completes the book. Only `status=read`
confirms the full text. Check `pending_page` for a missing or repeated
page or an incomplete response. A book request that receives no matching
permission reply reports `unconfirmed`. Items without a page record report
`not_readable`. Reading never consumes an item or accepts a quest.

A local build 18414 test read items 889, 916 and 938 using all three
forms. The five page IDs and content hashes matched the realm's records.
A Hearthstone had no pages, and the inventory was unchanged.

## Destroy carried items

**Destruction is permanent.** Use `inventory-state` to inspect the copies in
your bags. Preview the selection before removing anything.

```text
destroy 7073 count=7 preview=1
destroy 7073 count=7
```

`count=N` is a single total across stacks. Smaller stacks are used first.
With stacks of 4 and 19, the example takes 4 from the first and 3 from the
second, leaving 16. This was verified on a local build 18414 realm and
checked again after relogging.

- Add `guid=ITEM_GUID` to select only one carried instance. Both the
  item entry and the GUID must match.
- Omitting `count` removes **every matching item**. Zero, negative and
  excessive counts are rejected before any destruction request.
- The `item_destroy` event includes the per-stack plan, confirmed
  `destroyed_count` and total `remaining_count` for that entry. A changed
  slot, rejection or missing confirmation stops the operation. Examine the
  remaining inventory before retrying.

## Use an item and confirm the result

Use `use-item ITEM_ENTRY` to find a carried item by entry. Add `self` to
target yourself, `on=npc:ENTRY` for a creature, `on=go:ENTRY` for an object,
or `at=X,Y,Z` for a point on the ground. With `on=ENTRY`, both creatures
and objects can match. The default approach range is five yards.

For an exact target in view, pass a name, full GUID or reference such as
`@target`, `@focus` or `@party1`. Face the target first when required.
Only the entry and coordinate selectors (`on=` and `at=`) walk into range.

```text
face-target @target
use-item 17202 @target wait=4
use-item 16114 on=npc:10556 range=3 quest=25134 wait=5
```

For a creature whose state matters, use the same aura filter as `nearby`.

```text
nearby 95 kind=unit entry=10556 aura=17743
use-item 16114 on=npc:10556 aura=17743 range=3 quest=25134 wait=5
quest-journal 25134
```

`aura=ID` requires an observed effect. `without-aura=ID` requires a full
aura list and no matching effect. Both require `on=npc:ENTRY`. The closest
matching creature can qualify again after its state changes. WoWCli
checks it on arrival. If it no longer matches, `target_changed` and
`sent=false` tell you that the item was not used. Scan again before
retrying. A sent request includes its filter in `aura_filter`.

After walking, WoWCli checks the bag, slot and item GUID again. If the
stack moved or disappeared, `inventory_changed` and `sent=false` let you
rescan your bags before trying again.

In the Valley of Trials two successive uses hit distinct sleeping peons,
advancing quest 25134 from 2/4 to 4/4. A separate check with the inverse
filter picked an awake peon and the realm returned `BAD_TARGETS`.
The character then turned the quest in to NPC 11378.

The entry form emits `item_use_result`. Check its `status` even if the
command finishes normally. `wait` sets the response window in seconds
(default 1.5) for both the cast reply and any following bag updates.
For `use-item-confirm`, set the same window with `timeout`. Increase it
for long casts. A matched refusal or a confirmed
cooldown stops the step
unless you supply `fail=ok`. That option keeps the result visible to the
script. A failure on another cast sequence does not stop this command.

If the overall approach deadline expires after the request, the result
includes `sent=true` and `budget_expired=true`. Check `status` first. An
`executed` receipt still confirms the cast even if the bag update is
pending. With `timed_out`, check the quest log or your bags before
retrying to avoid spending the same item twice.

On the local realm, item 22218 produced inventory error 39 and no
consumption. A Snowball cast first returned `UNIT_NOT_INFRONT`. After
turning, both the target and focus requests hit the intended player and
used one Snowball each. For quest 25134 the item failed on the character
with `BAD_TARGETS` and raised the wake-up count to 2/4 on a sleeping peon.

Use `use-item BAG SLOT` for a specific slot. Choose the confirmation
command below if a script depends on knowing the outcome.

Run `use-item-confirm BAG SLOT [NAME_OR_GUID|self|at=X,Y,Z] [timeout=SECONDS]` for food,
potions, quest items, a Hearthstone or an equipped item's own effect. For example,
`use-item-confirm 255 28` uses the item observed in backpack slot 28. The
default timeout is 15 seconds.

Read `item_use_result` for the status and the observed decrease and remaining
count in carried bags. The `executed` result matches the player's GUID, the
item GUID and the request sequence. It also reports the spell ID and any hit
or miss details. `rejected` carries a cast reason code or an inventory reason.
`consumed` records a stack decrease when the realm gives no matching cast
result. `timed_out` means the command received no matched result within the
wait period. Inspect the bag and character state before retrying.

For a visible unit or game object, give the GUID after the slot. For a
player, you can also pass a known name. `self`, `@target`, `@focus` and
[group references](../gameplay/group.md) work in the same position. Move into range
first. The command leaves your current selection alone. Choose a target
or a destination for each use.

```text
inventory-state
use-item-confirm 255 31 @party1
use-item-confirm 255 31 @focus
```

`requested_target_guid` records whom you chose, even on rejection.
Read the realm's `target_guid`, `hits` and `misses` when present to
check the outcome. On an isolated realm a Snowball (17202) thrown
to `@party1` reduced a stack from six to five. A second throw to
`@focus` hit that same player while the caster had selected themselves.
A Handful of Rose Petals returned `item_unavailable` and consumed none.

For a ground-targeted item, append `at=X,Y,Z` using a world position
from `nearby`. For example, `use-item-confirm 255 25 at=1715.58,-2540.58,12.97`
uses the item from the current position without walking toward the target.
Check the slot with `inventory-state` first. The result includes
`requested_destination` even if the realm rejects the cast.

In an isolated test on the Westguard Zeppelin, item 33098 produced an
`executed` result for spell 42406. A second use with a new sequence returned
`rejected` with reason 70 (not ready). The item remained in the bag. The
two objective counts in `quest-journal 11153` each increased by one after
the first cast. Check the journal separately for quest credit.

## Choose one target for a quest item

```text
nearby 95 kind=unit entry=42940 aura=80175
use-item 58362 on=npc:42940 guid=GUID aura=80175 range=3 quest=26391 wait=5 timeout=30
quest-info 26391
```

Replace `GUID` with a value from the current scan. The character
approaches that exact object and checks the filter again on arrival.
With `on=npc:ENTRY` or `on=go:ENTRY`, it sends a target GUID. With
`at=npc:ENTRY` or `at=go:ENTRY`, it uses the object's position to aim
at the ground. The default aim point is two yards above the object's
origin. Set `lift=0` to aim at its origin.

`approach_guid` identifies the requested object. Check
`requested_target_guid` or `requested_destination` to see how the item
was aimed. A previous attempt does not exclude an explicitly chosen
GUID. A missing match never selects a different object. `timeout`
covers search, movement and response together. After a timeout check
the quest, cooldown and inventory before using another item.

On the isolated realm a warrior selected the second of eleven burning
targets. It lost aura 80175 and progress reached 1/8. Using the next
fire as a ground reference reached 2/8. The final approach began
61 yards away. That spray took the objective from 6/8 to 8/8. Spell
80199 lists the caster as its hit, so use the objective to verify the
effect on nearby fires.

## Potions, elixirs, flasks and Healthstones

```text
consumables potion
consumables flask
consume 255 23
consume ITEM_GUID confirm=1
```

`consumables` lists matching items by bag and slot, including level and
profession requirements, known cooldowns, and remaining Healthstone charges.
`consume` previews the exact carried item. Use `confirm=1` to use it on
yourself. Cooldowns inferred from a successful use and client data have
`estimated: true`. The realm can still reject an item use.

The `consume_result` event reports the item-use reply, the selected stack
or remaining charges, and any matching self-heal or aura observed during
confirmation. The before and after resource readings also reflect other
events that occurred during that time. Ongoing effects can continue after
the command returns.

On a local 18414 realm, ordinary mages used Master Healing Potion,
Master Mana Potion, Flask of the Warm Sun and Mantid Elixir. After the
healing potion, the mana potion showed the same estimated cooldown.
A Healthstone retained its bag slot as its charges dropped from three to two.

## First Aid bandages

```text
consumables bandage
bandage 255 23
bandage ITEM_GUID target=@party1 confirm=1 wait=end
```

`bandage` previews the specified stack and defaults to yourself. A target
can also be a visible party or raid member. The preview reports the
item's requirements, the target's health and any Recently Bandaged
debuff the client has seen. Use `confirm=1` to start the channel.

`bandage_result` reports the item-use receipt and matching periodic
heals. By default it returns after the first healing tick and debuff
are observed, or when the channel ends first. Use `wait=end` for the
ticks observed through the end of the channel. Afterwards, `cast-state`
and `combat-log` show ongoing casts and healing. Damage or movement can
interrupt the channel.

On an isolated 18414 realm, a player used Heavy Windwool Bandage (72986)
on a party member. The eight ticks restored 96,000 health. A second attempt
reported Recently Bandaged with the same stack count. The player then
bandaged themself and used the cast stop command after the first tick.

## Recovery food and drink

Use `refreshments [food|drink]` to find carried food and drink. The list
shows quantities, bag slots, minimum level, and the spells that restore
health or mana. Identification uses the item and spell tables extracted
from build 18414. Food that restores both appears under either filter.

Run `eat ITEM_ID_OR_NAME` or `drink ITEM_ID_OR_NAME` to use one item.
When a single carried item type meets the level requirement, you can omit
its name or ID. If several qualify, the command asks you to select one
and shows the choices.

`refreshment_result` includes the item-use status and any new matching
recovery auras observed from the realm. `recovery_started` means the
requested health or mana aura was observed after use. Use `combat-state`
to follow the aura duration. You can still use a known bag slot directly
with `use-item-confirm`.

## Check space for one item

```text
bag-space 7098
bag-space 2447 count=25
bag-space 2840 count=25
```

Use `bag-space ITEM_ENTRY [count=N]` before collecting, crafting or
buying. The count means **additional copies** and defaults to one.
The command reads the player's inventory and asks the realm for item
templates. It never moves an item or opens the bank.

- `carried_count` is the current total in carried bags.
- `partial_stacks` lists positions and room in existing stacks.
- `containers` identifies each bag's kind, empty slots and whether
  it accepts the requested item. For example, an herb pouch accepts
  Peacebloom (2447) and excludes Copper Bars (2840).
- `slot_capacity` counts physical room from partial stacks and
  compatible empty slots. `additional_capacity` also applies possession
  limits across bags, equipment and the observed personal bank.
  Equip-only limits do not restrict pickup.
- `fits` compares the requested count to this estimate. Check `reason`
  for `inventory_full`, `item_limit` or `carried_category_limit`.
  Unknown space or limit data gives a null estimate and null `fits`.

Confirm actual pickup with the loot result or `inventory-state`.
An inventory change or a quest restriction can still affect a purchase
or drop. See [collecting specific items](../gameplay/quest-items.md#collect-quest-objects) for
`collect loot=target` when a bag is nearly full.

On the isolated realm, a full backpack with five Splintered Tusks
could hold 15 more. Equipping a 12-slot Herb Pouch (22250) let a
second character move Peacebloom into slot 0. Moving Copper Bars
there returned `wrong_bag_type` (15). Freeing the backpack slot
increased room for bars from 255 to 275. With a Healthstone (5512)
in inventory, the estimate showed no room for another type (5509).
Depositing 5512 in the personal bank left that estimate at zero.

## Check available bag slots

`inventory-state` includes `bag_space` with total capacity and slot counts.
Each row in `bag_space.containers` includes its own counts and
`empty_slots` for use with `item-move`. The slot counts describe physical
positions. The realm applies stack limits and bag restrictions when an item
is moved or received.

If an equipped container's size has yet to arrive, its capacity and the
aggregate counts are null. Counts for containers that have arrived are still
available separately.

Purchase, loot, and quest-reward rejections that report an inventory error
include its numeric `inventory_error` and a readable `inventory_reason`.
For example, `inventory_full` is the realm's code 50. Moves and equipping
use the existing `reason_code` with the same `inventory_reason` names.

## Live item use

Aldric used Tough Jerky from backpack slot 28. The realm confirmed spell 433
with the GUID of the item in that slot, and the stack count fell by one.
Using the Hearthstone confirmed spell 8690 and teleported the character to
the saved bind coordinates with one Hearthstone still in the bag. A repeat
request during its cooldown reported `timed_out`. Using Tough Jerky in
combat returned inventory error 60 (`in_combat`) and kept the food count.
A fresh login showed the same counts.

## Live check

An ordinary character bought five Refreshing Spring Waters for 23 copper and
split them into stacks of three and two. Both stacks kept their positions and
counts after logging in again. Moving the smaller stack to an empty slot kept
its item GUID. Merging it back restored the original stack of five. The player
swapped it with a different item, swapped both items back to their original
positions, and logged out normally.

A second check started with all 16 backpack slots occupied. Both a boot
purchase and looting a Scorpid Worker Tail returned code 50
(`inventory_full`). Equipping a six-slot pouch raised the total capacity
to 22 and opened seven slots. The player then took the tail, moved it to
slot 0 of the pouch, and bought the boots for 56 copper. A fresh login
showed the tail in the same slot and 17 occupied slots out of 22.
