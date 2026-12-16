# Twilight Ward

Use `twilight-ward` to apply the Warlock's personal shield. The standard
ward absorbs Holy and Shadow damage. The Gladiator's Felshroud two-piece
bonus allows the ward to absorb damage from all magical schools.

```text
twilight-ward preview=1
twilight-ward
twilight-ward status
twilight-ward wait=8
```

Preview shows the active spell variant, cost estimate and cooldown.
On the tested build 18414 realm, Metamorphosis kept the mana-based
ward available.
The result includes the shield aura, school mask and remaining capacity
when the realm sends it. `status` reads the current ward without casting.

`wait=SECONDS` records incoming hits while the ward lasts. Each receipt
indicates whether its damage school is covered. The total absorbed
amount reported for matching hits can include other active shields.

## Live check

An ordinary Demonology Warlock on a local build 18414 realm applied
the same mana-based ward in normal form and Metamorphosis. The ward
absorbed Shadow Bolt and Smite. Fireball dealt damage while that ward
still had capacity for other schools. After equipping two pieces of
Gladiator's Felshroud, a separate Warlock received the all-magic ward.
