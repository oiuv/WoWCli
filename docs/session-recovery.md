# Interactive session recovery

Enable recovery for an interactive session using the usual realm and account settings.

```powershell
python -m wowcli --cmd play --interactive --char NAME --reconnect 3 --event-log playtest.jsonl
```

The attempt count applies per outage. On a lost connection the client signs
in again and loads the last active character. `session_disconnected` includes
the interrupted command ID, if any, and the last successfully dispatched
command ID. `session_reconnecting` reports the attempt and delay. When the
realm confirms character entry and current player state, the client emits
`session_reconnected` and pauses gameplay commands.

| Result | Meaning |
| --- | --- |
| `unconfirmed` | The connection failed while this command ran. Its game outcome is unknown. |
| `not_dispatched` | The command was read on the old connection or before the recovered session was resumed. |
| `dispatched` | The command ran. Use its gameplay events for realm confirmation. |

Send `resume` after `session_reconnected` and wait for
`session_resumed` before sending gameplay commands. Each retry requires a fresh
request. Use observations from the fresh world state to decide on a retry. For example, after an interrupted stack split, use
`inventory-state` to check both stacks before issuing another split. Keep
request IDs unique to distinguish a deliberate retry from the interrupted
command. Send `exit` to end the session instead of resuming. If recovery runs
out of attempts, the client reports `session_end` and exits with code 1.

## Live check

An ordinary character on an isolated build 18414 realm split two items from
a stack of six. A local TCP relay forwarded the split and dropped the
connection before the reply reached the client. WoWCli reported
`unconfirmed` for the split and `not_dispatched` for a queued split and a
command received before `resume`. After reconnecting, the realm reported
stacks of four and two. A second disconnect while idle preserved both stacks
and returned to the same character. The test finished with confirmed logout.

The same scenario passed when a plugin issued the split and attempted to
repeat it after the connection failed. Both runs retained their events in a
single JSONL file per run.
