# Intervene and Safeguard

A warrior can rush to a visible party or raid member and cover the next
eligible melee or ranged attack. If the warrior has learned the Safeguard
replacement, the same command uses it and checks for its damage reduction.

```text
intervene NAME_OR_GUID preview=1
intervene NAME_OR_GUID
intervene @party1 timeout=8
```

Run these commands in a [persistent play session](../../README.md#interactive-gameplay).
Party references such as `@party1` follow the current roster. Use a character
name or GUID in a raid. A preview checks the target, distance and cooldown
without casting.

`intervene_result` reports `protected` after the warrior is near the selected
teammate and the expected protection from that warrior has appeared. When the
server sends a charge, the result includes the charge's starting point and
destination. The `protection` list marks whether each observed aura was still
active when the command returned.

`movement_unconfirmed` and `protection_unconfirmed` identify the observation
that was missing when the timeout expired. Set the observation window with
`timeout=SECONDS`. Its default is eight seconds.

## Live check

On a local build 18414 realm, two ordinary warriors used the same command.
Intervene moved the first warrior to the priest and redirected a hostile
creature's melee swing to the warrior. The warrior with Safeguard charged
to the same teammate and applied both the intercept and damage-reduction
auras. A nearby player outside the party stayed in place.
