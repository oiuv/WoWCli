# Touch of Karma

Mark an enemy with Touch of Karma to absorb damage on your monk and
return Nature damage over time to that enemy.

    help touch-of-karma
    touch-of-karma @target preview=1
    touch-of-karma @target
    touch-of-karma @target wait=10

Select an enemy or pass its visible name or GUID. Preview shows the
estimated range, glyph state, cooldown, and expected shield capacity
from your maximum health. Glyph of Touch of Karma extends the server's
melee range check.

`applied` confirms both the monk's shield and the target's mark.
`partially_applied` means only one of those auras was observed.
Use `wait` to collect incoming absorbs and periodic damage from your
monk to the marked target. The incoming entries carry the total absorb
reported for each hit, including any other shields on your character.
`returned_ticks` and `returned_damage` describe only the Karma ticks
observed within the requested window.

## Live check

On a local 18414 realm, an ordinary monk marked a Defias Smuggler.
The monk's shield absorbed its Fireballs, melee attacks, and periodic
damage. The target received the return aura and periodic Nature damage.
The server accepted the glyphed spell at 23 yards and rejected it at
26 yards. At 23 yards the unglyphed spell was also rejected.
