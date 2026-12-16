# Metamorphosis

Build Demonic Fury as a Demonology Warlock with attacks such as
[Drain Life](drain-life.md). Apply your Corruption before entering demon
form to extend it with Touch of Chaos.
[Hellfire](hellfire.md) becomes Immolation Aura and [Fel Flame](fel-flame.md)
becomes [Void Ray](void-ray.md) while this form is active.

```text
cast-confirm 172 @target
metamorphosis status
metamorphosis enter preview=1
metamorphosis enter
metamorphosis touch @target preview=1
metamorphosis touch @target
metamorphosis leave
```

Status shows your live form, Fury, and the spell replacements observed from
your action-bar aura. Enter and leave confirm the form change and the
aura updates. Demon form continuously drains Fury. You can leave before
your balance runs low.

Touch of Chaos spends 40 Fury on a hostile target. The result shows the
impact, your Fury from the cast receipt when present, and your Corruption
before and after impact. `corruption_extension_ms` measures the change in
the aura expiration time, accounting for the normal countdown. It can be
smaller than six seconds when Corruption is near its extension cap.

## Live check

On a local build 18414 realm, an ordinary Demonology Warlock confirmed
Metamorphosis and restored the normal action bar by leaving. Touch of
Chaos dealt damage, spent 40 Fury, and extended the caster's Corruption
by about six seconds. A target without Corruption took the hit without
receiving Corruption. The client also showed the remaining re-entry
cooldown before sending another cast.

The test realm kept the demon form active after Fury fell below the
automatic exit threshold. The form and replacement auras were still
present at 7 Fury. That behavior is tracked in
[FEATURES.md](../../FEATURES.md#等待服务端修复).

For the normal-form attack and its glyph variant, see [Shadow Bolt](shadow-bolt.md).
