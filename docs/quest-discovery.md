# Quest discovery and navigation

Start `python -m wowcli --cmd play --interactive`. Use `quest-nearby` to find
quest NPCs and objects in view. It checks up to 100 yards by default.

```text
quest-nearby 80 status=available
quest-nearby status=turn-in limit=1
quest-nearby 60 status=in-progress
```

The `quest_nearby` event counts all matches in `matched` and lists the
nearest first in `givers`. Each row keeps its `available`, `turn_in`
and `in_progress` flags. One NPC can appear in more than one search.
The filters follow the server's dialog markers. A repeatable turn-in
marker alone does not confirm you have the items. Check the quest dialog
before handing anything in.

With no quest givers nearby, a reply with `matched=0` and `givers=[]`
replaces the previous markers. This includes the two zero bytes sent
by `QuestGiverStatusMultiple::Write` when it has no rows to flush the
last five count bits. A missing reply still reports an error.

A warrior on the isolated realm saw five quest givers in Goldshire.
In Elwynn Forest at (-9509.79, -528.13), the same query and a second
one for available quests both returned zero. Back at the inn, all five
original GUIDs reappeared.

On the isolated realm, Gornek (3143) carried both the available and
turn-in markers (0x404) and appeared in both searches. The nearest
turn-in led to Galgar's dialog for completed quest 25136. In Stormwind
the available search also returned the Hero's Call Board (206111).

Use `entry` and `guid` from the same row to open that giver's dialog.
`quest-list GIVER_ENTRY` approaches
an NPC and opens its quest dialog. Add `go=1` for a quest object such as a notice board. Some scripted quests are accepted automatically when
this dialog opens.

Check `quest_list.window` before acting. A `gossip` menu can contain
several quests or none. Use `gossip-menu` to inspect its other options.
A dedicated `quest_list` packet includes the giver's `greeting`.
A single quest can open `quest_details`, `quest_request_items` or
`quest_reward` directly.

Each row in `quest_list.quests` reports `quest_status` and `added_to_log`.
When the latter is true, the quest appeared in the character's log
during this visit. Skip `accept` and read `quest-journal QUEST_ID`.
A quest can already be complete at that point. Check the journal
again after a slow response if the expected update has yet to arrive.

On the isolated realm, opening Kaltunk's dialogue added 25152 as
`complete`. Marshal McBride added 28766 as `incomplete`. The same
character saw `quest_request_items` on the second visit and
`quest_reward` after six worgs. Only the first visit reported
`added_to_log=true`. Viewing quest 333 left it out of the log.
NPC 9796 offered no quests until the hunter turned in 25126, then
added 25136 during the next visit.

When a single quest opens a turn-in window, the entry in
`quest_list.quests` includes `window`. A `quest_request_items` window
includes the realm's `can_complete` flag. For `quest_reward`, inspect the
`quest_reward_offer` event and use `quest-claim` to claim that open
offer. Listing the quest does not claim it. Only a new response from
the selected NPC counts.

On an isolated build 18414 realm, repeated `quest-list 197` calls at
Marshal McBride showed `quest_request_items` before the six worgs and
`quest_reward` after all six. `quest-claim 28766` then returned a receipt,
300 copper and one pair of gloves (57255). The next list showed
Lions for Lambs (28774). A rider hovering next to Patch also saw
`can_complete=false` for Off The Wall (28591).

Use [`quest-dialog`](gameplay/quest-dialog.md) to select a quest at
a giver and read the actual window. The realm can auto-accept a quest
during selection.

Use `quest-info QUEST_ID` to read the quest text, objective IDs and current counts, and
rewards. NPC and world object names come from server template replies. Item objective names
come from local `Item-sparse.db2` when it is available. `creature-info ENTRY` and
`object-info ENTRY` provide template details independently.

