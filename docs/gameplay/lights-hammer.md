# Paladin Light's Hammer

Learn Light's Hammer, then use these commands in a [persistent session](../../README.md#interactive-gameplay).

```text
lights-hammer place on=@target preview=1
lights-hammer place at=X,Y,Z wait=5
lights-hammer
```

Use `at=` for explicit coordinates or `on=` to use a visible unit's
position at the time of the command. Omit both to place the hammer at
your feet. The nominal cast range is 30 yards and the nominal area
around the placed hammer is 10 yards.

A preview sends no cast. It lists potential healing recipients in the
group, including your character, and nearby creatures that may take
damage. The realm determines the actual recipients. The hammer stays
at the confirmed landing point when its original target moves.

After confirming placement, the command observes pulses for five
seconds by default. Set `wait=SECONDS` for a different window or
`wait=0` to return after placement. `timeout=SECONDS` limits the cast
and placement checks.

The `lights_hammer` event reports the owned hammer and its coordinates.
It keeps the healing, damage and slow aura observations from that
window separate. `effect_status=unconfirmed` means no effect was
observed in the observation window. Run `lights-hammer` again to see
the currently visible hammers and active slows from your Arcing Light.

## Live check

On a local build 18414 realm, a paladin placed the hammer at a chosen
creature's location. Four healing events restored 14,770 health in
total, and all four nearby creatures received damage and slow auras.
A range preview beyond 30 yards and a later cooldown preview both
sent no request. The state cleared after the hammer and effects expired.
