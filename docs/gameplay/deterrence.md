# Hunter Deterrence

```text
deterrence preview=1
deterrence wait=5
deterrence status
```

Preview shows the learned spell, available charges, next recharge, and
whether Glyph of Deterrence is equipped. The expected damage reduction
from the spell data is 30%, or 50% with the glyph. The `charges`
and `charges_after` records identify the realm snapshot or client
estimate used for the charge count.

`applied` confirms the aura and its reported damage reduction. Add `wait=SECONDS` to report incoming
spells deflected, melee attacks avoided, and damage still taken while the
aura is observed. The observation ends when the aura ends. A melee miss or
dodge in the interval describes the result of the swing. For early removal,
use `aura-cancel` with the aura's spell ID from `deterrence status`.
