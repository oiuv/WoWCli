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
