# Dungeon Finder

See [dungeon and raid guides](README.md) for checkpoints and boss mechanics.

| Command | Result |
| --- | --- |
| `lfg-bonus [NAME_OR_ID\|index=N\|off]` | Inspect, select or clear the bonus reputation faction for random heroics. |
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

## Regroup after a failed pull

Run `instance-regroup` inside the dungeon or `instance-regroup MAP_ID` after
releasing outside. The report separates life state from proximity and shows
which roster members are PlayerBots when confirmed by the realm. Nearby
living members must be visible in the current instance to count as regrouped.
Party stats can identify a member outside the dungeon even when that member is
out of sight. Same-map stats alone leave their instance and distance unverified.

Follow the suggested corpse or travel command as appropriate. After returning,
use `bot-order follow` to call the bots over and rerun `instance-regroup`. It
shows current boss frames and the latest observed attempt for that map in this
session. Check the group's readiness before pulling again.

### Deadmines approach with PlayerBots

On a local 18414 realm, a level-13 player and four bots were below the level
required by the Deadmines Dungeon Finder queue. The same player's normal
entrance remained accessible. With the realm's portal export and the local
navigation data configured, the client planned a route through trigger 78.

The player died to outdoor enemies on the first approach. The client
reported `character_unavailable`, reached corpse reclaim range on foot, and
observed the player alive after reclaiming. A second approach confirmed arrival
on map 36. After entry, all four bots sent “Following”, while party stats
reported all four still outside on map 0 and two dead. The regroup report
correctly stayed `recovering`. A later session reported all four alive and
still outside after a new set of follow acknowledgements. No boss was pulled.

### Stockade entry and party arrival

A separate level-90 fixture on the same local realm recruited three bots with
ordinary gameplay commands and walked in through trigger 101. Two bots became
visible at the entrance, one was reported alive outside, and a pre-existing
offline member stayed offline. The regroup report stayed `recovering`.
The two visible bots also sent greetings and follow acknowledgements as
separate messages. An acknowledgement can be compared with party presence
before starting an encounter.

After a later login with the three test bots back online inside the dungeon,
the combat log credited bots with trash kills. The player and bots fought
Randolph Moloch together, and the client confirmed his death and player loot
receipts. The session lacked the encounter credit export, so it could not
attribute that kill to the named encounter in `instance-progress`.
With the realm's encounter credit export in place, the same group defeated
Hogger. The client matched the exact target to encounter `1144` and a new
session read one defeat from the saved visit. The player received no Dungeon Finder settlement
because this visit used the physical entrance.

## Choose a bonus reputation faction

Run `lfg-bonus` before queuing. Pick a visible faction from `choices` by
name, faction ID or reputation list index. Each of these examples is a
separate command.

```text
lfg-bonus
lfg-bonus Golden Lotus
lfg-bonus 1269
lfg-bonus index=182
lfg-bonus off
```

