# Power Word: Barrier

Discipline Priests can place a Barrier at their feet, under a visible
unit, or at explicit map coordinates.

    power-word-barrier place on=@party1 preview=1
    power-word-barrier place on=@party1 wait=12
    power-word-barrier place at=X,Y,Z
    power-word-barrier

Preview lists known friendly units in range of the proposed center and
checks casting range and cooldown. The placement result includes the
realm's area trigger, coordinates, and duration. Run the command by
itself to list your visible barriers.

The observation lists recipients with fresh protection auras, including
friendly units outside the party. The realm applies the aura through the
recipient, so the client also checks the recipient's position and other
visible barriers. Incoming hits while the protection was observed are
recorded in `damage`. They show the actual damage taken.

## Live check

On a local build 18414 realm, a Discipline Priest placed a ten-second
Barrier under a Shaman 19 yards away. The Shaman and a nearby friendly
player outside the party received the protection aura. Shadow Word:
Pain dealt 495 damage per tick outside the Barrier and 371 per tick
inside it. When the area disappeared, both protection auras were gone.
