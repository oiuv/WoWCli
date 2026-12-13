# Choose a character

Configure the [realm and account](../../README.md#pointing-it-at-a-server)
first. Run the commands below from the project root, outside a play session.
Use `exit` to [log out](../session-recovery.md#exit-and-relog) before
connecting again with the same account.

## Check the roster

```powershell
python -m wowcli --cmd characters
```

The `characters` event lists names, levels, race and class IDs, GUIDs and
`can_enter`. An empty list is valid for a new account. To play an existing
character, pass its name or GUID as `--char`.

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
python -m wowcli --cmd play --char Testone --interactive
```

Wait for `CHAR_CREATE_SUCCESS` before logging in. If creation times out,
check the roster before retrying. During play, use `characters` and
`character-switch NAME_OR_GUID` to [switch characters](../../README.md#interactive-gameplay).
