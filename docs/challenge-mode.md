# Challenge mode

Check `difficulty status` before changing modes.
Set `difficulty challenge` before entering a supported dungeon. The group
leader selects the difficulty while the party is outside. The realm checks
the dungeon-specific entry requirements, including the Heroic achievement
for Scarlet Halls. Inside, use
`nearby 60 kind=go` to find the Challenge Orb, then use the existing gossip
commands to read and select its start option. The orb in Scarlet Halls
has entry `211674`.

```text
difficulty challenge
gossip-open 211674 go=1
gossip-choose OPTION_ID
challenge-status
challenge-records 1001
```

| Command | Result |
| --- | --- |
| `challenge-status` | Show the current phase, timer, boss and enemy objectives, medal time limits, and any settlement. |
| `challenge-records [MAP_ID]` | Ask the realm for the character's personal records. Each record shows the best time, last time, best medal and the date field sent by the server. |
| `challenge-leaders MAP_ID` | Show the realm and guild bests, including medal, time, and team members. The realm filters the guild list to the character's guild. |
| `challenge-rewards [MAP_ID]` | Preview the server's copper reward for each medal. Omit the map ID to list all reward tables. |
| `challenge-reset confirm=1` | Abandon current progress and return to a fresh challenge at the entrance. The leader must be out of combat. |

`challenge_status` can report `unobserved`, `ready`, `countdown`,
`running`, `stopped`, or `completed`. The timer advances from the last
server timer packet using the local monotonic clock. The `challenge_completion`
event supplies the authoritative elapsed time, medal, copper and reported
reward items or currencies. The `challenge_personal_best` event reports a
new best time. Each boss uses its server objective credit. The enemy-forces
counter uses the aggregate kill target from this realm's challenge scripts,
such as 50 in Scarlet Halls.

Times are in milliseconds. Extracted build 18414 data provides map names,
medal thresholds and objective descriptions. A confirmed records query can
return an empty list. An unconfirmed query timed out.

Leaderboard and reward queries distinguish an empty reply from a timeout.
The `challenge_reset` event reports `reset` after the client loads the
fresh challenge. The command may also report `not_leader`, `in_combat`,
`not_in_challenge` or `unconfirmed`.

## Live check

A level 90 character on an ordinary account entered Scarlet Halls on an
isolated 5.4.8 realm, selected the Challenge Orb option, and observed the
five-second countdown. The character killed the first enemies. A test
administrator then accelerated the remaining fights on the isolated realm.
WoWCli confirmed 50/50 enemies, credit for all three bosses, and a gold result
with the realm's money and currency reward fields. The personal best matched
the settlement and remained available after logout and login.

A three-member guild party also tested resetting a live Scarlet Halls run.
The ordinary member received `not_leader`, and the leader returned to a new
instance of the same map with cleared challenge progress. The party started
again and completed the instance with a test administrator accelerating the
remaining fights. The guild member saw both bests. An unaffiliated character
saw the realm best and an empty guild list. The four reward amounts matched
the realm's configuration, and the gold preview matched the copper in the
settlement packet.
