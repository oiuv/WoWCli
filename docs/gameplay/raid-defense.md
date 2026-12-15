# Raid defenses

Use `raid-defense` in a [persistent session](../../README.md#interactive-gameplay)
to list supported spells learned by this character and the active defensive
auras you can see on your party or raid. The command also works while solo.

```text
raid-defense
raid-defense 97462 preview=1
raid-defense 97462
raid-defense 31821
```

- Rallying Cry (97462) gives nearby group members temporary health within
  a nominal 30 yards. The realm reports the effect as aura 97463.
- Devotion Aura (31821) reduces magic damage and grants silence and
  interrupt immunity within a nominal 40 yards. With its glyph equipped,
  it affects the paladin alone.

The preview lists the possible recipients and cooldown state. The cast
result uses fresh aura updates from your character to confirm recipients.
For Rallying Cry, it also lists observed maximum health before and after
the cast. For Devotion Aura, it checks the reduction and immunity auras
separately. The maximum health difference can include other effects
applied in the same window. The individual aura shows any effect amount
reported by the realm.

`applied` means all observed recipients and reported group hits have the
required auras. `unconfirmed_guids` names the players still missing an
effect. `partially_confirmed` means some aura updates arrived, and
`auras_unconfirmed` means no matching update arrived before the timeout
(six seconds by default).

## Live check

On a local build 18414 realm, Rallying Cry increased a nearby teammate's
maximum health from 149,035 to 178,842 during creature combat. The teammate
saw the same aura and maximum health, and the value returned to its
original amount when the aura expired. Out-of-range players received no
aura. A paladin's Devotion Aura applied both the reduction and immunity
auras to nearby teammates. An ordinary paladin with the glyph equipped
received both auras alone, as predicted in the preview.
