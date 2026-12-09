# Dungeon Finder

| Command | Result |
| --- | --- |
| `lfg-list [ID_OR_NAME]` | Show the realm's random queues, active seasonal entries, and Raid Finder wings for the character. |
| `lfg-locks [ID_OR_NAME]` | Show the realm's current Dungeon Finder restrictions for the character. |
| `lfg-party-locks [ID_OR_NAME]` | Show the restrictions reported for other connected members of the active group. |

Search by Dungeon Finder ID or a case-insensitive name fragment. The client
reads names and difficulty IDs from `LfgDungeons.dbc` in the extracted data.
Numeric queries work without that table. A Dungeon Finder ID identifies a
queue entry and can differ from the map ID.

Listed entries show the realm's reward preview, including XP, money in copper,
items, currencies, shortage role masks, and encounter completion bits. Each
entry also carries its reported lock, if any. A lock includes the reason code
and the current and required item levels. The `unavailable` reason covers
the realm's shared code for saved instances, disabled entries, and some
permission restrictions.

A `confirmed` status means the client received a matching reply. An empty lock
list means the realm reported no restrictions matching the query. The realm
checks additional conditions when joining a queue, including party state and
penalties. An `unconfirmed` result has no reply. The party query returns
`not_in_group` before sending a request if the client is solo.

Use a Dungeon Finder ID with the existing queue commands, for example
`lfg-join 258 roles=dps`. The listing commands do not join a queue.
