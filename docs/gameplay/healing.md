# Direct and periodic healing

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

## Apply and refresh periodic healing

```text
heals periodic
heal 774 @party1 periodic=1 preview=1
heal 774 @party1 periodic=1 wait-tick=5
heal 33763 @party1 periodic=1
```

Use `heals periodic` to list learned spells that apply a periodic heal
directly to one selected ally. Add `periodic=1` when you want to confirm the
aura. For spells with both effects, such as Regrowth and Riptide, the default
action continues to confirm direct healing. A periodic preview shows the
caster's existing aura on the selected player if observed.

`heal_result.status` is `applied` when the new aura arrives, `refreshed`
when the aura's expiration moves later, or `stacked` when its observed
stack count increases. `aura_unconfirmed` means the cast hit but the
client could not confirm one of those changes.

Add `wait-tick=SECONDS` to wait after the aura confirmation for a
subsequent periodic log for the same caster, target and spell.
`tick_status=observed` includes that tick's effective healing, overheal
and absorption. `tick_delay_ms` measures the interval after the observed
aura update. `timed_out` and `aura_ended` describe the tick observation.
The aura result is retained even if a tick could not be confirmed.

## Live check

On a local 18414 realm, a priest's Flash Heal at full health produced zero
effective healing and 14,080 overhealing. During a creature fight, the
paladin's Flash of Light and Lay on Hands, the priest's Flash Heal, and
the druid's Regrowth restored health to the tank. The tank's separate combat
log agreed with the healer's results. Regrowth's later periodic healing was
recorded separately.

In a separate creature fight, a priest refreshed Renew on a tank and
confirmed the next healing tick. A druid applied Rejuvenation and stacked
Lifebloom from one to two, then confirmed healing from both effects. A
shaman's Riptide produced an initial direct heal and a separate periodic
healing event. The tank's own log confirmed the amounts.
