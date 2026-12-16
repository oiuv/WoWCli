# Soul Fire

Use Soul Fire on a hostile target. The command follows your spell bar into
[Metamorphosis](metamorphosis.md) and selects its Demonic Fury variant.

```text
soul-fire @target preview=1
soul-fire @target
```

Preview shows the effective spell, estimated resource cost, any current
Molten Core aura, and whether the target is below 25% health. The cast
reports direct combat damage, including whether it was a critical hit.
The `cast_time_ms` field in a cast receipt comes from the realm's
cast start when available.

The result shows active Molten Core stacks before and after the cast.
This is a net change. Demonology's Decimate can trigger against an enemy
below 25% health and replace a stack during the same cast. Fury gained
during the observation window is reported alongside the final balance.

## Live check

On a local build 18414 realm, a Demonology Warlock's ordinary Soul Fire
critically hit and generated 30 Fury. Molten Core reduced the observed
cast time from four to two seconds and halved the estimated mana cost.
The client confirmed a consumed stack above 25% health and a replacement
stack below that threshold.

In Metamorphosis, the cost estimate was 160 Fury at four seconds
and 80 Fury at two seconds with Molten Core. The realm confirmed both
casts. With only 65 Fury left and no proc, WoWCli reported insufficient
power before sending the next cast. The final balance also reflects
Fury drained by the form during the cast.
