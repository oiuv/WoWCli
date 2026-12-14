# Groups and ready checks

[All guides](README.md#groups-instances-and-pvp) · [Dungeon and raid guides](instances/README.md) · [Live checks](#live-check)

| Goal | Start here |
| --- | --- |
| Coordinate | [Minimap ping](#read-or-send-a-minimap-ping) · [Target icons](#refresh-the-roster-and-mark-targets) · [Ground markers](#place-a-ground-marker) · [Ready check](#ready-checks) |
| Help a teammate | [Roles and party slots](#target-a-party-slot-or-role) · [Follow](#follow-a-teammate) · [Assist](#assist-a-teammate) · [Focus](#keep-a-focus) |
| Check the party | [Combat state](#check-the-group-in-combat) · [Harmful effects](#find-harmful-effects-on-teammates) · [Distant members](#check-a-distant-member) |
| Organize a raid | [Convert](#convert-a-party-or-raid) · [Roles](#choose-your-group-role) · [Assistants](#assign-a-raid-assistant) · [Subgroups](#move-a-raid-member-between-subgroups) |
| Manage an instance | [Dungeon difficulty](#dungeon-difficulty) · [Raid difficulty](#raid-difficulty) · [Exit warning](#check-an-instance-exit-warning) · [Lockouts](#instance-lockouts) · [Reset schedule](#check-the-scheduled-reset) · [Manual reset](#reset-instances) |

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
has voted. Follow the [removal vote](dungeon-finder.md#vote-to-remove-a-member)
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

Use `summon-accept` to accept a pending summon or `summon-accept decline`
to refuse it. Check `location` for your arrival after accepting.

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

## Target a party slot or role

```text
group-combat
target-state @party1
assist @tank
cast-confirm 19750 @tank
follow-member @healer range=4
```

Check `group_references` on each visible, online member. The paladin
example casts Flash of Light on the tank while keeping the tank's target
selected. Use `help @tank` to list the commands that accept
[unit references](gameplay/casting.md#use-a-unit-reference).

- `@party1` through `@party4` follow the active party roster, skipping
  yourself. Offline and distant members keep their slots. Filtering
  `group-combat` leaves the numbering intact. Roster changes can move
  members to new slots. Use a GUID or a [focus](#keep-a-focus) for
  repeat actions on the same character.
- `@tank` and `@healer` use the assignments in `group-state`, including
  your own. A role must have a single member with a single combat duty.
  When two tanks are assigned, use the intended tank's name or GUID.
  Role references also work in a raid. Numbered party slots are disabled
  there.
- Commands stop if the referenced member is offline or outside your
  view. A visible player can still be behind an obstacle. Check the cast
  result for `LINE_OF_SIGHT`.

On an isolated 18414 realm a three-player party confirmed the assist,
heal and follow examples. Selecting a second tank blocked the ambiguous
cast. In a raid the single tank reference still worked. Back in the
party, when the first teammate moved to a different map, the second
remained `@party2`.

## Check the group in combat

```text
group-combat
group-combat injured range=40
```

The first command reads the active party or raid from the local roster.
`group_combat.members` includes roles, subgroup, online state and visibility.
Visible online members also show current health, missing health, distance
in yards, combat state and selected target GUID. Use
[`group-member`](#check-a-distant-member) to request details outside your view.

The second command lists living, injured members within 40 yards, including
your own character, starting with the lowest health percentage. Distance
is measured in three dimensions. A nearby unit may still be behind an
obstacle. Use [`cast-confirm`](gameplay/casting.md#confirm-a-cast) to check
the outcome of a heal.

`recent` totals effective damage and healing in the last five seconds
from the client's retained combat log. `damage_sources` lists the GUIDs
that dealt that damage. A source might have changed targets since the
hit. Use `combat-log GUID` for individual events.

On an isolated build 18414 realm, two grouped duelists both saw 164 damage,
82 effective healing and 82 missing health on the paladin. A separate
6,559-point overheal contributed zero. The five-second totals expired
and the group view cleared on leaving the party.

## Find harmful effects on teammates

```text
group-combat harmful
group-combat range=40 dispel=disease
group-combat injured dispel=poison
```

`dispel=TYPE` implies `harmful`. Each matching member has a
`harmful_auras` list with the same spell and duration fields as
[`auras`](gameplay/auras.md). Read `group_references` and the spell ID
before acting. For example, if the only healer has Frost Fever, a paladin
can try `dispel 4987 @healer if-aura=55095` and check the
[dispel result](gameplay/auras.md#confirm-a-dispel-or-spell-steal).
The filter describes the effect. It cannot guarantee a successful cast.

Check `aura_scan` before interpreting an empty result. `examined` counts
visible online members passing the health and range filters. `unavailable`
lists roster GUIDs offline or out of view. `without_baseline` lists scanned
members whose full aura list has not arrived. `unknown_dispel_count`
counts effects whose type could not be checked when filtering by type.

On an isolated build 18414 realm, three clients saw Frost Fever on
the same paladin during a duel. A poison filter returned no match.
After Cleanse removed Frost Fever, all three disease scans were empty.

## Follow a teammate

```text
follow-member Kargan
follow-member Kargan range=4 seconds=12
```

The first command walks within four yards of a visible group member
and stops. It allows up to 30 seconds to reach the member. Add `seconds`
to track the same member throughout a time window, even if the member
starts walking after you arrive. A full player GUID also works.

Read `follow_member` for the final positions, distance and number of
walks. `arrived` confirms a one-time approach. `followed` means the
member was within range when the interval ended. The command stops on
combat, loss of visibility, a group change or a map transfer.
`no_path` reports the ground route problem. Ships, taxis and flying
require separate travel commands.

On a build 18414 test realm the follower closed a 35.11-yard gap to
3.67 yards. During a 12-second follow the other player moved another
22 yards. Both clients' final positions put them 3.76 yards apart.
Leaving the party during a second follow returned `group_changed`.

## Assist a teammate

```text
target-state Kargan
assist Kargan
target-state
target clear
```

`target-state` reads your selection without changing it. Supply a
group member's name or a visible unit's GUID to inspect its selection.
The `target_state` event includes the target's GUID, visibility, distance,
health and its own `target_guid` when observed. A hidden target can have
a known GUID without a visible unit.

`assist Kargan` selects Kargan's visible target once. Alternatively,
run `target Kargan` followed by `assist`. Use `target self` to select
your character. When a target or focus points to you, its position follows
`state` and the distance is zero whenever your position is known.
These commands leave attacks and spells to you.

`target_result` reports `selected` or `cleared` after the realm updates
your selection. Check `target-state` after `unconfirmed`. An unchanged
selection, missing teammate or missing target sends no selection request.

On an isolated build 18414 realm, two ordinary group members selected
the same NPC using both forms of `assist`. After the first member cleared
their target, the second kept the NPC selected and received `no_target`.
Both stayed out of combat.

In a live check with both target and focus set to self, `step back 4`
and a subsequent transfer to Stormwind kept both positions aligned with
`state` and both distances at zero.

A realm `break_target` or `clear_target` notice can refer to any nearby
unit. When it matches your selection, the client requests a clear and
emits `target_break` with the unit GUID and reason. Check `target-state`
for `no_target` to confirm that the realm cleared the selection. Its
`last_break` records the last matching notice on this map. An unrelated
selection and your saved focus are left alone.

In an isolated two-player test, a forced deselection spell cleared
both players' selections while preserving their focus. Boarding a
Wyrmrest Skytalon cleared the observer's selection only when it was
the rider. Selecting the observer's own character survived boarding.

## Keep a focus

Save a teammate while you select someone else. For example, a paladin
who knows Flash of Light can keep healing the same warrior while
watching the warrior's selection.

```text
target Neryth
focus @target
target self
focus
target-state @focus
cast-confirm 19750 @focus
focus clear
```

Use `focus NAME_OR_GUID` to set a visible unit directly. `focus` reads it
without changing your selection. `@focustarget` follows that unit's
current target. Check `help @focus` for compatible commands.

The client stores one GUID locally. If a new choice fails, `focus_state`
keeps the previous focus. Check for `status=set` before acting on a new
choice. When the unit leaves view, `focus` reports `not_visible` and
references cannot be used until it returns. A world transfer or a new
login clears the focus. The spell camera used by
[`nearby ... from=focus`](travel/locations.md#scout-with-a-spell) is independent.

On a build 18414 test realm, a paladin kept herself selected and healed
the warrior with `@focus`. Healing `@focustarget` first hit the paladin,
then the warrior after he changed his selection.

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

## Check a distant member

Run `group-state` to find a name or GUID, then `group-member NAME_OR_GUID`.
This requests a fresh record for one member of the current group, even on
another map. The `group_member` result reports `online`, `offline`,
`group_changed` or `unconfirmed`. An offline result omits health and position.

Online replies include health, raw power, level, status flags, area ID,
approximate signed world coordinates, phase IDs and pet details when present.
This packet has no map ID. `aura_updates` contains only reported slot changes,
with spell ID zero for removal. An empty list cannot establish that a player
has no buffs. Incremental `party_stats` events still arrive separately.

On an isolated build 18414 realm, two parties compared remote values with
their own character state. A player in Stormwind followed a teammate's
location into Elwynn Forest and Dalaran, then observed logout and login.
The other party saw the hunter's boar with the same GUID and 104981 health
as the owner's `combat-pet` result.

## Choose your group role

```text
group-role tank
group-state
group-role none
```

Use `tank`, `healer` or `dps` for your own role in an ordinary party or raid.
`none` clears the combat role. The command preserves the leader bit, leaves
specialization and loot preferences alone, and skips managed groups. Use
`lfg-roles` during a [Dungeon Finder role check](dungeon-finder.md).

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
[quest credit warning](quest-discovery.md#quest-journal-and-rewards)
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
range cannot confirm yours. Use [loot-roll](loot.md) to vote on a
dropped item.

In a live test, two party members each rolled 17 in the same 10 to 20
range. Both clients reported the two distinct players and identified
their own result.

## Ready checks

Run `ready-check` to start a check. The realm sends the initiator and time
limit. The initiator is counted as ready. Each other member can run
`ready yes` or `ready no`. Read `group-state` to see which members are ready,
which are marked not ready, and which are still pending.

When the realm completes the check, remaining unanswered members are shown
as `no_response`. The final responses stay available until the next check or
until the character leaves the group. Ready check updates also appear
as `readycheck` events.

## Dungeon difficulty

Run `dungeon-difficulty status` to inspect the current setting. The
`difficulty` alias accepts the same arguments. Include `status` for a
read-only check since the original no-argument command selects heroic.

Before entering, a solo player or party leader can run
`dungeon-difficulty normal|heroic|challenge [timeout=SECONDS]`. The
`dungeon_difficulty_result` shows the selected `difficulty_id`, `mode`
and whether a request was sent. In a party it also reports the personal
`display_difficulty_id`. A change needs confirmation in the same party's
roster. Use `group-state refresh` after an `unconfirmed` result.

`already_set`, `loading`, `not_leader` and `inside_instance` skip the
request. The realm can silently refuse a change if a teammate is still
inside a dungeon.

On an isolated realm a solo character changed from heroic to challenge
and then normal. Two party members saw heroic after the leader selected
it. With one teammate inside Shadowfang Keep, the leader's attempt to
switch back timed out and the roster retained heroic. Once both players
had left, the same switch succeeded. Both clients also confirmed a raid
leader's change to 25-player normal.

## Raid difficulty

Run `raid-difficulty` to inspect the most recently observed raid setting. Set
one of the regular raid modes with `raid-difficulty 10-normal`,
`raid-difficulty 25-normal`, `raid-difficulty 10-heroic`, or
`raid-difficulty 25-heroic`. Solo players can select their own setting. In a
group, the leader selects the setting and the realm sends it to all members.
Keep the leader outside instances and have the other members leave their
raids before changing the setting. Each raid applies its own entry
requirements to the selected mode.

The `raid_difficulty_result` reports the observed `difficulty_id` and the
requested ID when a change was asked for. `changed` means the realm confirmed
the selected mode. `already_set` means the client already observed it.
`unknown` means the client has yet to observe the setting. If the realm sends
no confirmation, the result is `unconfirmed` and includes the last observed
setting. In a group, `difficulty_id` comes from the current roster. A change
requires an update from the same group. The separate `display_difficulty_id`
is the latest personal display value and can be null.

For example, after leaving an older raid the realm may display 10-normal
(`3`) while `group-state` still reports `raid_difficulty: 0`. That group
can receive `difficulty_not_found` on entry. Outside the instance, have the
leader run `raid-difficulty 10-normal` and check for `difficulty_id: 3`
before retrying.

## Check an instance exit warning

If you leave the party inside a dungeon, check `instance-exit-warning`
before deciding whether to rejoin. The `instance_exit_warning` event
reports the map, the realm's `time_limit_ms` and a local
`estimated_remaining_ms`. The command reads the current observation.

- `active` means the realm started a countdown.
- `cleared` means the realm withdrew the warning, for example after
  rejoining the original group in the same instance.
- `elapsed` means the estimate reached zero. Check `location` for a transfer.
- `unobserved` means no warning has been seen on the current visit.

Use `instance-lock-warning` separately for saved progress.

Inside the Stockade (map 34), a member of a three-player party left
and received a 60-second warning. Rejoining the same party cleared it
without moving the character. On a second departure the member waited,
arrived on map 0 near Stormwind's prison and received a clear on that map.

## Instance lockouts

Run `instance-lockouts` to refresh the character's saved instances.
Use `instance-lockouts 1008` to show only Mogu'shan Vaults. Each
`instance_lockouts` event includes the map and difficulty IDs, names from
the extracted client data when available, and the seconds until reset at
the time of the reply.

The realm lists permanent character binds and excludes Raid Finder.
A `confirmed` response with an empty list means no returned lockouts
match the query. An `unconfirmed` response means the request timed out.

A nonzero encounter mask is decoded into `completed_encounters`. Each entry
includes the encounter bit index and, when available, the encounter ID and
name from `DungeonEncounter.dbc`. A zero mask leaves progress unknown because
the realm can return zero while the instance is unloaded.

When the realm sends a warning for joining a saved instance, WoWCli emits
`instance_lock_warning` with the map, remaining time and any reported defeated
encounters. Run `instance-lock-warning` to check the remaining time again.
The realm can bind the character automatically when the timer expires if
the character is still in the instance.

Run `instance-lock-response accept confirm=1` to accept the pending lock or
`instance-lock-response decline confirm=1` to decline it. An `accepted` result
includes the new permanent lockout read back from the realm. A `declined`
result confirms arrival on a different map. Check your lockouts and location
after an `unconfirmed` result.

## Read instance save notices

```text
instance-lockouts notices
instance-lockouts 543
instance-reset-time
```

Use `instance-lockouts notices` to read the current session without
requesting a refresh. Check these fields in `instance_save_notices`.

- `last_created` records the last `instance_save_created` event with its
  age, the map observed at receipt and the realm's single flag. The packet
  carries no instance ID. This field starts at null on each login.
- `on_transfer` starts at null. The realm sends `instance_ownership` when
  transferring, then one `instance_saved_map` per reported permanent bind.
  Check `has_saves` and `reported_map_ids`. The list can still be arriving.
  A new save during a visit leaves this earlier observation intact.
- `last_calendar_change` contains the most recent add or removal.
  Match its `instance_id` with [the calendar](calendar.md#match-a-dungeon-or-raid-save)
  or a fresh `instance-lockouts` reply.

To verify the current bind, check the instance GUID and difficulty with
`instance-lockouts MAP_ID`. Accepting a lock warning preserves the visit's
[reset schedule](#check-the-scheduled-reset).

On an isolated build 18414 realm, defeating Watchkeeper Gargolmar in heroic
Hellfire Ramparts triggered a save notice. Another player joined, accepted
the warning and confirmed the same instance GUID. Both saw map 543 on
leaving. After relogging, both still had the lockout and neither had a
creation notice in the new session.

## Check the scheduled reset

Use `instance-reset-time` inside a dungeon or raid. It reads the last
`instance_reset_time` message for this visit without requesting a reset.
The realm can send a `welcome` on entry and follow it with `hours`,
`minutes` or `soon` warnings. Each message replaces the previous estimate.

Compare `reported_seconds` with `estimated_remaining_seconds`.
`elapsed` means the estimate has reached zero. `unobserved` means no
schedule was received during this visit. For a character's own saved
progress use `instance-lockouts`. This realm writes both schedule flags
as false even when a character has a save.

An unsaved character entering heroic Shadowfang Keep on an isolated
realm received a `welcome` for map 33 and difficulty 2. The countdown
matched the realm's reset table within a few seconds. The personal
lockout list stayed empty, and leaving the dungeon cleared the schedule.

## Reset instances

Run `instance-reset confirm=1` to request the realm's reset of all eligible
instances for your character or active party. The party leader runs the command
when grouped. Leave an instance before resetting it, and have your party
members leave it as well. The realm skips permanent raid and heroic lockouts.
For a challenge-mode restart while inside the instance, use `challenge-reset`.

The `instance_reset_result` lists the realm's responses by map. Each map has
`status=reset` or a reported failure, such as `players_inside`. A single request
can reset one map and report that another is occupied. Party members can also
receive `instance_reset_notice` broadcasts. An `unconfirmed` result means the
client could not confirm an outcome for the request, including when the realm
processed it without sending any map results.

## Live check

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
