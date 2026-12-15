# Druid Wild Mushroom

Run `wild-mushroom` to list your visible mushrooms, distance from each one,
and any stored healing reported by the realm. The command also lists the
placement spell and release actions your character currently knows.

## Restoration

```text
wild-mushroom plant @party1 preview=1
wild-mushroom plant @party1
wild-mushroom
wild-mushroom bloom preview=1
wild-mushroom bloom
```

Restoration plants one mushroom at an ally's position. Omit the ally or
use `self` to plant at your feet. Rejuvenation overhealing charges the
mushroom. `stored_healing` is the amount last reported for that mushroom
and is empty when the client has no observation. Plant again to move the
mushroom. Bloom consumes it and reports the native healing log, including
effective healing, overhealing, and healing absorbed per recipient.
With Glyph of Efflorescence active, use `plant at=X,Y,Z` for ground placement.

## Balance

```text
wild-mushroom plant at=X,Y,Z preview=1
wild-mushroom plant at=X,Y,Z
wild-mushroom detonate preview=1
wild-mushroom detonate
```

Balance places up to three mushrooms at selected coordinates. Omit the
coordinates or use `self` to place one at your feet. Detonate activates
your mushrooms within reach and reports observed spell damage.

## Read the result

The preview checks the known spell, target or placement coordinates,
distance, and cooldown without sending a cast. The nominal range is 40
yards. The realm also checks the destination and target. The command
emits `wild_mushroom` and waits up to six seconds by default after you
request an action. Set `timeout=SECONDS` to change that budget.

`planted` confirms a new owned mushroom. `consumed` confirms that the
in-range mushrooms disappeared or died. The `effects` array reports
actual damage or healing events, including an all-overheal Bloom when
the recipients were already at full health. An empty array means the
client observed no matching amount from that cast.

## Live check

On a local build 18414 realm, a Restoration druid stored 9,450 healing
from Rejuvenation on a mushroom and kept that charge when moving it
to another ally. Bloom consumed the mushroom and reported overhealing
on nearby allies who were at full health. A second Restoration druid
kept Glyph of Efflorescence ground placement after relogging.

A Balance druid placed and detonated multiple mushrooms. A separate
detonation by a hostile wolf and nearby creatures recorded Nature
damage and removed the mushroom while the character stayed online.
