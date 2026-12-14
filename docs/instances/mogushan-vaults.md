# Mogu'shan Vaults

[All guides](../README.md) · [Instances](README.md) · [Combat](../combat-state.md)

Choose a [group role](../gameplay/group.md#choose-your-group-role), then check the boss command's status view before assigning the next action.

- **Feng and Gara'jal**  [Feng the Accursed's Spirit Crystals](#feng-the-accurseds-spirit-crystals) · [Gara'jal's Spirit Realm](#garajals-spirit-realm)
- **Spirit Kings, Elegon and Will of the Emperor**  [Spirit Kings party rescues](#spirit-kings-party-rescues) · [Elegon's platform and energy lanes](#elegons-platform-and-energy-lanes) · [Will of the Emperor's Devastating Combo](#will-of-the-emperors-devastating-combo)

## Feng the Accursed's Spirit Crystals

In Mogu'shan Vaults, `feng status` shows the current phase, both Spirit
Crystals, reversible debuffs on visible group members, and the skills
that the server has granted to your character.

```text
feng status
feng claim reversal
feng shroud ALLY_GUID
feng reflect
```

Claim a crystal on a tank during combat. `feng shroud` targets a visible
group member and reports `copied` when the temporary reversal appears.
Then `feng reflect` uses that exact temporary spell. A targeted reversal
uses Feng by default and can take an enemy GUID. A self or area reversal
uses its native targeting.

The other tank can run `feng claim barrier` and `feng barrier` to deploy
Nullification Barrier. The result includes the new area GUIDs and the
group members with the observed protection aura.

On an isolated 10-player normal 5.4.8 realm, two ordinary Protection
Warriors grouped and each claimed one crystal. Shroud copied Flaming
Spear from the other tank. The server confirmed that the reversal hit
Feng and restored the Shroud action. The barrier produced three area
objects and applied its protection aura to both tanks. The fixture
preset the Stone Guard and the lead-in event, scaled Feng’s health and
damage, and increased test character health.

## Gara'jal's Spirit Realm

In Mogu'shan Vaults, `garajal status` shows your realm, the remaining
Spirit Realm or Banishment time, visible Spirit Totems and enemies, and
whether the temporary return action is ready.

```text
garajal status
garajal enter SPELL_ID [TOTEM_GUID]
garajal return
garajal sever SPELL_ID [SEVERER_GUID]
```

`garajal enter` moves into the totem's crossing range and casts a known
damage spell once. It confirms arrival from the Crossed Over and Life's
Fragile Thread auras. If the totem survives, use another damage cast.
The command reports Voodoo Doll or Frail Soul while either condition
prevents a normal crossing.

In the Spirit Realm, heal to full with normal healing spells and wait for
`return_ready` to become true. `garajal return` uses the server-granted
Soul Back ability and waits for the crossing auras to clear. A banished
tank uses `garajal sever` against a visible Severer of Souls. The result
reports whether the tank's Banishment aura actually cleared.

Two ordinary player accounts verified the flow on an isolated 5.4.8
realm in 10-player Normal. The paladin walked into range of a normally
spawned totem, crossed at 10% health, healed to unlock Soul Back, and
returned to the physical realm. Voodoo Doll blocked totem entry for the
warrior, who later killed the Severer with Heroic Throw and received
confirmation that Banishment had ended. The fixture preset the earlier
encounters, adjusted the boss's starting position, and scaled creature
combat stats and player health.

## Spirit Kings party rescues

In Mogu'shan Vaults, `spirit-kings status` shows each visible king, the
approaching handoff, Pinning Arrows and affected party members. Use
these commands on the character who will take the next king.

```text
spirit-kings status
spirit-kings approach
spirit-kings wait-active subetai timeout=20
spirit-kings free SPELL_ID [ALLY]
spirit-kings break-shout SPELL_ID ALLY
spirit-kings wait-complete timeout=20
```

- `incoming` lists unattackable kings with the activation visual
  (118212). Before finishing the current king, use `approach` to walk
  to the announced one. It requires a single marked king and a ground
  route. `positioned` reports the local distance, within 2.5 yards.
  A lost mark stops the walk. After `character_pinned`, have a teammate
  free you and try again.
- `active` lists attackable kings in combat. `wait-active` accepts
  `qiang`, `subetai`, `meng` or `zian` and returns the target GUID once
  that king engages. Use your usual combat commands to pick up the
  target. Watch for the next mark before switching.
- `free` aims a known damage spell at the Pinning Arrow on an ally.
  Supply a name or GUID, or omit it if exactly one other visible
  member has a targetable arrow. `break-shout` aims the spell at an
  ally affected by Maddening Shout. Stay within spell range. If an
  aura persists, another hit may be needed. A rescue succeeds when
  the ally stays visible and the aura clears.
- `wait-complete` confirms the exit passage (213373) has opened.
  Once open, both wait commands report `completed` and the active and
  incoming lists clear, even if a king remains visible during cleanup.
  If the door is outside view, `exit_state` is `unknown`. A timeout
  alone cannot distinguish a wipe from a delayed transition.

`approach` defaults to 20 seconds. Waits and rescues default to 10.
Append `timeout=SECONDS` to change the limit.

Two ordinary characters cleared 10-player Normal on an isolated 5.4.8
realm. The fixture preset earlier encounters, adjusted combat stats
and reduced the shout's absorb amount. The kings used their original
spawns and cast their own abilities. The party freed both characters
from arrows and broke Maddening Shout. A second client checked all
three approach distances. Both players saw the exit open and confirmed
completion against the instance save. In a separate attempt with both
players away from Subetai, the fight reset during the handoff.

## Elegon's platform and energy lanes

`elegon status` shows the Celestial Control Console, the actual Energy
Platform state, your Overcharged stacks, and the visible Energy Charges
and Empyreal Foci.

```text
elegon status
elegon start
elegon clear-overcharge
elegon charge SPELL_ID [LANE|GUID]
elegon focus SPELL_ID LANE|GUID
elegon wait-platform present|absent
```

Use `start` after the Spirit Kings to activate the control console.
The command waits for the platform to appear and Elegon to become
attackable. Use `clear-overcharge` during a stable platform phase. It
checks for an accessible landing on the outer ring, exits the platform,
and waits for the server to remove Touch of the Titans and Overcharged.

The six lanes are `northwest`, `north`, `northeast`, `southeast`, `south`,
and `southwest`. Each charge follows the lane of its destination focus.
Omit the lane for `charge` to select the closest attackable charge. Both
combat commands cast the supplied damage spell once. A successful cast
and a destroyed charge or depleted focus have separate results.
Use `wait-platform absent` to confirm the retraction. Wait for
`wait-platform present` to succeed before crossing the center.

Two ordinary characters verified the loop on an isolated 5.4.8 realm
in 10-player Normal. They walked to the console, removed Overcharged by
walking onto the outer ring, observed all six charge lanes, and destroyed
the northbound charge. After the platform retracted, they depleted all
six foci and confirmed the platform's return. The fixture preset the
preceding encounters, scaled combat stats, and used test administrator
placement at points on the outer ring beside the conduit lines.

## Will of the Emperor's Devastating Combo

After defeating Elegon, use the Ancient Control Console to start Will
of the Emperor. The construct waves begin before Qin-xi and Jan-xi
become attackable.

```text
emperor status
emperor start
emperor wait-bosses
emperor dodge [qin|jan]
emperor combo qin|jan
emperor strike qin|jan
```

`status` reports Qin-xi and Jan-xi separately, including their current
warnings, your Growing Opportunity stacks, and whether the server has
granted Opportunistic Strike. A warning includes its direction, origin,
and remaining time when available.

`dodge` follows one warning, keeps a safe position when possible, and
uses the ground mesh when it needs to move. Stay within range of your
selected boss to earn Growing Opportunity. Both bosses contribute to
the same stack counter. The result reports the actual movement and
the stack increase or strike grant observed from the server.

`combo` follows successive warnings and uses Opportunistic Strike on
the chosen boss as soon as the grant appears. You can also use
`strike` while the grant is active. `strike_landed` requires a
server-confirmed hit on the chosen boss.

Two ordinary characters tested the encounter on an isolated 5.4.8 realm
in 10-player Normal. The console started the construct waves, and both
bosses became attackable. The paladin kept safe positions for several
arcs, walked out of Stomp range, earned the temporary strike, and landed
it on Qin-xi. An earlier late move returned the Stomp damage and an
unconfirmed dodge result. The fixture preset earlier encounters, adjusted
combat stats, and used administrator placement before the fight.
