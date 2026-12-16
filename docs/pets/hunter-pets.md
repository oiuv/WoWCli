# Hunter pets and the stable

Use `combat-pet` to inspect the currently summoned combat pet. It reports the world GUID,
pet ID, level, health, and the action bar received from the realm. For a hunter, the saved
name and slot come from the observed pet roster.

| Command | Use |
| --- | --- |
| `combat-pet refresh` | Request the latest reaction and command states. |
| `pet-cooldowns [SPELL_ID]` | Refresh the active spell and category timers. |
| `pet-cast-confirm SLOT\|SPELL [NAME_OR_GUID]` | Check a specific spell request against the realm's reply. |
| `pet-auras` | Show the controlled pet's observed effects, slots and remaining time. |
| `pet-aura-cancel SPELL_ID_OR_NAME` | Request removal of a beneficial pet effect. |
| `pet-move X,Y,Z\|NAME_OR_GUID` | Send the pet to a point and check its observed position. |
| `pet-attack-confirm NAME_OR_GUID` | Wait for fresh damage from this pet against that unit. |
| `pet-stop` | Stop the pet's current attack without changing its reaction mode. |
| `pet-spells [SPELL_ID\|NAME]` | Refresh the combat pet spellbook and inspect assigned slots and autocast. |
| `pet-autocast SPELL_ID on\|off` | Enable or disable automatic casting for a learned pet spell. |
| `pet-bar [SLOT SPELL_ID\|clear]` | Inspect or change slots 4 to 7. |
| `hunter-pets` | Read the observed pet roster and unlocked active slots. |
| `hunter-spec [ferocity\|tenacity\|cunning]` | Inspect or change the active pet's specialization. |
| `hunter-tame CREATURE_ENTRY` | Approach a living creature and cast Tame Beast. Dismiss the current pet first. |
| `hunter-call SLOT` | Call the pet in the specified active slot, numbered 1 to 5. |
| `hunter-dismiss` | Dismiss the active hunter pet while retaining it in the roster. |
| `hunter-rename NAME` | Rename the active pet when its rename flag is available. The realm validates the name. |
| `hunter-mend [preview=1] [wait=SECONDS]` | Start Mend Pet and confirm its healing or glyph cleanses. See [Mend Pet](../gameplay/mend-pet.md). |
| `hunter-revive` | Cast Revive Pet on the active pet and confirm its living state. |
| `hunter-abandon PET_ID confirm=1` | Permanently remove the active pet from your roster. Use the pet ID from `combat-pet`. |
| `stable-list NPC_ENTRY` | Approach a stable master and read the current stable list. |
| `stable-move NPC_ENTRY PET_ID active:N\|stable:N` | Move a pet to a slot. Moving onto an occupied slot swaps the two pets. |

Run `nearby 60 kind=unit` to find creature and stable master entry IDs.
The list returned by `stable-list` has the permanent pet IDs used by `stable-move`.
Each hunter has up to five active slots, unlocked by the Call Pet spells, and 50 stable slots.
When moving a summoned pet into the stable, the server dismisses that pet.
Re-read the roster with `hunter-pets` or `stable-list` after an unconfirmed action.

## Inspect and cancel pet buffs

Run `pet-auras` to see effects on the active pet. Inspect `beneficial`,
`passive` and `remaining_ms`. Names and passive checks use extracted spell
tables. For example, use `pet-aura-cancel Cower` or `pet-aura-cancel 1742`.
For your character's own buffs, use [`aura-cancel`](../combat-state.md).

The client skips harmful effects, known passives and effects it has not
observed. The `pet_aura_cancel_result` event reports the pet GUID, whether
a request was sent and the matching slots before and after. A `removed`
result means the effect disappeared while the same pet was present.
Natural expiry can also clear an effect. Check the time remaining before
testing a cancellation.

A hunter on an isolated realm removed Cower by name and Dash by ID from
a boar. The effects had over five and fifteen seconds remaining. Each
disappeared in under half a second. Repeating either request sent nothing.
A warrior also removed Battle Shout with the character command.

