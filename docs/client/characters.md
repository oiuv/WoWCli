# Choose a character

Configure the [realm and account](../../README.md#pointing-it-at-a-server)
first. Run the PowerShell commands from the project root, outside a play session.
Use `exit` to [log out](session-recovery.md#exit-and-relog) before
connecting again with the same account.

## Check the roster

```powershell
python -m wowcli --cmd characters
```

The `characters` event lists names, levels, gender, race and class IDs, GUIDs and
`can_enter`. An empty list is valid for a new account. To play an existing
character, pass its name or GUID as `--char`.

## Choose a login character

```powershell
python -m wowcli --char first-ready
```

Use an explicit name, full decimal GUID or numeric `counter` to keep a script
on a particular character. Names ignore case. All three selectors must match
the current account roster. Neither a missing entry nor a blocked entry
will fall back to a different character.

- `auto` (default) and `0` keep the first listed character, even when it is
  blocked. In that case entry stops.
- `first-ready` chooses the first entry with `can_enter=true`. Use it only
  when playing any available character is appropriate.
- `relog` and [connection recovery](session-recovery.md) check the selected
  character's GUID again. They never switch to another character automatically.

The `character_selection` event reports `selected`, `empty`, `not_found`
or `unavailable`. Only `selected` sends a login request. Wait for `login`
or `session_ready` before treating entry as confirmed. Check the
`entry_restrictions` array on each roster row for pending renames,
customization, faction or race changes, transfers and locks.

## Complete a required rename

Use this when `--cmd characters` shows `rename_required` as the character's
only entry restriction. Exit the play session first. Choose the new name
carefully. This command changes the character on the realm.

```powershell
python -m wowcli --cmd rename --char Oldname --new-name Newname
```

Pass the current name, GUID or counter explicitly. Automatic selectors and
the default character from the environment cannot choose a rename target.

Read `character_rename_result`. A `renamed` result (exit 0) contains the
realm's spelling in `name`. A `confirmed` roster means the same GUID
now has the new name and the rename requirement has cleared. If the roster
is unconfirmed, run `--cmd characters` before logging in.

For `not_sent` or `rejected` (exit 1), check `reason` and the realm's
`code` when present. The realm can reject a taken name with the generic
`CHAR_CREATE_ERROR` code, which does not identify a unique cause.
For `unconfirmed` (exit 2), check the roster before trying again.

## Delete a character

Choose the character from the current account by name or GUID. First preview
the roster name, level and GUID. To submit deletion, confirm using the exact
name from the preview. The realm controls whether deletion can be recovered.

```powershell
python -m wowcli --cmd character-delete --char Valdarin
python -m wowcli --cmd character-delete --char Valdarin --confirm-name Valdarin
```

In a play session, use `character-delete Valdarin` for a preview or
`character-delete Valdarin confirm=Valdarin` to submit. Switch to another
character before deleting the active one. For a confirmed request, the
session logs out, verifies the target again at character selection, and
restores the original character when the request finishes.

Read `character_delete_result`. A `deleted` result means the selected GUID
is absent from the refreshed roster. `rejected` reports the realm response.
If the result is `unconfirmed`, refresh the roster before deciding whether
to try again.

On an isolated build 18414 realm, an ordinary account removed one disposable
character from the selection screen and another from a play session. Both
GUIDs disappeared from the roster. The play session returned to the original
character, whose deletion request had been refused while active.

## Check race and class combinations

```powershell
python -m wowcli --cmd character-options --create-race 24
python -m wowcli --cmd character-options --create-class 10
```

During play, use `character-options [race=ID] [class=ID]`. Omit both filters
for the full list. Use `character-options race=24 class=10` to look up a
Pandaren monk without creating one.

The `character_options` event lists `races` with their `class_ids` and a
`classes` table with names. Look for `meets_expansion` on both entries.
The login reply supplies those expansion requirements. Account limits,
realm settings and special class rules still apply at creation.

- `CharBaseInfo.dbc` supplies the combinations. With this table present,
  `combination_count=0` means the filter matched no local combination in
  the realm's lists. Faction-specific Pandaren entries are excluded.
- `ChrRaces.dbc` and `ChrClasses.dbc` supply names. If a table is missing
  or unreadable, `status=partial` lists it under `missing_tables`. Missing
  combination data leaves `class_ids` and `combination_count` at `null`.
- If the login reply lacks a readable race and class list, the query returns
  `unavailable`. Other gameplay commands remain usable.

## Choose a character appearance

Request appearance choices by specifying a race and sex. Include the class
when creating a death knight to include their additional skin and face options.

```powershell
python -m wowcli --cmd character-options --create-race 1 --create-class 1 --create-gender 0
python -m wowcli --cmd create --create-name Valdarin --create-race 1 --create-class 1 --appearance skin=2 face=3 hair-style=4 hair-color=3 facial-hair=2
```

During play, use `character-options race=1 class=1 gender=0` and
`create Valdarin 1 1 0 skin=2 face=3 hair-style=4 hair-color=3 facial-hair=2`.

The `character_options` event's `appearance` object gives face IDs by skin
and color IDs by hairstyle. Choose a face from `faces_by_skin` for the chosen
skin and a color from `colors_by_hair_style` for the chosen style. Choose the
`facial_hair` ID separately. Depending on the model, this field can represent
beards, earrings, horns, or other facial features. If only one ID in a pair
is given, the command fills in the lowest compatible ID for the other.

Custom choices require `CharSections.dbc` and `CharacterFacialHairStyles.dbc`
from build 18414. A missing table or invalid combination stops the creation
before any logout or creation request. Omitting all appearance options uses
the default appearance.

The creation result records the IDs sent under `appearance_requested` and
the IDs from the realm's roster under `character.appearance`. Check
`appearance_confirmed` to see whether they match. The `characters` command
also includes each character's appearance.

On an isolated build 18414 realm, an ordinary account created a human
warrior from the command line and a Pandaren monk from an active session.
The realm returned the requested IDs for both characters, and the IDs
were still present after relogging. An incompatible face selection
left both the roster and the active session intact.

## Preview a name

```powershell
python -m wowcli --cmd character-name --create-race 24 --create-gender 1
```

This asks the realm for one female Pandaren name. Run it again for another
draw. The realm chooses the spelling and language. Previewing a name leaves
the roster unchanged. It neither reserves the name nor checks its availability.

Use gender `0` for male (default) or `1` for female. Use the creation race ID
even if the character will later join a faction.

| Race | ID | Race | ID |
| --- | --- | --- | --- |
| Human | 1 | Orc | 2 |
| Dwarf | 3 | Night elf | 4 |
| Undead | 5 | Tauren | 6 |
| Gnome | 7 | Troll | 8 |
| Goblin | 9 | Blood elf | 10 |
| Draenei | 11 | Worgen | 22 |
| Pandaren (neutral) | 24 | | |

Read the `character_name` event's JSON `data`. It includes `race`,
`gender`, `status` and `name`. Only `suggested` contains a name. An
empty or declined suggestion returns `unavailable` (exit 1). A missing
or malformed reply returns `unconfirmed` or `invalid_reply` (exit 2).

## Create and enter

Choose the name explicitly. The following commands create a new orc
warrior and then enter the world on that character.

```powershell
python -m wowcli --cmd create --create-name Testone --create-race 2 --create-class 1
python -m wowcli --char Testone
```

Wait for `CHAR_CREATE_SUCCESS` before logging in. If creation times out,
check the roster before retrying. During play, use `characters` and
`character-switch NAME_OR_GUID` to [switch characters](../../README.md#interactive-gameplay).

## Create during a session

Run `create NAME RACE CLASS [GENDER] [FIELD=ID ...]` while playing to add a
character to the current account. The client logs out to character selection, waits for
the creation reply and logs the original character back in. Outside a rest
area this can take at least 20 seconds. Wait for `character_create_result`
and check `previous_restored` before continuing.

```text
create Lyrielle 1 8 1
characters
character-switch Lyrielle
```

The example creates a female human mage. Only run the last command if
`status` is `created` and `roster` is `listed`. Both creation commands
report the same result fields.

| Status | How to proceed |
| --- | --- |
| `created` | When `roster` is `listed`, use `character.name` or `character.guid` to switch. For `not_listed` or `unconfirmed`, use `characters refresh` to check the list again. |
| `rejected` | Read `code` and `reason`. For example, code 50 means `CHAR_CREATE_NAME_IN_USE`. |
| `not_sent` | Check `reason` and `logout`. A failed logout prevents the creation request. |
| `unconfirmed` | The connection closes if the client cannot confirm creation before reentry. Check `--cmd characters` before retrying. |

A failed reentry leaves the creation status intact. A `created` result with
`previous_restored=false` means you should reconnect and check the roster.

`characters` shows the cached list. `characters refresh` returns to selection,
loads the roster and reenters the same character. Both mark the active
character with `active=true`. If you switch away during a new character's
introduction, the client finishes the pending cinematic or movie before it
asks the realm to log out. Use [`cutscene status`](../gameplay/quest-progress.md#cinematics-and-movies)
to inspect the current character's introduction and other recent playback.
