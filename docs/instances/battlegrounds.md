# Battleground and arena queues

Use `bg-queues` before accepting an invitation or leaving a queue.
Inside a match, see [PvP objectives and scores](../gameplay/pvp.md). In Arathi Basin
and Battle for Gilneas, [approach a distant point by name](battleground-objectives.md#capture-point-battlegrounds).

## Choose a battleground

```text
bg-list
bg-list Warsong
bg-info Warsong Gulch
bg-info 32
```

`bg-list` matches an ID or part of a localized name in
`dbc/BattlemasterList.dbc`. You can also run
`python -m wowcli data lookup battleground 2` offline. The table includes
arenas, rated queues and internal entries. `level_in_range` compares your
level with the table limits. The realm decides who can queue.

Use `bg-info` to request a preview without joining. If you get
`choose_battleground`, repeat the command with one of the returned IDs.
The preview needs a battleground entry with a level range. Both lookup
commands report `data_unavailable` when the table is missing. You can
still queue by numeric ID.

Check for `status=received` in `bg_info` before using these fields.

- `bracket` gives the realm's level range for this character.
- `rewards` gives the win conquest, win honor and loss honor preview.
  This realm uses the random win flag when selecting amounts. Check
  `random_win_today` and `weekend_win_today` alongside the preview.
  Use the end-of-match results and currency balances to check actual payouts.
- `client_instance_ids` lists the visible matches in that bracket. An
  empty list can still accompany a valid response. With no matching
  reply, the client returns `unconfirmed`.

On an isolated 18414 realm, a level 90 character received the same
Warsong Gulch preview by name and ID. An Arathi Basin preview showed
instance `1` while a second test character was in the match. The observer
remained outside both queues.

## Check your rating and weekly conquest

Run `pvp-record` before queuing or after a match settles. The command
requests two fresh reports for the current character. Check the
`pvp_record` event for `received` (both), `partial` (one) or
`unconfirmed` (neither). A missing section is `null`.

- `season` contains the current and previous season IDs received at login.
  It stays `null` if the realm did not send them.
- `brackets` contains `arena_2v2`, `arena_3v3`, `arena_5v5` and
  `rated_battleground`. Each has the current rating, games, wins and
  best rating for the week and season. Empty brackets can be all zero.
- `weekly_conquest` gives points earned, cap and remaining room under
  the overall cap. The arena and random battleground pool shares that
  total with the rated battleground pool. Do not add the two caps.
  `remaining_by_source` limits each pool to the smaller of its own remaining
  capacity and the shared weekly remainder. `win_reward` gives the configured
  award before any cap applies.

Use `pvp-record rules` to request two additional reports. The `rules` section
includes `option_bits` in wire order (the realm gives them no names) and
`conquest_formula` with advertised constants. In this mode `received` requires
all four replies. Use the personal caps from `weekly_conquest` to plan play.
The realm can advertise a different minimum in the formula packet.

On an isolated build 18414 realm the character entered season 15 after
season 14. Both commands reported 1,350 available from the arena or random
battleground pool and 1,650 from rated battlegrounds, with 1,650 available
overall. The advertised formula minimum was 2,000. It did not override the
character's caps.

Use `currencies 390` for your spendable balance and `pvp-status` for the
current match and its settlement.

## Inspect a player's season

```text
pvp-inspect
pvp-inspect Seryne
```

Omit the argument for your own public record. Use a nearby player's
name or a visible player's GUID to inspect them. `pvp_inspect` pairs
two replies for that GUID. `honorable_kills` reports today, yesterday
and lifetime. Each entry in `brackets` reports the current rating and
the season's games and wins. The realm includes only recorded brackets.

A received empty object `{}` means no brackets were reported. A missing
reply is `null`. The status is `received` for both replies, `partial`
for one or `unconfirmed` for neither. To see your weekly conquest and
best ratings use `pvp-record`. For honor earned this session use
[`pvp-honor`](../gameplay/pvp.md).

Four ordinary characters on the isolated realm initially received
empty brackets. Their first Blade's Edge 2v2 created a single 2v2 row.
After one side left during play, both winners reported one win in one
game and rating 96. Both opponents reported zero wins in one game
and rating 0. After reconnecting, each character inspected their partner
by name and GUID. Both reports matched the partner's own record.

## Queue for a rated battleground

Form a party, convert it with `raid`, then invite the rest of the team.
Check `group-state` and `bg-queues` before the leader runs the following
commands.

```text
bg-join rated
bg-queues refresh
```

`bg-join 100 group` requests the same 10v10 queue. The command checks
for a leader, ten online members, an ordinary group and an empty local
queue. For example, `party_size` includes the observed count and the
required count. `request_sent` in `bg_queue_result` tells you whether the
client sent anything. Wait for `queued` or `confirm`. If the result is
`unconfirmed`, refresh before retrying.

Use `queue_id` to identify the original queue. The invitation and
in-progress `battleground_id` may describe the selected map. The realm uses `rated`
for its arena rating flag, and a separate internal flag for rated
battlegrounds. Queue 100 can show `rated: false`. Use the client's
`rated_battleground` field for this check. A `null` value means the original queue
could not be identified for this slot and join time.

## Find your slot

```text
bg-join 2
bg-join 3
bg-queues refresh
```

The first example queues for Warsong Gulch and the second for Arathi
Basin. `bg-join ID group` queues as the party leader. `arena-join 0`,
`arena-join 1` and `arena-join 2` request arena brackets of 2, 3 and 5
players per side. The arena bracket number is separate from the queue
slot the realm assigns.

`bg-queues` reads the current character's last observations. `bg-queues refresh` asks the realm for a new report per occupied slot. Check
`refreshed_slots`, the age of each row in milliseconds and the result
status. A `partial` update preserves any other observed slot. With no
reply, including when the realm has no queues to report, the status is
`unconfirmed`. A `cleared` update removes a slot.

Each `bg_queue_update` reports a change or refresh. The `bg_queues`
snapshot lists up to two occupied slots.

| Status | What to check |
| --- | --- |
| `queued` | `battleground_id`, `slot`, `waited_ms`, `estimated_wait_ms` and, for arenas, `arena_size`. A zero estimate can mean the realm has no wait history. |
| `confirm` | `map_id` and the locally updated `invite_remaining_ms`. Accept before it expires. |
| `active` | `map_id`, `team` and `elapsed_ms` from the realm. Use `state` to check the character has arrived. |

A `failed` update contains `reason_id` and `reason`. The snapshot
retains this separately as `last_failure`. For example, a rejected third
queue can mention slot 0 even while that slot is still valid.

## Accept or leave

```text
bg-queues
bg-queue-leave 0
bg-accept 1
pvp-status
bg-leave
```

Use the actual slot numbers returned for the character. If both slots
qualify and you omit the number, `bg_queue_result` returns `choose_slot`
and sends no request. `bg-queue-leave` drops a queued or invited slot.
Use `bg-leave` to leave a running match. In Wintergrasp or Tol Barad,
use [`battlefield-leave`](../gameplay/outdoor-pvp.md#leave-an-outdoor-battlefield).

An accepted invitation reports `entered` on the realm's active status.
Leaving a queue reports `left` when its slot clears. If the response is
`unconfirmed`, refresh the list before trying again.

## Return to a match

When the realm restores a character to a battleground, login keeps the
character there. Check `state`, `pvp-status` and `bg-queues refresh` before
choosing an action. Use `bg-leave` to return to the previous map.

The realm can remove pending queue entries during logout. Even in a
restored match, the original `queue_id` and `rated_battleground` may be
unknown. Check the active slot and map instead of inferring a new queue
from these fields.

## Live checks

Four ordinary characters joined Arathi Basin on a reduced-size test
realm. One logged out and started a fresh client. The realm restored
map 529 with an active slot, the Alliance team and current objectives.
All four left with `bg-leave` and returned to their original maps.

In a ten-player raid, leaving queue 100 cleared the queue for all ten
characters. When two full teams joined, all twenty received and accepted
Arathi Basin invitations. Each retained `queue_id: 100` and
`rated_battleground: true` as `battleground_id` changed to 3 on map 529.
Both teams used normal movement and banner interactions. The final
score was 1,600 to 10. All 20 records gained one game. Winners earned
400 conquest each and the losers received 1 each in this match.
The two players with 180 earlier arena points had 580 total. Everyone
left the instance and all 20 queue lists were empty.

Four ordinary level 90 characters completed a rated 2v2 in Ruins of
Lordaeron. Each started with zero games. Both winners reached rating
96 and earned 180 conquest each, leaving 1,470 of 1,650. Both opponents
recorded one game and no win. The other brackets stayed at zero.
All four records and balances matched after logging back in.

On an isolated 18414 realm, requesting a third battleground returned
`too_many_queues` and both previous queues remained. Leaving slot 1
kept slot 0. In single-player test mode, a Horde character entered
Warsong Gulch on map 489. An Alliance character entered Arathi Basin
on map 529 from slot 1, kept the Strand of the Ancients queue in
slot 0, left the match and then dropped the remaining queue.

Two ordinary party members received `arena_party_size` for a 3v3
request, both saw `arena_size: 2` after queuing for 2v2 and both saw
the queue clear when the leader left it.
