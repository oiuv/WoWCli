# Raid debuffs on an enemy

Select a living creature to inspect common PvE debuffs. You can also give
its GUID or use a saved focus. The command lists supported learned spells
for your character.

```text
raid-debuff
raid-debuff @target spell=7386 preview=1
raid-debuff @target spell=7386
raid-debuff @focus
```

Coverage includes Weakened Armor, Weakened Blows, Physical Vulnerability,
Magic Vulnerability and Mortal Wounds. Each observed aura includes its
spell ID, caster, remaining duration and raw stack count. Weakened Armor
also reports the highest observed stack count on the chosen creature,
up to three. A category remains `unknown` until its aura is observed or
a complete aura list shows it is missing.

| Category | Supported casts |
| --- | --- |
| Weakened Armor | Faerie Fire 770, Sunder Armor 7386, Expose Armor 8647, Faerie Swarm 102355 |
| Weakened Blows | Thunder Clap 6343 |
| Physical Vulnerability | Colossus Smash 86346 |
| Magic Vulnerability | Curse of the Elements 1490 |
| Mortal Wounds | Mortal Strike 12294, Widow Venom 82654 |

Use `spell=SPELL_ID` for an explicit cast. The preview checks the current
target, applicable range data, known spell replacement and cooldown.
Thunder Clap is centered on the caster. The chosen creature remains the
one inspected for the result.

A successful receipt distinguishes `applied`, `stacked` and
`refreshed` using the aura from your exact character. Existing coverage
from another caster can produce `coverage_unchanged`. An explicit miss
such as a parry returns `target_not_hit` with the
server reason in `target_miss`. The cast receipt also reports rejections. Use `auras` for the creature's full aura list.

## Live check

Ordinary characters applied all nine supported spells to outdoor creatures
on a local 5.4.8 realm. Sunder Armor stacked to three and a second Curse of
the Elements refreshed the same caster's aura. A player observing through
focus read other players' aura sources. Against an already stacked target,
Faerie Swarm reported unchanged coverage. A parried Mortal Strike left the
target without Mortal Wounds, while a later hit applied it.
