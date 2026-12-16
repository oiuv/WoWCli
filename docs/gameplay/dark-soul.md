# Dark Soul

Activate the Dark Soul buff for your Warlock's current specialization.

```text
dark-soul preview=1
dark-soul
```

| Specialization | Spell | Effect |
| --- | --- | --- |
| Affliction | Misery (113860) | Spell haste |
| Demonology | Knowledge (113861) | Master Demonologist |
| Destruction | Instability (113858) | Critical strike |

Preview reports your current buff and recovery without casting. After
casting, WoWCli confirms the buff using your aura data and reports its
remaining duration when the realm sends it.

If Archimonde's Darkness is active, the result also reports the two-charge
pool, including available charges, the time to the next charge, and the
source of the count. There is a cooldown between activations even when a
charge remains. Without the talent, use Dark Soul on its own cooldown.

## Live check

On a local build 18414 realm, ordinary Warlocks in all three
specializations received their 20-second buff. Without Archimonde's
Darkness, WoWCli estimated a 120-second cooldown from the cast.
With the talent, the preview showed a separate 20-second cooldown
between activations and a 120-second recharge for the first charge.

A Destruction Warlock successfully activated the buff twice after
waiting out the shorter cooldown. After both charges were spent and
the shorter cooldown elapsed again, the realm rejected a third
activation.
