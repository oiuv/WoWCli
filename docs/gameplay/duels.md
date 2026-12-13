# Player duels

Use `nearby 30 kind=player` to find a sparring partner. Agree on the
duel first. Choose an area where the realm permits dueling.

| Stage | Challenger | Opponent |
| --- | --- | --- |
| Invite | `duel NAME_OR_GUID` | `duel-state` |
| Before acceptance | `duel-cancel` to withdraw | `duel-accept` or `duel-accept decline` |
| After acceptance | `duel-state` | `duel-state` |
| While active | `duel-forfeit` to surrender | `duel-forfeit` to surrender |

## Read the result

`duel_result` reports whether a request was sent and what the realm
confirmed. A successful invitation shows `requested` for the sender.
A rejection can include a spell failure such as `no_dueling`. Check
`duel-state` before retrying an `unconfirmed` request.

`duel_update` reports incoming duel packets. Use `duel-state` to read
the latest `duel_state` with the opponent and flag GUIDs.

- `outgoing` and `incoming` identify the two sides of a pending invitation.
- `countdown` includes estimated milliseconds remaining. Wait for
  `active`, confirmed by the character's duel team and matching flag.
- When `out_of_bounds` is true, move back toward the flag.
- `idle` includes `last_result`. A declined or canceled request reports
  `interrupted`. A finished duel reports `completed` until a matching
  winner announcement establishes `won` or `lost`. The realm uses the
  same flag for leaving the area and surrendering.

### Stop attacking when the duel ends

A finished duel includes `last_result.stop_requests`. If your character
is still swinging at the opponent, WoWCli sends a melee stop. If the
latest automatic shot was released at that opponent during this duel,
it also requests a stop for Auto Shot or wand fire. Each request is
listed as `melee` or `auto_repeat`. An empty list means neither was sent.

Check [melee and ranged state](../combat-state.md#stop-ranged-auto-attacks)
and the combat log for subsequent events. A stop request cannot recall
a projectile in flight. The winner announcement alone never stops attacks.

## Live check

On an isolated build 18414 realm, the Valley of Trials rejected the
request with code 82. In Durotar two characters declined, withdrew and
accepted challenges. Both saw the countdown and distinct team numbers.
One walked beyond the flag boundary and back, receiving both notices.
Surrender produced matching winner and loser names for both players.
A third character nearby kept an empty result.

On a local realm, surrender left the winner swinging for ten seconds
without a server stop. With the client safeguard, the attacker received
a stop for the correct opponent. In a separate duel, the hunter saw
`stop_requested` and the opponent saw `cancelled`. Both pairs left combat
without further observed health loss. Decisive melee and ranged wins
already stopped both players and produced empty `stop_requests` lists.