## Free an ally with Master's Call

```text
masters-call preview=1
masters-call @party1
masters-call TARGET_GUID timeout=5
```

Keep your hunter pet active and alive. With no target argument, the spell
targets you. Preview shows the hunter-to-pet, hunter-to-target and
pet-to-target distances along with the visible roots and slows. The
nominal spell range is 40 yards.

Read `masters_call` for the hunter's cast and the pet's separate
immunity auras on itself and the target. Under each recipient,
`removed_movement_impairments` lists effects observed before the cast
that disappeared before their expected expiry.

## Control a creature temporarily

```text
control-undead @target preview=1
control-undead @target
control-undead status
pet-attack-confirm TARGET_GUID
control-undead release
```

Death knights use `control-undead` on eligible undead. Warlocks use
`enslave-demon` on eligible demons. Use `warlock-dismiss` to dismiss an
active summoned demon before enslaving one. The realm checks the target's
level, line of sight and immunities when you cast.

Read `creature_charm` for the creature's GUID, aura and observed control
bar. Send attack and follow orders with the combat pet commands. Release
uses the active temporary charm and waits for the realm to remove it.

## Direct a combat pet

- `pet-attack target=ENTRY` sends the pet to the nearest living creature
  of that entry. With no target, `pet-attack` uses the first attacker.
- `pet-stay` tells the pet to remain in place. Use `pet-follow` to recall it.
- Choose `pet-passive` to direct attacks yourself, `pet-defensive` for a
  defensive response or `pet-assist` to have the pet assist you.

## Stop an attack

Use `pet-stop` when the pet is attacking the wrong target. The `pet_stop`
event reports `stopped` only after the realm broadcasts a stop matching both
the controlled pet and its previous target. Check `target_dead` to see
whether that target was already dead. An idle pet returns `idle` without
sending a packet. A missing reply returns `unconfirmed`.

The pet can acquire another target. To keep it away from combat,
use `pet-passive` and `pet-follow`. On an isolated 18414 realm a hunter
ordered a passive boar to attack training dummy 31146, then ran `pet-stop`.
The reply identified the boar and the living dummy. A second call returned
`idle`. A warrior without a pet received `no_pet`.

## Confirm damage against a specific target

Use `pet-attack-confirm @focus` or supply a visible GUID to choose one
creature among several with the same entry. Use
`pet-attack-confirm target=31146 timeout=5` to choose the nearest
living training dummy of that entry. The default wait is eight seconds.

Read `pet_attack_result` for `pet_guid`, `target_guid` and the last
`observed_target_guid`. Only a new melee or direct spell damage event
from this pet to that target can produce `hit` or `no_damage`. Read
`damage` for the matching combat log row. A target selection alone
leaves the hit unconfirmed. If the pet is already swinging at that
unit, the command waits for a new hit with `request_sent=false`.
A timeout leaves the order in effect. Use `pet-stop` to end the attack.

Use `combat-log @pet type=damage` to review both incoming and outgoing
damage. Match `source_guid` to `pet_guid` for the pet's own hits.
The default combat log is scoped to your character.

On an isolated realm the hunter kept the nearer training dummy selected
while the boar attacked the other dummy via `@focus`. A second request
confirmed a later hit without resending the order. Switching by entry
reported zero damage on the nearer dummy. In three subsequent fights
against 46279, the boar dealt 15 melee hits per fight.

## Move a combat pet

Use `pet-move X,Y,Z [timeout=SECONDS]` on the current map, or
`pet-move @focus` to send the pet to a visible unit's current position.
The latter captures a single point and does not follow a moving target.
Choose nearby, reachable ground. Use `pet-follow` to call the pet back.

In `pet_move_result`, check `control.command` for `move_to` and read
`position` and `distance` separately. The client reports `arrived` when
the order is visible on a fresh bar, any observed movement has finished
and the pet is within 1.5 yards of the destination. A spline position
comes from the movement path and time supplied by the realm. The default
timeout is ten seconds. An unconfirmed order, timeout or loss of control
does not establish arrival.

