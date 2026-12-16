# Fire and Brimstone

Destruction Warlocks can turn certain single-target spells into area spells
centered on the selected enemy. Use the normal spell ID in the command.

```text
fire-and-brimstone status
fire-and-brimstone on
fire-and-brimstone cast 17962 @target preview=1
fire-and-brimstone cast 17962 @target
fire-and-brimstone off
```

| Spell | Normal ID | Area spell ID |
| --- | --- | --- |
| Immolate | 348 | 108686 |
| Conflagrate | 17962 | 108685 |
| Incinerate | 29722 | 114654 |
| Curse of the Elements | 1490 | 104225 |
| Curse of Enfeeblement | 109466 | 109468 |

Turning the effect on requires at least one Burning Ember. Each area cast
costs one Ember. Some of those spells generate Embers when they hit. Read
`before.ember_units` and `after.ember_units` for the observed net balance.
Ten units equal one full Ember. The realm can remove the effect after a
cast when the balance falls below one Ember. Check `after.active` before
using another area spell.

The preview lists visible attackable creatures within 10 yards of the
selected enemy. Position, line of sight, and immunity can change the hits
reported by the realm. Use `cast.hits`, `cast.misses`, `damage`, and `debuffs`
for the observed result. Immolate includes the applied aura and any initial
direct damage received during the command. Use `combat-log` to read its
subsequent periodic damage.

The `off` command waits for removal of the aura. Turn off Fire and Brimstone
before using `havoc strike` with a spell in the table. Shadowburn remains
available with either effect.

## Live check

On a local build 18414 realm, ordinary Destruction Warlocks enabled and
canceled the effect and used all five area variants. Conflagrate, Immolate,
and Incinerate each recorded damage on four enemies. Immolate and Curse of
the Elements each applied four auras. Curse of Enfeeblement applied three.
With one Ember before Conflagrate, the remaining balance fell below one Ember,
the effect ended, and the next Conflagrate used its normal single-target spell.
