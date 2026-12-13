# Raid boss mechanics

[All guides](../README.md) · [Instances](README.md) · [Combat](../combat-state.md)

For more Pandaria encounters, see [Mogu'shan Vaults](mogushan-vaults.md) and [Heart of Fear](heart-of-fear.md). [Raid travel](raid-travel.md) covers shortcuts and teleporters.

- **Throne of Thunder**  [Tortos shell kicks](#tortos-shell-kicks)
- **Siege of Orgrimmar**  [Immerseus's split phase](#immerseuss-split-phase)
- **The Ruby Sanctum**  [Halion in the Ruby Sanctum](#halion-in-the-ruby-sanctum)
- **Sunwell Plateau**  [Kalecgos's Spectral Rift](#kalecgoss-spectral-rift)

## Tortos shell kicks

In the Throne of Thunder, `tortos status` reports Tortos's observed Fury,
Furious Stone Breath, and visible Whirl Turtles. Damage a Whirl Turtle
until it shows `ready: true`. Use a GUID from the status output to choose
a particular shell.

```text
tortos status
tortos aim
tortos interrupt timeout=90
```

`tortos aim` moves behind the blocked shell and faces Tortos. Use
`tortos kick` to kick immediately or `tortos interrupt` to wait for the
breath before kicking. The client reports the kick and boss hit
separately. It reports `breath_interrupted` when the realm identifies
the selected shell as the source of the successful interrupt.
The `spell_interrupt` event also exposes the caster, target, interrupt
spell, and interrupted spell for other observed interrupts.

An ordinary mage on an isolated build 18414 realm pulled Tortos in
a 10-player normal raid. The mage hit a naturally summoned Whirl
Turtle until its shell locked, aimed it, and interrupted the breath.
The fixture reduced creature damage and turtle health, and raised
the mage's base health.

## Immerseus's split phase

In Siege of Orgrimmar, `immerseus status` shows the encounter phase,
corruption, and visible puddles. Each puddle includes its entry, health,
position, distance to the boss, and purification state.

```text
immerseus status
immerseus damage SPELL_ID [GUID]
immerseus heal SPELL_ID [GUID]
immerseus wait-reform timeout=90
```

Use a damage spell on Sha Puddles (`71603`) and a healing spell on
Contaminated Puddles (`71604`). Use spell IDs known by the current character.
When you omit the GUID, the client selects the nearest eligible puddle of
that type. Move into spell range using the positions in `immerseus status`.
Each command faces the target and casts once. The result shows which impact
the server reported, and `purified` requires the server's
Purified aura after the heal. The status also shows personal Sha Residue
and Purified Residue. `wait-reform` reports the corruption change from the
server when Immerseus reforms.

On an isolated 10-player normal 5.4.8 realm, an ordinary priest triggered
a split with 20 puddles, purified one with Flash Heal, and destroyed one
with Smite. The server then reformed Immerseus at 98 corruption, down
from 100. The fixture saved the defenders as defeated and adjusted boss,
puddle, and character health for solo testing.

## Halion in the Ruby Sanctum

Use `halion status` on map 724 to check your realm, the attackable
Halions visible there, and the portals leading to the other side.

```text
halion status
halion enter
halion status
halion leave
```

- `bosses` shows each GUID separately, with targets in combat first.
  Check the GUIDs if you see more than one Halion in the same realm.
- `portal_action` tells you which direction applies. `portals` lists
  the matching game objects by distance, including interaction blocks.
- `halion enter [GUID] [timeout=SECONDS]` and
  `halion leave [GUID] [timeout=SECONDS]` choose the nearest usable portal
  or the exact GUID supplied. The 15-second default covers walking to
  the portal and checking the result. If the chosen portal disappears,
  the client stops without clicking a substitute.
- `entered` and `left` require a change to your own Twilight Realm aura
  (`74807`). Your position can stay the same. If the aura does not
  change, the result is `phase_unconfirmed`. If there is no usable
  portal, the result is `portal_unavailable`.
- In the final phase, `corporeality` reports the physical and twilight
  percentages. It stays null until the realm enables the display and
  both percentages add up to 100.

On an isolated 5.4.8 realm, three players defeated the three prerequisite
bosses and engaged Halion. One player walked to portal `202794` from
30.71 yards away using its GUID. Another used automatic selection. Both
gained `74807`. The player who stayed outside still saw the entrance.

The final phase displayed 50% on each side. Neither player in twilight
saw exit `202796`. The encounter requests spell `300002` while the exit
script is bound to `203751`. Both spells exist in the test database.
Of the two, only `203751` has the two summon effects for `202796`
in `spelleffect_dbc`.
In a separate check, a test GM placed temporary entrance and exit objects
during combat. Both ordinary players then entered and returned. Their
positions stayed unchanged on exit as `74807` cleared.

Rejoining after General Zarithrian died produced additional physical
Halions. A second group stayed online from that kill until the final
phase. It saw one physical Halion and two twilight Halions with distinct
GUIDs.

## Kalecgos's Spectral Rift

At Kalecgos in Sunwell Plateau, check for temporary rifts and your current
floor with `kalecgos status`.

```text
kalecgos status
kalecgos enter timeout=35
kalecgos status
```

`kalecgos enter [GUID] [timeout=SECONDS]` waits up to 35 seconds by default
for the nearest usable rift during combat, walks to it and clicks once.
The timeout covers the whole operation. Supplying a GUID selects only that
rift. A missing or expired selection returns `rift_unavailable`. While
`exhausted` is true, wait for aura `44867` to clear before retrying.

Use `floor` and `spectral_aura` together. Entry requires a fresh transfer,
aura `46021` and a position on the lower floor. The result includes the
selected `rift_guid` and the observed position. `wrong_floor` means that
the player acquired the aura but did not reach the expected floor.
`transfer_unconfirmed` means a required transfer or aura update is missing.

In two isolated raids, ordinary players used rifts spawned by Spectral
Blast. The realm applied the aura but placed the players on the dragon
floor near Z 53.08. Teammates confirmed that height. The destination of
spell `46019` is near Z -74.56. After exhaustion expired, one player
walked to a selected rift from 30.36 yards away and observed the same
result. Access to the lower encounter remains unverified.