The `lfg_bonus` event reports the current `faction_id` and `faction`. A
change waits for the player's bonus faction field. If the status is
`unconfirmed`, read it again before queuing. The candidate list requires
the bonus flag in [build 18414 Faction.dbc](https://github.com/wowdev/WoWDBDefs/blob/master/definitions/Faction.dbd#L241-L255)
and the realm's visibility flags. Without the table you can still read the
current ID or clear it.

On the isolated 5.4.8 realm a level 90 character chose Golden Lotus,
switched to Shado-Pan and kept tracking Stormwind independently. Logging
back in cleared the bonus choice and preserved the watched faction. The
character then chose The Klaxxi and cleared it with `off`. Check the choice
each session. This test covered selection only. Bonus reputation depends on
completing an eligible first random heroic of the day.

## Preview a queue request

Run `lfg-join 1 roles=tank preview=1` to check the exact Dungeon Finder entry
without joining the queue. Read the `lfg_join_preview` event for the party
leader, a `join_blocker` such as `not_leader`, and each member's locks for the
entry. An empty `locks` list means the realm reported no lock for that member
and entry. A `null` value means the client has no reply for that member.
`listed_for_rewards` indicates whether the entry appeared in the character's
random, seasonal, or Raid Finder reward list.

- `blocked` means the preview found a leadership restriction or a reported lock.
- `no_reported_locks` means the available data showed no lock for the chosen entry.
- `unconfirmed` means the client lacks enough data to assess the full group or entry.
- `roster_changed` means the party changed while replies were in flight. Run the preview again.

The realm applies additional checks when joining, including availability of
dungeons within a random pool.

## Joining and tracking a queue

- `lfg-join 258 roles=dps` requests a queue and waits briefly for a reply.
  Its `lfg_join` event reports `accepted`, `role_check`, `rejected`, or
  `unconfirmed`. The realm's result code and any member-specific lock reasons
  appear in the `lfg_join_result` event and in the command result. Only the
  leader can start queueing for a regular party. Other members receive
  `not_sent` with `reason=not_leader` and the leader's GUID.
- `lfg-roles tank,healer` selects roles during a party role check.
  Use `lfg-roles none` to decline. Each `lfg_role_chosen` event includes the
  member's GUID, name when available, selected roles and a `mine` flag.
  `lfg_roles_result` reports `confirmed` or `declined` after the realm echoes
  your selection. A missing or different reply is `unconfirmed`. Without a
  party or an active check the command returns `not_sent`.
  Read `role_check_status` separately. The group can still be choosing or
  have incompatible roles even when the realm confirms your choice.
  `lfg_role_check` includes each member's roles and response state.
- `lfg-status [QUEUE_ID]` shows the active queues observed for this character
  during this session, plus the latest queue update, join result, and role check.
  The realm periodically reports elapsed seconds, estimated waits, and needed
  roles in `lfg_queue_wait`. An estimate is `null` when the realm has no sample.
- `lfg-status refresh=1` requests fresh updates for current queues.
  Use `lfg-status 22 refresh=1` to wait for queue 22. The `refresh` field
  contains only new status replies for the selection. Its status is
  `received`, `partial` or `unconfirmed`. Check `unconfirmed_queue_ids`
  for missing replies. The realm sends no end marker and stays silent when
  idle, so a timeout alone cannot prove that a queue ended.
- `lfg-leave [QUEUE_ID]` defaults to the last active queue. With several
  queues, use the ID from `lfg-status`. The `lfg_leave_result` event
  reports `removed` only on a new removal for that queue. A timeout returns
  `unconfirmed`. Without an observed queue, or as a non-leader in a party,
  the result is `not_sent` with a reason. If the queue is missing after a
  reconnect, run `lfg-status refresh=1` first.

Keep the same session open while waiting for estimates. A newly joined queue
may have no wait snapshot yet.

## Live check

On an isolated build 18414 realm, a level 25 player previewed Wailing
Caverns (1) alone and with a level 8 party member. The party preview showed
`level_too_low` for the level 8 member. The non-leader saw `not_leader` in
both the preview and the real join attempt. The previews left the queue empty.
After the party disbanded, the level 25 player queued and left by queue ID.

On an isolated build 18414 realm, a level 90 warrior and paladin tried
Random Mists of Pandaria Heroic (462). The leader selected tank. The
paladin's `none` returned `declined` and ended the check with `no_role`.
Two tanks produced a confirmed choice but `wrong_roles` for the group.
A tank and healer finished the check and entered the queue. The leader
observed all three choices. Both characters saw the queue clear on leaving.

In a second check, the non-leader received `not_leader` and the party
remained queued. The leader left by ID. A solo run then used `lfg-leave`
without an ID. Both removals matched the requested queue and update code 8.
A repeat attempt sent no request.

An ordinary character recruited a warrior through PlayerBots and tried to
queue for Wailing Caverns. The realm reported the party member's level lock.
An existing five-member party then started the Random Classic Dungeon role
check. All four bots submitted roles and the realm finished the check.
The test queue was cancelled and the original party roster was preserved.

An isolated build 18414 hunter queued for Random Mists of Pandaria Scenario
(493). Both the general and queue-specific refresh returned a new type-15
update for queue 1. Querying a different ID stayed unconfirmed. After the
removal event a refresh returned no updates.

On an isolated realm, a solo character entered the queue and received elapsed
time and missing role counts. A two-player party selected tank and healer,
entered the queue, and received removal confirmation for both players.

## Proposals and instance travel

`lfg-status` shows pending proposals and the latest matching outcome. Each
proposal includes the displayed Dungeon Finder entry, the assigned role
masks, and each slot's pending, accepted, or declined answer. A random queue
can still display its random category in the proposal.

Use `lfg-accept auto` when only one proposal is pending, or supply its ID.
Add `decline` to refuse. The `lfg_proposal_response` event confirms the
character's own answer. The separate `lfg_proposal` event reports
`matched` once everyone has accepted.

After matching, `lfg-status` shows the actual instance from the realm's
group roster. The extracted client data supplies its name and map ID.
The dungeon's position is `inside`, `outside`, `loading`, or `unknown`.
Use `lfg-teleport out` to return to the previous area and
`lfg-teleport in` to rejoin the instance. The `lfg_teleport` event
reports the completed arrival, the realm's rejection, or a timeout.
A position correction after loading the new map still leaves the crossing
confirmed. In an isolated five-player Ragefire Chasm run, the client
confirmed leaving the instance and returning to it through the Finder.

The hosted realm sent a Random Classic Dungeon proposal after four PlayerBots
accepted. The human player declined, the realm closed the proposal, and the
original party was preserved. On an isolated realm, five ordinary characters
accepted a Wailing Caverns proposal and loaded map 43. The same session
confirmed teleporting out and back in, plus the rejection received when
requesting a transfer while solo.

## Check the group before entering

Run `instance-preflight MAP_ID` for the roster, assigned roles, last ready-check
responses, PlayerBots recognized by the realm, your saved instances, equipped
item durability, and carried combat consumables. For a Dungeon Finder entry,
add `finder=DUNGEON_ID` for the realm-reported member restrictions.
The `local_data.travel_portals` field shows whether [portal data](../travel.md#prepare-portal-data)
is available. `local_data.encounter_credits` is true when the
[encounter credit export](#boss-frames-and-completion) and the client tables
identify at least one kill or spell credit for the requested map. The check
uses the map ID across all difficulties.

```text
instance-preflight 389
```

Use the report to decide whom to recruit, what to repair, and which supplies
to bring. A blank assigned role means the member has no such assignment on
the group roster. Personal saves and Finder restrictions appear in their
respective sections.

## Check for a replacement offer

When a member leaves an unfinished run, the realm can send the leader
an `lfg_continue_offer`. It includes the raw `dungeon_entry`, the low
24-bit `dungeon_id` and a matching roster's `group_guid` when available.
Use `lfg-status` without a queue ID to read `last_continue_offer`. It
appears only for the current leader of that group and dungeon.

This is a record of the last prompt. Check `group-state` for current
membership and `lfg-status` for active queues. Receiving an offer never
sends a join request.

On an isolated 5.4.8 realm, one of four players left the Temple of the
Jade Serpent. The leader received entry 16777680 (dungeon 464), still
had three members including the leader and saw no active queue. The
previous leader's prompt disappeared after leadership changed.

## Vote to remove a member

Use `lfg-vote` to inspect a removal vote. The same record is available
as `lfg-status` → `removal_vote`. A vote belongs to a group, so a filtered
`lfg-status QUEUE_ID` leaves that field empty.

In a matched Dungeon Finder party the initiator can use
`lfg-vote start NAME_OR_GUID [REASON]`. Check the name with `group-state`.
Reasons may contain spaces and must fit in 255 UTF-8 bytes. A normal party
or a raid cannot start a vote through this command. In those groups the
ordinary `uninvite` action can remove a member immediately.

Each other eligible voter chooses one reply. Supplying the expected target
protects against answering a different vote.

```text
lfg-vote
lfg-vote no Selia
```

Use `lfg-vote yes Selia` to support removal. The realm counts the
initiator as yes and the target as no. Read `my_vote` for the server's
record. An `unconfirmed` reply keeps your request in `pending_choice`
and blocks duplicate submissions. The realm can stay silent until the
deciding vote. Check the next `lfg_vote_update` for `passed` or `failed`
and the roster for the actual change. A rejected start includes the party
result code, reason and detail.

On an isolated build 18414 realm five ordinary players queued separately
for Temple of the Jade Serpent (464) and loaded map 960. A 1–3 vote kept
all five members. Retrying the same target returned `target_ineligible`
with 293 seconds left in `detail`. A 3–1 vote removed a different member,
who returned to map 0. The other four saw the updated roster inside the
dungeon.

A third test let the vote time out. The realm sent `reported_seconds=0`
at the start because `SendLfgBootProposalUpdate` divides a difference in
seconds by 1000. The client leaves `remaining_seconds` empty in that case.
After about 121 seconds four players received `failed`. The target received
no settlement packet. The client stops offering a reply after the local
120-second limit and shows `expired_unconfirmed` until the next update.

## Raid Finder progress

Run `lfr-progress` to list the Raid Finder wings available to the current
character. Select a single wing with its Finder ID, such as `lfr-progress 527`,
or enter its full name. Each result includes any queue restriction and the
realm's reward preview for that entry, including its first-reward flag.

The realm reports personal loot lockouts for the whole raid map. Wings on the
same map can therefore show the same encounter mask. The client resolves set
bits to boss names using `DungeonEncounter.dbc`. Bits with no local name retain
their numeric index so they can still be identified. Without the local Finder
catalog, the command reports `partial` and lists the unresolved Finder IDs.
Actual Dungeon Finder payouts are recorded separately in `lfg-status`.

On an isolated 5.4.8 realm, two ordinary characters returned different records
for Guardians of Mogu'shan. The character with seeded personal loot locks saw
Feng the Accursed and The Stone Guard on both Mogu'shan wings. The other
character had an empty lock list.

## Instance history

Enable local history and reuse the same file for later sessions.

```powershell
python -m wowcli --char NAME --instance-history data/instance-history.sqlite
```

Run `instance-history` for recent recorded visits, or use
`instance-history 389 limit=5` to filter by map and limit the list.
Run `instance-visit VISIT_ID` with an ID from the list to read the boss
defeats, Finder settlement, and confirmed items and copper collected
from corpses and chests, items awarded through a Need or Greed roll, and
rewards received from a personal bonus roll.
A recorded item or currency drop includes its loot source and links to the
encounter when the client observed that boss defeat. The history lists
currency totals by ID. The visit details show each credit with its name,
source, and quantity received. Only confirmed wallet increases count as
currency drops. A loot slot consumed at the currency cap adds no credit.
The copper total reflects what the character received, including their share
when the realm splits a payout. The active `instance-progress` snapshot includes the visit ID after the
first record has been saved.

Each visit starts when the client logs in or loads an instance and receives
its first recorded defeat, settlement, or loot receipt. Records are scoped by address, realm
and character. After reconnecting, use the visit ID to review the earlier
observations and use `instance-lockouts` for the realm's current saved progress.

On an isolated 5.4.8 realm, five ordinary characters shared one history file
while completing a Random Classic Dungeon run in Ragefire Chasm. After a
fresh client login, the character's visit still contained both observed
defeats and the realm's settlement of 3500 copper, 3050 experience, and one
item. A party member's query returned that member's own visit.

## Review a boss attempt

`encounter-attempts` lists recent boss engagements. Pick an ID and run
`encounter-attempts ID` for the timeline of the boss's observed casts,
interrupts and party members who went down. It retains 20 finished attempts
during the current session. Each timeline keeps the 100 latest observations
and reports how many older entries it omitted.

An attempt starts when the realm announces an engaged boss frame. A matching
kill log or encounter credit confirms defeat. A frame that clears without
defeat credit is reported as `disengaged`. This can mean a reset, a phase change,
or an outcome the client could not observe. If you leave the instance during
the attempt, the report says `left_instance`. The optional JSON Lines event log
captures completed snapshots.

## Boss frames and completion

Run `instance-progress` inside a dungeon or raid to see the expected encounters,
defeats observed in this visit, saved progress for the current instance, and
any Dungeon Finder settlement. Use `wait-for evt=instance_boss_defeated` to wait
for a live defeat. Each defeat includes its evidence in `source`.

| Source | Evidence |
| --- | --- |
| `party_kill_log` | The combat log reports the credited creature kill. |
| `encounter_credit_spell` | An observed NPC cast the realm's configured encounter credit spell and the spell packet reports a hit. The record includes `credit_spell_id` and the caster. |
| `dungeon_finder_settlement` | The realm sent the matching settlement and defines exactly one scripted final boss for that dungeon and difficulty. |

The visit records each encounter once. A matching reward packet also emits
`instance_run_settled`. A scripted defeat can leave the boss alive and its
record has no corpse GUID unless a matching creature kill was observed first.

Export the encounter credit table from the world SQL dump or database ZIP
that matches your realm to enable creature and spell credit tracking.

```powershell
python -m wowcli data instance-encounters WORLD_SQL_OR_ZIP --output data/instance-encounters.json
```

The tracker uses `DungeonEncounter.dbc` for encounter names. A boss observed
during this visit shows `defeat_observed`. A boss confirmed only by the realm's
mask shows `lockout_completed`. `realm_progress` identifies the lock warning
or matching permanent save that supplied the mask. A permanent save must
match the active map and difficulty. Finder groups keep their existing
encounter and settlement observations. Bosses with no matching evidence show
`unobserved`.

The visit snapshot clears on world transfer. Saved progress can still appear
on a new visit or after a fresh login. It does not emit a new defeat event
or add a kill to visit history. Use `instance-lockouts` to query the full list
of saved instances.

On an isolated 5.4.8 realm, five ordinary characters queued for Ragefire Chasm.
The client tracked Adarogg and Lava Guard Gordoth in both the attacker's and a
party member's sessions. The Dungeon Finder settled the run after Gordoth.
In Ruins of Ahn'Qiraj, an ordinary character defeated Kurinnaxx and the
tracker recorded the raid encounter from the combat log.

On an isolated 5.4.8 realm, an ordinary character defeated Taran Zhu in
Shado-Pan Monastery. Taran Zhu remained alive and the client recorded encounter
1306 from credit spell 123095.
After a fresh login, the saved visit still contained the same defeat.
In a separate five-player Drak'Tharon Keep run, the Finder settlement
confirmed Tharon'ja for a party member at the entrance who never saw the boss.

An ordinary raid leader defeated Kurinnaxx on the isolated 5.4.8 realm. The
fixture reduced the boss's health to shorten the fight. A party member who
entered afterward saw the saved progress first in the realm's warning and
then in the accepted lockout. The leader logged in again and saw the same
completed encounter from the realm's save. The new visit had no live defeat
record for Kurinnaxx.

Run `instance-encounters` to see the realm's active boss frames on the current
map. `instance_encounter` events report engagement, disengagement, priority,
and encounter objectives. Disengagement also occurs when a fight resets.

The Dungeon Finder sends an `lfg_completion` event when it settles a run.
The event includes the queued entry, the actual dungeon, copper, experience,
items, and currency amounts. A specific-dungeon run can complete with an empty
bonus reward. Use `lfg-status` to see the latest completion recorded in the
current session, or `wait-for evt=lfg_completed` in a play script.

On an isolated realm, the random queue was restricted to Ragefire Chasm
and the final boss was placed near the entrance. A combat run verified the
live engagement frame. A short kill run verified the disengagement frame
and the completion packet for five ordinary characters. Each wallet
increased by 3500 copper. The packet also listed 3050 experience and one
item. Regression tests cover clearing tracked frames and keeping the
latest settlement available in the session.

## Karazhan chess

Inside Karazhan's chess room, `chess status` lists the visible pieces,
their faction, square and health. The files run from A to H as viewed
from the Alliance end of the board. The Alliance king begins on E1 and
the Horde warchief begins on E8.

```text
chess status
chess control E1
chess cast 4
chess release
```

Use `chess control SQUARE` to open the piece's native control dialogue.
The realm determines which pieces each player can take. While you
control a piece, check its current action bar with `chess status`.
`chess cast SLOT` uses a button from that action bar. Add `target=E3`
to select a target square for an ability that accepts one.

Use `chess move E3` to move to an unoccupied square, and
`chess face D3` to turn toward a square. Choose a destination within
the piece's native range. The command reports a move once the observed
piece reaches the requested square. An executed cast and a confirmed
move are reported separately in `chess_result`. The realm can delay
taking another piece immediately after release.

The realm announces a finished match through `chess_settlement` with
`result=won` or `result=lost`. `chess status` keeps the last result for
the current visit and shows the Dust Covered Chest when it is visible.
If the chest is outside your view, approach Echo of Medivh's platform.

After a win, release your piece and run `chess reward` to approach and
open the chest. The `chess_result` includes the confirmed loot window,
its `loot_guid`, and the item slots. Use `loot-take LOOT_GUID SLOT` for an
available item. Group loot rules still apply.

On an isolated 5.4.8 realm, two ordinary players read all 64 squares
and 32 starting pieces. One took the king and cast Heroism. The other
took a footman, rejected an occupied destination, moved from E2 to E3
and received the facing spell response for D3. Both released their
pieces. The fixture positioned the players in the chess room and
relaxed the raid group requirement.

Two settlement runs used ordinary accounts on an isolated 5.4.8 realm
with one king's health reduced in each run to shorten the match. The
win run confirmed the realm's victory announcement, opened the chest
from about seven yards away, and verified an item in the winner's
bags. The loss run confirmed the realm's defeat announcement and
reward unavailability.
