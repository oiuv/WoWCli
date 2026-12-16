# Quest items and world objects

Check which items a quest supplies with `quest-item QUEST_ID`. For a missing item, check [the journal](../quest-discovery.md#quest-journal-and-rewards) and [available bag space](../items/bags.md).

## Start a quest from an item

A map, letter or other carried item can offer a quest. Use `quest-starters`
to find these items in your backpack and equipped bags. The list gives
the item name, GUID, bag and slot, plus the quest ID and current journal
status. Use `state=none` to find quests absent from the current log and
observed completion records.

```text
quest-starters
quest-starters state=none
quest-starters state=complete titles=0
```

A partial result lists item IDs whose realm templates were unavailable
under `unresolved_item_entries`. Use `limit` to enlarge the result and
`titles=0` for IDs and item names without a quest title lookup. When you
know which item to use, inspect it with `quest-from-item ENTRY`. Use its
item GUID or `BAG SLOT` to select a particular copy. The actual item dialog
confirms whether the character can take the quest.

```text
quest-from-item 1357
quest-from-item 1357 accept=26353
quest-journal 26353
```

The first command reads the template and quest description without
opening a quest giver. The second checks that the selected item still
starts quest 26353 and asks the realm to accept it. An item can be
consumed during acceptance. The `quest_from_item` event includes the
quest ID, title, summary, minimum level, source item and the selected
stack's observed `remaining_count`. Check `status` and `quest_status`
for acceptance. A rejection includes the stage and realm reason when
available. The client stops if the quest is already in the log.

On a local build 18414 realm, a human warrior consumed items 1357 and
1307, receiving item 2223 for quest 123. Items 5179 and 9326 remained
in the bags as required objectives. Quests 26353, 123, 927 and 2945
were still ready to turn in after relogging. The realm rejected quest
25030 with reason 6 (`wrong_race`) and left item 3082 in place.

An ordinary account on an isolated 18414 realm scanned a test inventory
containing items 1357 and 5179 in the backpack and item 1307 in the bank.
The list showed the two carried quest starters with their titles. After
acceptance, the consumed map left the list and the retained heart moved
to the complete filter. The result persisted after relogging.

## Use an item provided by a quest

Run `quest-item QUEST_ID` to see the item listed by the realm as part of
an active quest, including its bag, slot, and carried count. The command
reports `no_source_item` when the quest has no declared item.

Run `quest-use QUEST_ID [NAME_OR_GUID|self|at=X,Y,Z]` to use it. Omit the target
for an ordinary item use, or supply the GUID of a visible creature,
player, or object. Move into range first. Use `nearby` to get a target
GUID or `quest-go` to approach an objective area.

For a unit, you can use a known name or a reference like `@target`
or `@focus`. The same references work with [use-item-confirm](../items/bags.md#use-an-item-and-confirm-the-result)
when you choose a bag and slot. `item_use.requested_target_guid` keeps
your requested target separate from the spell's hit list.

Read the item result and the quest log separately. A successful cast can
precede its credit. For an item used in place, `timeout` (eight seconds by
default) covers the cast reply, subsequent bag updates and quest credit.
For guided use, `wait` sets that window after the approach, within the
overall `timeout`. If the log is still unchanged after confirmation,
`quest-use` watches for up to 1.5 seconds from the remaining window.
For a slower script, check `quest-journal` or
[wait for the objective](quest-progress.md#wait-for-one-objective).

In `quest_use_result`, compare `quest_before` and `quest_after`.
`quest_progress_changed` covers the whole command. When walking,
`approach_progress_changed` identifies updates received before using
the item. If the client goes on to use it after such an update,
`quest_on_arrival` preserves that intermediate snapshot. A result with
`sent=false` can include progress that arrived while approaching.

If `item_use.budget_expired` is true, the approach deadline ended the
wait after dispatch. Read `item_use.status` and `quest_after` before
repeating the command. During a local test with a 0.32-second deadline,
the server confirmed spell 19938 and quest 25134 advanced from 2/4 to
3/4. The next use walked to a peon 50 yards away and finished at 4/4.

On the isolated 18414 realm, a 0.24-second reply window worked for
direct quest use, guided quest use, and use by bag and slot.
All three casts got matching receipts, and the objective advanced from
1/4 to 4/4. A repeat made during cooldown was rejected with no credit.

### Approach a target with a quest item

For *Lazy Peons* (25134), use the quest ID directly. Find a sleeping peon,
check its GUID, then have the character approach it and use the blackjack.

```text
quest-item 25134
nearby 95 kind=unit entry=10556 aura=17743
quest-use 25134 on=npc:10556 aura=17743 range=3 wait=6 timeout=42
quest-journal 25134
```

Use `guid=GUID` to choose a specific spawn. Omit it to let the client
choose a nearby matching target. `aura=ID` and `without-aura=ID` require a confirmed
aura state with `on=npc:ENTRY`. A unit whose aura list is unknown will not
match either filter.

Use `on=go:ENTRY` for an object. To aim at a location, use `at=go:ENTRY` or
`at=npc:ENTRY` instead. The latter two aim above the selected object's
origin. Direct targets and `at=X,Y,Z` still require you to be in range.

For approaches, `range` defaults to five yards. `timeout` covers the full
operation (300 seconds by default). `wait` limits the reply wait to eight
seconds by default. Check the item result and the updated objectives before
repeating the command. If the target stops matching, the quest status changes
or the item moves during the walk, the client can report `target_changed`,
`quest_changed` or `inventory_changed` with `sent=false`.

On an isolated build 18414 realm, an orc walked up to a sleeping peon
88.49 yards away. Spell 19938 hit the selected GUID and the quest
advanced to 1/4. A request for that same peon with the sleep filter
timed out without another cast. With the GUID omitted, the character
woke two nearby sleepers. A fourth hit completed the quest and the
turn-in awarded 270 copper. The next request returned `not_in_log`.

In Northshire, a warrior aimed at a burning field with
`quest-use 26391 at=npc:42940 guid=GUID range=3`. The item cast succeeded
before the quest changed. The next journal update showed 1/8. Check
[the specific objective](quest-progress.md#wait-for-one-objective)
before retrying a cast that showed no immediate progress.

With the follow-up wait, two more casts reported the transitions from
4/8 to 5/8 and from 5/8 to 6/8 in their respective results. One ground
cast then changed the count from 6/8 to 8/8. The warrior returned to
Milly and received 210 copper and two items.

On a second character, a fire went out during the approach. The
objective went from 1/8 to 2/8 with `approach_progress_changed=true`,
`status=target_changed` and `sent=false`. No second item use was sent.

### Check an item received on acceptance

```text
quest-journal 25134
quest-track 25134
wait-quest 25134 objective=265117 count=1 timeout=1
```

On the local 18414 realm, accepting Lazy Peons put one item 16114 in the
backpack. The journal showed 1/1 and the wait returned `reached` even
though the raw slot was 0. Only the wake-up objective remained. On the next
login the slot also read 1. On quest 25136, a second character collected
Cactus Apples. The journal and tracker followed 0, 1, 3 and 6 out of 6,
and the realm reported completion on the sixth apple.

## Read a book or sign in the world

Use `nearby 60 kind=go` to list visible objects. Check `object-info ENTRY`
for a `first_page`. Run `object-read ENTRY` to approach the closest visible
copy, or supply the full object GUID to choose a particular copy. For a
book in your bags use [item-read](../items/bags.md#read-a-book-or-letter).

The character walks to interaction range and reports the use of the
object. For an interactive book the client activates it and waits for a
page notification matching its GUID. This interaction can advance a
quest. Locked, busy and unselectable objects report `unavailable`.
Read `object_read.pages` in order and check for `status=read` before
treating the text as complete.

On a local build 18414 realm, two characters read Stormwind objects
179706 and 212212, one plain book and one interactive book. All 14 page
hashes matched the realm records. The warrior then walked from about
26 yards away to read the single-page sign 201518.

## Collect quest objects

Use `use-go` to loot one object and `collect` for a target count in the
bags. For The Boon of the Seas (13520), start near the clams in Darkshore.

```text
object-info 194107
use-go 194107 quest=13520 loot=1
collect 44864 count=16 go=194107 quest=13520
quest-journal 13520
```

The `count` is the desired total in your bags. If you already carry that
many, no interaction is needed. `collect_result` reports `source_kind`
(`go` or `unit`), `initial_count`, `requested_count`, `count`, `count_delta`
and `remaining` with status `reached`, `stopped` or `timed_out`. For objects,
`timeout=S` covers the search, movement, defense, opening and looting.
`wait=S` limits each search within that budget. If a timeout interrupts
looting, check `loot-state` and your bags before retrying.

Choose `loot=target` when bag space is tight. The client takes the
specified item and collects money, even if a creature dropped only
unrelated items. Other directly available items are listed in
`loot_all_result.skipped_items` with source, loot GUID, slot, entry
and count. The list describes what was skipped on this opening.
Nearby corpses may appear again in later loot windows. Counts can exceed
the goal because a loot slot gives its full stack.

```text
collect 11583 count=6 go=171938 quest=25136 loot=target
collect 7098 count=3 from=3098 loot=target timeout=90
```

Check `collect_result.loot_policy` to see the choice in effect.
With the default `loot=all`, the client tries the requested drop first,
one slot per request, before taking the remaining loot. This lets an item use the last free slot
or join an existing stack. A rejected incidental item cannot stop a
collection. A full inventory alone does not establish that a drop
will fail.

If the realm rejects the requested item for lack of space or an item
limit, check `collect_result.reason` and `rejected_drop` for the
source GUID, loot slot, item entry, quantity and `inventory_error`.
The possible reasons are `inventory_full`, `bag_full`, `item_limit`
and `carried_category_limit`. Review `inventory-state`, free space or
check the item limit, then repeat the same command. The client checks
the carried total again. A rejected object can be retried immediately
if it is still available.

A player with all 16 slots in use stopped on the first rejected
scorpid tail (quest 25127) and cactus apple (25136) with error 50.
One free slot was enough to collect all eight tails in one stack.
After freeing a slot again, the same object command collected two
apples. Repeating the completed tail request took no more loot.

With `loot=target`, a warrior collected four more apples in a full
backpack, reaching six. A hunter collected five items (7098) from
boars, leaving 1364 and 4865 behind. During a separate search for
1364, the hunter received 21 copper and timed out without that item.

On the isolated realm, a search for an absent object with `wait=4` and
`timeout=0.4` stopped in about 0.51 seconds with four items and one still
needed. `collect 11583 count=6 go=171938 quest=25136` then took the carried
count from four to six. Another character used `collect 7098 count=1 from=3098`
and received one item from a boar.

If the initial interaction needs an opening spell, WoWCli matches the
template's `lock_id` against `Lock.dbc` and `SpellEffect.dbc`. Each
`object_open_cast` event reports the target GUID, entry, spell ID and
source. `lock` means a matching basic spell, `previous_loot` means a
previous cast opened that entry's own loot window, and `fallback` uses
the known-first order when no match is available. Check loot events or
the quest journal to confirm collection.

On an isolated build 18414 realm a character with the prerequisite
completed accepted 13520 and collected 16 clam muscles from 16 objects.
The first cast selected 6247 from lock 1634. The next 15 used the cached
spell without a cast failure. At Serendia Oakwhisper, `quest-list 32972`
reported `can_complete=true`. Turning in the quest removed the 16 items
and awarded 510 copper and item 52609.

## Returning to an NPC around a detour

A shore, wall or hill can make the path lead away from a visible NPC.
During a ground approach, `npc_approach` reports `out_of_view` when the
realm sends an out-of-range update. WoWCli keeps following the last
observed position within the original walk timeout. `visible_again`
identifies the same GUID returning to view. If the NPC stays absent,
the command stops before interacting.

In Darkshore, Serendia was 83 yards from the last clam. The path went
up to 106.5 yards away. Two characters followed the detour on an isolated
18414 realm. `goto-npc 32972 range=3.5` ended 2.82 yards from her.
The second character ran `turnin 32972 13520` from the water and
received the reward in the same command.
