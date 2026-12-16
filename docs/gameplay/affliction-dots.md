# Affliction damage over time

Use `affliction-dots` to maintain the Agony, Corruption and Unstable
Affliction your Warlock applies to an enemy.

```text
affliction-dots @target preview=1
affliction-dots @target
affliction-dots status @target
affliction-dots status @target wait=4
affliction-dots @target dot=agony refresh=6
```

The default refresh window is three seconds. The command casts learned
spells whose effect is missing or inside the window. Use `refresh=0` to
apply only missing effects. Each cast waits for the global cooldown and
reports whether the realm confirmed application or refresh. `timeout`
limits the whole sequence. If an action fails after earlier casts,
`partial` preserves those completed steps and the failure receipt.

Preview shows the planned action per spell without sending a cast.
`status` shows your observed effects, their remaining durations and
Agony's current stacks. With `wait=SECONDS`, it also reports periodic
damage received during that window. When `aura_baseline_received` is
false, the realm has yet to provide a full aura list for that enemy.

## Live check

On a local build 18414 realm, an ordinary Affliction Warlock used one
command to apply all three effects. A second call with `refresh=0`
left all three active and sent no cast. The command then recorded
periodic damage from each effect.

A single-spell refresh extended Agony with six stacks intact. The
Warlock also used the same command to apply Corruption by itself to
a second enemy.
