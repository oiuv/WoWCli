# Battleground and arena queues

Use `bg-queues` before accepting an invitation or leaving a queue.
Inside a match, see [PvP objectives and scores](../pvp.md).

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
Use `bg-leave` to leave a running match.

An accepted invitation reports `entered` on the realm's active status.
Leaving a queue reports `left` when its slot clears. If the response is
`unconfirmed`, refresh the list before trying again.

## Live checks

On an isolated 18414 realm, requesting a third battleground returned
`too_many_queues` and both previous queues remained. Leaving slot 1
kept slot 0. In single-player test mode, a Horde character entered
Warsong Gulch on map 489. An Alliance character entered Arathi Basin
on map 529 from slot 1, kept the Strand of the Ancients queue in
slot 0, left the match and then dropped the remaining queue.

Two ordinary party members received `arena_party_size` for a 3v3
request, both saw `arena_size: 2` after queuing for 2v2 and both saw
the queue clear when the leader left it.
