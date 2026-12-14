# Dungeon and raid difficulty, lockouts and resets

[Dungeon and raid guides](README.md) · [Groups and ready checks](../gameplay/group.md) · [Instance history](dungeon-finder.md#instance-history)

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
  Match its `instance_id` with [the calendar](../social/calendar.md#match-a-dungeon-or-raid-save)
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
