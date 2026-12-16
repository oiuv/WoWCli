# Haunt

As an Affliction Warlock, spend a Soul Shard to deal Shadow damage
and make your periodic spells hit harder on that enemy. Select a hostile
target or pass its GUID.

```text
haunt @target preview=1
haunt @target
```

Preview shows the target's range, your observed shard balance, and any
existing Haunt from your character. One shard is 100 units.

The cast reports the projectile's combat damage and whether your debuff was
applied or refreshed. `shard_units_after_cast` is the balance from
the cast receipt when present. `shard_units_observed` is the balance the
client sees after the impact and can include a separate shard gain.

Use `auras @target mine spell=48181` to inspect the remaining duration.
You can keep using your damage-over-time spells and
[Malefic Grasp](malefic-grasp.md) while Haunt is active.

## Live check

On a local build 18414 realm, an ordinary Affliction Warlock generated
three shards with Drain Soul. Three Haunts spent one shard each.
The first applied the debuff and the next two refreshed it. With zero
shards, the next Haunt reported insufficient shards without sending a
cast to the realm.

Against the same enemy, the same noncritical Corruption tick increased
from 259 to 349 damage while Haunt was active. The client also observed
the debuff expire.
