# Sacred Shield

Learn Sacred Shield on a Paladin, then use the normal shield command.
Holy Paladins use the version with up to three charges and can shield
several players. The preview shows the actual spell and the available
charges reported by the existing spell-charge tracker.

    shield 20925 @party1 preview=1
    shield 20925 @party1 wait=8
    shield 20925 self wait=0
    shields @party1
    spell-charges spell=148039

The `driver` is the aura that produces each absorb. The `absorb_changes`
are the observed applications, refreshes, capacity changes, and removals
of the actual absorb aura. The default seven-second observation covers
the first pulse. Use `wait=0` to return after confirming the driver.
The `absorbed_hits` entries show damage and total absorption observed
on the target during this window. Other active shields can contribute
to that total.

Use `shields TARGET` to check both the driver's remaining duration and
the current absorb capacity. The Holy variant reports charges before
and after the cast.

## Live check

On a local build 18414 realm, a Protection Paladin shielded a party member
taking creature damage. The command observed two absorb pulses and two
hits that consumed them. Recasting on the Paladin removed the old
driver. A Holy Paladin shielded two targets, kept both drivers active,
and spent one charge on each cast.
