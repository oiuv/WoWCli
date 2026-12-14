# Character sheet and spellbook

[Combat state](../combat-state.md) · [Talents and specializations](talents.md) · [Cast a spell](casting.md#confirm-a-cast)

## Character sheet

Run `character-stats` to read the active character's current attributes,
armor, resistances, weapon damage, and combat ratings. WoWCli reads the
realm's player update fields. Run the command again after changing equipment
or gaining an aura to see the updated values.

- `attributes` and `attribute_modifiers` show the five primary attributes
  and the separate modifier fields.
- `defense` includes armor, each magic resistance, and percentages for block,
  dodge, and parry.
- `attack_power` uses the realm's value and multiplier. Weapon swing times
  are in milliseconds. The weapon rows include damage ranges and crit chances.
  Use `inventory-state` to see which weapons and shield are equipped.
- `spells` shows the cast time multiplier, healing bonus, and per-school
  damage bonuses and crit chances. Combat ratings are raw rating points.
- `inebriation` separates the current percentage from `aura_modifier`,
  the signed amount from effects that simulate inebriation. The realm
  classifies 0 as `sober`, 1–49 as `tipsy`, 50–89 as `drunk` and
  90–100 as `smashed`. A change of band emits `inebriation_changed`.
  Its `item_id` is null when no source item was reported. `last_change`
  retains your last such notice, even when the percentage later moves
  within the same band.

In a local session, item 2594 raised the reported percentage by 20
per use. The character crossed three bands and a nearby player
remained sober. Aura 65607 alone reported a modifier of 60 and
an actual percentage of zero.

Run `played-time` for a fresh pair of realm counters. The `played_time`
event reports the active character, GUID, current level, total time
played in seconds (`total_seconds`) and time played at that level
(`level_seconds`). Both counters advanced while online and continued
from the saved values after two characters reconnected to a local
build 18414 realm.

## Character posture

Run `posture` to read the character's current pose, also included in `state`.
Use `sit`, `stand`, `kneel`, or `sleep` to change it. The result is
`confirmed` when the realm acknowledges the pose and `already_set` if
the character was already in it. The realm reports posture updates in
`posture_observed`.

Walking sends a stand request before moving a seated, kneeling, or sleeping
character. Use `emote NAME` to send a text emote to nearby units and players.

## Server time and the daily quest reset

Run `server-time` to ask the realm when daily quests reset. The
`server_time` event gives the current time and next reset as Unix seconds
(`server_time_unix`, `daily_reset_unix`) and UTC timestamps
(`server_time_utc`, `daily_reset_utc`). Use `daily_reset_in_seconds`
for a countdown independent of the client clock. If the realm sends an
out-of-range countdown, the reset fields are null. Query again after the
reset. Raid lockouts and the character's played time have separate clocks.

When available, `login_clock` preserves the realm's two local timestamps
at login, its game minutes per second and both advertised timezone labels.
These timestamps have minute precision and stay fixed until the next login.
For a current local clock and its measured UTC offset, use
[`calendar-list`](../social/calendar.md). The realm can advertise a fixed timezone
label independent of its actual calendar clock.

On a local 18414 realm, consecutive queries two seconds apart reduced the
countdown by two seconds. The reset timestamp stayed the same after login.
A separate login and relog both advertised `Etc/UTC` but reported 20:10
local at 12:10 UTC. The calendar independently measured +480 minutes.

## Experience and level gains

Run `experience` to see the level cap, current XP, next threshold, XP
remaining, rested pool, and whether the character is resting or has XP
gains disabled. At the level cap, `remaining` is null. `state` keeps its
compact pair of current and next-level values.

```text
experience limit=0
kill 49871 count=1
experience limit=3
```

The default report includes the last 10 notifications in chronological
order. Set `limit` from 0 to 50. Only `xp_gain.amount` increases
`session_xp`. This total continues when older entries leave the list
and starts over on login or a character switch.

- `xp_gain` includes the total award. Kill awards include the victim GUID,
  base XP and bonus XP. Other sources omit the breakdown on the wire and
  those fields are null in the event.
- `area_discovered` carries the area ID and the exploration notice's
  `reported_xp`. The same award may already appear in `xp_gain`.
- `level_up` carries the new level and changes to base health, mana and
  the five primary attributes. Read `character-stats` for current values
  with gear and modifiers.

On an isolated build 18414 realm, eight 50 XP kills in Northshire raised
a paladin from level 1 to 2. The realm reported +31 base health and +1
to each primary attribute. The next threshold was 900 XP. A level 90
character reported no remaining XP.
Walking into Goldshire (area 87) generated an XP award of 45 and a
discovery notice for 45. The running total went from 400 to 445. After
relogin the level bar still read 45 of 900 and the session total was 0.
Selecting both options at the experience eliminator toggled
`xp_disabled` on and back off. Each change cost 10 gold on this realm.

## Spellbook and action bar

For shaman summons, see [inspect and recall individual totems](totems.md).

Run `spellbook [NAME_OR_ID]` to list learned spells or search by name or ID.
Names and passive flags come from the extracted `Spell.dbc` and
`SpellMisc.dbc`. Each spell lists its slots in the latest observed action bar.

When a trainer unlocks a higher rank, `spellbook_changed` reports the
activated rank under `learned` and the previous one under `removed`.
The spell ID offered by the trainer can differ from both. On a downgrade
the lower rank becomes active again. The extra `rank_pairs` field keeps
the IDs in wire order. If the current spellbook cannot distinguish the
active side, the pair is reported without guessing a change. Use a new
login to refresh that spellbook. A rank change does not by itself confirm
a saved action button edit.

On a local realm, two players bought First Aid offer 3280 from trainer
2329. Both spellbooks immediately replaced 3273 with 3274 and still
showed only 3274 after relogging. Removing the higher rank in the test
fixture activated 3273 again.

- `action-bar [SLOT]` shows the occupied player buttons, or one slot from 1
  through 132. It reports the action kind, ID, and local name when available.
- `action-set SLOT SPELL_ID` assigns a learned spell. `action-clear SLOT`
  removes the assignment. Both commands report `sent` and show the request
  under `pending` until a new action bar snapshot arrives. A fresh login
  fetches the saved action bar.
- `action-cast SLOT [GUID] [timeout=SECONDS]` casts the spell in an observed
  player slot and returns the usual `cast_result`.
