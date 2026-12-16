# Wild pet battles · 5.4.8 (18414)

WoWCli can walk to a visible wild pet, enter the battle, submit player actions, and read
the server's round and final results. Wild battles use the ordinary player session and
the account's existing Pet Journal loadout. To check quality, weaken a target and
verify a new journal entry, see [Catch a rare wild pet](pet-capture.md).

## CLI steps

| Step | Behavior |
| --- | --- |
| `pet-battle-find [RADIUS] [entry=ID] [collection=MODE] [limit=N]` | List visible wild pets nearest first. |
| `pet-battle-preview [CREATURE_ENTRY\|guid=GUID]` | Compare your equipped pets and selected attacks with a visible opponent. |
| `pet-battle-start [CREATURE_ENTRY]` or `pet-battle-start guid=GUID` | Approach the nearest match or the selected individual and start a battle. |
| `pet-battle-log [N]` | Read recent [round effects](#read-the-battle-log) in order. |
| `pet-battle-state` | Review the current round or the latest settlement in this session. |
| `pet-battle-cast ABILITY_ID_OR_NAME` | Use a skill by ID or its full name on your front pet. |
| `pet-battle-pass` | Keep the active pet in front and skip its action. An opponent can still deal damage. |
| `pet-battle-swap SLOT` | Swap to a living player-side pet. Use the one-based battle slot from the team event. |
| `pet-battle-catch` | Attempt a capture while the server allows the trap. |
| `pet-battle-forfeit` | Request an ordinary forfeit, which can carry the server's health penalty. |
| `pet-journal` | Re-read the collection after a capture or a new login. |
| `pet-lineup` | Read owned pets and unlocked loadout slots as JSON. |
| `pet-equip SLOT PET_ID` | [Assign or swap an owned pet](battle-pet-journal.md#change-the-battle-lineup) and verify the affected slots. |

## Choose a wild pet

```text
pet-battle-find
pet-battle-find 100 entry=61080 limit=5
pet-battle-start guid=17379653298625186141
```

Use a current `guid` from `pet_battle_find.pets` in the last line. It identifies
one creature in the world. A journal pet ID and a species ID serve different
purposes. The example filters for Rabbits. The default radius is 100 yards
and the limit is 20. `matched` counts all matches within view and radius
before the limit. A search leaves the character in place.

Each row shows the creature entry, name, distance, position and **battle**
level. Species and family IDs come from `BattlePetSpecies.db2` and can be
null without local data. Check `wild_quality` after the opening round.
The creature's visible fields do not reveal its battle quality.

The client follows the selected creature as it wanders. If it disappears
or loses its wild flag on approach, search again. The client will not
switch to another individual. Compare `pet_battle_target.requested_guid`
with `wild_guid` from the initial server packet. A match reports `confirmed`.
A missing or different ID reports `unconfirmed` or `different` respectively.
The battle can already be active in either case.

## Find species missing from the journal

```text
pet-battle-find 100 collection=missing limit=5
pet-battle-find 100 entry=62664 collection=owned
pet-battle-find 100 collection=room
```

With `collection=all`, the client requests a fresh journal and adds the
number owned, best owned quality, species limit and remaining spaces to
each known species. The other modes filter those results before applying
`limit`. Use `missing` for species with zero copies, `owned` for species
you have, and `room` or `full` to check the per-species limit. Unknown
species are kept only in `all`. Omitting the option skips the journal
request. `pet-battle-preview` includes the same summary in `wild.collection`.

`best_quality_name` describes the pets already in your journal. The wild
opponent's quality becomes visible when the battle starts. Species space
does not guarantee a capture. Check `trap_status` in battle.

In an isolated Elwynn Forest session, five of six visible pets belonged
to species missing from the journal. At a farm, capturing a third Chicken
left nine visible Chickens in `full` and eight Rabbits in `room`. Preview
reported three owned Chickens, no free species slots and a best owned
quality of `rare`.

## Compare attacks before moving

Use `pet-battle-preview 61080` to check the nearest Rabbit or pass
`guid=GUID` from `pet-battle-find`. Without arguments the command picks
the nearest visible wild pet. It reads your journal without changing
your lineup, moving the character or starting a battle.

The `pet_battle_preview` event pairs `wild` with the equipped pets in
`lineup`. Check the pet's health, level and slot. Each selected ability
with a known direct damage effect has a `damage_vs_wild` matchup and
family multiplier. Other abilities have a null matchup. Missing client
data can leave ability lists or families unknown. A multiplier describes
the damage type only. The target's quality and actual health become
available in battle.

Use `pet-battle-start guid=GUID` with the same `wild.guid` to approach
that individual, even if another wild pet has wandered closer.

On an isolated realm, previewing a Rabbit left the character in place,
the journal unchanged and the battle state idle. Claw (429) on a level 2
Bombay Cat showed a strong 1.5 multiplier. The battle snapshot for the
same Rabbit agreed, and the round log marked Claw as strong. The cat
won in three rounds.

## Read the battlefield layout

Read `location` in `pet_battle_target` or run `pet-battle-state` during a
battle or after settlement. With `status=reported`, `origin`, `player` and
`wild` are the battle center and both team positions in X, Y, Z order.
`map` is the current world map. The realm may include `facing` in radians
and a raw `location_result`. Absent fields are null. WoWCli sends an
explicit zero for this optional result. Only the battle start response
confirms whether the realm accepted the site.

The layout describes the encounter. Continue using `state` for your
character's actual position. A missing layout is null, and malformed data
gives `status=invalid` without preventing play.

Two wild Rabbit battles near Goldshire kept the same layout through
settlement. The center matched the midpoint of the two teams within
0.001 yard. The player's team position was 0.35 yard above the
character, as supplied in the battle request. With an omitted location
result the realm returned 2. Sending zero explicitly left it absent in
the reply. Both encounters ended in wins.

## Resolve a refused start

`pet-battle-start` checks character combat and death before walking,
while approaching and before requesting a battle. If combat starts on
the way, the character stops. Resolve the fight, run `pet-battle-find`
again and check that the same wild pet is still available.

A failed character check or a refusal from the realm emits
`pet_battle_blocked`. Use `reason` and `hint` to choose your next step.
`requested_guid` identifies the target when known. A local stop has
`source=client` and a null `code`. A realm refusal has `source=server`
and the original code. For an unrecognized code the reason is `unknown`.

| Reason | Realm code | Next step |
| --- | ---: | --- |
| `already_in_combat` | 5 | Check `attack-state` and `state`. Finish character combat. |
| `cannot_interact` | 8 | Check the target with `pet-battle-find`. |
| `too_far` | 9 | Get closer to the same individual. |
| `invalid_target` | 10 | Find a visible wild pet. |
| `all_pets_dead` | 15 | Check `pet-lineup` and heal the team. |
| `empty_first_slot` | 16 | Check `pet-training` and `pet-lineup`, then use `pet-equip 1 PET_ID`. |

A failed start leaves the previous battle result intact. Check for a new
`pet_battle_target` before attributing a result to a new encounter.

On an isolated 18414 realm, an empty lineup produced server code 16.
A character in combat stayed in place, then challenged the same frog
successfully after combat ended. Another character started 42.68 yards
from a frog and stopped after 7 yards when hit during a duel. The
client reported `already_in_combat` and did not open a pet battle.

## Training and healing

| Command | Use |
| --- | --- |
| `pet-training` | Check the character's battle pet flag, learned spells, and unlocked slots. |
| `pet-train NPC_ENTRY` | Approach a battle pet trainer and buy the unlock spell offered by the realm. In Goldshire, use `pet-train 63014` near Marcus Jensen. |
| `pet-heal` | Cast Revive Battle Pets (125439) outside battle. The result reports an observed cooldown when one is active. |
| `pet-bandage [ITEM_GUID]` | Use a carried Battle Pet Bandage (86143). Omit the GUID to use the first available stack. |
| `pet-stable-heal NPC_ENTRY` | Approach an NPC with the battle pet healing gossip option and pay the price shown by the realm. |

Training is confirmed by the battle pet flag, the three unlock spells, and the first journal slot.
`pet_training` reports the trainer's quote and the observed cost after purchase.
Healing compares journal health before and after the action, including pets outside the active lineup.
`pet_heal_result` reports each observed health change, the number fully healed and revived, and the
item consumption or NPC fee when applicable. A healthy journal causes the command to return
`already_healthy` without casting, using an item, or paying a fee.

Keep battle actions in the same login using `--step` or `--script`. The `pet_battle_entry` events
identify the pets and their abilities. `pet_battle_state` reports health, wild quality, whether
the trap is enabled, and the next round number. The `pet_battle_finished` event records the
server's winner and capture count.

## Check a round or result

```text
pet-battle-state
pet-battle-cast 429
pet-battle-state
```

Read `pet_battle_snapshot` before choosing an action. Use an ability ID
from your current front pet. The example uses a cat with Claw (429).
Reading the snapshot consumes no turn and sends no battle request.

- `idle` means this session has no encounter to show.
- `active` includes both teams, the next round, front slots, health,
  ability IDs, names if available, cooldowns and lockdowns. Check
  `must_replace`, `abilities_locked`, `swap_locked` and `trap_status`
  before acting. A forced replacement takes priority over a swap lock.
  The player slots are 1–3 and the wild slots start at 4. Check
  [trap health](pet-capture.md#weaken-the-target) for the remaining damage needed.
- `finished` includes the winner, capture count and each pet's final
  health, level and XP. Compare `level_before` and `xp_before` with
  `level` and `xp`. XP is progress in the current level. The final packet
  can show a new level and different health from the last damage event.
  `reported_old_level` is the realm's separate historical field.
- `interrupted` means the encounter ended without a final score.
  `invalid` means a battle update could not be decoded.

The client also emits `pet_battle_result` on settlement. A result stays
available until another battle opens or the session ends. Check
`pet-lineup` after a capture to see the new journal ID.

## Check hit chance

During a wild battle, `pet-battle-state` shows `hit_states` for each pet.
They describe accuracy, dodge, and whether the server currently allows
the pet to be targeted. Both front pets' supported single-hit abilities
include `damage_estimate.hit_chance_pct`. The estimate applies observed
accuracy and dodge changes and subtracts two percentage points for each
level the defender is above the attacker. An untargetable defender gives
a zero chance.

The estimate describes the current front pets and their effects. The
opponent may swap or apply a new effect before the hit. Read the next
[round log](#read-the-battle-log) for the actual result.

On the isolated 18414 realm, Rain Dance raised Steam Vent's estimated
hit chance from 80% to 100%. It returned to 80% after the aura expired.
The lower-level wild Rabbit's Scratch showed the 28-point level penalty,
and the realm reported Dodge adding 100 points of dodge to the active pet.

## Check trap and forfeit rules

During a battle, `pet-battle-state` reports the player's `trap_ability`
from the opening packet. Only use `pet-battle-catch` when `trap_ready`
is true. A trap can be equipped while the opponent is still too healthy.

Before `pet-battle-forfeit`, check `forfeit.penalty_pct` and the
`estimated_loss` and `estimated_health` of each pet in `forfeit.pets`.
The estimate uses each pet's remaining health, rounded down for the
loss. It includes pets that stayed on the back line. If the realm omits
the penalty, `forfeit` is null. Read `pet-lineup` after settlement to
confirm actual health.

In a two-pet test, the opening packet reported Trap (427) and a
10% penalty. With no damage taken that round, a fresh journal after
forfeiting showed 150 → 135 health for the front pet and 142 → 128
for the back pet. Both matched the preview.

## Check which team moves first

Read `initiative` in an active `pet-battle-state` before choosing a move.
The snapshot compares `player_speed` and `wild_speed` for the current
front pets. A speed change or swap can reverse the order next round.

- `speed` predicts `first=player` or `first=wild` for ordinary casts.
- `tie` leaves `first` null. The realm chooses randomly at equal speed.
- `replacement` waits for living front pets. `unknown` means a speed is missing.

Passing, swapping or a round-start effect can change the events you see.
Check `pet-battle-log 1` for what each side actually did.

On an isolated realm the Bombay Cat (speed 33) cast first in rounds
1–3 against a Rabbit (23). The Rabbit sped up to 41 and cast first in
rounds 4 and 5. All five predictions matched the recorded cast order.

## Check active effects

Use `pet-battle-state` between moves. Each pet's `auras` lists active
instances with their source slot, ability ID and name when available.
An aura's ability can differ from the move that caused it. Track an
instance by target slot and `aura_id`. A replacement can arrive before
the earlier instance is removed.

`current_turn` and `turns_remaining` are the last values the realm sent.
The realm sends the duration before decrementing it. A duration of
`-1` has no fixed countdown. An explicit removal still ends it.

`modifiers` shows the last nonzero percentage changes reported for
damage dealt or taken, healing dealt or taken, and speed. For example,
`damage_dealt_pct: -50` on the opponent reduces its outgoing damage.
Zero clears the field. Check `pet-battle-log` for individual state
updates or failed applications.

On an isolated 18414 realm, Rake (492) applied Attack Reduction (537)
to a Small Frog. Power went from 16 to 8 and returned to 16 after
the third round. The duration had read `-1` until removal. In another
battle a Rabbit gained Adrenaline (161) and its speed rose from 28
to 50. On reapplication the realm created instance 3 before removing
instance 2. The Rabbit kept one aura and a single `speed_pct` of 75.

## Check damage types

`pet-battle-find` shows a wild pet's `family_name`. Use `pet-abilities PET_ID`
to see each of your skills' families and base cooldowns before a battle.
During a battle, `pet-battle-state` adds `damage_vs_front` for skills
with a recognized damage effect.

| Field | Meaning |
| --- | --- |
| `slot` | Opposing front pet used for this comparison. |
| `matchup` | `strong`, `neutral` or `weak`. |
| `multiplier` | Base type modifier from the local 18414 damage table. |

The comparison uses the **skill's** family against the defending pet.
For example, Claw is a beast attack. Its base multiplier is 1.5 against
critters and 0.66 against flying pets. Health, critical hits, passives
and other effects can change the actual damage. Check `pet-battle-log`
after the turn for reported damage and flags.

The modifier is null for healing, utility, unrecognized effects or
missing local data. It uses the species, ability, turn and effect DB2
tables and `gtBattlePetTypeDamageMod.dbc` from the same client build.

Two ordinary players on an isolated 18414 realm used Claw against
a Rabbit, a Small Frog and a Chicken. The server reported strong,
neutral and weak damage respectively. The type modifier is independent
of hit chance. One strong attack missed, leaving the Rabbit at 202 health.
The next test hit reduced it to 110.

## Read the battle log

```text
pet-battle-log
pet-battle-log 1
pet-battle-log 20
```

`pet_battle_log` returns the latest three resolved rounds by default,
oldest first. It keeps up to 20 rounds of the current or last battle
until the next battle opens or you disconnect. The first round of
actions is round 1. A fresh battle has no resolved actions yet.

Each `pet_battle_round` event lists effects in server order. Slot numbers
match `pet-battle-state`. A negative `health_change` means health lost.
Use `tags` to check for a miss, critical hit or type advantage. A single
move can have multiple effects. Each health target has an `outcome`.
Damage and healing follow the actual change. A zero change with a miss,
block, dodge, reflect or immunity flag reports that failure. A zero
change alone reports `unchanged`. The original `flags` remain available.
A failed attack can carry hit and critical bits on this realm, so
`tags` suppresses those two labels when failure bits are present.

Use the trap target's `caught` field for an individual throw and the
final result for the capture count.

The effect ID comes from the server. To identify the skill, WoWCli
follows `BattlePetAbilityEffect.db2` through `BattlePetAbilityTurn.db2`
to `BattlePetAbility.db2`. Missing data leaves unknown IDs or names null.
The snapshot also reports current `speed` and `power` from the opening
packet and subsequent stat updates.

On an isolated build 18414 realm, Rake reduced a Small Frog's health
from 199 to 160. Healing Wave restored it to 199 in the same round.
The log showed both changes. The fourth round included a failed throw
and the fifth a successful one. The final result and journal confirmed
one new frog. A separate Rabbit fight showed strong hits and a critical
hit. The next encounter began with an empty log.

In a repeat check, a Claw with `flags=5122` left the Rabbit at 202 HP.
The log reported `miss` and `strong`, with no hit. In another battle,
Claw took a Small Frog from 92 to 15 HP and Healing Wave brought it back
to 76 in round 3. The two targets reported `damage` and `healing` in
that order.

## Choose a move

```text
pet-battle-state
pet-battle-cast Rake
pet-battle-state
pet-battle-cast 429
```

An active `pet_battle_snapshot` includes `commands`. Each string is one
candidate input for this turn. Choose one, then check the next state.
This list uses the observed pet health, input flags, cooldowns, lockdowns
and trap status. The realm has the final say. The list has no preferred
action. Forfeiting can cost pet health.

For example, a cat with Claw (429) and Rake (492) can start with either.
While Rake cools down only Claw is offered for casting. A premature
`pet-battle-cast Rake` returns a local error without submitting a move.
Use the full ability name from your local `BattlePetAbility.db2` in the
current language. Names are case-insensitive and can contain spaces.
The numeric IDs in `commands` also work without local ability names.

During an automatic multi-turn cast the list can be empty. Use
`wait 0.5` and read the state again. When a new pet is required, the
list includes only living replacements and the option to forfeit.

On an isolated 18414 realm, two players cast `rAkE`. Repeating
`Rake` or `492` during cooldown left the whole snapshot unchanged.
For one player the skill reappeared on turn four and worked again.
In a separate encounter, a defeated front pet left only a swap and
forfeit in the list. The replacement weakened the Rabbit and the
trap appeared among the choices. A capture was confirmed in the journal.

## Pass a turn

Build 18414 uses the same move for passing and swapping. A pass explicitly
selects the current slot, including slot zero on the wire. A forced
replacement still requires `pet-battle-swap SLOT` with a living bench pet.
Check the next `pet_battle_state` or the final result before sending a move.

Two ordinary players on the isolated 18414 realm each passed the opening
turn against a Rabbit. Both pets stayed in slot one. The Siamese lost
30 health and the Bombay lost 32 while both Rabbits remained at full health.
Both players then used ability 429 and won their respective battles.

## Protocol flow

| Step | Opcode | Notes |
| --- | --- | --- |
| Request a wild battle | `CMSG_PET_BATTLE_REQUEST_WILD` (`0x06C5`) | Sends the wild creature GUID and the terrain positions occupied by the players' side and the wild pet. |
| Confirm battle layout | `SMSG_PET_BATTLE_FINALIZE_LOCATION` (`0x082E`) | Returns the origin, both teams, and optional location result and facing. |
| Receive the lineup | `SMSG_PET_BATTLE_INITIAL_UPDATE` (`0x0E1E`) | Decodes both teams, front pet indices, abilities, levels, quality, and health. |
| Confirm the front pet | `CMSG_PET_BATTLE_SET_FRONT_PET` (`0x1A07`) | Carries the zero-based team index, also used to replace a defeated front pet. |
| Receive the first round | `SMSG_PET_BATTLE_FIRST_ROUND` (`0x0613`) | Provides the initial input and trap flags. |
| Submit a turn | `CMSG_PET_BATTLE_INPUT` (`0x17BA`) | Presence bits control the optional ability and replacement indices. Moves include cast, pass/swap, trap, and forfeit. |
| Receive round updates | `SMSG_PET_BATTLE_ROUND_RESULT` (`0x0C1A`) | The client updates health, trap status, cooldowns, and active pets. |
| Read the settlement | `SMSG_PET_BATTLE_FINAL_ROUND` (`0x1C2F`) and `SMSG_PET_BATTLE_FINISHED` (`0x04BB`) | Settlement gives the winner and per-pet capture bits. Read the journal again to verify persistence. |
| Start rejected | `SMSG_PET_BATTLE_REQUEST_FAILED` (`0x022F`) | The server supplies a reason code. |

Protocol reference from LoA-Pandaria-Playerbots at the migration revision.
[Input and wild request handler](https://github.com/oiuv/LoA-Pandaria-Playerbots/blob/847d6744e6f82735d73d8bef3f25cb7bde581e3e/src/server/game/Handlers/BattlePetHandler.cpp#L536) · [Battle packet writers](https://github.com/oiuv/LoA-Pandaria-Playerbots/blob/847d6744e6f82735d73d8bef3f25cb7bde581e3e/src/server/game/BattlePet/PetBattle.cpp#L987)

## Live check · 2026-12-08

- Used the level-11 character 雪风 with two battle pets in the loadout. The collection held 14 pets
  before the encounter.
- Approached a level-1 rare Rabbit, species 378 and creature entry 61080, and started a wild
  battle. One attack reduced the Rabbit from 154 to 34 health. The realm then enabled the trap.
- The second trap attempt succeeded. The realm reported a player win and one capture.
- Logged out, logged back in, and confirmed the new Rabbit remained in the 15-pet collection with
  `quality=3`. Both logouts were confirmed.
- The live encounter covered opening, front pet confirmation, a cast, two trap attempts,
  settlement, and persistence. Pass, swap, and forfeit were not exercised in that encounter.

[Pet Journal reference](battle-pet-journal.md)

On the same level 11 test character, swapping the two occupied slots and restoring the original lineup both produced the expected journal state.

## Round and settlement live check

On an isolated 18414 realm, a Siamese ended a fight at level 2 with
55 XP. In the next battle, Rake (492) showed two turns of cooldown,
then one. The victory took the cat to level 3 with 236/236 health and 0 XP. A Bombay that
forfeited a separate battle went from 160 to 144 health. All three results
matched the journal.

Level 3 unlocked the second slot and the trap on this realm. In the
next encounter the player switched to the second cat, passed with it
and switched back. A Rabbit at 9/197 health enabled the trap. The final
packet reported one capture and the cats ended with 22 and 33 XP. A new
login confirmed both totals and the level 2 Rabbit in the journal.

In another encounter the front pet reached zero health. Input flags
were 12. Passing was rejected without consuming a turn and
`pet-battle-swap 2` brought the remaining cat forward.

## Wild target live check

Two ordinary characters on an isolated 18414 realm searched near Goldshire.
The first selected the Rabbit 83.77 yards away while another was 70.41 yards
away. The server returned the requested individual, species 378, level 1.
The second character could still challenge a Chicken by entry 62664.
In a separate run the second character walked 21 yards toward a Rabbit
before the first started a battle with it. The walk stopped without starting
a different encounter. Both players used the normal forfeit action.

## Training and healing live check

The 5.4.8 build 18414 test realm used two ordinary Alliance accounts. Each account started with
training locked and two pets in its journal, one injured and one at zero health. Marcus Jensen
(63014) charged the trainer's quoted 902 copper, unlocked the first slot, and taught all three
training spells. Training and the recovered health were still present after relogging.

Revive Battle Pets, one Battle Pet Bandage, and Oriana's healing option (NPC 72005, menu 15753,
option 0) each restored both pets to full health in independent trials. Oriana charged 1000
copper. Repeating the commands with a healthy journal consumed no items or money.