A local hunter and a second observer saw the same boar reach a point
10 yards ahead, then the monk's position via `pet-move @focus`. The
hunter stayed in place. A 0.45-second wait on a longer move timed out
with 15.28 yards still to travel. The observer later saw the boar within
0.64 yards of that point. `pet-move @self` returned it to the hunter
and `pet-follow` restored the follow order.

## Check pet position and resources

Use `combat-pet` to read the pet's `position`, three-dimensional `distance`
from the player in yards and `target_guid`. A moving pet's position can
come from the current movement spline. The target belongs to the pet and
can differ from your selected target. Use `target-state @pet` for details.

`vitals` contains health, the displayed resource type and the five current
and maximum power slots reported for that unit. For a hunter pet, check
`display_resource=focus` and read `power_slots[0]` and `max_power_slots[0]`.
An unobserved field is null. A refresh requests the pet bar. Resource
values come from unit updates and can change between commands.

On an isolated realm, a boar attacked the focused training dummy 12.5 yards
from the hunter. Focus fell from 100 to 54 after Bite, then rose to 77
and 100 after the stop and follow orders. The target cleared and the boar
returned within 2.62 yards. A different character driving a Demolisher
had no combat pet. The vehicle's 32,400 health appeared in `vehicle-state`.

## Read pet orders

`combat-pet` reads the last observed action bar. After a change, use
`combat-pet refresh` and check `refresh_status=ok` for a new reply.
`control.reaction` describes how the pet responds to combat, for
example `passive`, `defensive` or `assist`. The separate
`control.command` records the order, such as `follow` or `stay`.
Both include their numeric IDs. A missing or stale reply leaves
`control` null on a refresh. The pet's `status` still describes its
presence, independent of the bar request.

Use `target-state @pet` to see what the pet is actually targeting.
In a local check, switching a boar from passive to defensive to assist
preserved `stay`. After a recall and a switch back to passive, a direct
attack on a training dummy left the bar at `passive` and `follow`.
The pet's own target confirmed the attack.

## Check pet cooldowns

Use `pet-cooldowns` for all active timers or `pet-cooldowns 17253` for
Bite. Each query requests a new control bar for the same combat pet.
In `pet_cooldowns`, the longer of `spell_remaining_ms` and
`category_remaining_ms` is reported as `remaining_ms`. These durations
describe the instant the realm prepared the bar.

