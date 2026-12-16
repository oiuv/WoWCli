# Loot and rewards

Use `loot-nearby [RADIUS]` to find nearby corpses that the realm has marked
lootable. Approach a corpse and use `loot-open SOURCE_GUID`. A single action
can open multiple corpse windows through area loot. Use `loot-state` to see
the open windows, copper, item names, stack counts and slot numbers.

- `loot-take LOOT_GUID SLOT` collects a whole item stack. Use the loot window
  GUID and the slot from its `items` list. The `loot_take` event reports
  `taken` after the slot is removed and the carried item count increases.
  A refusal includes the realm's `inventory_reason`.
- `loot-money` collects copper across the open windows. The `loot_money`
  event reports both the offered total and the amount credited to this
  character. The realm can divide the copper among nearby party members.
- `loot-close [SOURCE_GUID]` closes one window by its source GUID, or closes
  all open windows when called without an argument.
- `loot-all [SECONDS]` collects available item stacks, currencies and copper. If any result
  needs attention, the command leaves remaining windows open for inspection or
  retry. `loot_all_result` shows the confirmed stacks, the amount received and
  `inventory_errors` for the batch. The realm sends these errors without a loot
  slot, so an uncertain stack stays `unconfirmed`. Use `loot-state` to find the
  stacks left in the window, then free space and retry `loot-take` or `loot-all`.

