# Catch a rare wild pet

Keep one game session open through the battle. Start with a trained
character and a living pet. See [training and healing](wild-pet-battle.md#training-and-healing)
for the trainer and healing commands.

## Find a candidate

```text
pet-training
pet-lineup
pet-battle-find 100 entry=61071
```

The last command looks for Small Frogs near the character. A pond east
of Goldshire in Elwynn Forest has several. Use the current creature
`guid` from the list in place of `GUID`.

```text
pet-battle-start guid=GUID
pet-battle-state
```

Check the wild front pet. A blue pet has `quality=3` and
`quality_name=rare`. Quality appears when the battle opens. You cannot
filter by it on the world map. If you decide to leave, a forfeit can
cost health.

## Weaken the target

Choose a move from `commands`. With a cat that knows Claw, you could
take one turn and check the new health.

```text
pet-battle-cast Claw
pet-battle-state
```

On this realm a living target must have at most 35% of its maximum
health, rounded down. With 95 of 215 health left, the snapshot shows
the following values.

```json
{"trap_status":"health_too_high","trap_ready":false,"trap_health":{"slot":4,"threshold":75,"damage_needed":20,"max_nonlethal_damage":94}}
```

At least 20 damage brings this target into range. A single hit of 95 or
more defeats it.

For a supported ability on your active pet, `damage_estimate` compares
`normal_hit` and `critical_hit`. Each gives the immediate damage and
remaining health ranges. `can_defeat` flags a potentially lethal hit.
`all_outcomes_in_trap_health` means the target stays alive and falls within
the capture health limit across that hit's range. Check `trap_ready` again
before throwing a trap.

The estimate uses the observed power, pet families, and damage modifiers
at the command's snapshot. It covers unconditional single-hit abilities.
Misses, healing later in the round, pet swaps, and changes before the hit
can change the outcome. Multi-effect or multi-turn abilities have no
estimate. Read the next snapshot and [round log](wild-pet-battle.md#read-the-battle-log)
to confirm the result.

`trap_health` is null if another restriction applies. Check `trap_status`
for a disabled trap or a full collection. Use `trap_ready` and the
available commands to decide whether the realm permits a throw.

On the isolated build 18414 realm, an ordinary character previewed Claw
against a 197-health Rabbit. The estimate gave 175 to 176 normal damage
and flagged a critical hit as lethal. The server applied 176 damage,
leaving 21 health, and enabled the trap at the end of the round.

## Estimate the next throw

When `trap_ready` is true, check `trap_chance` in `pet-battle-state`.
The estimate uses your trap's base chance and the increase for each
failed attempt against this particular pet during the battle. Check
`failed_attempts` and `estimated_pct` after each round. The estimate is
capped at 100%. Other opponents have their own failure counts.

The client reads effect 25 from `BattlePetAbilityEffect.db2` using
`BattlePetAbilityTurn.db2`. Missing data or an unavailable trap leaves
the estimate null. Always use the server's catch result and the journal
to verify ownership.

On an isolated realm, Trap (427) started at 20% against a rare Chicken.
Two failed throws raised the estimates to 40% and 60%. The third caught
the pet. The journal still showed the rare Chicken after login. A Rabbit
in the next encounter started at 20% and was caught on the second
attempt. These checks verify the failure counter and the estimates.
A few throws cannot establish the long-run success rate.

## Confirm the catch

```text
pet-battle-catch
pet-battle-state
pet-battle-log 1
```

A trap can fail. If the battle continues, check the next turn's
commands. After a successful throw, look for `captured=1` in the final
`pet-battle-state` or `pet_battle_result` event. Check `capture.status`:

- `reported` means the realm announced one new journal ID for the captured
  species during the battle. Read `capture.pet_id`, `level` and `quality_name`.
  Compare `wild_level`, `wild_quality_name` and `quality_changed` with the
  opponent you saw at the start.
- `unconfirmed` means no single new journal entry could be identified.
  Run `pet-lineup` and compare IDs with the starting list.

On the tested realm, `BattlePetMgr::Create` rolls a new quality when the
incoming quality is 0 (`poor`). A poor Chicken entered the journal as rare.
The client keeps both readings. In separate captures, a level-1 uncommon
Rabbit and a common Squirrel kept their qualities. A second Squirrel changed from poor to
common with `quality_changed=true`. The three reported IDs, levels and
journal qualities matched `pet-lineup`.

To use the new pet, put its journal ID in an unlocked slot.
For example, if slot 3 is free, replace `PET_ID` below.

```text
pet-equip 3 PET_ID
pet-lineup
```

Check again after logging back in. Journal IDs identify owned pets.
A world creature GUID is only for selecting the wild opponent.

## Live check

On an isolated build 18414 realm, a cat advanced from level 4 to 5
and unlocked the third slot. A rare level-2 Small Frog dropped from
95 to 5 health and the trap succeeded. The journal grew from five
pets to six. After equipping the frog and logging back in, the same
journal ID occupied slot 3 with species 419, quality 3 and 215 maximum
health.

Another Small Frog had 208 maximum health. At 154 health the client
reported a threshold of 72 and 82 damage needed. At 42 the realm enabled
the trap. The catch brought the journal to three Small Frogs. The next
encounter showed `collection_limit`, no health target and no catch command.
