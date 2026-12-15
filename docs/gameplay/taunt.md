# Tank taunts

Use the learned single-target taunt for your class against a selected
creature. The command supports warrior Taunt, paladin Reckoning, death knight
Dark Command, druid Growl in Bear Form, and monk Provoke.

```text
taunt
taunt @focus preview=1
taunt TARGET_GUID timeout=5
```

Run these commands inside a [persistent play session](../../README.md#interactive-gameplay).
Omit the target to use your current selection. The preview reports range,
form and cooldown checks available to the client. The server resolves
line of sight and creature immunities when you cast.

The `taunt_result` event reports `switched` after the selected creature
changes its observed attack target from another unit to your character.
`engaged` means there was no observed previous target.
`already_targeting_you` skips the cast if the creature already targets you.
When the cast hits but the creature's target does not switch within the
observation window, the result is `victim_unconfirmed`. One confirmed
switch describes the creature's immediate target. Watch
`threat TARGET_GUID` for subsequent changes in the fight.

The default cast and confirmation window is five seconds. Warriors can use
[Vigilance](vigilance.md) to cast Taunt repeatedly while their Vigilance
aura is active.

## Live check

A priest in a six-player raid pulled a creature on a local build 18414
realm. A warrior, paladin, death knight, druid in Bear Form and monk used
`taunt` in turn. The creature switched to each caster, as confirmed from
both the taunting character and the priest's separate session. A repeat
request while a creature already targeted the caster was skipped.
