# Contacts

Run `contacts` in an interactive session to read the character's
friend and ignore lists. The `contacts` event includes character names
when the realm can resolve them, GUIDs, notes, and relationship flags.
Friend entries show whether the player is online. Online entries also
show the area ID, level, and class ID.

| Command | Effect |
| --- | --- |
| `friend-add NAME` | Add a character on this realm to the friend list. Repeating it preserves the existing note. |
| `friend-remove NAME_OR_GUID` | Remove the friend entry. |
| `ignore-add NAME` | Add a character on this realm to the ignore list. |
| `ignore-remove NAME_OR_GUID` | Remove the ignore entry. |
| `contact-note NAME_OR_GUID "NOTE"` | Set a note of up to 48 characters. Use `""` to clear it. |

The `contact_result` event reports the operation's outcome and the
realm's result code when one was received. For an `unconfirmed` result,
run `contacts` to check the current list. Friend sign-in and sign-out
notifications arrive as separate `contact_presence` events.

## Build 18414 protocol

The realm returns `SMSG_CONTACT_LIST` after a list request and
`SMSG_FRIEND_STATUS` for friend and ignore changes, including
online notifications. WoWCli resolves names through the ordinary
player name query. It reads a fresh list to confirm changes to
membership and notes.

## Live check

Two ordinary test characters added and removed each other by name,
including a Chinese character name. The realm reported online and
offline transitions. A note containing Chinese text and a space
survived a duplicate friend request and reconnecting. The friend and
ignore flags were both present after reconnecting. Removing the ignore
entry preserved the friend and its note. Both test contact lists were
restored and checked after signing in again.
