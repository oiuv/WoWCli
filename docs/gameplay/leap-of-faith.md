# Leap of Faith

A priest who knows Leap of Faith can pull a visible party or raid member
close. Use it in a [persistent play session](../../README.md#interactive-gameplay).

```text
leap-of-faith NAME_OR_GUID preview=1
leap-of-faith NAME_OR_GUID
leap-of-faith @party1 timeout=8
```

Use a character name or GUID in a raid. Party slots such as `@party1` refer
to the current party roster. A preview checks the target, distance and cooldown
without casting. A cooldown derived from client data appears as estimated.

`leap_of_faith_result` reports `landed` after the server sends a new jump for
the chosen teammate and the observed position reaches its endpoint near you.
The result includes the teammate's starting position and the landing position.
`movement_unconfirmed` means the spell hit but the expected landing
was not observed in time. Use `timeout=SECONDS` to change the observation
window from the default of eight seconds.

## Live check

On a local 5.4.8 build 18414 realm, an ordinary priest pulled a teammate
from 18 yards away. The priest and recipient sessions agreed on the landing
position. A nearby player outside the group stayed in place, and the next
preview reported the estimated spell cooldown.
