# Void Shift

A Priest can swap health percentages with a living party or raid member.
The realm raises the lower starting percentage to 25% before the swap.

    void-shift @party1 preview=1
    void-shift @party1

Preview shows the current health of both characters and their projected
health after the swap. The command also accepts an exact name or GUID.
When the realm confirms the cast, `after` shows the latest unit health,
and `health_from_effects` shows the starting health adjusted by the
observed transfer packets. Current health can also include concurrent
damage, healing, or regeneration. `effect_observed` means the realm
sent transfer effects and the client could verify only part of the exchange.

## Live check

On a local build 18414 realm, the command exchanged health in both
directions between an ordinary Priest and Shaman. The injured character
received full health from the other character's starting value, and
the other character received 25% health. Each cast reported a healing
packet for one character and a damage packet for the other.
