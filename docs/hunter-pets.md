# Hunter pets and the stable

Use `combat-pet` to inspect the currently summoned combat pet. It reports the world GUID,
pet ID, level, health, and the action bar received from the realm. For a hunter, the saved
name and slot come from the observed pet roster.

| Command | Use |
| --- | --- |
| `hunter-pets` | Read the observed pet roster and unlocked active slots. |
| `hunter-tame CREATURE_ENTRY` | Approach a living creature and cast Tame Beast. Dismiss the current pet first. |
| `hunter-call SLOT` | Call the pet in the specified active slot, numbered 1 to 5. |
| `hunter-dismiss` | Dismiss the active hunter pet while retaining it in the roster. |
| `stable-list NPC_ENTRY` | Approach a stable master and read the current stable list. |
| `stable-move NPC_ENTRY PET_ID active:N\|stable:N` | Move a pet to a slot. Moving onto an occupied slot swaps the two pets. |

Run `nearby 60 kind=unit` to find creature and stable master entry IDs.
The list returned by `stable-list` has the permanent pet IDs used by `stable-move`.
Each hunter has up to five active slots, unlocked by the Call Pet spells, and 50 stable slots.
When moving a summoned pet into the stable, the server dismisses that pet.
Re-read the roster with `hunter-pets` or `stable-list` after an unconfirmed action.

## Build 18414 protocol

| Direction | Opcode | Observation |
| --- | --- | --- |
| Client → server | `CMSG_LIST_PETS` (`0x02CA`) | Packed stable master GUID. |
| Server → client | `SMSG_PET_STABLE_LIST` (`0x1613`) | 19-bit count, byte lengths for pet names, followed by pet rows and packed GUID bytes. |
| Client → server | `CMSG_SET_PET_SLOT` (`0x10A7`) | Permanent pet ID, zero-based destination slot, and packed stable master GUID. |
| Server → client | `SMSG_PET_STABLE_RESULT` (`0x14BE`) | One-byte movement result. |
| Server → client | `SMSG_PET_TAME_FAILURE` (`0x040E`) | Tame failure reason. |

The saved slot boundaries on the wire are 0–4 for active slots and 5–54 for stabled pets.
The CLI confirms a move against a fresh list from the same stable master. A swap also
requires the other pet to appear in the original slot. The summon and tame commands
confirm the active pet through the player's summon GUID and the resulting unit fields.

`hunter_pets` reports the roster, `combat_pet` reports the active pet, and
`hunter_stable` and `hunter_pet_result` report action results.

## Live check

A normal Alliance hunter on an isolated 5.4.8 realm tamed a Stonetusk Boar (113) and a
Forest Spider (30). The observed pet IDs matched the roster, and each summoned pet
exposed its own action bar. The hunter dismissed the boar and called it again from
active slot 2.

At Jenova Stoneshield (11069) in Stormwind, placing the summoned boar in stable slot 1
dismissed it. Moving the summoned spider to the same stable slot returned the boar to
active slot 2. The hunter then moved the spider to active slot 5 and called it.
After reconnecting, the stable showed both pets in the expected slots and the spider
was still the active pet.
