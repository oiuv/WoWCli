# Balance Druid Solar Beam

Use `solar-beam` in a [persistent session](../../README.md#interactive-gameplay)
to inspect your beams and the visible creatures they are silencing.

```text
solar-beam cast @target preview=1
solar-beam cast @target
solar-beam
```

The command places the beam at the chosen creature's location. The
preview shows the nominal 40-yard cast range, the proposed center, and
potential targets around the 3.5-yard beam. The realm decides which
creatures are covered. The beam stays at the location where it appears.

To save Solar Beam for a particular cast, use the enemy spell's ID from
`cast-state` or `nearby-casts`, then run
`solar-beam cast @target if-spell=SPELL_ID`. The client checks for that
cast before sending. If the cast has stopped or changed, it sends no
request. Omit the condition to place the beam even if no cast is visible.

Read the `solar_beam` event for the actual beam object, the creatures
that received your silence aura, and any confirmed interrupt. The
interrupt report comes from the realm's interrupt log for the selected
target. Silence can apply to several creatures even when the selected
target had no active spell to interrupt.

`silenced` or `partially_silenced` means at least one aura was observed.
`placed` means the area appeared before any silence was confirmed.
A caster can move into or out of the beam after the command returns.
Run the status command again to see current effects. The default
timeout is five seconds for the cast and its observations together.

## Live check

On a local build 18414 realm, a Balance druid waited for a creature's
Fireball (133) and cast Solar Beam. The realm reported interrupt 97547
for that Fireball, the beam object and the creature's silence aura.
A second druid silenced four creatures with one beam while the selected
creature had no active cast. Both clients confirmed the areas and
silences cleared after the beams expired.
