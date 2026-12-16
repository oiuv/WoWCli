# Hand of Gul'dan and Chaos Wave

A Demonology Warlock uses the same command for Hand of Gul'dan and its
Chaos Wave replacement in [Metamorphosis](metamorphosis.md). Both versions
spend from the same pool of two charges, with a 15-second recharge per
charge.

```text
hand-of-guldan status
hand-of-guldan @target preview=1
hand-of-guldan @target
```

Preview shows the selected ability, remaining charges, estimated range,
and visible enemies near the impact point. The cast reports actual direct
hits and the caster's observed debuffs on those targets. Hand of Gul'dan
applies Shadowflame. Chaos Wave spends 80 Demonic Fury and can report
its slow and Molten Core when the corresponding auras arrive.

With Glyph of Hand of Gul'dan, using a target aims at its current position.
Use `hand-of-guldan at=X,Y,Z` to pick a precise point. Ground coordinates require
the glyph's ground-targeted spell.

## Live check

On a local build 18414 realm, an ordinary Demonology Warlock spent one
charge on Hand of Gul'dan and one on Chaos Wave. The available count
returned to one after the first charge recharged. Chaos Wave used
80 Fury and applied its slow and Molten Core.

With the glyph applied, hits were confirmed both at a chosen world point
and at the position of a selected target. Two successive Hand casts
stacked Shadowflame to two on enemies hit by both.
