# Groups and ready checks

[All guides](../README.md#groups-instances-and-pvp) · [Dungeon and raid guides](../instances/README.md) · [Live checks](#live-check)

| Goal | Start here |
| --- | --- |
| Coordinate | [Minimap ping](#read-or-send-a-minimap-ping) · [Target icons](#refresh-the-roster-and-mark-targets) · [Ground markers](#place-a-ground-marker) · [Ready check](#ready-checks) |
| Help a teammate | <a name="target-a-party-slot-or-role"></a>[Party slots and roles](group-combat.md#target-a-party-slot-or-role) · <a name="follow-a-teammate"></a>[Follow](group-combat.md#follow-a-teammate) · <a name="assist-a-teammate"></a>[Assist](group-combat.md#assist-a-teammate) · <a name="keep-a-focus"></a>[Focus](group-combat.md#keep-a-focus) |
| Check the party | <a name="check-the-group-in-combat"></a>[Combat state](group-combat.md#check-the-group-in-combat) · <a name="find-harmful-effects-on-teammates"></a>[Harmful effects](group-combat.md#find-harmful-effects-on-teammates) · <a name="check-a-distant-member"></a>[Distant members](group-combat.md#check-a-distant-member) |
| Summon a teammate | [Warlock ritual and summon requests](#summon-a-party-or-raid-member) |
| Organize a raid | [Convert](#convert-a-party-or-raid) · [Roles](#choose-your-group-role) · [Assistants](#assign-a-raid-assistant) · [Subgroups](#move-a-raid-member-between-subgroups) |
| Set difficulty | <a name="dungeon-difficulty"></a>[Dungeons](../instances/lockouts.md#dungeon-difficulty) · <a name="raid-difficulty"></a>[Raids](../instances/lockouts.md#raid-difficulty) |
| Manage a save | <a name="check-an-instance-exit-warning"></a>[Exit warnings](../instances/lockouts.md#check-an-instance-exit-warning) · <a name="instance-lockouts"></a>[Lockouts](../instances/lockouts.md#instance-lockouts) · <a name="read-instance-save-notices"></a>[Save notices](../instances/lockouts.md#read-instance-save-notices) · <a name="check-the-scheduled-reset"></a>[Reset schedule](../instances/lockouts.md#check-the-scheduled-reset) · <a name="reset-instances"></a>[Manual reset](../instances/lockouts.md#reset-instances) |

## Recruit and direct PlayerBots

On a realm with the PlayerBots module, use `bot-roster` to check which bots the
realm recognizes and whether they are in the group. Role coverage comes from
the group roster's assigned roles.

```text
bot-roster
bot-recruit warrior
bot-rejoin BOT_NAME
bot-order follow
bot-order stay
bot-order who BOT_NAME
```

Recruitment waits for the bot to appear. `joined` confirms the bot was found in
the roster and the group. `online` means the bot is online but has not joined
your group. If you get `requested` or `unconfirmed`, check `bot-roster` before
retrying. Use `bot-order attack` with the desired enemy selected. Use
`bot-order pull BOT_NAME` or `bot-order who BOT_NAME` to address one bot.
The command reports received whispers when available. A `sent` result means
the order was sent and no reply was observed.
Use `bot-rejoin BOT_NAME` for an offline bot still listed in
the same ordinary group after reconnecting. The realm controls which bots
the player is allowed to log in. `rejoined` requires an online party member
and a matching online bot in the realm's bot roster. Check presence separately.
After a local Stockade test character reconnected, three named bots were
restored to the existing group. `instance-regroup` then saw all three nearby.
Use `bot-order follow wait=15` to give the whole party longer to answer. The
default observation window is two seconds. It ends early once each addressed
bot has sent a whisper. `missing_reply_guids` lists those that did not answer
within the window. Confirm movement or combat through the game state.
For `follow` and `stay`, only the realm's shortcut reply counts. Greetings
and other unrelated whispers remain in the chat log.
In a raid, use `bot-order stay subgroup=2 wait=15` to address the online bots
in subgroup 2 individually. `follow` and `attack` also support a subgroup.
In a local five-member raid roster, moving two bots to subgroup 2 restricted
both the hold and follow orders to those two bots. Both replied to each order.

On a local 18414 realm, a player leading four bots assigned healer and DPS
roles and confirmed both assignments in the next roster. All four bots later
answered a native ready check. During a trip through Westfall, their first
follow responses arrived after the default observation window. After the
player recovered their corpse, `bot-order follow wait=20` reported four
distinct “Following” replies and an empty `missing_reply_guids` list.

## Invite a player and read the roster

Use `invite NAME` to invite a character. The `group_action` event reports the
realm's invitation result. A successful invitation becomes a group when the
other character accepts and the realm sends a roster.

The recipient can run `group-state` to inspect the inviter and use
`accept INVITER` or `decline INVITER` to respond. The named form checks who sent
the pending invitation. A decline is reported to the inviter as
`group_declined`.

The roster shows the group GUID, leader, members, online state, role masks,
subgroups, loot method and difficulty settings. The client emits `group_roster`
when the roster changes. Use `leader NAME_OR_GUID` to hand leadership to a
current member and `leave` to leave the active group. Both commands report the
result seen in the updated realm roster.

Use `uninvite NAME_OR_GUID [REASON]` to request a member's removal.
Read the resulting `group_action`. The client reports `removed` when a
member disappears from the same group's roster. If that group vanishes
or changes identity, check `group_changed` and `last_notice`. A rejection
includes `result.reason`. An explicit GUID can also identify a pending
invite. Without a confirming update the result stays `unconfirmed`.

In a matched Dungeon Finder party, `vote_started` means the initiator
has voted. Follow the [removal vote](../instances/dungeon-finder.md#vote-to-remove-a-member)
with `lfg-vote`. A repeat during the vote returns `vote_in_progress`
without sending a new request.

On an isolated realm a non-leader received `not_leader`. A leader removed
a third member by name, then used a GUID in a two-player party and saw
`group_changed` with a fresh `disbanded` notice. In Temple of the Jade
Serpent (464), five separately matched characters verified the vote path.
The initiator could not resend during the vote. After a 3–1 result, four
members remained on map 960 and the fifth returned to map 0.

The `disband` command sends the same request as `leave`. The remaining members may
still be grouped.

The `group_notice` event reports a new leader (`kind=leader_changed` and
`leader_name`), your own removal (`removed`) or group dissolution
(`disbanded`). Read `group-state` for the session's `last_notice`, even
after the roster disappears. Notices carry no group ID. Use `group` for
current membership and leadership, especially when a character belongs
to both a home party and an instance group.

In a three-player test, all three clients saw the same new leader. Only
the removed player saw `removed`. The two remaining players then saw
`disbanded` when one left, and both rosters cleared.

## Summon a party or raid member

For a warlock ritual, group with two helpers and the player you want to
summon. The warlock and both helpers should stand together, out of combat.
Use `summon-state` to find visible summon objects within 20 yards and read
their `guid`, `stage` and `distance`. Stand within 5 yards to interact.

1. The warlock runs `summon-ritual`. A `ritual_opened` result gives the
   `opening_ritual` object's GUID. Both nearby helpers run
   `summon-assist OBJECT_GUID` with that GUID. The warlock should stay
   still until the `open_portal` appears in `summon-state`.
2. A nearby member runs `summon-member PORTAL_GUID NAME_OR_GUID` with the
   `open_portal` GUID and the recipient's roster name or player GUID.
   `member_ritual_opened` gives the new `member_ritual` object's GUID.
   Keep the recipient selected and stand still until the next step finishes.
   A `rejected` result includes the realm's spell failure.
3. Another nearby member runs `summon-assist OBJECT_GUID` with the
   `member_ritual` GUID. `assist_sent` reports that the click was sent. The
   recipient's `summon_request` event confirms that the realm sent an offer.
4. The recipient runs `summon-state` to check the summoner, destination zone and
   remaining time. Run `summon-accept` to travel or `summon-accept decline`
   to refuse. Add `from=GUID` to answer only the named summoner's latest
   offer. `arrived` includes the fresh server teleport's map and position.
   `arrival_unconfirmed` means the client sent the response but did not
   observe a completed teleport before the timeout.

Add `preview=1` to check a ritual, member selection or assistance without
sending the action. `timeout=SECONDS` sets how long to wait for an opening
ritual, a member ritual or teleport arrival. The default is 15 seconds.

Four ordinary characters verified the complete ritual on an isolated 5.4.8
realm. The first offer was declined and the character stayed in place.
The second offer was accepted and the realm confirmed the landing beside
the summoner. In the cross-map test the helper completed the member ritual,
but the realm sent no offer to the distant player.

## Read or send a minimap ping

```text
minimap-ping
minimap-ping wait=10
minimap-ping here
minimap-ping 1177,-4302
```

With no argument the command reads the latest ping from a current
teammate. `wait=10` waits up to ten seconds for a new ping. The result
can be `observed`, `empty`, `timed_out`, `not_grouped` or `group_changed`.
An incoming `minimap_ping` event identifies the sender. The
`minimap_ping_result` observation also includes its age in milliseconds.

Only `here` and an explicit world `X,Y` send a ping. The realm sends it
to other group members. The sender reports `sent` without a receipt.
The packet carries no map, height or object ID. When the sender is in
view, the client records the current map and lists visible game objects
within one horizontal yard under `possible_objects`. They may be on
another floor. Verify the entry and position before approaching.

PlayerBots can ping a gathering node using its world coordinates.
See [RevealGatheringItemAction](https://github.com/oiuv/LoA-Pandaria-Playerbots/blob/oiuvbot/modules/mod_playerbots/src/strategy/actions/RevealGatheringItemAction.cpp).

On an isolated 18414 realm, one ordinary client pinged a Peacebloom
and both teammates matched the same object GUID and entry 1618. A
cross-map ping had no map or candidates. The last ping cleared on
the sender's departure. The test used three players and no bots.

## Refresh the roster and mark targets

```text
group-state refresh
icon list
icon skull Seryne
icon moon Seryne
icon clear moon
```

`group-state` reads the current observations. Add `refresh` to request
the roster and target icons together. Check `refresh` for `refreshed`,
`partial`, `unconfirmed`, `group_changed` or `not_grouped`. The
`target_icons.complete` flag indicates whether the client has ever
received a full list for this group. It can remain true on a timed-out
refresh. `icon list` asks for the current marks.

Use a party member's name or a visible target's full GUID. The leader
or a raid assistant can set or clear one mark. Numeric icons use the
protocol's zero-based order.

| 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| star | circle | diamond | triangle | moon | square | cross | skull |

Watch `group_icon_changed` for updates from any group member, including
the automatic removal of an old mark when assigning another to the same
target. A successful `group_icon_result` reports `marked` or `cleared`
after a matching change from your character. If the result is
`unconfirmed`, query the list before retrying.

On an isolated realm, a raid leader changed a member's skull to a
moon, marked a second character and cleared each mark independently.
A member on another map also read a marked Wooly Mammoth's full GUID
and confirmed its removal.

## Place a ground marker

```text
raid-marker
raid-marker blue
raid-marker green at=3345.33,5479.99,61.38
raid-marker clear green
raid-marker clear all
```

Choose `blue`, `green`, `purple`, `red` or `yellow`. By default the
marker goes at your feet. For a nearby point use world coordinates on
your current map. Placing the same color again moves that marker. In a
raid the leader and assistants can change markers. In an ordinary party
any member can do so.

`raid-marker` reads the last broadcast for your group. Before the first
broadcast it reports `unobserved`. An `observed` result with an empty
`markers` list confirms that the last broadcast contained no markers.
Check `age_ms` and each marker's map ID. Distance is in yards on your map
and `null` across maps. Watch `raid_markers_changed` for updates and
`raid_marker_result` for confirmation of a placement or removal.

On an isolated realm a raid leader placed all five colors, moved blue
three yards and removed purple. An assistant on another continent moved
green and cleared the remaining markers. Both clients saw the empty list.

## Choose your group role

```text
group-role tank
group-state
group-role none
```

The leader of an ordinary group can assign a role to an online member, including
a PlayerBot, with `group-role healer target=BOT_NAME` or a member GUID. This
changes the group's assigned role. The bot's combat strategy and spec are
configured separately. A leader's assignment does not answer a role poll for
the recipient.

Use `tank`, `healer` or `dps` for your own role in an ordinary party or raid.
`none` clears the combat role. The command preserves the leader bit, leaves
specialization and loot preferences alone, and skips managed groups. Use
`lfg-roles` during a [Dungeon Finder role check](../instances/dungeon-finder.md).

Members expose both the numeric `roles` mask and `role_names`. A
`group_role_changed` event identifies the assigner and recipient. Only a
matching roster for the same group confirms `changed`. Check `group-state`
if the command returns `unconfirmed`.

Two characters on an isolated build 18414 realm confirmed each other's tank
and healer roles. A duplicate selection sent no request. After switching to
a raid they observed a change to DPS and a cleared role, then returned to a
party and cleared the remaining role.

## Ask group members to confirm roles

Run `role-poll` in an ordinary party or raid. Each client receives
`group_role_poll`. Each player can answer with `group-role tank`,
`group-role healer`, `group-role dps` or `group-role none`. An unchanged
role still sends one answer to the new poll and returns `answered` when
the realm echoes it. Use `ready-check` separately to check readiness.

`group-state` shows the last poll's initiator and `role_poll.responses`,
a map from member GUID to the latest self-selected role mask observed
since the poll. The realm sends no end event. Subsequent selections can
update that map until a new poll or the group ends.

On the isolated 18414 realm two players verified two party polls and one
raid poll. Both saw the same answers, including repeated roles. A new
poll started empty and leaving the group cleared the previous poll.

## Convert a party or raid

The leader can run `raid` to form a raid and `raid group` to return to
a party with up to five members. Both require at least two members.
Use `group-state` to check the current leader and `group.raid`.

`group_action.requested_raid` records the target mode. The client reports
`converted` when the same group's roster confirms the change. If the
current mode already matches, it returns `unchanged` without sending a
request. The other local results are `not_grouped`, `not_leader`,
`too_few_members`, `too_many_members`, `battleground_group` and `lfg_group`.
Check `group-state` after `group_changed` or `unconfirmed`.

On the isolated 18414 realm, a leader switched a raid to a party, back to
a raid and then to a party again. Both members saw the roster and
[quest credit warning](../quest-discovery.md#quest-journal-and-rewards)
change together. They then received credit for quest 30143 as a party.
A member's conversion requests returned `not_leader`, a solo player's
returned `not_grouped`, and repeat requests returned `unchanged`.

## Assign a raid assistant

```text
raid-assistant Seryne on
group-state refresh
raid-assistant Seryne off
raid-assistant @all on
raid-assistant @all off
```

Only the leader of a player-organized raid can grant or revoke this
permission. Use a member name or GUID. Each member's `assistant` field
reflects the flag on the current roster. The `group_action` result is
`changed` after a matching roster update or `unchanged` if the requested
flag was already set. Check `group-state refresh` after an
`unconfirmed` result.

Use `@all` to toggle the raid-wide `group.everyone_is_assistant` flag.
It lets the whole raid place and clear [ground markers](#place-a-ground-marker).
Each member's individual `assistant` flag stays separate. Moving members
between subgroups and assigning target icons still require the leader
or an individual assistant on this realm.

In a three-player raid, all three clients saw the switch change while
the same player kept their personal assistant flag. An ordinary member
placed and cleared blue with `@all` enabled. After the leader turned it
off, only the individual assistant and leader retained that permission.
The assistant placed and cleared green.

On an isolated raid, the assistant could set and clear a target icon.
After the leader revoked the flag, the same character received
`not_leader_or_assistant` without sending a marking request.

## Move a raid member between subgroups

```text
group-state refresh
raid-subgroup Seryne 8
raid-subgroup Seryne 1
```

Use the displayed `subgroup_number` (1 through 8) in commands. The raw
`subgroup` value remains zero-based for scripts. The raid leader or an
assistant can move a member by name or GUID. Each subgroup holds five
members, including offline members. If the result is `subgroup_full`,
make room before moving anyone into that subgroup.

A `changed` result requires a roster update for the same raid and member.
Moving a member to their current subgroup returns `unchanged`.

## Roll a die

```text
random-roll
random-roll 6
random-roll 10 20
```

The realm rolls from 1 to 100 by default. One argument sets the upper
bound. Two specify both bounds, inclusive, from 0 to 10,000. You can
roll while solo. In a group every member receives a `random_roll`
event with the player's name, GUID, range and result.

Use `random_roll_result` to check your own request. `received` requires
your GUID and the requested bounds. Another player's roll in the same
range cannot confirm yours. Use [loot-roll](../items/loot.md) to vote on a
dropped item.

In a live test, two party members each rolled 17 in the same 10 to 20
range. Both clients reported the two distinct players and identified
their own result.

## Ready checks

The group leader or an assistant can run `ready-check`. The realm sends the
initiator and time limit. The initiator is counted as ready. Other members
answer with `ready yes` or `ready no`.

`ready-check status` and `group-state` show the estimated countdown in
`remaining_ms` and the counts of ready, not ready, pending and unanswered
members. The countdown uses the time since the realm's start packet.
`ready-check wait [timeout=SECONDS]` waits for the current check, with a
40-second default. `timed_out` means the client stopped waiting.
`awaited_check` holds the responses for the check the command waited on.

When the realm completes the check, remaining unanswered members are shown
as `no_response`. `all_ready` is available after completion. The client
emits `group_ready_check_started` and `group_ready_check_completed` when the
realm sends the corresponding packets. Use the completion event in scripts. Final responses
stay available until the next check or until the character leaves the group.

## Live check

On an isolated build 18414 realm, a leader and another ordinary
player observed the same ready check summary. A short client wait left the
check active. A later answer of `no` yielded one ready and one not ready.
After promotion to raid assistant, the second player started a check that
ended with both ready. In a third check the realm's 35-second limit expired.
Both clients reported one ready and one unanswered.

Two ordinary Horde characters tested the flow. The realm rejected an invite
for a missing character. The recipient saw the correct inviter, declined
the first invitation and accepted the second. Both clients showed the same
two online members and the original leader.

The leader handed over leadership. The new leader ran two ready checks with a 35-second time limit. Both clients observed the same completed results, first one ready
and one not ready, then both ready. Both clients returned to an empty roster
when the test party ended.
Both characters remained ungrouped after logging back in.

On an isolated 5.4.8 realm, ordinary characters joined prepared runs in Heroic
Shadowfang Keep and Mogu'shan Vaults. The client showed the warning countdown
and named the defeated bosses in both maps. Declining the dungeon warning
returned the character to the outside map and kept the character unbound.
Accepting added a permanent bind for each map, and both binds persisted after
the character logged back in.

A separate isolated test covered solo and party resets. A party leader reset
the empty Deadmines while the occupied Shadowfang Keep reported a failure.
After the party left, its remaining normal instance was reset. The server
removed the eligible binds, and the heroic lockout was still present after
a relog.

Two ordinary accounts verified solo and raid-leader changes, all four
modes, and the setting broadcast to the other member. The tested Icecrown
Citadel realm required a leader achievement for 25-player heroic entry.
The isolated test granted it to the leader, then both players entered a
25-player heroic instance through the raid portal. A member inside the raid
kept the leader's change unconfirmed. After both players left, the change to
10-player normal was confirmed and broadcast to the member.
