# Atonement

Discipline Priests can damage a creature to heal a nearby ally with Atonement.
Run `atonement` to list supported spells in the current spellbook.

```text
atonement 585 @target preview=1
atonement 585 @target
atonement 14914 @target wait=8
atonement 47540 @target
atonement 129250 @target wait=8
```

Use Smite (585), Holy Fire (14914), offensive Penance (47540), or
Power Word: Solace (129250). Choose Solace when the active talent replaces
Holy Fire. The list shows the active spell. Preview checks the current
creature, range, and known cooldown.
Penance waits for the channel's damage bolts by default. Give Holy Fire
and Solace a longer window to capture their periodic ticks.

The result includes the damage events, matching healing packets, and
totals by the actual recipients selected by the realm, including the
Priest when applicable. Matches use the order and timing of the packets.
Overlapping damage effects can leave a heal in `unmatched_heals` with no
specific hit assigned. `healing_unconfirmed` indicates observed damage
without a matched heal. Solace also reports mana restored by the spell.

## Live check

On a local 5.4.8 realm with ordinary player accounts, Smite produced one
damage and healing pair. Holy Fire produced one direct pair and seven
periodic pairs. Penance produced three pairs. Power Word: Solace produced
eight pairs and restored 3,000 mana. The Solace healing selected both a
party member and a nearby friendly player outside the party.
