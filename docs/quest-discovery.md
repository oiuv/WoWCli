# Quest discovery and navigation

Start `python -m wowcli`. Use `quest-nearby` to find
quest NPCs and objects in view. It checks up to 100 yards by default.

| Activity | Guides |
| --- | --- |
| Get a quest or use its item | <a name="start-a-quest-from-an-item"></a>[Start from an item](gameplay/quest-items.md#start-a-quest-from-an-item) · <a name="use-an-item-provided-by-a-quest"></a>[Use a quest item](gameplay/quest-items.md#use-an-item-provided-by-a-quest) · <a name="check-an-item-received-on-acceptance"></a>[Verify a new item](gameplay/quest-items.md#check-an-item-received-on-acceptance) |
| Explore and collect | <a name="read-a-book-or-sign-in-the-world"></a>[Read a sign or book](gameplay/quest-items.md#read-a-book-or-sign-in-the-world) · <a name="collect-quest-objects"></a>[Collect items](gameplay/quest-items.md#collect-quest-objects) · <a name="returning-to-an-npc-around-a-detour"></a>[Return to the giver](gameplay/quest-items.md#returning-to-an-npc-around-a-detour) |
| Check progress | <a name="wait-for-one-objective"></a>[Wait for an objective](gameplay/quest-progress.md#wait-for-one-objective) · <a name="track-a-multi-stage-quest"></a>[Track several stages](gameplay/quest-progress.md#track-a-multi-stage-quest) · <a name="share-quests-with-the-group"></a>[Share a quest](gameplay/quest-progress.md#share-quests-with-the-group) |
| Handle a prompt | <a name="scripted-quest-scenes"></a>[Play a scene](gameplay/quest-progress.md#scripted-quest-scenes) · <a name="choose-an-isle-of-thunder-assignment"></a>[Choose an Isle of Thunder assignment](gameplay/quest-progress.md#choose-an-isle-of-thunder-assignment) |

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

### Browse active quests on the map

Use `quest-map` to list markers for the current quest log in one request.
The default view shows markers on your current map. The overview retains
each quest's status and lists the maps on which the realm reported markers.

```text
quest-map
quest-map state=complete kind=turn-in
quest-map map=all kind=objective
```

A marker includes its floor, objective index, and the center of the points
reported by the realm. The distance is horizontal and is available for
markers on your current map. Use `quest-go` with `preview=1` to check
whether the terrain offers a usable route. A quest with `marker_status=filtered` has markers
outside the selected map or kind. `unconfirmed` means its marker reply
did not arrive in the query window.

On an isolated build 18414 realm, an ordinary character logged in with
three tasks prepared in its quest log. The overview returned markers
on both Eastern Kingdoms and Kalimdor, while the current-map view showed
only Eastern Kingdoms markers and ordered them by horizontal distance.
The turn-in filter matched the single-quest POI reply. Switching to a
character with an empty log returned an empty map summary.

For a single active quest, `quest-poi QUEST_ID` reads the realm's full marker coordinates. Use
`quest-go QUEST_ID [OBJECTIVE_INDEX] [preview=1] [z=HEIGHT] [timeout=S]` to plan
or walk to one. Use the objective index from the marker reply. Omitting it
selects the turn-in marker.

```text
quest-go 62 preview=1
quest-go 60 0 preview=1
quest-go 60 0
```

A preview selects a usable point with the same planner as walking. It reports
the selected marker, floor, destination, path length and endpoint. A route
ending within interaction range can be usable even when the navmesh reports
a partial path. The character stays at its current position during planning.
Read `no_matching_marker` when the chosen objective has no point on the
current map, or `no_reachable_surface` when the terrain offers no usable path.

The client checks local `mmaps`, including stacked floors. For a marked
objective area, it tries the center and then the supplied points when
the center cannot be reached. It reports the chosen `marker_blob`,
`destination` and final `position`. If you know the intended floor,
use `z=HEIGHT` to keep candidates within four yards of that elevation.
The default timeout is 12 seconds for a preview and 180 seconds for walking,
including the marker query and route selection. Use `timeout=S` to adjust it.
On the isolated 18414 realm, `quest-go 76 0` reached the Jasperlode mine
when the marker center had no mesh. The walk triggered the exploration
credit. `quest-go 60 0` reached the underground marker in the Fargodeep
mine from the same surface starting point. The character then looted a
candle and received quest credit.

An ordinary character on the isolated 18414 realm previewed a 25-yard route
to the turn-in marker for quest 62, reached the same marker on foot, and then
received `in_range` with zero distance in a new preview. A marker on another
map and a height with no reachable terrain returned their respective statuses.

Use the normal `accept`, `kill`, `collect`, and `turnin` gameplay verbs for quest actions.
The optional quest runner can plan and carry out active kill objectives. [Quest runner](client/plugins.md#run-a-kill-quest)

When `data/dbc/AreaTrigger.dbc` is available, normal walking reports entering and leaving
area triggers to the realm. A quest POI indicates the area to explore. Walk through the
actual trigger and check the quest log for progress.

### Preview a route through active quests

`quest-route` orders reachable objectives and ready turn-ins on your current map.
Pass quest IDs to limit the plan, or omit them to consider the quest log. Each
leg selects the shortest checked ground path among the remaining stops and
starts at the preceding leg's planned endpoint.

```text
quest-route
quest-route 76 60 limit=3 timeout=30
```

The preview leaves the character in place. It reports each leg's length,
destination, and starting position, plus skipped markers and the number of
stops omitted by the limit or timeout. Run `quest-go QUEST_ID OBJECTIVE_INDEX`
to walk to one of the listed objectives. A cave or other marker with no ground
path may need a different approach.

### Review a zone before leaving

`quest-region` shows unfinished, failed and ready-to-turn-in quests connected to
your current zone, along with visible turn-in targets, known follow-ups and
unrevealed map sections. Use `quest-region ZONE_ID` to review another zone and
add `map=MAP_ID` when selecting a different chart.
Regional reports use the extracted client map tables. Set `WOWCLI_DATA` to the
directory containing `dbc/` if the tables are stored outside `data/`.

```text
quest-region
quest-region 12
quest-go 76 0 blob=0 preview=1
```

The command uses the quest log and the realm's zone and map markers. It lists
quests whose region could not be determined under `unplaced_quests`. A follow-up
indicates a link supplied by the realm, with the character's observed status.
The report includes known follow-ups of quests turned in during this session.
For a marked task, run its printed preview command. The optional `blob=ID`
selects that exact marker within the quest before searching for a walkable point.

### Resume a chosen quest

Start play with `--play-notes FILE` and reuse the file on later logins.

```text
quest-focus set 62
quest-focus show
quest-focus clear
```

The file stores the selected quest ID for this character. Each report reads
the current quest log and completion history. An incomplete quest lists live
objective progress and same-map route previews. A complete quest also looks
up its turn-in targets. A complete or rewarded quest may name a follow-up
when the realm provides one. After reviewing it, use `quest-focus set` to
choose it explicitly. Follow-up availability can depend on other prerequisites.

#### Wandering Isle playtest

Start an ordinary local test character next to Master Shang Xi (`53566`) with
*Much to Learn* (`30045`) complete in the quest log. Enable `--play-notes FILE`
and `--story-journal FILE`. On this character, the reward window has no item
choice.

```text
quest-focus set 30045
expect-event quest_reward_offer match=data.quest=30045 -- quest-offer 53566 30045
expect-event quest_claim match=data.status=rewarded -- quest-claim 30045
quest-journal 30045
```

On the local 18414 realm, the reward receipt reported 20 XP and 10 copper, and
the journal marked `30045` as `rewarded`. After logging back in with the same
files, `quest-focus show` retained the quest and named the linked quest `30038`.
`story-journal kind=quest quest=30045` retained the dialogue from the reward
window. The NPC was still visible, but `quest-list 53566` returned an empty
quest list. This run confirmed the turn-in and the saved history. The follow-up
was identified by its quest template and remained unavailable in that session.

#### Westfall route and reward playtest

Start on foot in Elwynn Forest with *Hero's Call: Westfall!* (`28562`) complete.
Configure the extracted client and navigation data. Enable `--story-journal FILE`
and preview turn-in marker 0 before walking.

```text
quest-go 28562 -1 blob=0 preview=1
expect-event quest_go match=data.status=arrived timeout=170 -- quest-go 28562 -1 blob=0 timeout=160
expect-event quest_claim match=data.status=rewarded timeout=25 -- turnin 42308 28562 timeout=20
```

On the local 18414 realm, a level-12 character walked the 945-yard route and
the realm awarded 840 XP. The reward result identified quest `26209` as offered
and showed it had not yet been added to the quest log. After logging out and
starting a new session with the same story file, check the stored receipt.

```text
expect-event story_journal match=data.entries.0.event=quest_claim match=data.entries.0.data.status=rewarded -- story-journal kind=quest quest=28562
quest-journal 28562
expect-event quest_list match=data.quests.0.quest=26209 -- quest-list 42308
```

The same character accepted `26209` from Lieutenant Horatio Laine. Eight paid
dialogue choices with one West Plains Drifter brought all four clues to `1/1`.
After comparing the three rewards, the character claimed item `58906` and
received one cloak, 20 silver and 1,750 XP. A subsequent login confirmed the
rewarded quest and found the same item ID in the saved reward receipt.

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

## Browse quest completion records

Use `quest-history` to browse the completion bits reported by the realm for
the current character. The client maps those bits to quest IDs with the
extracted build 18414 `QuestV2.dbc`.

```text
quest-history
quest-history min-id=25100 max-id=25200 limit=10
quest-history min-id=25100 max-id=25200 offset=10 limit=10 titles=0
```

The rows are ordered by the first matching quest ID. Keep the same filters
and use `next_offset` for the next page. Each row is one completion bit. When
`shared` is true, its displayed quests are possible matches for a single
shared flag. `mapped_quest_count` counts all IDs tied to that flag, including
IDs outside the requested range.

By default the client looks up titles for the page. Use `titles=0` for IDs
only. Title lookups are limited to 50 uncached IDs per call. A partial result
with `unmapped_set_bits` counts realm flags missing from the local mapping.
Daily, weekly and seasonal entries follow the realm's current reset cycle.
When the realm clears completion bits, `quest_completion_reset` reports
the affected bits and their mapped quest IDs. `invalidated_receipts`
lists locally observed rewards cleared for those quests. This lets
`quest-journal QUEST_ID` reflect the new cycle during the same login.
The journal exposes `repeat_cycle` as `daily` or `weekly` when the quest
definition identifies that schedule.

A weekly reset on the isolated 18414 realm cleared a completion bit while
the character stayed logged in. The ordinary character claimed quest 62,
configured as weekly for this test. After the reset the journal reported
`none` and the same character accepted the quest again.

On an isolated build 18414 realm, an ordinary level-one orc accepted
and turned in Your Place In The World (25152) with the native quest
givers placed for the test. The history returned the title and the
same completion bit after relogging. Switching to a second character
with seeded completion data showed a separate history, including one
flag shared by three quest IDs.

## Follow a quest chain

Use `quest-chain` to follow the forward links advertised in quest query
replies. Each step shows the title, minimum level, current quest status,
and whether the quest is in your log.

```text
quest-chain 25152
quest-chain 25152 limit=3 timeout=8
```

The client follows up to ten quests by default. If the query stops early,
read `stop_reason` and `continuation_quest`. For example, after a page limit
you can continue from the returned quest ID. The links describe the
realm's quest definitions. Check the giver's actual dialog for availability.

After a confirmed `quest-claim` or `turnin`, the `quest_claim` event includes
`followup` when a new quest window arrives from the same giver. The follow-up
reports `offered` when a fresh offer was seen and `accepted` when the quest
is in the log. For an offer, use the reported quest ID to inspect the
dialog and choose whether to accept it.

An ordinary level-one orc on an isolated 18414 realm saw Your Place In The
World (25152) link to Cutting Teeth (25126). After turning in 25152 to the
native quest giver placed for the test, the claim reported the follow-up
dialog and confirmed that Cutting Teeth was already in the log. Both
quest states persisted after relogging.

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
- `quest-reward-compare QUEST_ID` inspects the open offer before claiming.
  It lists the choice item IDs and zero-based indexes, along with fixed rewards.
  For equipment, it shows the observed character requirements, the ordinary
  comparison slots, the items worn there, and their base stats and item levels.
  `requirements_met` means the observed requirements passed. For deeper slot
  rules and set bonuses, use `item-info ITEM_ID`. An unavailable template or
  comparison is reported in the `quest_reward_compare` event.
- `quest-claim QUEST_ID [ITEM_ID]` claims an open offer. Supply an item ID
  from the offer when it has multiple choices. A confirmed claim includes
  the server's receipt and any inventory and wallet changes observed by WoWCli.
  A rejected claim reports the realm's reason, such as `inventory_full`.
  If `offer_open` is true, free a compatible bag slot and retry the same claim.
- `turnin GIVER_ENTRY QUEST_ID [reward=INDEX]` opens and claims in one command.
  The optional choice index starts at zero. A rejected reward includes its
  reason in the command result. Use the two-step flow to inspect the choices
  before claiming.
- `turnin-go ENTRY QUEST_ID [reward=INDEX]` turns a quest in at a game
  object. It is equivalent to `turnin ENTRY QUEST_ID go=1` with the same
  reward index.
- `choose-reward [INDEX]` answers the pending offer, including one opened
  automatically. The default is index 0. Use `quest-claim` when you have
  the item ID instead of its position in the list.

## Live check

On an isolated build 18414 realm, two ordinary characters tried to claim
a test item reward from Marshal Dughan with full backpacks. Both the direct
claim and `turnin` reported `inventory_full` and preserved the reward offer.
After opening a slot, `quest-claim` and `choose-reward` received the item and
the completion receipt from the same offers.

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

In a reward comparison playtest, an ordinary level 8 orc mage used
`quest-reward-compare 25126` at Gornek's open offer. Mottled Bracers
(53378) were seven item levels below the equipped Patchwork Bracers (3373).
The leather belt and mail gloves required proficiencies the mage lacked.
The character then used `quest-claim 25126 53378` and equipped the bracers.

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
