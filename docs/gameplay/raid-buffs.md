# Party and raid buffs

Use `raid-buff` in a [persistent session](../../README.md#interactive-gameplay)
to find supported buffs in your spellbook and inspect active coverage on
visible party or raid members. Each aura keeps its caster, effect categories,
and remaining duration. A member whose aura list is incomplete has unknown
missing coverage.

```text
raid-buff
raid-buff 21562 preview=1
raid-buff 21562
```

The preview lists coverage for the selected buff's effects and reports an
active cooldown when observed or estimated. Its radius is an estimate of the
realm's normal target selection. For Blessing of Kings and Blessing of Might,
the preview also shows the caster's other blessing on each member.

Use a spell ID from `spells` to cast. WoWCli confirms each recipient from a
fresh matching aura from the caster. A refreshed aura can confirm another
cast. Existing equivalent coverage appears in `still_covered_guids`.
`unconfirmed_guids` are visible expected recipients with no confirmed
application or equivalent coverage.

Enter a compatible stance before casting a stance-dependent buff. For
example, a monk can use `cast-confirm 103985` to enter Fierce Tiger before
casting Legacy of the Emperor or Legacy of the White Tiger.

## Live check

The twelve supported casts were exercised with ordinary accounts on a
local 5.4.8 test realm. Fortitude reached the eight nearby members of a
nine-player raid, and the nearby and distant recipients checked their own
aura lists. Blessing of Might replaced the caster's Blessing of Kings.
The warrior preview reported the shared cooldown between the two shouts.
Legacy of the Emperor used its raid aura in the group and its solo aura
after the monk left the group.