With `status=ok`, an empty list means no active timer was reported
for the query. It cannot prove range, available focus or cast success.
If no valid reply arrives or the pet changes, `cooldowns` is null.
Use [confirmed pet casts](#confirm-a-combat-pet-cast) to verify execution.

On the local realm, Cower (1742) and its category 1241 both had
44,637 ms left. A later bar reported Cower at 37,900 ms and Bite
at 2,634 ms with no category delay. An immediate Bite returned
`NOT_READY`. Once the filtered list was empty, the same cast
succeeded and the new timer showed 2,632 ms.

## Confirm a combat pet cast

```text
pet-bar
pet-spells
pet-cast-confirm 7 @target
pet-cast-confirm 17253 @focus timeout=4
pet-cast-confirm 1742
```

Check the current bar first. In this example a hunter's boar has Bite
(17253) in slot 7 and Cower (1742) in its spellbook. You can also use a
visible unit name or GUID, `target=ENTRY` for the nearest living creature
of that entry, or `at=X,Y,Z` for a ground spell. The command does not
move the pet into range. Use `pet-attack` or `pet-follow` to position it.

Read `pet_cast_result`. With `status=executed`, inspect `hits` and
`misses` for the actual outcome. A rejection includes the realm's
`reason` and `reason_name`. A timeout or loss of control leaves the
outcome unconfirmed. The client compares the spell, sequence and caster
on success. The pet failure packet contains the spell and sequence.

Check `request_sent` before retrying. A missing pet, stale bar,
non-spell slot, unknown spell or known passive returns without casting.
Use `pet-spells` to request a fresh bar. The original `pet-cast` command
continues to send a control button without waiting for a matching result.

On a local realm, a boar's Bite returned `OUT_OF_RANGE` (100) while the
boar was by the hunter, 16 yards from the training dummy. After
`pet-attack`, Bite hit that same dummy and an immediate repeat returned
`NOT_READY` (70). Slot 5 then applied Cower for six seconds, confirmed
with `pet-auras`. Slot 1 (attack), an unlearned ID and a known passive
did not send casts.

## Inspect pet spells

```text
pet-spells
pet-spells 2649
pet-spells growl
```

Each call asks the realm for the current combat pet's spellbook and
action bar. The optional filter accepts an exact spell ID or part of a
name. `pet_spells.spells` includes learned spells with no action slot.
`action_slots` uses the same 1–10 numbering as `pet-cast`. The realm
reports `autocast` as on or off for toggleable spells. Other spells
have a null value. Names and `passive` come from local client tables
and can be null without them.

Check `status` first. An empty match with `ok` means the filter found
nothing. Other results include `no_pet`, `not_controlled` and
`unconfirmed`. A vehicle's buttons never substitute for a pet spellbook.

On an isolated realm, Growl (2649) matched by ID and name in slot 6.
A boar had 18 spell records each in Cunning and Tenacity. Five spells
differed, including Dash and Charge. Switching back restored the first
list. A second character drove a vehicle (34775), saw two vehicle
actions and no pet spells, used a vehicle action and dismounted.

## Toggle pet autocast

```text
pet-spells 2649
pet-autocast 2649 on
pet-autocast 2649 off
```

Use a spell ID from `pet-spells` with a true or false `autocast` value.
The spell does not need an action slot. `pet_autocast` reports
`unknown_spell` for an unlearned ID, `not_toggleable` for a spell without
a toggle and `unchanged` when the target state already matches.
`changed` requires a fresh spell list from the same pet and matching
button states for any assigned slots. After `unconfirmed`, inspect
`pet-spells` before retrying.

An isolated hunter enabled Growl (2649) in slot 6 and Dash (61684)
off the bar. Both remained enabled after relogging. Disabling them
restored the original spellbook and button states.

## Arrange pet spell slots

```text
pet-bar
pet-spells 61684
pet-bar 5 61684
pet-bar 5 clear
```

`pet-bar` refreshes the four editable spell slots (4–7). Supplying a
slot and spell ID replaces that button and preserves the learned spell's
autocast setting. `clear` removes the button without unlearning the spell.
The command leaves movement and behavior buttons alone. For a spell
already assigned elsewhere, `already_assigned` identifies the existing
slot. Clear that slot before moving the spell.

For wire type 1, the client checks the passive flag in local spell data.
It leaves the previous button in place on `passive_spell` or
`passive_unknown`. `pet_bar.status` reports `assigned` or `cleared`
only after the same pet's refreshed bar confirms the change.

An isolated hunter replaced Cower in slot 5 with Dash. The slot and
enabled autocast survived a relog. Clearing the slot kept Dash learned.
The hunter then restored the previous button and autocast settings.

## Choose a pet specialization

Run `hunter-spec` with a summoned pet to see the current choice and the
three available names. Change it out of combat while both hunter and pet
are alive.

```text
hunter-spec
hunter-spec tenacity
combat-pet
```

| Choice | Specialization ID |
| --- | --- |
| `ferocity` | 74 |
| `tenacity` | 81 |
| `cunning` | 79 |

The active pet in `combat-pet` and `hunter-pets` also shows
`specialization` and `specialization_id`. ID 0 means no selection.
A null ID means that a matching control bar is unavailable.

`hunter_spec.status` reports `changed` when a fresh action bar identifies
the same summoned pet and the requested specialization. Repeating a
choice returns `unchanged`. If the result is `unconfirmed`, check
`combat-pet` before trying again.

After a confirmed switch, read `hunter_spec.spell_changes.learned` and
`removed` for the difference between the previous and final spellbooks.
Each row uses the same fields as `pet-spells`. A slot or autocast change
alone does not count. If the final specialization notice is missing, the
comparison stays `null`. Use `pet-spells` to request a fresh snapshot.

During play, `pet_spell_change` reports `kind` (`learned` or `removed`) and
`spell_ids` as each notification arrives. The realm can send several
notifications during a single switch and includes no pet identity in them.

On an isolated realm, a level 90 hunter's boar initially had ID 0.
The hunter selected Ferocity, Tenacity and Cunning in that order.
Each repeat returned `unchanged`. After logout and login, the same
permanent pet still had Cunning (79).

A second run compared each switch with a fresh `pet-spells` response.
Ferocity to Tenacity added five spells and removed four. Tenacity to Cunning
added five and removed five. Both switches temporarily removed and relearned
spell 20782, which stayed out of the final differences. Repeating Cunning
emitted no skill changes.

## Build 18414 protocol

| Direction | Opcode | Observation |
| --- | --- | --- |
| Client → server | `CMSG_PET_SPELL_AUTOCAST` (`0x06F0`) | Spell ID, pet GUID mask, enabled bit and packed GUID bytes. |
| Client → server | `CMSG_PET_SET_ACTION` (`0x12E9`) | Zero-based slot, packed action and packed pet GUID. |
| Client → server | `CMSG_REQUEST_PET_INFO` (`0x135B`) | Empty payload. The response refreshes the active control bar. |
| Client → server | `CMSG_LEARN_PET_SPECIALIZATION_GROUP` (`0x1463`) | Selection index 0, 1 or 2 followed by the packed pet GUID. |
| Server → client | `SMSG_PET_SPELLS_MESSAGE` (`0x095A`) | The pet GUID, action bar, family and specialization identify the active choice. |
| Server → client | `SMSG_PET_LEARNED_SPELL` (`0x0282`), `SMSG_PET_REMOVED_SPELL` (`0x1CAE`) | 22-bit count followed by 32-bit spell IDs. |
| Server → client | `SMSG_SET_PET_SPECIALIZATION` (`0x060F`) | 16-bit specialization ID sent after the final control bar. |
| Client → server | `CMSG_LIST_PETS` (`0x02CA`) | Packed stable master GUID. |
| Server → client | `SMSG_PET_STABLE_LIST` (`0x1613`) | 19-bit count, byte lengths for pet names, followed by pet rows and packed GUID bytes. |
| Client → server | `CMSG_SET_PET_SLOT` (`0x10A7`) | Permanent pet ID, zero-based destination slot, and packed stable master GUID. |
| Server → client | `SMSG_PET_STABLE_RESULT` (`0x14BE`) | One-byte movement result. |
| Server → client | `SMSG_PET_TAME_FAILURE` (`0x040E`) | Tame failure reason. |
| Client → server | `CMSG_PET_RENAME` (`0x0A32`) | Permanent pet ID and the new name. |
| Client → server | `CMSG_PET_NAME_QUERY` (`0x1C62`) | The permanent pet ID and summoned object GUID. |
| Server → client | `SMSG_PET_NAME_QUERY_RESPONSE` (`0x0ABE`) | Name and permanent pet ID. |
| Client → server | `CMSG_PET_ABANDON` (`0x07D0`) | The GUID of the currently summoned pet. |

The saved slot boundaries on the wire are 0–4 for active slots and 5–54 for stabled pets.
The CLI confirms a move against a fresh list from the same stable master. A swap also
requires the other pet to appear in the original slot. The summon and tame commands
confirm the active pet through the player's summon GUID and the resulting unit fields.
Renaming uses a fresh name query. Abandoning requires a fresh roster in which the selected
pet ID is absent. Mend Pet (136) and Revive Pet (982) confirm the action using the actual
summoned pet's updated health and the realm's cast response.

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

### Care and abandonment

A normal hunter on the isolated 18414 realm renamed a newly tamed boar to Bristlehide.
The realm rejected a numeric name first and disabled another rename after the valid one.
Mend Pet raised the boar's observed health after an injury. Revive Pet restored the same
pet after its health reached zero. A separate tamed spider was abandoned after its ID
and explicit confirmation were supplied. Reconnecting preserved the boar's name and
health and confirmed that the spider was absent from the roster.
