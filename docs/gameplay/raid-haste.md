# Raid haste

Every class can check who has raid haste and who is still under a shared
lockout. A shaman who has learned Bloodlust or Heroism, or a mage who has
learned Time Warp, can also cast that spell.

```text
raid-haste
raid-haste cast preview=1
raid-haste cast timeout=8
```

Use a [persistent play session](../../README.md#interactive-gameplay). Run
`raid-haste` to see the active haste and lockout auras, their remaining time
in milliseconds when available, and the observed eligibility of each
party or raid member. The spell radius is 100 yards. Members outside the
client's view appear as `not_visible`. A visible member whose full aura
list has yet to arrive can appear as `unknown`. The caster appears in
the list when playing solo.

Add `preview=1` to check the selected spell, possible recipients and cooldown
without casting. A cast uses the spell already in the character's spellbook.

The `raid_haste` event returns `applied` when fresh aura updates confirm the
haste from the caster and the matching lockout on the observed recipients.
`recipients` lists the confirmed players. `unconfirmed_guids` lists players
for whom the spell reported a hit, or for whom one effect arrived, when
the complete aura pair could not be confirmed. `partially_confirmed` means
at least one player was confirmed. `auras_unconfirmed` means none were
confirmed before the observation window ended. The default window is
eight seconds. `no_eligible_targets` means the client could rule out each
listed member before sending a cast.

## Live check

On a local build 18414 realm, ordinary Horde and Alliance shamans used
Bloodlust and Heroism with a teammate. Both received the expected haste
and lockout in each party. A nearby player outside the Heroism party did
not receive either aura.

The Alliance mage joined that party and used Time Warp. It affected the
mage and another newly joined teammate while Heroism's Exhaustion was
still active on the original pair. After the party converted to a raid,
all four members remained visible in the eligibility check and the
client held a repeat request while all four were exhausted.
