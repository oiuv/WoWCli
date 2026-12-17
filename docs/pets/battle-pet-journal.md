# Battle Pet Journal · 5.4.8 (18414)

The `pet-journal` step reads the account's Battle Pet Journal through a normal logged-in
player session. It reports the collection and all battle loadout slots, including locked or
empty slots. This operation is separate from the combat-pet commands for hunters and warlocks.

```powershell
python -m wowcli --batch --host 'realm.example' --account 'YOUR_ACCOUNT' --step pet-journal
```

Set `MOP_PASSWORD` in the current process as described in the [connection settings](../../README.md#pointing-it-at-a-server).

## Find a pet in your journal

```text
pet-lineup equipped=1 names=1
pet-lineup family=flying quality=rare
pet-lineup species=379 favorite=1
pet-lineup family=critter equipped=0 limit=5
```

Filters combine. Use `species` for a species ID, `equipped` and `favorite`
with 1 or 0, and `family` and `quality` with a name or number. For example,
`quality=3` selects rare pets. Family data comes from `BattlePetSpecies.db2`.
Use `names=1` to request creature names for the returned rows. Each pet's
own `nickname` stays separate.

`total` counts all journal entries and `matched` counts matches before
`limit`. A limit takes the lowest matching journal IDs first. The three
loadout slots stay visible even if the filter excludes their occupants.

In a ten-pet test journal, `equipped=1` returned the Bombay Cat and
Cornish Rex Cat. Five unequipped critters matched, including three Rabbits
and two Squirrels. Two rare Chickens matched both the named flying-family
filter and `species=646 quality=3`. Marking one Squirrel as a favorite
and removing that mark changed its filtered count from zero to one and
back to zero.

## Change the battle lineup

`pet-lineup` and `pet-journal` report the latest `journal_lock` notice for
this character. It starts as `unknown`. The realm normally sends `acquired`
on login. If it sends `denied`, the client blocks journal edits. You can
still read your pets and slots. Finish an active battle before changing
the lineup. Use `pet-battle-swap SLOT` to change the front pet in battle.

```text
pet-lineup
pet-equip 1 PET_ID
pet-lineup
```

Use the journal ID of a battle-capable pet and an unlocked slot, numbered
1 to 3. If the pet already occupies the requested slot, `pet_equipped`
returns `already_equipped` and `request_sent=false`. Otherwise, `equipped`
requires a fresh journal. When `source_slot` is present, its occupant
must now be `previous_pet_id` from the destination. ID `0` means empty.

In an isolated session, two cats traded slots and switched back. Equipping
a recently captured Squirrel replaced the second cat. After restoring
the pair, an attempted edit during a wild battle left both slots intact.
The realm granted the lock on login. The denial path has offline coverage.

## Save a battle lineup

Start play with `--pet-presets FILE` and reuse the file on later logins.
Each preset belongs to the account's journal on the selected realm. It records
occupied battle slots and each pet's unlocked, selected abilities.

```text
pet-preset save wildcatch
pet-preset list
pet-preset apply wildcatch
pet-preset apply wildcatch confirm=1
```

The preview lists the required pets, slot availability and current health.
With confirmation, the client applies each saved slot and ability selection
through the journal and checks the resulting lineup. Empty slots from the
original lineup are omitted. Use `show NAME`, `delete NAME` or repeat `save`
with `replace=1` to inspect, remove or replace a preset.

## Find gaps in the collection

```text
pet-collection state=missing family=critter limit=10
pet-collection state=upgrade
pet-collection state=blue species=55
pet-battle-find 100 collection=upgrade
```

The collection summary compares a fresh account journal with the build 18414
species catalog. `missing` means zero owned, `upgrade` means the best owned
battle pet is below blue, and `blue` includes blue and higher qualities.
The catalog source text, when present, describes original sources. Use the
reported `next_offset` for the next page. A visible wild pet's collection
state describes your existing copies. Its own quality is revealed in battle.

## Journal changes

Run `pet-changes [limit=N]` to read recent `pet_change` notices on this
connection, oldest first. The default is 10. The history holds 50 entries.
Each notice includes `pet_id` and a `kind`:

- `updated` includes the pet's current stats, quality, XP, nickname and
  flags. A notification can announce a newly learned pet.
- `slot` uses a one-based slot and pet ID 0 for an empty slot. A slot
  unlock can trigger this notice, as can removing an equipped pet.
- `removed` identifies the pet that left the journal. The notice alone
  does not distinguish caging from releasing.

Use `pet-lineup` for the current collection and slots. The realm does
not send these notices for every edit. Reading the history makes no
request and leaves the history intact.

In an isolated session, training unlocked slot 1. Learning, caging
and uncaging a Bombay Cat produced an update, a removal and an update
with a new ID. A second, favorited cat named 月影 defeated a wild
Rabbit and reached level 2. The update matched the fresh lineup,
including the nickname, favorite flag, XP and 190/190 health.

## Managing the collection

Use `pet-lineup` to find the pet ID in the collection. A pet ID identifies one owned pet.
Use `pet-cages` to find the item GUID of a carried cage.

| Command | Result |
| --- | --- |
| `pet-rename PET_ID NAME` | Set a nickname of up to 16 UTF-8 bytes. Quote names with spaces or use `""` to clear a nickname. |
| `pet-favorite PET_ID on\|off` | Add or remove a favorite. |
| `pet-abilities PET_ID` | List choices by slot with their names, required levels, and currently selected choices. |
| `pet-ability PET_ID ABILITY_ID` | Select one unlocked choice for its slot. |
| `pet-companion`, `pet-summon PET_ID`, `pet-dismiss` | Read, summon, or dismiss the follow-along pet. Summoning an already active pet keeps it active. |
| `pet-learn-items` | List carried teaching items by GUID, item name, intended species, stack count, and bag position. |
| `pet-learn ITEM_GUID` | Consume a teaching item and add its pet to the journal. |
| `pet-cage PET_ID confirm=1` | Move a cageable pet out of the journal into an item in your bags. |
| `pet-uncage ITEM_GUID` | Use a carried cage and confirm the new collection entry. |
| `pet-release PET_ID confirm=1` | Permanently release an eligible pet. |

Use `pet-learn` with the item GUID reported by `pet-learn-items`. The realm's learning
request removes the entire selected stack. For a result of `split_required`, use
`item-split SOURCE_BAG SOURCE_SLOT DEST_BAG DEST_SLOT 1` to put one item in an empty bag slot,
then use the new item's GUID from `pet-learn-items`. A `species_limit` result reports
the number already owned and the species limit.

Dismiss the pet and switch it out of the battle lineup before caging or releasing it.
A cage stores the species, level, breed, and quality. Uncaging creates a new pet ID and
resets the nickname and journal flags. The realm can reject a cage whose level exceeds
your highest owned pet. Keep a pet of at least that level in the journal if you plan to open
the cage yourself.

Species restrictions and ability choices come from the extracted 18414
`BattlePetSpecies.db2` and `BattlePetSpeciesXAbility.db2`. Commands confirm edits against
the realm's journal, companion object, or bag contents. A result of `unconfirmed` means the
expected change could not be observed. Re-read the journal and bags before retrying.

## Inspect a visible companion

```text
pet-inspect
nearby 30 kind=player
pet-inspect @target
pet-inspect PLAYER_GUID
```

Use `pet-inspect` for your own summoned companion, or supply a visible
player's name, GUID or unit reference. Choose the player who summoned
the companion. A hunter's combat pet is a separate unit.

`pet_inspect` reports the owner's GUID, the companion's world GUID,
journal pet ID, creature entry and name, species, family and nickname.
The species and family require local pet data. An empty nickname on a
`confirmed` reply means the pet uses its default name. `not_observed`
means there is no visible companion to query. `changed` means the owner
or companion left view or changed during the query. Retry after the
new summon appears. `unconfirmed` means no matching reply arrived.

On an isolated realm, the owner and a nearby player both identified
a Bombay Cat (species 40, creature 7385) with no nickname. The observer
then saw `Moonshadow` and `月影` after two renames. Summoning it again
changed its world GUID and preserved the nickname. After dismissal,
the observer got `not_observed` without sending a name query.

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

Collection mutations use the native 18414 opcodes.

| Request | Opcode |
| --- | --- |
| Modify nickname | `0x1887` |
| Set a favorite or select an ability tier | `0x17AC` |
| Toggle a summoned companion | `0x1896` |
| Learn from a teaching item | `0x1540` |
| Cage a pet | `0x1561` |
| Release a pet | `0x18B6` |

The learning request carries the packed GUID of a carried item. WoWCli identifies those items
with `ItemToBattlePet.db2`, `Item-sparse.db2`, and `BattlePetSpecies.db2`. Its
`pet_learn_result` confirms both the disappearance of the selected item and the appearance
of a new pet of the expected species.

The client sends a toggle only when the observed companion state needs to change.
Uncaging uses the normal item-use request on item 82800. Item modifiers 3, 4, and 5 carry
species, packed breed and quality, and level. The confirmed new pet must match those values.

## WoWCli events

- `battle_pet_journal` carries `status=ok` and the `pets` and `slots` counts. A missing or malformed
  response produces `status=timeout` or `status=invalid` and ends the step with an error.
- `battle_pet_slot` carries the one-based `slot`, `pet_id`, and `unlocked` (0 or 1).
- `battle_pet` carries the pet ID, species, creature template, display ID, JSON-escaped nickname,
  level, quality, breed, flags, health, max health, power, speed, and XP.
  Both the journal and `pet-lineup` include `quality_name`. For example,
  [a rare pet](pet-capture.md) has quality 3.

- `pet_abilities` includes the pet's species, level, and slot choices. Skills show their [damage type](wild-pet-battle.md#check-damage-types) and base cooldown in turns. Each choice reports whether it is unlocked and selected.
- `pet_companion` identifies the active pet and world object, or reports an empty or unconfirmed state.
- `pet_cages` lists carried cages and their observed metadata. `pet_collection_result` reports the requested mutation and its confirmed state.

## Verification

The offline fixture contains two pets, a UTF-8 nickname, an occupied slot, and locked slots.
It exercises optional fields plus truncated and oversized responses.

Live player sessions returned an empty collection and three locked slots. See the [playtest record](../playtests/2026-12-08-aldric.md).

An ordinary account on an isolated build 18414 realm verified nickname changes in Chinese,
names with spaces, clearing a nickname, favorite toggles, unlocked ability selection,
companion switching and dismissal, and confirmed release of a disposable wild pet.
The cage round trip preserved species, level, breed, and quality. Reconnecting confirmed the
selected ability and favorite flags, the edited nickname, and the exact pets left in the journal.
The realm's journal and loaded item modifiers confirmed the transfer between the collection and bags.

Two ordinary accounts on the isolated build 18414 realm tested teaching items. The first bought
four Bombay cat carriers from Donni Anthania (6367), learned three pets, and summoned one.
The fourth carrier stayed in the bags after reaching the species limit. The second account
learned from a single Clockwork Gnome and from a Sky Lantern, which uses the summon spell
mapping in the extracted tables. Both journals still matched after reconnecting.
The test realm rejected a split of the two-item Clockwork Gnome stack with inventory
error 32, and WoWCli kept both items and displayed the server's restriction.

The server's player challenge and match confirmation opcodes have no active handlers in this
build. Wild battles continue to use their implemented request and settlement flow.

```powershell
python -B -m unittest discover -s tests
```

See [wild pet battles](wild-pet-battle.md) for opening a battle, round actions, captures, and settlement.
