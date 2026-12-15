# Blink

Use a Mage's Blink to move a short distance. Set your facing with
`face RADIANS` or `face-target GUID` before casting. The realm chooses the
landing point and can shorten the blink when terrain is in the way.

    blink preview=1
    blink

Preview checks the current cooldown and reports the origin. If the
Glyph of Momentum is active, `direction` is `movement` and the realm
uses your movement direction. Without that glyph, it is `facing`.

`arrived` requires both a successful cast and a new teleport from the
realm. The result includes `arrival` and the actual `distance_yards`.
If the realm confirms the cast without supplying a new teleport,
the result is `arrival_unconfirmed`. A teleport of at most 0.1 yards
returns `no_displacement`.

With Glyph of Rapid Displacement, the result shows the available charges
when their count is known. The client can estimate charge consumption
and recharge from confirmed casts. Once both charges are spent,
`charges_depleted` includes the time until the next charge when observed.
Allow the global cooldown to finish between casts. Rapid Displacement
removes Blink's usual ability to free the Mage from stuns and bonds.

## Live check

On a local build 18414 realm, a normal Blink moved an ordinary Mage
18.62 yards. The cooldown remained active after the global cooldown.
With Rapid Displacement, the Mage used two charges, saw the next
recharge timer, and cast again after one charge recovered. Equipping
Momentum changed the reported direction rule to movement.
