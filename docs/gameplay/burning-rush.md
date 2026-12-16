# Burning Rush

Learn Burning Rush in the Warlock talent tree. It increases movement
speed by 50% and drains 4% of maximum health per second while active.
Its movement effect keeps slows from reducing running speed below
normal. The realm removes the aura at its next tick when health is at
or below 4%.

```text
burning-rush on preview=1
burning-rush on
burning-rush status wait=3
burning-rush off
```

`on` confirms the active aura. `off` removes it and confirms that it
cleared. Repeating either command with the requested state already in
effect sends no request. Health and running speed are readings from
the current character.

`on wait=SECONDS` or `status wait=SECONDS` records health changes until
the observation window ends or the aura clears. Those readings can
also include regeneration or damage from other abilities. An
observation window ending leaves the current ability state in effect.

## Live check

On a local build 18414 realm, an ordinary Warlock's running speed
changed from 7 to 10.5 yards per second. A four-yard movement used
the increased speed and canceling the aura restored the original
speed. The client saw damage ticks equal to 4% of maximum health
before rounding. A separate low-health Warlock reached about 3%
health, and the realm removed the aura and restored running speed.
