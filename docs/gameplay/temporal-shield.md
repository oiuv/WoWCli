# Temporal Shield

Learn the Temporal Shield talent on a Mage to reduce incoming damage
for four seconds. After the shield ends, Temporal Ripples returns
qualifying damage as periodic healing. The base spell data specifies
15% damage reduction and 100% recovery before healing modifiers.

    temporal-shield preview=1
    temporal-shield
    temporal-shield wait=12
    temporal-shield status

Preview checks the cooldown without casting. The cast confirms the
shield aura. Use `status` to see the current shield, Temporal Ripples,
and any observed cooldown.

Set `wait` to follow both phases. `damage_events` contains incoming
damage observed during the shield. `healing_ticks` contains the
subsequent Temporal Ripples events. `effective_healing` reports
life actually restored and `overheal` reports the excess.
`observation_end` is `recovery_complete` once all three ticks arrive,
`shield_ended` if no fresh Ripples aura arrived after the shield ended,
or `ripples_ended` if the recovery aura ended before all ticks were
observed. If the observation period elapses first, it reports
`window_elapsed`.

## Live check

On a local build 18414 realm, an untouched shield expired without
Temporal Ripples. In combat, the same creature's curse dealt 500 per
tick before the shield and 425 while it was active. The Mage received
6,192 damage during the shield and recovered it in three ticks of
2,064 each.
