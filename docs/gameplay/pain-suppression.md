# Pain Suppression

Discipline Priests can cast Pain Suppression on themselves or a visible party
or raid member. Preview checks whether the target is in range and reports any
known cooldown without sending a cast.

```text
pain-suppression @party1 preview=1
pain-suppression @party1
pain-suppression self wait=10
```

`status=applied` confirms that the realm sent a fresh aura from your Priest.
Set `timeout=SECONDS` to change how long the command waits for the cast and
aura to be confirmed.

Use `wait=SECONDS` to observe incoming damage on the recipient while the aura
is active. `damage_observation.direct` lists direct hits and
`damage_observation.periodic` lists periodic ticks. The entries show the
amounts sent by the realm. Compare the same attack on the same recipient
before, during, and after the aura to measure its effect. `no_damage_observed`
means no matching event arrived during the observation window. `end_reason`
reports when the window elapsed, the aura ended, or the target left view.

## Live check

On a local build 18414 realm, an ordinary Discipline Priest applied Pain
Suppression to a Shaman while the same enemy used Fireball and Shadow Word:
Pain. The command confirmed the eight-second aura and reported direct hits
and periodic ticks separately. Shadow Word: Pain dealt 495 damage per tick
before and after the aura and 297 per tick while it was active, with zero
absorption reported. The observation ended with the aura and a subsequent
preview reported the remaining cooldown.
