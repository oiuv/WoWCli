# NPC conversations

Start `python -m wowcli` to open a live session. Find NPC entries with
`nearby RADIUS kind=unit`. Use `kind=go` to find game objects.

For a portal, chest or door, use `nearby 15 kind=go entry=181576`.
Each game object includes the numeric `go_type`, `go_state`, raw `go_flags`
and an `interaction_blocks` list. Check the same GUID again after an event
to see if its flags changed.

| Flag | Reported value | Meaning |
| --- | --- | --- |
| 0x01 | `in_use` | The object is busy. |
| 0x02 | `locked` | Opening it may require a key, spell or event. |
| 0x04 | `condition` | An interaction condition is active. |
| 0x10 | `not_selectable` | The object cannot be selected. |

An empty list only means these four flags are clear. Range, quest progress
and other server checks can still prevent the interaction. On a local
Naxxramas run, the Construct Quarter portal changed from `0x10` to `0`
on the same GUID when the test fixture completed the encounter. The central
orb showed `0x24` with a wing unfinished and `0x20` with all four complete.

## Conversation commands

| Command | Effect |
| --- | --- |
| `talk ENTRY [option=TEXT [cost=COPPER]] [go=1] [guid=GUID] [wait=S] [timeout=S]` | Approach and open the conversation. With an option, select by text substring. Use `go=1` for a game object. |
| `use-go ENTRY [guid=GUID] [loot=0] [quest=ID]` | Approach a specific or nearby game object. Use `loot=0` to leave a matching loot window open. |
| `gossip-open ENTRY [go=1] [guid=GUID] [wait=S] [timeout=S]` | Approach the visible NPC and open its conversation. Add `go=1` to use a visible game object. |
| `gossip-menu` | Read the current conversation, including the greeting, options, and any listed quests. |
| `gossip-choose ID\|text="TEXT" [revision=N] [code="TEXT"] [cost=COPPER] [preview=1 or quest=ID [wait=S]]` | Select an option by ID or unique text. Supply the code when the option is marked as coded. |

Use the `revision` from the observed menu when selecting by ID in a script.
The client rejects the choice if another menu arrived in the meantime.
Option rows include the server's quoted cost in copper and its confirmation prompt.

