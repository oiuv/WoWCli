# Achievements

WoWCli reads the completed achievement list and both sets of progress
counters when a character signs in. The journal combines subsequent
updates with the initial state.

| Command | Effect |
| --- | --- |
| `achievements [ID_OR_NAME]` | List the visible completed achievements. Filter by exact ID or part of the name. |
| `achievement-info ACHIEVEMENT_ID` | Read the achievement definition, reported completion, and tracked criteria with their required counts. |
| `achievement-progress [CRITERION_ID]` | Read the character and account counter lists. An ID narrows both lists to the corresponding criterion. |

The extracted `Achievement.dbc` adds titles, descriptions, and points.
`CriteriaTree.dbc` links a definition to its criteria and requirements.
Run `python -m wowcli data lookup achievement 1157` to read a definition
offline. Rows with counters are observations from the realm. The realm
determines when an achievement is earned. The completion and update
times are the realm's local calendar times.

The `achievement_criterion` event identifies the updated scope and
criterion. The `achievement_earned` event records a new achievement
reported for the current character. The query output includes whether
the character and account snapshots have arrived.

## Build 18414 protocol

The initial data arrives in `SMSG_ALL_ACHIEVEMENT_DATA` and
`SMSG_ACCOUNT_CRITERIA_UPDATE_ALL`. Subsequent counter changes use
`SMSG_CRITERIA_UPDATE` and `SMSG_ACCOUNT_CRITERIA_UPDATE`. The
current-character journal applies `SMSG_ACHIEVEMENT_EARNED` to its
own character and applies the realm's achievement and criteria deletions.

## Live check

On the build 18414 test realm, signing in restored the Level 20
achievement and returned both character and account criteria snapshots.
A normal duel win sent an update for criterion 3629 at 1/1 and the
Duel-icious achievement notification. A nearby character kept its own
journal state. Signing in again restored the winner's achievement and
criterion at 1/1.
