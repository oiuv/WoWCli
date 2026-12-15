# Alter Time

Use Alter Time on a Mage who knows the spell. The realm records the
Mage's state for six seconds. The Mage can return early or wait for the
spell to expire.

    alter-time preview=1
    alter-time
    alter-time return
    alter-time status wait=8

`preview=1` checks readiness without casting. Use `return` while the
Alter Time aura is still active. If it has already ended, `return` reports
`not_armed`. Use `status` to inspect the current aura, wait for the rewind,
or read the last outcome in this session.

`rewind_confirmed` requires a fresh same-map teleport near the starting
point and an observed end to the Alter Time aura. `arrival` contains the
realm's coordinates and facing. `before` and `after` show client
observations of location, health and mana. Resource observations can
also reflect regeneration or damage around the rewind. The aura lists cover visible
timed effects. `restored` identifies effects seen missing during the window
and present after the rewind. `removed` identifies effects gained during
the window and absent after it. Passive or permanent effects may be
outside these lists.

If the aura ends without a matching teleport, the outcome is
`ended_unconfirmed`. Keep the Mage within 100 yards of their Past Self
on the same map for the realm to perform a return. If Alter Time was
armed with a generic spell command, the dedicated return command can
still cast it and will report `cast_executed_untracked` because it has no
initial snapshot.

## Live check

On a local build 18414 realm, an ordinary Mage walked about 12 yards
from the starting position before each rewind. Early return restored
the starting position, facing and health, lowered mana toward the
starting value, and restored an Ice Barrier canceled during the window.
Natural expiry returned the Mage to the same coordinates and removed
an Ice Barrier cast after starting Alter Time. In a separate PvE fight,
a natural rewind restored health while the Mage continued taking damage.
