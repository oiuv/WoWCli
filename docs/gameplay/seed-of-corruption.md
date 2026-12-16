# Seed of Corruption

Plant a seed on an enemy to deal damage over time. The seed detonates
when your damage reaches the threshold or the seeded enemy dies.
The base explosion radius is 10 yards.

```text
seed-of-corruption @target preview=1
seed-of-corruption @target
seed-of-corruption status @target
seed-of-corruption watch @target wait=4
```

Check `damage_to_detonate` for the last threshold reported by the realm.
The value can be absent when no threshold value was sent. Cast your other
spells between planting and watching. `watch` can report a detonation
already received in the past 30 seconds. Use the seed's GUID if the enemy
has disappeared or your current target has changed.

```text
seed-of-corruption soulburn @target preview=1
seed-of-corruption soulburn @target
```

The Soulburn command can spend a shard to activate the empowerment or use
an already active one. The planted seed uses the empowered spell when the
realm reports its override. After the detonation, check the hit GUIDs,
observed Corruption auras, and your shard balance.

`detonated` identifies a matching explosion. When the realm sends only the
blast location, WoWCli correlates it with a nearby removal of your seed.
`detonation_not_observed` means the seed disappeared during the wait and
the client has no detonation receipt. For successive explosions of the
same spell, the damage list ends at the next cast receipt. The hit GUIDs
come from the explosion itself.

## Live check

An ordinary Affliction Warlock on a local build 18414 realm planted a
normal seed and lowered its reported damage threshold with Fel Flame.
The detonation matched the seed removal and recorded damage on five
enemies.

The Warlock then spent one Soul Shard on Soulburn and planted the
empowered seed. Its detonation hit five enemies and returned one Soul
Shard. The client observed fresh Corruption auras on four of the five hit
enemies during the observation window.
