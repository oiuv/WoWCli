# Malefic Grasp

As an Affliction Warlock, use Malefic Grasp on a hostile target. Each
channel tick can trigger extra damage from your active Agony, Corruption,
Unstable Affliction, and Seed of Corruption on that enemy.

```text
malefic-grasp @target preview=1
malefic-grasp @target wait=6
```

Pass the selected target as `@target` or use its GUID. Preview reports
range, readiness, and the active auras the client sees from your
character in `eligible_dots`. The realm checks which effects are active
on each tick.

With `wait=SECONDS`, the result separates the direct channel ticks in
`damage_ticks` from the extra hits in `triggered_damage`. Each list comes
from combat receipts observed during the channel. Regular damage over
time continues ticking separately.

Without `wait`, the command returns at channel confirmation. Use
`cast-state` to check the channel and `cast-stop 103103` to interrupt it.

## Live check

On a local build 18414 realm, a full four-second channel produced four
direct ticks. With Agony, Corruption, and Unstable Affliction active,
the same channel produced 12 extra hits. With Seed of Corruption
alone, it produced four extra hits. The target stayed above 20% health
in all three cases.
