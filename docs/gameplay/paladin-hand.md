# Paladin Hand spells

Use Hand of Protection to block physical attacks on yourself or a nearby
party or raid member. The recipient also loses access to physical attacks
while protected and gains Forbearance. Hand of Sacrifice protects another
party or raid member by transferring damage to the paladin. With Glyph
of Hand of Sacrifice active, it reduces damage without the transfer.

```text
paladin-hand protection @party1 preview=1
paladin-hand protection self
paladin-hand sacrifice NAME_OR_GUID
```

Use a [persistent play session](../../README.md#interactive-gameplay).
Choose the named character or full GUID in raids. A preview checks the
learned spell, target, range, observed Forbearance and cooldown without
casting. The server checks line of sight when you cast.

The `paladin_hand` event reports `applied` when the fresh aura from your
paladin appears on the chosen recipient. Hand of Protection also requires
the corresponding Forbearance aura. `forbearance` means the client already
observed an active lockout before attempting the cast. `aura_unconfirmed`
and `forbearance_unconfirmed` identify the missing effect after a spell
hit. Set the confirmation window with `timeout=SECONDS`. The default is
five seconds. When the cast and talent state is available, the command
reports charges, including the extra use from Clemency.

For sacrifice, `sacrifice_mode` reports whether the caster's observed
active glyphs indicate `damage_transfer` or `damage_reduction`. A value
of `unknown` means the active talent layout has not arrived. After the
cast, `damage_transfer_pct` and `damage_reduction_pct` come from the
recipient's aura when the server sends effect amounts. Use `combat-log`
to see incoming attacks and any damage transferred later in the fight.

## Live check

On a local build 18414 realm, a creature dealt damage to a priest before
Hand of Protection. The next two physical swings dealt zero damage once the
aura arrived. A second paladin's attempt on that priest was stopped by
Forbearance. The final client build also confirmed both auras when the second
paladin protected themselves.

Hand of Sacrifice transferred damage to an ordinary paladin. With the glyph
equipped on a second paladin, the priest still took damage and the paladin
received no transferred damage. The final client build reported a 30 percent
transfer in the first setup and a 30 percent damage reduction in the second,
matching the observed aura amounts.

## Hand of Freedom

```text
paladin-hand freedom @party1 preview=1
paladin-hand freedom @party1
paladin-hand freedom self
auras @party1 spell=1044 wait-gone=8
```

Hand of Freedom gives your character or a group member temporary immunity
to movement restrictions. Preview reports known active roots and slows.
After a confirmed cast, the result shows the aura from your paladin and
the movement restrictions that disappeared before their remaining time
elapsed. The protection aura includes its observed duration. Use the
`auras` command to see when it expires.

### Hand of Freedom live check

A normal Paladin removed Entangling Roots from a nearby party member.
The protection aura reported six seconds. Two repeat root casts returned
`IMMUNE` during the aura, and the same root applied again after expiry.
The command showed a cooldown after one ordinary use. A second Paladin
with Clemency successfully cast on themselves and a party member, and
the command reported a cooldown on the third request during recharge.

## Hand of Salvation

```text
paladin-hand salvation @party1 against=@target preview=1
paladin-hand salvation @party1 against=@target
paladin-hand salvation @party1
```

Hand of Salvation temporarily reduces the party or raid member's threat.
Pass a visible creature using `against=CREATURE_GUID`, `against=@target`
or `against=@focus` to observe that enemy without changing your selection.
Preview reports its current victim, the latest available threat value for
the recipient, and the age of that snapshot.

`status=applied` confirms the spell aura. The separate `threat_observation`
can report `victim_changed` if the creature turns from the recipient to
another target, or `threat_reduced` if a fresh realm snapshot shows a lower
value for the recipient. If the realm sends neither observation during the
confirmation window, `threat_observation.status` is `unconfirmed`.
Use `auras @party1 spell=1038 wait-gone=12` to watch the aura expire.

### Hand of Salvation live check

On a local build 18414 realm, a Paladin and another party member both
established threat on a creature. Hand of Salvation took the other
member's threat from 1480 to zero. The fresh threat update reported
the Paladin as the new victim, and the combat log recorded two hits on
the Paladin. After the ten-second aura expired, the threat update again
reported 1480 and the original victim. A subsequent preview showed the
remaining cooldown.

## Hand of Purity

```text
paladin-hand purity @party1 preview=1
paladin-hand purity @party1
paladin-hand purity @party1 wait=5
```

Learn Hand of Purity as a Paladin talent. The command checks your target,
range, and cooldown. `applied` confirms the aura from your own Paladin.
The normal cast returns when that aura is confirmed.

Set `wait=SECONDS` to observe the recipient's incoming damage while this
aura is still observed. `damage_observation.direct` and
`damage_observation.periodic` contain separate combat events.
`periodic_absorbed` totals the absorbs in the periodic damage packets.
Those packets can include absorption from other active effects. Compare
with the same attacker and spell outside the aura to measure the change.
The observation ends when the window expires or the aura or recipient is
no longer visible.

### Hand of Purity live check

On a local build 18414 realm, an ordinary Paladin used Hand of Purity on a
Shaman taking Fireball and Shadow Word: Pain damage. The command confirmed
the six-second aura and kept the direct Fireball hits separate from the
periodic ticks. Shadow Word: Pain dealt 495 damage per tick before and
after the aura. While the aura was active, a tick dealt 89 damage and
reported 356 absorbed. The observation ended when the aura expired, and
a subsequent preview reported the cooldown.
