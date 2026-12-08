# Wild pet battles · 5.4.8 (18414)

WoWCli can walk to a visible wild pet, enter the battle, submit player actions, and read
the server's round and final results. Wild battles use the ordinary player session and
the account's existing Pet Journal loadout.

## CLI steps

| Step | Behavior |
| --- | --- |
| `pet-battle-start [CREATURE_ENTRY]` | Select the nearest visible wild pet, approach it, request a battle, and confirm the server-selected front pet. |
| `pet-battle-cast ABILITY_ID` | Submit a skill from the active pet's ability list. |
| `pet-battle-pass` | Pass the turn. |
| `pet-battle-swap SLOT` | Swap to a living player-side pet. Use the one-based battle slot from the team event. |
| `pet-battle-catch` | Attempt a capture while the server allows the trap. |
| `pet-battle-forfeit` | Request an ordinary forfeit, which can carry the server's health penalty. |
| `pet-journal` | Re-read the collection after a capture or a new login. |
| `pet-lineup` | Read owned pets and unlocked loadout slots as JSON. |
| `pet-equip SLOT PET_ID` | Assign an owned pet to an unlocked slot and confirm the change in the journal. Slots are numbered 1 to 3. |

Keep battle actions in the same login using `--step` or `--script`. The `pet_battle_entry` events
identify the pets and their abilities. `pet_battle_state` reports health, wild quality, whether
the trap is enabled, and the next round number. The `pet_battle_finished` event records the
server's winner and capture count.

## Protocol flow

| Step | Opcode | Notes |
| --- | --- | --- |
| Request a wild battle | `CMSG_PET_BATTLE_REQUEST_WILD` (`0x06C5`) | Sends the wild creature GUID and the terrain positions occupied by the players' side and the wild pet. |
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
