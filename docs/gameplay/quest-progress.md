# Tracking and sharing quests

Start with [the quest journal](../quest-discovery.md#quest-journal-and-rewards). Look up the objective ID before waiting for progress. For the quest's source item, see [quest items](quest-items.md#use-an-item-provided-by-a-quest).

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

## Cinematics and movies

`cutscene status [limit=N]` lists active and recent cinematics and movies
for the current character session. The default history limit is 10 and the
retained maximum is 50. Use `limit=0` to show only active playback.

`cutscene_started` carries a `kind` (`cinematic` or `movie`), the ID from
the realm, and a session sequence number that distinguishes repeats.
Cinematic camera IDs and asset names are included when the extracted
client tables provide them. WoWCli runs without a video or camera renderer.

The client sends the playback completion packet automatically after
three seconds. Use `cutscene skip` to send it immediately for a single
active entry. If both kinds are active, use `cutscene skip cinematic` or
`cutscene skip movie`. Switching characters finishes pending playback
before requesting logout.

`cutscene_completion_sent` identifies the client response. Check the
quest state or the character's location for the gameplay outcome.
History marks a request as `superseded` when the realm starts another
of the same kind before the completion packet is sent.

On 2026-12-15, a new human character received cinematic 81 and resolved
camera 142 from the extracted tables. The client sent the automatic
completion packet. A separate ordinary character with the prerequisite
quest already rewarded replayed Wrathgate movie 14 from Alexstrasza's
gossip menu. Manual skipping sent one completion packet, and repeating
the command reported `not_active`.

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

## Choose an Isle of Thunder assignment

At your [faction base](../travel.md#return-visits-to-the-isle-of-thunder),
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
