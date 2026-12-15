# Paladin Holy Prism

Learn the Holy Prism talent, then use `holy-prism` in a
[persistent session](../../README.md#interactive-gameplay).

```text
holy-prism @target preview=1
holy-prism @target
holy-prism @party1 preview=1
holy-prism @self
```

An enemy target takes Holy damage and emits healing to nearby allies.
An allied target receives a heal and emits Holy damage to nearby
enemies. The server chooses up to five splash recipients within a
nominal 15 yards of the primary target. Cast range is nominally 40 yards.

The preview sends no cast. It lists the observed target relation, range,
cooldown and possible splash recipients. A neutral or uncertain relation
stays `unknown` in the preview. The realm decides the actual mode and
recipients.

Read the `holy_prism` event for the confirmed `mode`, the `primary`
effect and the separate `splash` effects the realm reported.
The result includes effective healing, overhealing and absorbed healing
by recipient, plus effective damage. `partially_observed` means splash
events arrived and the primary effect was unconfirmed. An acknowledged
cast with no matching combat-log event returns `effect_unconfirmed`.

## Live check

On a local build 18414 realm, two ordinary paladins tested both modes
while grouped. Casting on a party member restored 15,823 health and
dealt splash damage to nearby creatures. Casting on a creature dealt
17,893 damage to the primary target and healed nearby players. Both
previews selected the expected mode and both cooldown checks blocked
an immediate recast.