The `gossip_open` and `gossip_choose` results report the observed response.
A `menu` result carries the new menu. A `window` result identifies the
quest or service window opened by the server. The server can close the
conversation or send a point of interest. A result can include both a
point of interest and a new menu. A class trainer can return a
[reset quote](talents.md#reset-at-a-class-trainer) with the type and price
under `gossip_choose.quote`. Use `respec-confirm` to accept the charge.
`gossip-menu` reports an empty current
menu after the server closes it. `unconfirmed` means no recognized response
arrived during the wait.

The `gossip_menu`, `gossip_point`, and `gossip_closed` events report the
corresponding native updates. A point has an in-game name, map ID, and
two-dimensional world coordinates.

## Check the cost of a dialogue option

Run `gossip-choose OPTION_ID preview=1` to read the quoted copper amount,
confirmation prompt and affordability without selecting the option.
Add `cost=COPPER` to `gossip-choose` or `talk ... option="TEXT"` when
you want the selection to proceed only if the current menu quotes that price. Use
`cost=0` to require a free option. A changed price or known insufficient
funds returns `not_sent` with the reason and keeps the menu open.

After a choice, `gossip_choose.payment` reports the observed copper change
separately from the dialogue result. A `matched` payment means the change
equalled the quote. `unobserved` means a charge could not be confirmed,
and `different` means the wallet changed by a different amount.
These checks use the price shown in the menu.

On an isolated build 18414 realm, a paid test menu quoted 175 copper
and offered another option above the character's balance. Preview, mismatched
price and insufficient funds all preserved the menu and wallet. Both
`gossip-choose` and `talk` with a quoted option opened the next menu and
reported a 175-copper deduction. A free option recorded zero change.

## Check quest progress after choosing an option

Open the current menu and use `gossip-choose OPTION_ID quest=QUEST_ID`
to observe an active quest while choosing the option. For example:

```text
gossip-menu
gossip-choose 0 quest=26209 wait=3
```

`quest_progress.before` and `quest_progress.after` show each objective's ID,
count and completion state. `changed` means a change was observed during the
wait. `unchanged` means the recorded progress stayed the same. The default
quest observation is two seconds, including when the menu closes first.
The top-level `status` still describes the dialogue window. Find the
quest ID and objective details with `quest-journal QUEST_ID`.

In Westfall, an ordinary player questioned a West Plains Drifter for quest
26209 on an isolated build 18414 realm. Eight bribes produced four new clues
and four requests with unchanged progress. All four objectives reached 1/1, and the
player received the quest reward.

## Hear NPC dialogue and encounter cues

`npc_speech` records dialogue delivered to your character by the realm.
It covers NPC speech, party messages, yells, whispers and text emotes,
including boss emotes and boss whispers. When the packet identifies the
speaker, the event includes its GUID, entry and name. Player chat stays
in the regular chat stream.

```text
npc-speech limit=10
npc-speech kind=yell entry=ID
wait-npc-speech guid=GUID text="a phrase" timeout=20
```

Use a GUID or an entry from `nearby`. A GUID selects a specific spawn,
and an entry matches any spawn of that NPC. Use a case-insensitive text
substring or one of these kinds to narrow results. The kinds are
`say`, `party`, `yell`, `whisper`, `emote`, `boss-emote` and
`boss-whisper`. Each line includes the map where you heard it.

The history keeps up to 100 lines for the current connection. The
`npc_speech_history` reply returns the latest matches, in order. With
`after=SEQUENCE`, it returns the first matches after that cursor, so you
can read forward in batches. Check `oldest_sequence` to tell when a
cursor predates the buffered history.

`wait-npc-speech` watches for a new match and returns `npc_speech_wait`
with `status=matched` and the line, or `status=timeout`. To catch a
line that may arrive during a preceding action, save `latest_sequence`
from `npc-speech` before that action and pass it as `after=SEQUENCE`.
Use `timeout=0` with a cursor to check buffered lines without waiting.

On an isolated realm, a normal character received outdoor NPC dialogue
and checked whispers addressed to that character. A wait ignored the same
line from a player and from a different NPC. In Heroic Deadmines the
character observed Glubtok's opening yell and matched his fire wall
warning. The fixture adjusted health for the phase check.

## Revisit a story after logging in again

Start play with `--story-journal FILE` and keep using that SQLite file on later
logins. The journal stores NPC speech, greetings resolved from opened gossip
menus and their replies, actual quest windows, confirmed rewards, and books,
signs or letters you read. Each record belongs to the active character on the
selected realm.
The first menu greeting from `talk` is saved before choosing an option.

```text
story-journal limit=10
story-journal kind=quest quest=76
story-journal kind=reading text="the library"
```

Results are newest first. Use `before=ID` with the returned `next_before`
cursor for older entries. The journal starts collecting once enabled.

## Identify the service window

Check `gossip_open` or `gossip_choose` for `status=window`. The window must
come from the NPC named by `guid`. A previous reply, a reply from a
different NPC or a packet that failed to decode cannot confirm the window.

| Window | Result and next command |
| --- | --- |
| `vendor` | Use [vendor-list](../economy/merchants.md#merchants) without arguments for this page. `service.revision` identifies the shop, alongside `service.offer_count` and `service.reason`. |
| `trainer` | Read `service.spell_count` and `service.trainer_type`. Use `trainer-list NPC_ENTRY` for prices and requirements. |
| `flight_map` | `service.source` identifies the departure node. Check `service.known_node_count` against `taxi-list NPC_ENTRY`. |
| `auction_house` | Check `service.house_id` and `service.enabled` before an [auction search](../economy/auction-house.md). |
| `pet_stable` | `service.pet_count` includes active and stored pets. A hunter can use `stable-list NPC_ENTRY` for slots. |
| `bank` | Read `bank-list NPC_ENTRY` to see the available storage. |
| `mailbox` | Use [mail-list npc:ENTRY](../economy/mail.md#use-a-mailbox-npc) for this NPC. |
| `bind_confirmation` | The innkeeper is asking for confirmation. Check `home-location` or use `bind-home NPC_ENTRY` to bind here. |

On the isolated realm, Auctioneer Fitch returned house 7 with service
enabled. The vendor, trainer, flight map and stable summaries matched the
corresponding lists. Opening the innkeeper prompt left the bind point
unchanged.

## Read a quest window

Use `gossip-open 1427` to talk to Harlan Bagley. Both `gossip-open` and
`talk` use the quest greeting for NPCs with only the quest giver flag.
When both flags are present, they use the normal gossip greeting so that
other options remain available. Game objects still use `go=1`.

For a `window` response from `gossip-open` or `gossip-choose`, read
`window` and `quests`. Each quest includes its ID in `quest` and its title.

| Window | What to check |
| --- | --- |
| `quest_details` | Check the journal before accepting. The realm may already have added the quest. |
| `quest_request_items` | Read `can_complete` to see whether the giver accepts the turn-in. |
| `quest_reward` | Review the choices with `quest-offer` before claiming a reward. |
| `quest_list` | Read the list and its `greeting`. A normal gossip menu instead lists its quests under `menu.quests`. |

Only a fresh reply from the current giver counts. A party invitation
can use the same details packet and is handled separately.
[Quest discovery](../quest-discovery.md) covers journal status and turn-ins.

On the isolated realm, Harlan offered quest 333. Galgar and Zureetha
reported incomplete objectives for 25136 and 25132. Marshal McBride
offered the reward for 28762. A temporary test object with three quest
links also returned a separate list. In each case `talk` recognized the
window and the IDs from `gossip-open` matched `quest-list`.

## Talk to a specific NPC or game object

```text
nearby 80 kind=unit entry=1423
gossip-open 1423 guid=GUID wait=0 timeout=45
gossip-menu
gossip-choose 3 revision=N
```

Replace `GUID` with the decimal or hexadecimal value from `nearby`.
Check the menu, then use its option ID and revision in the last step.
For game objects add `go=1`, as in `talk 206111 go=1 guid=GUID`.
Omit the GUID to use the nearest match.

The entry, kind and GUID must match the same object. An absent GUID
never falls back to another spawn. Use `wait=0` to search the current
view once. The default search lasts up to 8 seconds. `timeout` covers
the search, approach and conversation together. Check `requested_guid`,
`guid` and the returned menu's `guid` in `gossip_open`. If a timeout
occurs after interaction, inspect `gossip-menu` before retrying.

On the isolated realm, two guards shared entry 1423. A warrior walked
past the nearer option to speak to the guard 27 yards away. The
warrior then spoke to the original guard and received directions to
Lion's Pride Inn. Both commands also opened Stormwind's Hero's Call
Board by GUID. A missing GUID left the character in place.

## Use one object and check the result

```text
nearby 60 kind=go entry=171938
use-go 171938 guid=GUID quest=25136 loot=0
loot-state
loot-all 1
quest-journal 25136
```

Use a GUID from the scan to select the [exact object](../travel.md#approach-one-visible-creature-or-object).
Omit it to approach a nearby match. The default `loot=1` takes items
only when the observed windows belong to the selected object.

`wait=S` sets the interaction wait. Use `timeout=S` (default 300) to cap
the entire approach, use and loot sequence. On the isolated realm an
absent GUID with `timeout=0.4` stopped in about 0.51 seconds. If the
deadline expires after an interaction, check `loot-state`, `inventory`
and quest progress before repeating it.

Read `object_use_result` for the actual GUID, `loot_sources`, number of
`slots_taken` and changes in bag quantities. `looted` means at least one
slot was taken. `loot_checked` means no slot was confirmed taken.
`loot_open` leaves the window for manual collection. Check `loot-state`
for `other_source` or `loot_pending` before deciding what to do next.
Without a loot window, the status is `quest_progress` if the requested
quest changed, otherwise `unconfirmed`. A scripted interaction can have
other effects. Check the relevant state separately.

On the local realm a character used the second closest cactus, then
the closest. Both added one apple, including the second apple in the
same bag slot. Opening a third with `loot=0` kept the objective at 2/6
until `loot-all` changed it to 3/6. The next automatic pickup reached 4/6.

## Build 18414 protocol

`SMSG_GOSSIP_MESSAGE` supplies the menu, options, and quest titles.
`SMSG_GOSSIP_COMPLETE` closes the menu, and `SMSG_GOSSIP_POI` supplies the
map point. `CMSG_NPC_TEXT_QUERY` resolves the greeting's text ID to
BroadcastText IDs using `SMSG_NPC_TEXT_UPDATE`. WoWCli reads the greeting
variants from extracted `BroadcastText.db2` when available and requests
missing records using `CMSG_REQUEST_HOTFIX` and `SMSG_DB_REPLY`. The greeting
rows include the text source.

## Live check

In Darkshire, an ordinary character read a Watcher's greeting from
the realm and opened the engineering trainer window by selecting
"Train me." The client rejected an option request with an old revision.

In Stormwind, the character asked a city patroller for a profession
trainer and chose Alchemy from the submenu. The realm returned both a
directions dialogue and a map point for Stormwind Alchemy & Herbalism
at approximately (-8979.49, 763.87) on map 0. The client displayed the
colored Battle Pet Trainer option as ordinary terminal text.
