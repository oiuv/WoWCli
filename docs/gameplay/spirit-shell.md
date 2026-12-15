# Spirit Shell

Use Spirit Shell on your Discipline Priest, then cast Heal, Greater Heal,
Flash Heal, or Prayer of Healing while the aura is active.

```text
spirit-shell preview=1
spirit-shell
heal 2061 @party1
group-heal 596 @party1
shields @party1
```

`spirit-shell` returns `applied` when the Priest's activation aura arrives.
Compatible heal previews report whether the aura is currently active.

A confirmed conversion returns `shielded`. A single heal includes a
`shield` record. Prayer of Healing includes a `shields` list with one
record per confirmed recipient. Each record reports the current
`remaining_absorb` and, when both readings are available, the previous
capacity and its change. Damage can consume some of the capacity while
you are casting. Use `shields TARGET` for the latest visible capacity.

`shield_unconfirmed` means the command expected a conversion and did
not observe the new or updated shield. When a normal heal lands after
Spirit Shell expires, the command reports the healing result.

## Live check

On a local build 18414 realm, two Flash Heals from an ordinary Discipline
Priest created and increased a teammate's shield from 26,123 to 60,760.
Prayer of Healing raised that shield to 88,488 and gave the Priest a
separate 11,833-point shield. A further Flash Heal refreshed the
teammate's shield at the same capacity. After the activation aura
expired, Flash Heal produced its usual healing result again.
