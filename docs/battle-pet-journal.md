# Battle Pet Journal · 5.4.8 (18414)

The `pet-journal` step reads the account's Battle Pet Journal through a normal logged-in
player session. It reports the collection and all battle loadout slots, including locked or
empty slots. This operation is separate from the combat-pet commands for hunters and warlocks.

```powershell
python .\headless.py --cmd play --host 'realm.example' --account 'YOUR_ACCOUNT' --step pet-journal
```

Set `MOP_PASSWORD` in the current process as described in the [connection settings](../README.md#pointing-it-at-a-server).

## Protocol

| Direction | Opcode | Payload |
| --- | --- | --- |
| Client → server | `CMSG_BATTLE_PET_REQUEST_JOURNAL` (`0x0A23`) | Empty. |
| Server → client | `SMSG_BATTLE_PET_JOURNAL` (`0x1542`) | Pet and slot bit headers, followed by slot records, pet records, and a reserved 16-bit trailer. |

- The pet count uses 19 bits. The pet headers encode GUID byte masks, the nickname length in
  UTF-8 bytes, and presence flags for quality, breed, and flags.
- A slot-enabled bit precedes the 25-bit slot count. The server writes three slot records in
  this protocol variant. Each record has a GUID mask and an unlock bit. Packed GUID bytes
  appear in packet-specific order using the build's usual XOR-by-one encoding.
- The slot index in the payload starts at zero. WoWCli reports slot numbers starting at one.
  A `pet_id` of zero represents an empty slot. A collection pet's `species` is a BattlePetSpecies
  ID. Its `creature` field is a creature template ID.

The layouts and IDs come from the corresponding server handlers at the migration revision.
[Journal packet writer](https://github.com/oiuv/LoA-Pandaria-Playerbots/blob/847d6744e6f82735d73d8bef3f25cb7bde581e3e/src/server/game/BattlePet/BattlePetMgr.cpp#L589) · [Request handler](https://github.com/oiuv/LoA-Pandaria-Playerbots/blob/847d6744e6f82735d73d8bef3f25cb7bde581e3e/src/server/game/Handlers/BattlePetHandler.cpp#L280)

## WoWCli events

- `battle_pet_journal` carries `status=ok` and the `pets` and `slots` counts. A missing or malformed
  response produces `status=timeout` or `status=invalid` and ends the step with an error.
- `battle_pet_slot` carries the one-based `slot`, `pet_id`, and `unlocked` (0 or 1).
- `battle_pet` carries the pet ID, species, creature template, display ID, JSON-escaped nickname,
  level, quality, breed, flags, health, max health, power, speed, and XP.

## Verification

The offline fixture contains two pets, a UTF-8 nickname, an occupied slot, and locked slots.
It exercises optional fields plus truncated and oversized responses.

Live player sessions returned an empty collection and three locked slots. See the [playtest record](playtests/2026-12-08-aldric.md).

```powershell
python -B -m unittest discover -s tests
```

See [wild pet battles](wild-pet-battle.md) for opening a battle, round actions, captures, and settlement.
