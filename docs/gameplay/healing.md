# Direct healing

Use `group-combat injured` to find injured party or raid members and
`heals` to see your learned direct single-target heals, including names,
base cast times and friendly ranges. Choose a spell from that list.

```text
heals
heal SPELL_ID @party1 preview=1
heal SPELL_ID NAME_OR_GUID
heal SPELL_ID self timeout=8
```

Run these commands in a [persistent play session](../../README.md#interactive-gameplay).
A preview reports the target's observed health, missing health, range
and cooldown without casting. Use a character name or GUID in a raid.
An explicit heal can be cast on a full-health ally.

`heal_result` confirms the direct healing log for the spell, healer and
target of that cast. Check `heal.effective_amount` for health restored,
`heal.overheal` for healing beyond the target's missing health, and
`heal.absorbed` for healing absorbed by effects. A heal can be confirmed
with zero effective recovery. Periodic ticks from spells such as Regrowth
are still available through [combat logs](../combat-state.md). The
confirmation matches the initial direct heal.

`heal_unconfirmed` means the cast hit but no matching direct healing
log arrived. Rejections and misses retain the cast reply. The default
cast and confirmation window is eight seconds.

## Live check

On a local 18414 realm, a priest's Flash Heal at full health produced zero
effective healing and 14,080 overhealing. During a creature fight, the
paladin's Flash of Light and Lay on Hands, the priest's Flash Heal, and
the druid's Regrowth restored health to the tank. The tank's separate combat
log agreed with the healer's results. Regrowth's later periodic healing was
recorded separately.
