# PvP match status

[All guides](README.md#groups-instances-and-pvp) · [Player duels](gameplay/duels.md) · [Live checks](playtests/pvp.md)

| Goal | Start here |
| --- | --- |
| Enter a match | [Queues](instances/battlegrounds.md) · [Rated battlegrounds](instances/battlegrounds.md#queue-for-a-rated-battleground) · [Rejoin](instances/battlegrounds.md#return-to-a-match) |
| Play in the open world | [PvP flag](#character-pvp-flag) · [Honor](#honor-and-honorable-kills) · <a name="tol-barad"></a>[Tol Barad](gameplay/outdoor-pvp.md#tol-barad) · <a name="wintergrasp"></a>[Wintergrasp](gameplay/outdoor-pvp.md#wintergrasp) · <a name="leave-an-outdoor-battlefield"></a>[Leave the battlefield](gameplay/outdoor-pvp.md#leave-an-outdoor-battlefield) |
| Control a zone | <a name="hellfire-peninsula"></a>[Hellfire](gameplay/outdoor-pvp.md#hellfire-peninsula) · <a name="halaa"></a>[Halaa](gameplay/outdoor-pvp.md#halaa) · <a name="zangarmarsh"></a>[Zangarmarsh](gameplay/outdoor-pvp.md#zangarmarsh) · <a name="terokkar-forest"></a>[Terokkar](gameplay/outdoor-pvp.md#terokkar-forest) · <a name="silithus"></a>[Silithus](gameplay/outdoor-pvp.md#silithus) |
| Take objectives | [Flags](instances/battleground-objectives.md#take-return-and-deliver-flags) · <a name="capture-point-battlegrounds"></a>[Capture points](instances/battleground-objectives.md#capture-point-battlegrounds) · <a name="eye-of-the-storm"></a>[Eye of the Storm](instances/battleground-objectives.md#eye-of-the-storm) · <a name="temple-of-kotmogu"></a>[Kotmogu](instances/battleground-objectives.md#temple-of-kotmogu) · <a name="silvershard-mines"></a>[Silvershard](instances/battleground-objectives.md#silvershard-mines) · <a name="deepwind-gorge"></a>[Deepwind](instances/battleground-objectives.md#deepwind-gorge) |
| Fight a siege | <a name="isle-of-conquest"></a>[Isle of Conquest](instances/battleground-objectives.md#isle-of-conquest) · <a name="strand-of-the-ancients"></a>[Strand of the Ancients](instances/battleground-objectives.md#strand-of-the-ancients) · <a name="alterac-valley"></a>[Alterac Valley](instances/battleground-objectives.md#alterac-valley) |
| Use arena terrain | <a name="arena-shadow-sight"></a>[Shadow Sight](instances/arenas.md#arena-shadow-sight) · <a name="dalaran-sewers"></a>[Dalaran Sewers](instances/arenas.md#dalaran-sewers) |

## Read scores and objectives

See [battleground and arena queues](instances/battlegrounds.md) to check
invitations, select a queue slot or find out why a join failed.

Run `pvp-status` inside a battleground or arena to see the current map, objectives,
and latest scoreboard. With `refresh`, the client requests a current
battleground scoreboard and reports whether the realm answered. Arenas send
their scoreboard at settlement.

```text
bg-join 2
bg-queues refresh
bg-accept
pvp-status
pvp-status refresh
```

During preparation, `start_countdown` reports `duration_ms` from the
realm and the locally estimated `remaining_ms`. It becomes `null` when
preparation expires or the player leaves the match. Each server update
emits `pvp_start_countdown`. A play script can wait for the next update
with `wait-for evt=pvp_start_countdown`.

Strand of the Ancients also reports a preparation countdown after the
teams switch sides. The existing `round_seconds_remaining` objective
reports the time left once the attack begins.

For flag positions, returns and deliveries, see
[Take, return and deliver flags](instances/battleground-objectives.md#take-return-and-deliver-flags).

In battlegrounds and arenas, `team_changes` holds the last 16 teammate
arrivals and departures observed on this map. Each `pvp_team_change`
event carries `map_id`, `guid` and `change` (`joined` or `left`). Players
already in the match when you enter may have no event. This history and
the [arena opponent list](instances/arenas.md#opponents-during-preparation)
clear on map change.

Arena objectives report the number of players alive on each side.
The `world_states` field preserves the realm's numeric IDs and values.

The scoreboard includes per-player damage, healing, and killing blows.
Battleground rows include deaths, honorable kills, bonus honor, and the
map-specific objective totals supplied by the server. Rated arena results
include team ratings and any per-player rating change sent by the realm.

- `pvp_objectives` reports the initial objective state for the active map.
- `pvp_objective` reports a change to a named objective.
- `pvp_scoreboard` reports a scoreboard received from the realm.
- `pvp_completion` reports the server's final scoreboard and winner.

Use `wait-for evt=pvp_completed` in a play script. After leaving a match,
`pvp-status` keeps the most recent settlement under `last_result` for the
current character session.

## Honor and honorable kills

Run `pvp-honor` before and after a fight. The `pvp_honor` snapshot reports
today's, yesterday's and lifetime honorable kills from the character fields.
`balance` is the last observed Honor Points balance (currency 392). It can be
`null` until received.

Each `pvp_credit` reports `honor` in points, `honor_raw` in hundredths, a
sequence number for this login and the victim's rank and GUID when supplied.
The realm can omit the GUID even for a player kill. Fixed rewards also generate
credits. Check the kill counters separately. The wallet displays whole points
and may update later or cap a gain.

`pvp-honor limit=3` returns the last three credits in arrival order. The
default is 10 and the range is 0 to 50. Use `limit=0` for just the summary.
`session_awarded` sums all reported awards since entering the world, including
those that have rolled out of the list. Relogging clears that history.

On an isolated build 18414 realm, two level 90 characters enabled PvP.
After the first kill, the attacker logged back in with 3 points, one honorable
kill and no recent credits. The next kill yielded `honor_raw=300` and
`honor=3`. The wallet then showed 6 points and the kill counters rose to 2.
The other character received no credit.

## Character PvP flag

```text
pvp-flag
pvp-flag on
pvp-flag off
```

Use `pvp-flag` to read the current character's flag. The `pvp_flag` event
reports whether PvP is currently `active`, whether the character enabled
it manually, and whether the realm is counting down to disable it. After a
request, `confirmed` means those fields show the requested change.
An off request can be confirmed with both `active` and `disable_pending`
still true. The flag is off once `active` becomes false. A realm's zone
rules can also keep a character flagged.

## Protocol

| Packet | Build 18414 opcode | Purpose |
|---|---:|---|
| `SMSG_INIT_WORLD_STATES` | `0x1560` | Initial fields for the current map |
| `SMSG_UPDATE_WORLD_STATE` | `0x121B` | Individual objective and counter updates |
| `CMSG_PVP_LOG_DATA` | `0x14C2` | Request the current battleground scoreboard |
| `SMSG_PVP_LOG_DATA` | `0x1E8F` | Scoreboard, rated results, and final winner |
| `SMSG_PLAY_SOUND` | `0x102A` | Battleground flag delivery and return broadcasts |
| `SMSG_BATTLEGROUND_PLAYER_POSITIONS` | `0x060A` | Flag, orb, and cart carrier teams and map positions |
| `SMSG_MOVE_KNOCK_BACK` | `0x0562` | Receive the player's launch direction and speeds |
| `CMSG_MOVE_KNOCK_BACK_ACK` | `0x00F2` | Acknowledge the launch with the character's starting position and fall vector |
| `MSG_MOVE_JUMP` | `0x1153` | Start the character's jump, with a transport offset while above the ship deck |

## Live checks

[PvP playtests by map](playtests/pvp.md) cover arena matches, battleground
objectives and outdoor events, including known limits of the test realm.
