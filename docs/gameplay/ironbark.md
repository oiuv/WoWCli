# Ironbark

Restoration Druids can cast Ironbark on themselves or a visible party or raid
member. Preview shows the target, range, and available cooldown information
without sending a cast.

```text
ironbark @party1 preview=1
ironbark @party1
ironbark self wait=12
```

`status=applied` confirms that the realm sent a fresh Ironbark aura from your
Druid. Set `timeout=SECONDS` to change the time allowed for the cast and aura
confirmation. With `wait=SECONDS`, the command also reports the recipient's
observed direct hits and periodic ticks while the aura is active. Compare
incoming damage from the same attack outside the aura to measure its effect.

## Live check

On a local build 18414 realm, an ordinary Restoration Druid applied
Ironbark to a Shaman. The command confirmed a twelve-second aura and
recorded direct hits separately from periodic damage. The same enemy's
Shadow Word: Pain dealt 495 damage per tick before and after the aura.
Four ticks during the aura dealt 396 each, with zero absorption reported.
The observation ended with the aura and preview reported the cooldown.
