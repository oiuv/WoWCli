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

## Find online players

Run `who` to see the online characters the realm makes visible to you.
The `who_result` event reports the number of returned rows and includes
the character name, GUID, guild, level, class ID, race ID, and zone ID for
each row. WoWCli adds the zone name when the extracted area table is available.

- `who Aldric min=15 max=25 zone=1519` combines a partial character name,
  a level range, and a zone ID.
- `class=ID[,ID]`, `race=ID[,ID]`, and `zone=ID[,ID]` accept comma-separated IDs.
- `guild="NAME"` filters by partial guild name.
- `text="Stormwind City"` searches character names, guilds, and regions.
  Up to four `text=` filters can be provided. The realm accepts a match to any
  of those text filters.

The realm accepts one query every five seconds. During that interval the client
returns `cooldown` with the remaining time. A `returned` result can be empty.
`unconfirmed` means a list reply did not arrive. The count reflects the rows
returned by the realm, which can limit the list size.

## Inspect a nearby player

Run `inspect Aldric` or `inspect PLAYER_GUID` to read another player's
equipped items and active talent setup. Use `nearby 28 kind=player` to
find nearby character GUIDs. WoWCli sends the request when the character
is visible within 28 yards.

The `inspect_result` event reports equipment by slot, item IDs and
names, enchantments, item modifiers, active specialization, selected
talents, and glyphs. Item, specialization, talent, and glyph names come
from the extracted client tables when available.

A GUID outside the range returns `out_of_range`. A target absent
from the current view returns `unavailable`. `unconfirmed`
means the client did not receive a matching inspection reply.

## Build 18414 protocol

The realm returns `SMSG_CONTACT_LIST` after a list request and
`SMSG_FRIEND_STATUS` for friend and ignore changes, including
online notifications. WoWCli resolves names through the ordinary
player name query. It reads a fresh list to confirm changes to
membership and notes. Online player search uses `CMSG_WHO` and `SMSG_WHO`.
Inspection uses `CMSG_INSPECT` and matches the `SMSG_INSPECT_RESULTS` target GUID.

## Live check

Two ordinary test characters added and removed each other by name,
including a Chinese character name. The realm reported online and
offline transitions. A note containing Chinese text and a space
survived a duplicate friend request and reconnecting. The friend and
ignore flags were both present after reconnecting. Removing the ignore
entry preserved the friend and its note. Both test contact lists were
restored and checked after signing in again.

The Who list returned visible characters on the live realm. A query combining
a name fragment, level 20, Stormwind City, the Warrior class, and the Human
race found Aldric. A Chinese name fragment found the level 5 test character in
Elwynn Forest. The realm also matched Stormwind City as a text filter. The
wrong level and guild filters returned empty results. Aldric disappeared from
the list after signing out. An immediate repeat returned the query cooldown.

In Goldshire, one ordinary character inspected Aldric by name and by GUID.
The four equipped items and the selected Double Time talent matched Aldric's
own equipment and talent views. The reply showed an unset specialization
and six empty glyph slots. A request at 42 yards reported `out_of_range`,
and a request after Aldric signed out reported `unavailable`. The packet tests
also cover a populated specialization, glyph, guild, and equipment modifiers.