With `--instance-history` enabled, confirmed items and copper collected
directly from corpses and chests inside a dungeon or raid are saved with the
visit. See [Instance history](../instances/dungeon-finder.md#instance-history).

Check the current window and carried inventory before retrying an
`unconfirmed` claim. The realm reports roll, master loot and locked slots
through `slot_type`. Direct collection uses item slots marked
`available: true`. The `currencies` list shows currency drops alongside the
items and copper.

## Collect currency drops

Use `loot-take LOOT_GUID SLOT` with a currency slot marked `available`
in `loot-state`. The `loot_take` event reports the offered count and the
wallet balances before and after the request. `status=taken` means the slot
was removed and the realm sent a positive wallet update. `received_count`
shows the actual credited amount in the same units as `currencies`, which
can differ from the drop count when a cap or multiplier applies.

`status=consumed` means the realm removed the slot and the client observed
no positive wallet update. An unchanged or unconfirmed balance never counts
as a successful credit. `loot-all` shows these receipts separately under
`currencies` and leaves unresolved slots available to inspect.

On an isolated build 18414 realm, an ordinary character looted three
Lesser Charms from one corpse, then used `loot-all` to take its items,
copper and Justice Points. The Justice Points slot offered 13 and the
wallet increased from 3,999 to 4,000. At the cap, a second slot was consumed
without a wallet increase. The other drops remained collectable and the
realm saved the resulting currency balances.

## Retry after a full bag

On an isolated build 18414 realm, an ordinary player opened a corpse
with two item stacks and one free backpack slot. The batch confirmed the
first item and the copper, reported `inventory_full` and kept the window
open. A single take of the remaining stack reported the same inventory
error. After freeing a slot, the player retried from that window, confirmed
the second item in the backpack and saw the window close.

## Who loots a corpse

Use `loot-assignments [SOURCE_GUID] [limit=N]` to see recent `loot_assignment` notices
on this map in arrival order. The default is 10, with at most 50 retained.
To check one kill after an area attack, pass its creature GUID and
`limit=1`. The limit applies after filtering by source.
Under round robin, `looter_guid` names
the designated player. Under master loot, compare `master_guid` from
the notice with `roster_master_guid` from the party roster. `name` and
`is_self` refer to the announced player.

A solo kill can send a notice with no player to everyone nearby. A party
can also clear its designation. In both cases `is_self` is null. Use
`loot-nearby` and `loot-open` to check actual access and
`loot-master-list` to inspect award candidates. An assignment alone
does not grant loot, reserve a particular item or confirm a transfer.

On a local realm, a solo kill sent both nearby players an unnamed
notice. Only the killer saw the corpse in `loot-nearby`. Once grouped,
the players saw matching round-robin assignments, including several
corpses from one attack. Filtering by creature GUID recovered each
assignment. With master loot, both notices named the designated player.

## Roll on group loot

```text
loot-rolls
loot-roll need LOOT_GUID SLOT
loot-roll greed LOOT_GUID SLOT
loot-roll pass LOOT_GUID SLOT
```

The list shows each affected item's loot GUID, slot, allowed choices, and
remaining time. With exactly one eligible item, you can omit the GUID and slot.
Choose `disenchant` when the realm offers it. The legacy `roll` command accepts
the same arguments.

`loot_roll_vote` reports whether the realm acknowledged your choice.
`loot_roll_result` reports the winner or an all-pass result. For a Need or Greed
win, `loot_roll_receipt` reports the matching increase in your bags. With
instance history enabled, that receipt is saved to the visit with its source.
Disenchant outcomes show the winner and mark the material receipt unconfirmed.

## Pass on future group rolls

Use `loot-auto-pass on` to give up your chance on **every new group roll**
during this session. Use `loot-auto-pass off` to resume manual choices.
An existing offer still needs your vote. Logging in starts a new session.

Run `loot-auto-pass` without an argument to inspect the requested setting
and the last automatic pass seen since that request. The realm sends no
immediate acknowledgement. A `loot_auto_passed` event with `is_self: true`
identifies a real automatic pass. Other players see the passing member's
GUID in `votes` when the roll opens.

Two characters on an isolated 18414 realm defeated Adarogg in Ragefire
Chasm. One automatically passed on all three items and received no prompts.
After switching the setting off, the same character manually passed on all
three items from Dark Shaman Koranthal. The other player's six Greed wins
were verified in the bags.

## Check or change loot rules

Run `loot-method` or `loot-method status` to inspect the active group's
method, item quality threshold and designated master. The leader can use
any of the following forms.

```text
loot-method freeforall
loot-method roundrobin
loot-method group threshold=rare
loot-method needbeforegreed
loot-method master Seryne threshold=2
loot-method threshold=epic
```

Choose a current member by name or GUID for master loot. Changing only
the threshold keeps the current method and master. Omitting the threshold
keeps the observed quality. Accepted values are `poor`, `common`, `uncommon`,
`rare`, `epic`, `legendary`, `artifact` and `heirloom` (IDs 0 through 7).

The `loot_method` event separates `requested` from `current` and indicates
whether a packet was sent. Only a fresh roster from the same group
matching the requested settings confirms `changed`. Check again after
`unconfirmed` or `group_changed` before retrying.

Two ordinary characters on a local realm observed identical settings
for all five methods. Changing the threshold alone preserved the named
master. Reassigning by GUID reached both clients, and a repeated request,
a typo and a non-leader attempt left the rules intact.

## Assign master loot

The group leader can run `loot-method master NAME_OR_GUID` to select the
master looter. `group-state` reports the active method and its `looter_guid`.
The master looter opens the corpse or chest with `loot-open SOURCE_GUID`.

```text
loot-master-list
loot-master-list LOOT_GUID
master-give LOOT_GUID SLOT NAME_OR_GUID
```

The list reports the server's candidates per open window and the slots marked
for master loot. Use the loot GUID shown in the window. The realm still checks
whether the recipient can receive the particular item and has bag space.

`master_give_result` reports `awarded` after the server announces the matching
item stack for the selected recipient and removes the exact slot. It reports
`rejected` for an inventory rejection and `unconfirmed` when it lacks either
confirmation. Party clients also receive `loot_item_push` notifications. Use
`inventory-state` on the recipient to inspect the carried stack.

## Roll for a personal raid bonus

Prepare the realm's bonus-roll templates with its offline world SQL dump or
database ZIP. Save the result alongside the extracted `dbc/` directory.

```powershell
python -m wowcli data bonus-rolls WORLD_SQL_OR_ZIP --output data/bonus-rolls.json
```

After a boss fight, use `bonus-rolls` to see your current offers, the boss
source, the currency cost and balance, and the time remaining when the realm
reports it. Spend one unit of the listed currency with
`bonus-roll OFFER_ID confirm=1`. An unused offer can expire on its own.

`bonus_roll_result` reports the outcome. A confirmed item or copper reward
requires the realm's bonus reward toast, the currency deduction, and the
corresponding increase in bags or copper. The confirmed receipt is written
to the visit when instance history is enabled. An `unconfirmed` result means
some evidence is missing. Check `currencies`, `inventory-state` and `state`
to review the character's current balances and inventory.

## Pick a creature's pocket

Use a rogue with Pick Pocket (921) and enter Stealth before approaching a
living humanoid or undead. Use a full GUID from `nearby` or select the
creature and pass `@target`.

```text
cast-confirm 1784
pickpocket @target preview=1
pickpocket @target
```

Preview shows the creature, current distance and whether an approach is
needed. An actual attempt follows the selected creature within ordinary
cast range and stops the approach if observed Stealth is lost. The
realm decides whether the creature is a valid target and whether its
pocket has loot. The timeout covers the approach, cast and loot response.

The command normally collects the matching pickpocket window. Use
`pickpocket @target loot=0` to inspect it first with `loot-state`.
`loot_unavailable` means the realm declined to open the pocket and
`empty` means the pocket opened with nothing to collect. Corpse loot has
its own loot type. The command collects only the selected creature's
pickpocket window.

On 2026-12-15, an ordinary rogue approached Erlan Drudgemoor from 8.01
yards in Stealth and picked up 290 copper through the selected pocket.
A repeat returned an empty window. For Surena Caledon, `loot=0` left a
Minor Healing Potion and 40 copper in the pickpocket window. The rogue
then collected both with `loot-all`.

## Pick a lock

Use a rogue with Pick Lock (1804). Run `locked-chests [RADIUS]` to see
visible locked chests near the character. The default radius is 60 yards.
The results include the chest GUID, its distance and any Pick Lock rank
listed for that lock in the extracted 18414 data.

```text
locked-chests
lockpick go CHEST_GUID preview=1
lockpick go CHEST_GUID
loot-state
```

The preview checks the visible chest and the character's spellbook. An
actual attempt approaches the selected chest on foot. If the realm opens
its loot window, `lockpick_result` reports `loot_open` with the source GUID.
Use the normal loot commands to take the contents.

```text
lockpick item 255 25 preview=1
lockpick item 255 25
open-item 255 25
```

You can also use `lockpick item ITEM_GUID` for a specific lockbox in your
bags. A result of `unlocked` confirms that the realm cleared the lock.
Use the lockbox's current bag and slot with `open-item` to view its
contents. `different_lock` means the lock's data lists another opening
method. The realm decides whether the rogue meets the lock's requirements.

On 2026-12-15, an ordinary rogue tried two bronze lockboxes. The realm
rejected both before Pick Lock and let the rogue open and loot them after
relogging. The rogue also found and approached two Battered Footlockers
in the world. Both opened a loot window for the selected chest. One
yielded items and the other opened an empty window that closed normally.
The second approach shortened the distance from 4.73 to 2.58 yards, and
the result reported the cleared lock flag.

## Open a carried container

Find the container's bag and slot with `inventory-state`, then run
`open-item BAG SLOT [timeout=SECONDS]`. The `open_item` event contains the
matching loot window once the realm opens it. The client checks the realm's
item template and can read the extracted item table if the template reply is
unavailable. A wrapped gift reports `unwrapped` when the revealed item
appears.

Use the window's loot GUID and slot with `loot-take`, or collect its
contents with `loot-all`. To leave contents for later, use
`loot-close SOURCE_GUID`. The realm removes an emptied container from the
bag.

## Wrap and open a gift

Use `inventory-state` to find the GUIDs of your wrapping paper and the item
to give. Supply the paper GUID first.

```text
wrap-gift PAPER_GUID ITEM_GUID [timeout=SECONDS]
open-item BAG SLOT [timeout=SECONDS]
```

Both GUIDs can be decimal or hexadecimal. Choose a single unbound item
that cannot stack and has no unique limit. Equipped items, bags and
previously wrapped gifts are ineligible. Wrapping uses one sheet of paper.
The `wrap_gift` event confirms `wrapped` once the server reports the gift
and the stack decrement. If a result is `unconfirmed`, its observed item
and paper fields show which updates arrived.

Use the gift's current bag and slot with `open-item`. When a recipient
receives a gift through the [trade window](../economy/trade.md), they can
find its position in their own inventory. The `open_item` event reports
`unwrapped` and returns the original item entry.

On 2026-12-15, two ordinary characters on a local 18414 realm wrapped a
sword, traded the gift and unwrapped it. A second gift persisted across
a logout and login, then unwrapped to the original sword with the same GUID.

## Build 18414 protocol

The source GUID identifies a corpse or container. The loot GUID and slot
identify the selected item in `CMSG_AUTOSTORE_LOOT_ITEM`. Window and slot changes
arrive in `SMSG_LOOT_RESPONSE`, `SMSG_LOOT_REMOVED` and
`SMSG_LOOT_RELEASE_RESPONSE`. Copper collection uses
`SMSG_LOOT_CLEAR_MONEY` and `SMSG_LOOT_MONEY_NOTIFY` alongside the wallet
update.

## Live check

Two ordinary characters on an isolated 5.4.8 realm defeated Kurinnaxx in the
Ruins of Ahn'Qiraj. The fixture supplied two fixed drops. The master looter
assigned Vestments of the Shifting Sands to the other character and Qiraji
Sacrificial Dagger to himself. Both awards removed the selected slot, appeared
in the selected character's bags, and persisted after relogging. An unopened
loot GUID, a character outside the candidate list, and an already awarded slot
were rejected before sending a request.

Ordinary characters on an isolated 5.4.8 realm defeated Jin'rokh in Throne of
Thunder. The fixture supplied a known loot table and controlled the reward
outcomes. Each roll cost one Mogu Rune of Fate. One character received Drape
of Booming Nights and the other received 333,333 copper. Both receipts were
saved to their own visits. After a fresh login, the item, remaining rune and
saved receipt were still present.

Two ordinary characters on an isolated 5.4.8 realm received three simultaneous
roll offers from Adarogg. They voted by slot, received one item each, and both
passed on the third. WoWCli confirmed the winning items in their bags and
preserved the encounter's receipt for a fresh login.

On an isolated 5.4.8 realm, an ordinary character defeated Adarogg in
Ragefire Chasm and collected two Linen Cloth and 53 copper. The visit
stored the boss's loot source and the amounts received. After starting
a new client session, the character could still query that visit.

An ordinary character defeated two Northwatch Scouts in Durotar. The first
loot window showed one Small Barnacled Clam and 10 copper. The character
took the item by slot, collected the copper separately, and closed the
window. The second window contained two items and 10 copper. The existing
`loot-all` command collected both stacks and the copper, then closed the
window. The three items and 20 copper were present after logging back in.

Two additional nearby corpses opened together in one area-loot action.
The client read both windows, claimed five stacks and collected the two
10-copper payouts. Both windows closed and all items and copper persisted
after logging back in.

In Northshire Valley, Aldric used the realm's item metadata to open
Imported Supplies with the extracted client data disabled. A second open
reported `already_open`. Closing the window left the supplies in the bag.
After signing back in, Aldric reopened the same container and took the same
seven Cocoa Beans by loot slot. The realm removed the empty container and
closed the window automatically. Another login preserved the seven Cocoa
Beans and the container's removal. Wrapped gifts and changed inventory slots
are covered by regression tests.