For an active quest, `quest-poi QUEST_ID` reads its map markers. `quest-go QUEST_ID
[OBJECTIVE_INDEX]` uses local `mmaps` to walk to the nearest matching marker on the current
map. Use the objective index from the marker reply. Omitting it selects the turn-in marker.
Use the normal `accept`, `kill`, `collect`, and `turnin` gameplay verbs for quest actions.
The optional quest runner can plan and carry out active kill objectives. [Quest runner](plugins.md#run-a-kill-quest)

When `data/dbc/AreaTrigger.dbc` is available, normal walking reports entering and leaving
area triggers to the realm. A quest POI indicates the area to explore. Walk through the
actual trigger and check the quest log for progress.

## Choose a particular quest giver

```text
quest-nearby 80
quest-list 206111 go=1 guid=BOARD_GUID wait=0
accept-go 206111 27724 guid=BOARD_GUID wait=0
quest-journal 27724
```

Substitute the GUID from the current view. `quest_list` gives the
`kind`, `entry`, `giver_guid` and optional `requested_guid` along with
the quests. For an NPC use `quest-list ENTRY guid=GUID` followed by
`accept ENTRY QUEST_ID guid=GUID`. Look up the turn-in source separately.
It can differ from the starting one.

```text
quest-turnins 28762
quest-offer 197 28762 guid=TURNIN_GUID wait=0
turnin 197 28762 guid=TURNIN_GUID wait=0
```

For a quest object add `go=1` to the offer and use `turnin-go` to
hand it in. Each command accepts `wait=S` for the initial search
and `timeout=S` for the entire operation. Use `wait=0` for a visible
giver. A missing GUID never selects another giver. After a timeout,
check the journal before trying again.

When an interaction occurs, `quest_accept_result`, `quest_offer`
and `quest_claim` include the giver GUID. A local `already_in_log`
or `already_rewarded` result has no new interaction to report.

On the isolated realm, a warrior accepted 27724 at board 206111 and
332 from Renato Gallina. A paladin claimed 28762 at Marshal McBride
for 300 copper and item 57255. Trying the wrong GUID first left the
quests untouched. The next quest, 28770, was already in the log.

## Find quest turn-ins

`quest-turnins` queries every quest in your log. Supply up to 50 quest
IDs to check specific quests, including ones you have not yet accepted.
The output keeps the first occurrence of each requested ID.

```text
quest-turnins
quest-turnins 123 26353
quest-offer 240 123
quest-offer 35 26353 go=1
```

Each row in `quest_turnins.quests` includes the character's quest
`status` and the possible `targets` listed by the realm. For a `unit`
use its entry with `quest-offer`. For a `go` add `go=1`. A target's
`visible` list contains the observed instances with GUIDs, coordinates
and distances, nearest first. An empty list means the target is out of
view or has no known position. Use `quest-poi` to look for a turn-in
marker. An empty `targets` list means the reply listed no recipient.

Finding a target does not open a dialog or guarantee eligibility.
For a completed quest, approach the target and check `quest-offer`
before claiming a reward.

An ordinary character on an isolated 18414 realm queried four completed
quests. Quest 123 listed Marshal Dughan and Marshal McCree. Only Dughan
was in view in Goldshire. The character opened the reward previews at
Dughan (240) and at the Captain's Footlocker (35) in Westfall. A separate
query for quest 27675 returned six possible NPCs. The realm sent two
zero bytes when no requested quest had a listed recipient.

## Accept a quest

Use `accept GIVER_ENTRY QUEST_ID` for an NPC or `accept-go OBJECT_ENTRY QUEST_ID`
for a board or other quest object. Watch `quest_accept_result` after the
interaction. `quest_status` is the current journal state.

| Status | What to do |
| --- | --- |
| `accepted` | Check `quest_status`. A scripted quest can already be `complete`. |
| `already_in_log` | Continue the current quest. No new request was sent. |
| `rejected` | Read `stage` (`open`, `query` or `accept`), `reason` and `reason_code` before trying again. |
| `unconfirmed` | The journal did not confirm acceptance and no refusal arrived. Check `quest-journal QUEST_ID`. |

A refusal stops further requests immediately. `reason_code` is the numeric
value from the realm. Code 0 means `unspecified`. A full quest log has
its own packet, so `reason` is `quest_log_full` and the code is null.
Rejected and unconfirmed attempts retain the command's failure exit code 3.

On an isolated 18414 realm, Adarrah refused `accept 44833 27003` at the
query stage with code 0. The same character accepted the Uldum lead-in
with `accept-go 206294 28558` in Stormwind and handed it in with
`turnin 44833 28558` in Tanaris. The next `accept 44833 27003` teleported
the character into Uldum. The script completed Easy Money directly.
The journal showed `complete` with the caravan counter still at 0/1.
`turnin 46873 27003` confirmed the reward. Retrying either quest after
the reward produced code 13 (`already_on_quest`) even though the journal
reported `rewarded`. Read the journal to decide whether to turn in a quest.

## Start a quest from an item

A map, letter or other carried item can offer a quest. Inspect it with
`quest-from-item ENTRY`. Use an item GUID or `BAG SLOT` from
`inventory-state` to select a particular copy.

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

## Quest journal and rewards

- `quest-log` prints slots, statuses, objective counts and quests rewarded
  this session. Use `quest-journal` for structured output.
- `wait-quest QUEST_ID accepted|complete|rewarded [timeout=SECONDS]` waits
  up to 60 seconds by default. An already completed quest satisfies
  `accepted`. A rewarded quest satisfies all three conditions.

- `quest-journal` lists active quests, their status and current objective counts.
  `quest-journal QUEST_ID` looks up a specific quest. `rewarded_bit` comes from the
  realm's completion data and the ID mapping in the extracted `QuestV2.dbc`. A
  null value means WoWCli could not determine the bit for that quest. A receipt
  is available when this session received the server's reward confirmation.
- For an active item objective, `progress_source=inventory` uses the
  quantity in bags and equipment. Banked items do not count for turn-in.
  `carried_count` reports the full quantity. `progress` stops at the
  required quantity. Compare `quest_log_progress` with the carried count
  when a quest gives you the required item on acceptance. The quest slot
  may still report zero. The realm decides the overall quest status.
- Money, currency and faction requirements use the current character state.
  `quest-info` can show them before you accept a quest. `progress` is
  measured in copper, raw currency units, or absolute faction standing.
  `comparison` reports `at_least` or `at_most`. When the realm sends a
  rounded currency balance, `progress_range` gives the inclusive bounds
  in raw units. `complete` is null when the available data cannot establish
  whether the threshold has been met.
- On ordinary quests, unfinished creature and player kill objectives can
  show `"credit_warning":"raid_group"` in `quest-info`, `quest-journal` and
  `quest-track`. Scripted conversations can use these counters too. Check
  `group-state` and retry in a party or solo if progress stalls. This is
  advisory because the realm can override the restriction with
  `Quests.IgnoreRaid`. The displayed counter always comes from the quest log.
  On an isolated realm, both players tracking quest 30143 saw the warning
  disappear on conversion to a party and return on conversion to a raid.
  Both counters stayed at 0/1 throughout the two roster changes.
- For a timed quest, `quest-journal` also reports the realm's Unix deadline
  and estimated remaining seconds in `timer`. The estimate uses the local
  clock. The `quest_timer_failed` event reports a timer failure sent by the
  realm.
- `abandon QUEST_ID` removes an active quest. `quest_abandon_result` reports
  `abandoned` after the realm clears the quest's slot and `not_in_log` when
  the quest is already absent. If confirmation times out, the result is
  `unconfirmed`. Reaccept the quest from its giver to start a new attempt.
- `quest-offer GIVER_ENTRY QUEST_ID` opens the turn-in dialog and reports the
  experience, copper, fixed rewards, and reward choices sent by the realm.
  Append `go=1` when the quest giver is a world object.
- `quest-claim QUEST_ID [ITEM_ID]` claims an open offer. Supply an item ID
  from the offer when it has multiple choices. A confirmed claim includes
  the server's receipt and any inventory and wallet changes observed by WoWCli.
- `turnin GIVER_ENTRY QUEST_ID [reward=INDEX]` opens and claims in one command.
  The optional choice index starts at zero. Use the two-step flow to inspect
  the choices before claiming.
- `turnin-go ENTRY QUEST_ID [reward=INDEX]` turns a quest in at a game
  object. It is equivalent to `turnin ENTRY QUEST_ID go=1` with the same
  reward index.
- `choose-reward [INDEX]` answers the pending offer, including one opened
  automatically. The default is index 0. Use `quest-claim` when you have
  the item ID instead of its position in the list.

## Choose an Isle of Thunder assignment

At your [faction base](travel.md#return-visits-to-the-isle-of-thunder),
approach the Assignment Map. Use `spellclick 70561 fresh=0` for Alliance
or `spellclick 70567 fresh=0` for Horde. Read `quest_choice_offer` or run
`quest-choice` to inspect the current prompt and reward previews.

| Command | Effect |
| --- | --- |
| `quest-choice` | Report `no_offer`, `available` or the completed route and hidden quest ID. |
| `quest-choice pve` | Choose the offered PvE route. |
| `quest-choice pvp confirm=1` | Choose the offered PvP route. **This flags your character for PvP.** |

Use `route` and `command` for each option. This realm sends the label
`PvE` for both responses. The client preserves the labels and identifies
the routes by response ID. It sends one response per offer while the
character is near the map. The preview describes the offer only.

A `confirmed` result in `quest_choice_result` requires the hidden daily
quest's completion bit. This check needs `QuestV2.dbc`. If the result is
`unconfirmed`, check `quest-choice` and `quest-journal QUEST_ID` before
trying again. The daily quest does not occupy a normal quest log slot.

With the prerequisite story quests marked complete on an isolated 5.4.8
realm, two level 90 characters clicked their faction's map. Alliance PvE
(response 64, quest 32260) and Horde PvP (55, quest 32258) both showed
`rewarded` and survived a new login. The Horde character's `pvp-flag`
changed from inactive to active. Both clients declined a duplicate choice.

## Scripted quest scenes

A conversation or spell can start a scripted scene. WoWCli reports
`scene_started` and waits for your choice. It does not render the scene.
Use `scene status` to see the active instances, scene and package IDs,
position, transport, playback flags and whether skipping is allowed.

For **They Grow Like Weeds** (30143), start outside a raid near Instructor
Windblade in the Jade Forest. Check that option 0 asks about your serpent.

```text
quest-journal 30143
gossip-open 58420
gossip-choose 0
scene status
scene complete
wait 1
quest-journal 30143
```

Use `scene skip` to request cancellation when `skippable` is true.
With several scenes active, specify the `instance_id` from `scene status`,
for example `scene complete 2`. The client reports `select_instance`
for an ambiguous choice, `not_skippable` for a protected scene, and
`not_active` for an unknown or already handled instance.

A `scene_result` of `sent` means the client sent the playback response.
Check the quest or the character's position for the outcome. Some scripts
grant credit only on completion. A server `scene_stopped` event can also
follow a normal completion.

On an isolated 18414 realm, two characters triggered scene 218 through this
conversation. Completing and skipping each advanced objective 58572 from
0/1 to 1/1 outside a raid. Inside a raid the same objective stayed at 0/1.
Separately, test spells started scenes 77 and 79 together. Stopping 77 left
79 active, and 79 rejected a skip. Completing scene 46 as Horde moved the
character to Orgrimmar on map 1.

## Read a book or sign in the world

Use `nearby 60 kind=go` to list visible objects. Check `object-info ENTRY`
for a `first_page`. Run `object-read ENTRY` to approach the closest visible
copy, or supply the full object GUID to choose a particular copy. For a
book in your bags use [item-read](bags.md#read-a-book-or-letter).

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

## Wait for one objective

```text
quest-journal 28766
wait-quest 28766 objective=254141 count=1 timeout=30
wait-quest 28766 objective=254141 timeout=60
```

Copy `objectives[].id` from your own active quest. The creature entry
and the map marker index serve different purposes. Add `count=N` to
wait for an absolute total from 1 to the required amount on creature,
item, object, conversation or player-kill counters. Omit it to wait
for the individual objective to be complete. The default wait is 60
seconds after retrieving the quest details. Other objectives can still
be open. The command leaves `quest-track` unchanged.

The `quest_objective_wait` event reports `quest_status` and, when observed,
`initial_progress` and the most recent `objective`. An already satisfied
condition returns `reached` immediately. `timeout`, `failed` and
`not_in_log` stop the step with `STUCK`. For a quest already turned in,
use `wait-quest QUEST_ID rewarded`.

In an isolated Northshire party, one worg kill advanced a warrior's
28766 (objective 254141) and a paladin's 28762 (253905) from 0/6 to 1/6.
Waiting for one succeeded. A short full-objective wait timed out with
1/6. A later wait started at 4/6 and returned at 6/6. The separately
tracked quest 26391 stayed at 0/8.

## Track a multi-stage quest

Run `quest-track QUEST_ID` to select one quest. The `quest_track` event gives
its current state. Keep playing with the usual commands. A
`quest_progress_changed` event lists changed objective IDs and the updated
quest snapshot when the realm updates the tracked quest. The snapshot lists
known incomplete required objectives in `remaining_objectives` and required
objectives with unavailable counts in `unobserved_objectives`. Check the
quest's `status` before turning it in. A finished objective can leave other
objectives open.

For player-kill objectives, `quest_credit` with `type=9` announces the new
cumulative count. Run `quest-track QUEST_ID` or `quest-journal QUEST_ID`
before combat to load the objective's `object` and `required` fields.
Without the template these two fields are `null`. The realm sends only the
quest ID and count. Wait for the quest log update to verify the objective and
the quest status. A [PvP honor award](pvp.md#honor-and-honorable-kills) is
independent of quest progress.

On an isolated 18414 realm, the fixture gave a level 90 character quest
13233, *No Mercy!*. With `quest-track 13233` active, an outdoor PvP kill
produced one credit for object 329. Objective 252787 advanced from 0 to
1 of 15 in both the tracker and the journal. The quest remained incomplete.

Use `quest-track` to print the current selection, or `quest-track off` to clear
it. The tracker can be selected before acceptance. It includes the realm's
next quest ID when the quest template provides one. Use the quest giver to
check whether that quest is available. Select the tracker again after
changing character or reconnecting.

## Use an item provided by a quest

Run `quest-item QUEST_ID` to see the item listed by the realm as part of
an active quest, including its bag, slot, and carried count. The command
reports `no_source_item` when the quest has no declared item.

Run `quest-use QUEST_ID [NAME_OR_GUID|self|at=X,Y,Z]` to use it. Omit the target
for an ordinary item use, or supply the GUID of a visible creature,
player, or object. Move into range first. Use `nearby` to get a target
GUID or `quest-go` to approach an objective area.

For a unit, you can use a known name or a reference like `@target`
or `@focus`. The same references work with [use-item-confirm](bags.md#use-an-item-and-confirm-the-result)
when you choose a bag and slot. `item_use.requested_target_guid` keeps
your requested target separate from the spell's hit list.

`quest_use_result` includes the observed item result and snapshots of the
quest before and after use. A spell can execute before an objective
changes. Use `quest-journal` to check a later update.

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

## Share quests with the group

1. Run `quest-share QUEST_ID` for an active quest that supports sharing.
2. On the receiving character, run `quest-share-state` to see the pending quest
   and the character who shared it.
3. Use `quest-share-accept [QUEST_ID]` or `quest-share-decline [QUEST_ID]`.
   Supplying the quest ID checks that it matches the pending invitation.
   WoWCli confirms acceptance when the quest appears in the receiver's log.

Some quests also invite eligible party members as soon as another member
accepts them from an NPC. The receiver uses the same commands in steps 2
and 3. Check `invitation.source` for `party_accept` (automatic prompt) or
`manual` (a player ran `quest-share`). Accepting a party prompt requires
the sender to remain in the group. Neither kind is accepted automatically.

The receiver's `decline_sent` confirms the request was sent. The sharer's
`quest_share_result` reports the realm's response per member. These
responses do not include a quest ID. In particular, accepting a party
prompt can leave an earlier decline visible to the sender. Check the
receiver's `quest_share_response` or `quest-journal QUEST_ID` for acceptance.

Two ordinary characters on an isolated 18414 realm grouped at Thork
(3429). The receiver declined the automatic prompt for *Crossroads
Caravan Delivery* (13975), then accepted when the sender abandoned and
retook the quest. The same pair shared *Supplies for the Crossroads*
(5041) manually. Both quests appeared in the receiver's log after login.

## Live check

An ordinary level 1 paladin found Marshal McBride with `quest-nearby`. Opening his dialog
started *Beating Them Back!* (28762). The quest reply identified Blackrock Battle Worg
(49871) and the objective count of six. After defeating six worgs, the test resumed from
the saved quest log in another session, used `quest-go` to walk to the server's turn-in
marker, and received the reward. The character reached level 3.

On the 5.4.8 test realm, a level 4 paladin walked into trigger 197 while exploring
The Fargodeep Mine (62). The realm marked the objective complete, and the quest was
still complete after the character logged in again.

On the 5.4.8 test realm, a level 1 orc accepted *Your Place In The World*
(25152) and used `quest-offer` and `quest-claim` to receive 80 XP. The quest
still showed as rewarded after reconnecting. For *Cutting Teeth* (25126), the
journal tracked six Mottled Boar kills. Gornek offered three item choices.
`turnin` selected Mottled Bracers (53378). WoWCli observed the item in the
character's bags, a wallet increase of 325 copper, and a receipt for 440 XP.

For *Invaders in Our Home* (25172), the orc defeated one Northwatch Scout and
saw 1/7 in the journal. The realm removed the quest after `abandon 25172`,
and a second call returned `not_in_log`. Reaccepting from Gornek restored the
active quest at 0/7. A fresh login showed the same 0/7.

Two test characters shared *Kobold Candles* (60) on the 5.4.8 realm. The first
invitation was declined, and the quest stayed out of the receiver's log.
The second invitation was accepted, the quest appeared in the receiver's log,
and the sharer received `accepted`. A third share returned
`already_has_quest` for that member. The temporary party member then left,
restoring the original roster.

An ordinary level 4 orc accepted *Lazy Peons* (25134). `quest-item 25134`
found Foreman's Blackjack (16114) in the player's bags. Using it with
`quest-use 25134 GUID` woke a sleeping peon and advanced the objective from
0/4 to 1/4. The item remained in the bags. A fresh login confirmed both the
saved objective count and the item.

In a separate run an orc used `quest-use 25134 @target`, switched
selection to self and used `quest-use 25134 @focus` on a second peon.
`use-item-confirm 255 25 @target` advanced the same quest to 3/4.
A peon without the sleep aura returned `BAD_TARGETS`. Checking
`auras @target` for 17743 found a sleeping peon. The fourth hit
completed the quest and turn-in returned `rewarded`.

On an isolated game realm, a level 1 night elf accepted *The Balance of
Nature* (28713) from a test quest giver with a 75-second limit. The journal
showed 75 seconds, then 72 seconds. After a normal logout and fresh login,
the same deadline showed 49 seconds remaining. The realm sent
`quest_timer_failed` at expiry, and the journal reported `failed`.
On the live realm, *Fel Moss Corruption* (28714) continued to show its
objectives with no timer.

An ordinary level 60 priest selected and accepted *Unusual Behavior... Even
For Gnolls* (27152) on an isolated build 18414 realm. The fixture supplied the
prerequisite and moved the priest between the quest giver and the investigation
area. The priest walked into trigger 6238 normally. The
tracker recorded objective 261620 and showed the quest in progress with
Moldfang (261619) remaining. After the priest killed Moldfang and turned in
the quest, the tracker saw the reward and named quest 27153. The realm also
added 27153 to the quest log. The JSONL log recorded the stages, and
`quest-track off` cleared the selection.
