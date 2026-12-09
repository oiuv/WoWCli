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

## Joining and tracking a queue

- `lfg-join 258 roles=dps` requests a queue and waits briefly for a reply.
  Its `lfg_join` event reports `accepted`, `role_check`, `rejected`, or
  `unconfirmed`. The realm's result code and any member-specific lock reasons
  appear in the `lfg_join_result` event and in the command result.
- `lfg-roles tank,healer` selects roles during a party role check.
  Use `lfg-roles none` to decline role selection. The `lfg_role_check` event
  includes each party member's selected roles and whether they have responded.
- `lfg-status [QUEUE_ID]` shows the active queues observed for this character
  during this session, plus the latest queue update, join result, and role check.
  The realm periodically reports elapsed seconds, estimated waits, and needed
  roles in `lfg_queue_wait`. An estimate is `null` when the realm has no sample.
- `lfg-leave [QUEUE_ID]` requests removal from the queue. The realm's
  `lfg_queue_update` with status `removed` confirms that it left the queue.

Keep the same session open while waiting for estimates. A newly joined queue
may have no wait snapshot yet.

## Live check

An ordinary character recruited a warrior through PlayerBots and tried to
queue for Wailing Caverns. The realm reported the party member's level lock.
An existing five-member party then started the Random Classic Dungeon role
check. All four bots submitted roles and the realm finished the check.
The test queue was cancelled and the original party roster was preserved.

On an isolated realm, a solo character entered the queue and received elapsed
time and missing role counts. A two-player party selected tank and healer,
entered the queue, and received removal confirmation for both players.
