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

## Character titles

```text
titles
title-set 42
title-set Gladiator
title-set index=29
title-set none
```

`titles` lists the current title, known choices and recent `title_change`
notices for this character. `limit=0` hides notices. The default is ten
and the maximum is 50. Ownership comes from the character update fields.
Title notifications can arrive before the ownership fields change.

Use a title ID or an exact title name as printed by `titles`.
`python -m wowcli data lookup title 42` reads both display formats and
the bit index in `CharTitles.dbc`. On build 18414, Gladiator has ID 42
and index 29. If local data is unavailable, use `index=N` from a known
row. `title-set none` hides the current title.

`title_result` reports `changed` after the selected character field
updates. Check `request_sent` for skipped selections and `current`
when no confirmation arrives. The realm retains ownership of a hidden title.

### Verify a title through a new session

On an isolated realm an attempt to select an unearned Gladiator title
sent no request. A title granted by itself was removed at login.
`AchievementMgr` checks for achievement 2091 when it loads the character.
After the fixture awarded 2091, the player selected 42, checked the name,
hid it, selected index 29 and logged in again. The title persisted.
A subsequent removal cleared the display and produced a `lost` notice.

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
