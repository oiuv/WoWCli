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

## Send a message

Choose the audience before sending. Use `say TEXT` for nearby players,
`party TEXT` for the party, `raid-chat TEXT` for the raid, or
`guild-chat TEXT` for the guild. Each command sends a real message on
the active character.

## Roleplay speech

Use `me TEXT` to describe an action in your own words. Write the part that
follows your character's name. For a built-in gesture, use a
[text emote](#text-emotes) such as `emote wave`. Use `yell TEXT` to call
out over a wider area in your character's language. Both commands broadcast
to nearby players.

```text
me unfolds a weathered map and points north.
yell Meet at the bridge!
```

Use one line of up to 255 UTF-8 bytes. Avoid a leading `.` or `!`, which
the realm can interpret as a command. `chat_sent` records the send.
`speech_result` reports the action, text and status. A matching echo from
your character within three seconds gives `confirmed`. If the status is
`unconfirmed`, check the chat before repeating the line. Other players may
have heard it.

Two ordinary characters on an isolated build 18414 realm exchanged English
and Chinese actions and shouts. Each sender saw the matching echo and each
recipient received the original message with the correct sender and type.

## Player whispers

| Command | Effect |
| --- | --- |
| `whisper NAME TEXT` | Send a private message to a character. |
| `reply TEXT` | Reply to the last player who whispered to you during this session. |
| `whispers [NAME_OR_GUID]` | Read the current session's most recent 100 incoming and confirmed outgoing whispers. A name or GUID filters the list. |

A `whisper_message` event includes the direction, correspondent GUID,
and message text. The player name is present when the client has resolved it.
The history query resolves names through the realm when needed. The history is
held in memory for the current session. When `--event-log` is in use,
the event log also contains the message text.

The `whisper_result` reports `confirmed` when the realm echoes the
message to the sender. It includes the journal message ID and recipient GUID.
The realm can return `not_found` or `ambiguous_name`. An
`unconfirmed` result means the client could not match a reply to the send.

## Build 18414 protocol

The realm returns `SMSG_CONTACT_LIST` after a list request and
`SMSG_FRIEND_STATUS` for friend and ignore changes, including
online notifications. WoWCli resolves names through the ordinary
player name query. It reads a fresh list to confirm changes to
membership and notes. Online player search uses `CMSG_WHO` and `SMSG_WHO`.
Inspection uses `CMSG_INSPECT` and matches the `SMSG_INSPECT_RESULTS` target GUID.
Player whispers use `CMSG_MESSAGECHAT_WHISPER`. The realm reports incoming
messages and outgoing confirmations through `SMSG_MESSAGECHAT`. Recipient
lookup failures use `SMSG_CHAT_PLAYER_NOT_FOUND`.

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

Two ordinary characters exchanged a Chinese whisper and a reply on the realm.
Both clients showed matching incoming and outgoing messages and the realm
confirmed both sends. A message to a nonexistent character returned
`not_found`.

## Chat channels

- `join-channel NAME [ID]` joins a custom channel by name or a built-in
  channel by its `ChatChannels.dbc` ID. The realm may return a different
  display name for a built-in channel. Use the returned name in later commands.
- `channels` lists the character's currently observed memberships.
  `channel-members NAME` asks the realm which members are visible to you.
- `channel-say NAME TEXT` sends a message. `channel_message` records both
  incoming messages and the realm's echo of your own message.
  `channel-history [NAME]` reads recent messages observed during this session.
- `leave-channel NAME` waits for the realm to confirm that you left.

Use double quotes around channel names containing spaces. `channel_result`
reports the operation and the realm's result when available. `unconfirmed`
means the client sent a request and received no matching result.

## Guild

Run `guild-info` for your guild's name, level, ranks, announcement, and
member counts. `guild-roster` also lists member names, ranks, online
status, public notes, and professions. Append `online` to show currently
online members. Append `officer` to request officer notes. The client reads the current
rank permissions from the realm before showing officer notes. `guild-permissions`
reports the current rank, rights mask, and guild bank allowances.

| Command | Effect |
| --- | --- |
| `guild-invite NAME` | Invite an online character. |
| `guild-invitation`, `guild-accept`, `guild-decline` | Read or respond to the current invitation. |
| `guild-promote MEMBER`, `guild-demote MEMBER` | Move a member up or down one rank. |
| `guild-rank MEMBER RANK_ID` | Assign an existing rank listed by `guild-info`. |
| `guild-note MEMBER public\|officer TEXT` | Edit a note when the realm grants the relevant permission. Quote a multiword note or use `""` to clear it. |
| `guild-kick MEMBER confirm=1` | Remove a member. |
| `guild-leave confirm=1` | Leave the current guild as a member. |
| `guild-lead MEMBER confirm=1` | Transfer leadership as the current guild leader. |

Use an exact roster name or GUID for `MEMBER`. Invitation acceptance checks the
joining character's guild identity. A declined invite sends a separate notice to
the inviter. Member and rank changes are confirmed by a fresh roster. Notes
are confirmed by the realm's matching update packet. The `guild_member_result`
event distinguishes confirmed changes, permission refusals, and unconfirmed
requests.

`guild_info` and `guild_roster` report `confirmed` after receiving both
the guild profile and the member list. A `partial` result contains the
data the realm supplied. A character without a guild receives
`not_in_guild`.

### Guild member live check

Two ordinary accounts on an isolated 5.4.8 realm exercised invitation delivery,
decline, acceptance, promotion, demotion, and direct rank assignment.
A guild leader set a UTF-8 public note and an officer note. A regular member
could see the public note, and the realm rejected their officer note edit.
The client also withheld the officer-only view for that rank.
Both accounts transferred guild leadership in turn. One note was edited while
its member was offline and remained in the roster after reconnecting.
Kicking a member and a later voluntary departure both cleared the membership
confirmed by the realm.

## Text emotes

Run `emotes wave` to find an emote by name or ID. Names come from the
extracted build 18414 `EmotesText.dbc`. You can send a known numeric ID
without extracted data.

Use `emote wave` for an untargeted gesture. Use `nearby` to find the
GUID of a player or creature, then use `emote salute TARGET_GUID` to
target that unit.

`emote_observed` reports the emote ID, sender and target GUIDs, and the
name when available. `emote_result` is `confirmed` when the realm echoes
your emote with the requested target. If the echo has a different target,
the result is `target_unconfirmed`. Check the quest journal separately
when an NPC uses a gesture as a quest trigger.

## Character animations and poses

Use `emote-animations dance` to search the internal animation names from
`Emotes.dbc`. Play a one-shot gesture with `emote-animate 3` (wave), or
hold a pose with `emote-animate STATE_DANCE` (ID 10). Use
`emote-animate 0` to clear a held pose. Numeric IDs work when the data
table is unavailable.

`emote_animation_result` confirms a one-shot animation from your own
broadcast or a pose from your own observed unit fields. The command
returns `already_active` for a pose that is already set and
`unconfirmed` when the realm sends neither observation during the wait.
Use `emote wave` to include the usual text emote in chat.

`emote-animation-state [NAME_OR_GUID]` shows a visible unit's current
pose and up to ten recent one-shot animations. Omit the target to see
your own state. Find NPC GUIDs with `nearby`. The `emote_animation`
event also reports observed one-shot animations as they arrive.
Repeated identical NPC broadcasts within half a second are grouped
into one observation.

On an isolated build 18414 realm, two ordinary characters confirmed
a wave, observed the same dance pose, and saw that pose clear. A repeated
request for the active pose sent no packet. The second character also
recorded an NPC's talking animation. The built-in `emote wave` command
continued to receive its text-emote confirmation.
