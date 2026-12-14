# Wait for state or events

Use `wait-for` to coordinate game actions. It checks the current map and
party size immediately. Event conditions apply only to new arrivals.

```text
wait-for group members=2 timeout=30 required=1
wait-for map=0 timeout=15
wait-for evt=readycheck,readycheck_done timeout=10
wait-for map=1 evt=quest_credit timeout=20
```

## Choose conditions

| Option | When it matches |
| --- | --- |
| `members=N` | The group roster has at least N members, including the leader. Use 1 to 40. |
| `map=ID` | The current map has this ID. Map 0 is valid. |
| `evt=KIND[,KIND...]` | At least one of the listed events has arrived since the wait began. |

Combine conditions to require all of them. If an event arrives first, the
command remembers that match while checking the current map and roster.
For example, the last command above can see quest credit before a map
change. Use two waits in sequence if the order matters.

Copy an event name from the third word in an `EVT` line or the `event`
field in the JSONL log. The name is case sensitive. Script names such as
`readycheck_done` and `bg_need_confirmation` are also supported.
A second wait starts fresh. For an event that may have arrived already,
query the current state with [group-state](../gameplay/group.md),
[quest-journal](../quest-discovery.md) or [pvp-status](../gameplay/pvp.md).

## Read the result

Read `wait_result.status` to distinguish `matched` from `timeout`. The
result gives the requested conditions in `expected`, the last map and
roster count in `map` and `members`, and the first matching event name in
`event` when available. An event can match while a different condition
still times out. `elapsed_ms` measures the wait inside the client.

The default timeout is 30 seconds. A fractional value limits the final
poll to the time remaining. Use `timeout=0` for an immediate state check.
By default the script continues after a timeout. With `required=1`, a
timeout emits the result and stops the step with `STUCK`. In an
[interactive session](session-recovery.md) you can inspect the result
and issue another command.

In a two-player party on map 1, a wait for either `readycheck` or
`random_roll` matched a teammate's roll. Repeating the wait without
another roll timed out. Separate waits caught the start and end of the
ready check. A 50 ms timeout on the wrong map reported 58 ms inside the
client and stopped the required step.

For one quest counter, use [wait-quest](../gameplay/quest-progress.md#wait-for-one-objective).
For boarding or leaving, use [vehicle-wait](../travel/vehicles.md).
