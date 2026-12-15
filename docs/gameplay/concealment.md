# Camouflage and Shroud

## Hunter Camouflage

```text
camouflage cast preview=1
camouflage cast
camouflage
```

`camouflage` shows the observed effects on the hunter and the active pet.
`camouflaged` is the main protective aura. `hidden` reports the separate
concealment aura. Without the glyph, the realm applies that second aura
while stationary. The spell can be used in combat for a shorter duration.
Dealing damage can end the effect on both hunter and pet. Run the state
command again to check each subject.

## Rogue Shroud of Concealment

```text
cast-confirm 1784
shroud cast preview=1
shroud cast
shroud
```

Enter Stealth before casting. The preview lists current party or raid
members and identifies visible living candidates within the 20-yard
radius. Members outside range or already fighting are shown separately.
The realm also excludes members who are casting when it applies the aura.

After casting, `covered_guids` identifies players with an observed Shroud
aura from this rogue. The rogue's own casting aura is shown separately.
`unconfirmed_guids` lists candidates still awaiting confirmation. Use
`shroud` from any party member to
inspect the visible roster and read each aura's caster. The rogue can
also see the timer on the Shroud cast.

## Live check

On a local build 18414 realm, the rogue confirmed Shroud on a nearby
hunter. An out-of-range priest and a priest in combat received no aura.
Leaving Stealth ended the hunter's Shroud. Camouflage applied to both
the hunter and pet, and Arcane Shot cleared both effects.
