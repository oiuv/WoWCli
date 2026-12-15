# Frozen Orb

Frozen Orb travels in the Mage's facing direction and can hit more than
one enemy. Use `face-target GUID` or `face RADIANS` to aim. The realm
controls the projectile's movement and interactions with enemies.

    frozen-orb preview=1
    frozen-orb
    frozen-orb wait=8
    frozen-orb status

Preview reports the facing and current cooldown. A normal cast returns
once the realm exposes a new orb owned by you. `first_seen` records its
GUID and first visible position. Use `status` to list the orbs that are
still visible and read the current Fingers of Frost aura.

Add `wait` to watch for the first damage pulse. `impact=confirmed`
requires a damage receipt for your Frozen Orb. `damage_events`,
`targets_hit`, and `effective_damage` describe the observed pulse during
the command. They can include more events if several targets are hit
close together. If the wait ends without a damage receipt, the impact is
`unconfirmed`. `fingers_change` reports a visible aura change during
the cast. Other sources can also grant Fingers of Frost.

## Live check

On an isolated build 18414 realm, a Frost Mage aimed at a group
of Kobolds. The client saw the owned orb, damage on three targets
in the first pulse, and Fingers of Frost. The orb was no longer
visible after its duration. Casting in Stormwind without an enemy in
the orb's path confirmed the launch and left the impact unconfirmed.
