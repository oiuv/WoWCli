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
| `error` | Invalid input or a gameplay step stopped. Read the result before choosing the next command. |

Send `resume` after `session_reconnected` and wait for
`session_resumed` before sending gameplay commands. Each retry requires a fresh
request. Use observations from the fresh world state to decide on a retry. For example, after an interrupted stack split, use
`inventory-state` to check both stacks before issuing another split. Keep
request IDs unique to distinguish a deliberate retry from the interrupted
command. Send `exit` to end the session instead of resuming. If recovery runs
out of attempts, the client reports `session_end` and exits with code 1.

## Gameplay stops

A step that logs `STUCK` exits a batch script with code 3. In interactive mode
the same step returns `command_result` and leaves the session open. For example,
if a quest counter stays at zero, the result for request `q1` can look like this
(coordinates rounded here).

```json
{"id":"q1","status":"error","error":"3","exit_code":3,"verb":"wait-quest","reason":"objective-timeout","map":0,"position":[-8834.38,-139.26,81.66],"quest":26391}
```

Use `quest_objective_wait` for the last count on a timeout. For
`objective-not_in_log`, check `quest-journal` before retrying. A step such as
`wait-map` can report a location with `quest: null`. Argument errors have an
`error` message and can omit all of the stop fields. Send the next command
directly. Only a reconnected session needs `resume`.

## Realm notices

Check `server-notices` before starting a long action. The `server_notices`
snapshot includes the latest login message in `motd`, any outstanding restart
or shutdown notice in `maintenance`, and the last 10 notices. Use
`server-notices limit=0` for the summary or `limit=50` for the full buffer.

Each `server_notice` event has a sequence number, kind and the realm's text
when provided. Kinds include `motd`, `notification`, `announcement`,
`shutdown`, `restart`, `shutdown_cancelled` and `restart_cancelled`.
The original `lines` are available for a multi-line login message.

`announced_seconds` comes from a recognized realm countdown.
`maintenance.estimated_seconds` subtracts elapsed time on the client.
An unfamiliar time format leaves both values null and preserves the text.
A matching cancellation clears the maintenance notice. A zero estimate alone
cannot confirm a shutdown. History follows the world connection across
character switches and starts over on reconnect. The client never requests
a restart or automatically quits in response to a notice.

## Exit and relog

Send `exit` or close stdin to end the process. Read the final
`session_logout` event after the command result.

| Status | Confirmed | Interactive exit |
| --- | --- | --- |
| `complete` | true | 0 if the session itself succeeded |
| `refused` | false | 1 with `reason_code` and `reason` in the event |
| `unconfirmed` | false | 1 after a timeout or a lost connection |

The realm can keep the character online after an unconfirmed exit.
Reason 1 means combat, 2 means a duel or freeze, and 3 means falling.

Use `relog` to return to the same character with a fresh connection.
`relog_result` reports `logged_in` with the character GUID and map ID on
success. If the realm declines logout, the interactive command reports
`logout_refused` and leaves the connection open. Read the nested `logout`
reason, resolve it and retry. For `logout_unconfirmed`, check the connection
and character state first. A scripted relog stops with code 3 on either
logout failure. After a confirmed logout, `login_failed` reports a failed
return to the same character. Check [login restrictions](client/characters.md#choose-a-login-character)
on the latest roster before retrying.

## Live check

On an isolated build 18414 realm, a character received a login greeting,
an on-screen notification and a server announcement. The fixture scheduled
and cancelled a restart, then repeated the check for a shutdown. Both
warnings reported 86,465 seconds. Each cancellation cleared the countdown
while the connection stayed open.

On an isolated build 18414 realm, a duel request in Durotar prevented
logout with reason 2. The challenger could still inspect character state
and relog after the opponent declined. Exiting during a second invitation
returned 1 for the challenger. The opponent then declined and exited
with a confirmed logout and code 0.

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
