# PvP match status

[All guides](README.md#groups-instances-and-pvp) · [Player duels](gameplay/duels.md) · [Live checks](#live-checks)

| Goal | Start here |
| --- | --- |
| Enter a match | [Queues](instances/battlegrounds.md) · [Rated battlegrounds](instances/battlegrounds.md#queue-for-a-rated-battleground) · [Rejoin](instances/battlegrounds.md#return-to-a-match) |
| Play in the open world | [PvP flag](#character-pvp-flag) · [Honor](#honor-and-honorable-kills) · [Tol Barad](#tol-barad) · [Wintergrasp](#wintergrasp) · [Leave the battlefield](#leave-an-outdoor-battlefield) |
| Control a zone | [Hellfire](#hellfire-peninsula) · [Halaa](#halaa) · [Zangarmarsh](#zangarmarsh) · [Terokkar](#terokkar-forest) · [Silithus](#silithus) |
| Take objectives | [Capture points](#capture-point-battlegrounds) · [Eye of the Storm](#eye-of-the-storm) · [Kotmogu](#temple-of-kotmogu) · [Silvershard](#silvershard-mines) · [Deepwind](#deepwind-gorge) |
| Fight a siege | [Isle of Conquest](#isle-of-conquest) · [Strand of the Ancients](#strand-of-the-ancients) · [Alterac Valley](#alterac-valley) |
| Use arena terrain | [Shadow Sight](#arena-shadow-sight) · [Dalaran Sewers](#dalaran-sewers) |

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

Warsong Gulch (`bg-join 2`) and Twin Peaks (`bg-join 108`) report each team's
captures, the capture limit, and their flag observations. A value of `1`
means carried, `-1` records a drop, and `0` clears the carrier or drop.
When exactly one flag is observed on the ground, the realm's reset
broadcast also clears that drop. The timer fields are
`match_timer_visible` and `match_minutes_remaining`, as sent by the realm.

The `flag_carriers` list shows each carrier's player GUID, battleground
team, the flag owner's faction and map position `[x, y]`. The realm
broadcasts the positions about every five seconds. Changes emit
`pvp_flag_carriers`. A drop or capture can clear a carrier before the
next position broadcast.

Warsong Gulch, Twin Peaks, and Eye of the Storm also report `flag_objects`.
Each visible flag has its owner, GUID, entry, position `[x, y, z]`, distance
in yards and a status of `at_base` or `dropped`. On Eye of the Storm the
owner is `neutral` and `at_base` means the central stand.

Use `pvp-ctf take` to pick up the opposing flag or the central Eye of the
Storm flag. Use `pvp-ctf return` to walk to and return your own visible
dropped flag in Warsong Gulch or Twin Peaks. In both maps,
`pvp-ctf deliver` carries the opposing flag into your own flag room once
your own flag is home. In Eye of the Storm, `pvp-ctf deliver` goes to the
nearest team-controlled tower. You can also name a tower, for example
`pvp-ctf deliver fel_reaver_ruins`. The command checks the personal capture
or return counter. A flag dropped underfoot can be picked up again with
`pvp-ctf take` when the realm allows it.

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

## Leave an outdoor battlefield

```text
pvp-status
battlefield-leave
battlefield-leave confirm=1
location
```

Use this command in Wintergrasp or Tol Barad. Preview the battlefield
and confirm when ready to travel. The realm selects the destination.
For an instanced battleground or a queue, see
[`bg-leave` and `bg-queue-leave`](instances/battlegrounds.md#accept-or-leave).

The `battlefield_leave` event reports `left` only after a new player
teleport on the same map and an updated zone outside the original
battlefield. If either is missing, check `pvp-status` and `location`
before retrying. No request is sent from another zone, while on a
transport or when the realm has yet to send battlefield world states.

On an isolated 18414 realm, two ordinary characters left Wintergrasp
for Icecrown (4197 to 210) and Tol Barad for Tol Barad Peninsula (5095
to 5389). Both destinations persisted after relogging. With Tol Barad
disabled, the island still had a zone ID but the client reported
`awaiting_world_states` and sent no exit request.

## Tol Barad

On a realm with the Tol Barad battlefield enabled, enter the battlefield on
the southern island and run `pvp-status`. The battlefield snapshot reports
peace, preparations or battle, the announced attacker and defender, the
active deadline and remaining seconds. It also reports the state of Ironclad
Garrison, Warden's Vigil, Slagworks, the three spires, and the total captured
bases and destroyed towers.

`pvp_objectives` reports full battlefield updates. Nearby capture points send
contesting, controlling and capture-bar updates as `pvp_objective` events.
The capture bar runs from 0 for Horde to 100 for Alliance. A point outside the
character's capture area shows its latest observed state. The normal battlefield
invite can be accepted by starting the session with `--bf-accept`. World
states arrive from the realm without requesting a scoreboard
(`pvp-status refresh` reports `passive`). Moving onto Tol Barad Peninsula
clears the active battlefield view even though the map ID stays the same.

## Wintergrasp

In Wintergrasp on Northrend, `pvp-status` reports
`mode: outdoor_battlefield` and `battlefield: wintergrasp`. The
`objectives` include the fortress defender, the attacking team during
battle, and `seconds_remaining` based on the realm's published deadline.
The phase is `peace` or `battle` as reported by the realm.

The snapshot names all six workshops, the southern and fortress towers,
the fortress and vault gates, and each faction's current vehicle count
and limit. Workshop values indicate ownership. Buildings report their
faction and whether they are intact, damaged or destroyed. The realm
broadcasts ownership changes and resulting vehicle limits, and
`pvp_objective` records each change when it arrives. Near a workshop,
the realm also supplies the character's capture bar and progress.
Refresh is passive.
Leaving Wintergrasp clears its objective fields, including on a move
to another zone on the same map.

## Hellfire Peninsula

In Hellfire Peninsula, `pvp-status` reports `battlefield: hellfire_peninsula`.
The snapshot names Broken Hill, The Overlook and The Stadium, with their
displayed faction and each side's confirmed tower count. Near a tower, the
capture bar gives `capture_bar_progress` from 0 (Horde) to 100 (Alliance)
and the neutral band percentage. The realm broadcasts ownership and counts,
while capture progress is local to the character. Refresh is passive.

On a realm that supplies only the default tower icons, the client reports
`awaiting_world_states`. Crossing into another Outland zone clears the
Hellfire snapshot even though the map ID stays unchanged.

## Halaa

In Nagrand, `pvp-status` reports `battlefield: halaa`. The snapshot
shows Halaa's map icon, its defending faction, its remaining guards
and guard limit. While Halaa is neutral, `guards_remaining` is `null`.
The snapshot also names the north, south, west and east wyvern roosts. Roost labels distinguish which faction can use a restored
roost and which faction can repair a destroyed one. During a challenge
the Halaa icon can be contested while the defending faction stays the
same. Capture progress appears near the objective when the realm
shows its bar. Refresh is passive.

A realm that supplies only the default Nagrand world states reports
`awaiting_world_states`. Entering another Outland zone clears the
Halaa objectives and selects any objectives that belong to the new zone.

The attacking faction can repair a destroyed roost and board a wyvern.
The defending faction can sabotage the restored roost using its bomb
wagon. Move within sight of the roost or wagon, then select its direction
with `east`, `north`, `south`, or `west`. The client walks into interaction
range when needed.

```text
pvp-halaa status
pvp-halaa repair south
pvp-halaa fly south
pvp-halaa land
pvp-halaa sabotage south
```

The `pvp_halaa_result` event reports the Opening cast and resulting roost
state after repair or sabotage. `fly` confirms the server's taxi spline
and reports the observed Fire Bomb count separately. `status` reports the
estimated position and remaining time during the flight. Use `land` while
in flight to wait for arrival at the reported landing point.

On the isolated realm, boarding returned `EQUIP_ERR_ITEM_NOT_FOUND`
(23). The character's bag and saved server inventory both showed
zero Fire Bombs (24538), so the bombing interaction remains pending.

## Zangarmarsh

In Zangarmarsh, `pvp-status` names the East and West Beacons, the Twin
Spire Graveyard and each faction's scout flag indicator. The real-time
capture bar belongs to the beacon nearest the current player. Its
percentage runs from 0 (Horde) to 100 (Alliance).

The scout indicator reports the realm's map state. To verify a flag
pickup, read `personal_standard`. The field reports a faction and spell
ID when the character's aura is active. It reports `not_active` when
the realm has supplied a full aura baseline and the flag is absent.
The graveyard owner changes when the realm accepts the flag capture.
Refresh is passive, and leaving the zone clears its objectives.

## Terokkar Forest

In Terokkar Forest, `pvp-status` names the five Spirit Towers, each
side's server-reported count, and the local capture bar. When the
realm locks the towers, `phase` becomes `locked` and `locked_by`
identifies the faction. `lock_remaining_minutes` shows the realm's
minute display. The client combines the separate timer fields before
publishing a change.

A realm that sends the default display without tower states reports
`awaiting_world_states`. Entering another zone clears Terokkar's
objectives. Refresh is passive.

## Silithus

In Silithus, `pvp-status` shows each faction's delivered Silithyst and
the realm's delivery goal. An inactive realm reports
`awaiting_world_states`. The live counters are also available as
`pvp_objective` events.

With PvP enabled, approach a Silithyst Geyser. Use
`nearby 10 kind=go entry=181598` to find its GUID, then use
`gameobject-use GUID` within interaction range. Read
`personal_silithyst.carrying` to confirm the pickup before travelling
to your faction's delivery point. Alliance delivers at
`-7142.04,1397.92,4.33` (trigger 4162), and Horde delivers at
`-7588.48,756.81,-16.42` (trigger 4168). Walk into the point with the
18414 client data configured. Check that `carrying` clears, the
faction's count increases, and `traces_of_silithyst` is active.
A personal field can be `null` until the character's aura list arrives.

## Capture-point battlegrounds

Queue for Arathi Basin with `bg-join 3` or for Battle for Gilneas with
`bg-join 120`. The `objectives` field in `pvp-status` reports each named
point as `neutral`, `alliance_contested`, `horde_contested`,
`alliance_controlled`, or `horde_controlled`. Both maps also provide team
resource totals, the number of controlled bases, and the resource limit.

Use `pvp-status` to choose a destination before the banner is visible.
`capture_points` lists map positions by distance, with the last observed
`state` and a separate `banner_visible` flag. A missing state is unknown.
`capture_banners` lists only visible game objects with live GUIDs.

| Map | Point names |
| --- | --- |
| Arathi Basin | `stables`, `blacksmith`, `farm`, `lumber_mill`, `gold_mine` |
| Battle for Gilneas | `lighthouse`, `waterworks`, `mine` |

When a banner is visible, use `pvp-capture blacksmith` or
`pvp-capture waterworks`. To start farther away, add `approach=1`.
For example, in Arathi Basin run the following after the gates open.

```text
pvp-status
pvp-capture blacksmith approach=1
pvp-status refresh
```

In these two battlegrounds `approach=1` allows up to 180 seconds for
the whole action. Set `timeout=SECONDS` to change the limit. The command
reports `preparing` during the observed countdown or preparation aura.
It uses the map position to approach within 20 yards, then looks for a
live matching banner. It rechecks the banner after the final walk before
casting `Opening`. If the team already holds or contests the point, the
client stops with `already_held`. An absent banner gives `banner_unavailable`
and a failed approach can give `banner_unreachable`.

Read `pvp_capture_result` for the realm's outcome. `assaulted` means your
team has started contesting the point. `defended` means your team regained
control. Both results require the point update and a personal scoreboard
credit. Use `pvp-status` to see when the contested point changes to controlled.

Individual point states come from the realm's active map icons. In Gilneas,
an already occupied point can be absent from the initial list. The next
announced state for that point appears in both `pvp-status` and
`pvp_objective`.

On an isolated 18414 realm, four ordinary characters joined two
reduced-size test battles. During preparation each received `preparing`.
After the gates opened, three targets were outside the character's view.
The Alliance reached Farm from 671 yards and Mine from 511. The Horde
reached Stables from 710 yards. The fourth character approached a visible
Waterworks banner from 452 yards. Each character received one personal
assault credit and `already_held` on a second attempt.

## Eye of the Storm

Queue with `bg-join 7`. The `objectives` field shows the four tower owners,
the number of controlled towers, and each team's resource score. The
local capture bar uses `capture_bar_visible` and `capture_bar_progress`.
When the bar is shown, progress moves toward 0 for Horde and 100 for
Alliance. `capture_bar_neutral_width` gives the width of the neutral band.

`capture_points` lists the four capture areas with their owners, positions
and distances. Only the active area shows local progress. Use
`pvp-capture mage_tower`, `pvp-capture draenei_ruins`,
`pvp-capture blood_elf_tower` or `pvp-capture fel_reaver_ruins` to walk
into the area and stay there until the realm confirms team control.
The default timeout is 210 seconds. Equal presence can stall the bar.
The command reports the last observed progress if it times out. The
scoreboard's `flag_captures` still counts deliveries of the central flag.

`netherstorm_flag` reports `at_center`, `alliance_carried`, `horde_carried`,
`dropped`, or `respawning`. If a player arrives while the flag is away and
the initial update gives no carrier, the value is `away_from_center` until
the next flag observation. The flag delivery event includes the scoring
team. Player flag capture totals are available through `pvp-status refresh`.

While a team holds the flag, `flag_carriers` reports the carrier's GUID,
team and map position `[x, y]`, with `flag_owner` set to `neutral`. The
realm sends position updates about every five seconds. A drop or delivery
clears the marker, and leaving the match removes the list. Watch
`pvp_flag_carriers` for changes.

## Temple of Kotmogu

Queue with `bg-join 699`. `pvp-status` reports each team's resources, the
match timer, and whether the blue, purple, green and orange orbs are
`available` or `held`. Nearby available orbs also appear under
`orb_objects` with their GUID, position and distance.

Use `pvp-orb blue`, `pvp-orb purple`, `pvp-orb green` or `pvp-orb orange`
to walk to the pedestal and take the orb. The command reports `picked_up`
after the realm confirms the player holds that color and their personal
pickup count increases. A player can carry one orb at a time. Orbs return
to their pedestals when the carrier dies or leaves the match.

The `orb_carriers` list shows each carrier's player GUID, battleground
team and map position `[x, y]`. The realm broadcasts their positions
about every five seconds. The `orb` field identifies the color when the
carrier count matches the held-orb snapshot. During a partial update it
can be `null`. Watch `pvp_orb_carriers` for changes, or use
`pvp-status refresh` for each player's `orb_handles` and `orb_score`.

## Silvershard Mines

Queue with `bg-join 708`. `pvp-status` reports both team scores and the local
cart control bar. Read `cart_control_progress` while `cart_control_visible`
is 1. The scale runs from 0 for Horde through 50 for neutral to 100 for Alliance.

`mine_carts` lists the carts visible to the character by cart number, unit
entry, GUID, position and owner. Ownership comes from the cart's control aura
and can be `null` until the client sees it. The list follows the character's
visibility range. A team delivery broadcast emits `pvp_mine_cart_delivery`.
Use `pvp-status refresh` for individual `mine_cart_captures`.

Use `pvp-cart 1`, `pvp-cart 2` or `pvp-cart 3` to follow a cart in its
control radius. The command reports `delivered` when the cart reaches its
depot under your team's control and the realm confirms your personal
capture. Cart 2 always goes to Waterfall. The north switch routes cart 3
to Troll or Diamond. The east switch routes cart 1 to Lava or Diamond.
For example, use `pvp-switch east lava` or `pvp-switch north diamond`.
`mine_switches` reports the routes of visible switches. A new setting affects
the next cart that reaches the fork. These commands can descend from the
starting ledge after its gate opens.

## Deepwind Gorge

Queue with `bg-join 754`. `pvp-status` shows the Goblin, Central and Pandaren
mines as neutral, contested by a team, or controlled by a team. It also reports
each team's gold and number of controlled mines.

`capture_points` lists the visible mine targets by name, state, GUID,
position and distance. Use `pvp-capture goblin_mine`, `pvp-capture central_mine`
or `pvp-capture pandaren_mine`. The client walks into range and clicks the
mine target to start the realm's `Capturing` cast. The result confirms the
point state and the player's mine assault or defense credit.

The two `*_cart_carried` fields identify carts by owner. When another team is
carrying a cart, the realm broadcasts its player's GUID, team and map position
`[x, y]` in `cart_carriers` about every five seconds. Changes emit
`pvp_cart_carriers`. A false carried field can cover a cart at base or on the
ground. `cart_objects` distinguishes those two states for carts visible to the
character and supplies their gameobject GUID and position for interaction.

Use `pvp-cart take` to pick up the opposing cart, `pvp-cart return` to
return a visible dropped friendly cart, and `pvp-cart deliver` to walk
into your team's depot with the opposing cart. You can deliver while your
own cart is away. Use `aura-cancel 140876` to drop the Alliance cart or
`aura-cancel 141210` to drop the Horde cart. The
`pvp_deepwind_cart_result` event reports the outcome. The client confirms
returns and deliveries with the player's scoreboard counters.

Use `pvp-status refresh` for individual cart captures and returns, and mine
assaults and defenses.

## Isle of Conquest

Queue with `bg-join 30`. `pvp-status` reports both teams' reinforcement
counts and the status of the docks, hangar, quarry, refinery, workshop and
both keeps. It also reports each keep's front, west and east gates as
`unbreached` or `breached`. Changes to these fields emit `pvp_objective`.

Nearby flags appear in `capture_banners` with position, distance, current state
and whether the flag is locked. Use `pvp-capture docks` or substitute
`hangar`, `quarry`, `refinery`, `workshop`, `alliance_keep` or `horde_keep`.
The flag must be visible to the client. A keep flag is locked until one of
its gates is breached. The client walks into range and uses Opening. It
reports `assaulted` or `defended` once the new state and personal credit
both arrive from the realm. Run `pvp-status refresh` to see individual
`bases_assaulted` and `bases_defended` on the scoreboard.

Use `pvp-seaforium take keep` for a Huge Seaforium Bomb or
`pvp-seaforium take workshop` for a regular bomb. The workshop must be
yours, and its piles can take about ten seconds to appear after capture.
Without a source name, the command picks the nearest eligible pile
shown under `seaforium_piles` in `pvp-status`. Pickup is confirmed by
the item appearing in a bag.

Use `pvp-seaforium plant horde_west_gate` or another gate name from
`pvp-status`. Add `keep` or `workshop` to choose the bomb explicitly.
The command approaches the named enemy gate from the character's side,
places the charge with the normal item action and waits for gate health
or breach state. `pvp_seaforium_result` includes the item-use result,
the observed gate health change and the corresponding keep on a breach.

After your team controls the hangar, use `pvp-gunship board` to
walk to a visible friendly portal and board the moving gunship.
`pvp-status` lists nearby portals under `gunship_portals`. The
`pvp_gunship_result` event confirms boarding against your team's ship
and includes its GUID and the observed deck position. Calling the
command again reports `already_aboard`.

Once aboard, use `pvp-gunship cannon` to walk to the nearest reachable,
available cannon on the same ship. The walk uses the ship's collision
model from the extracted VMAP data and the cannon's observed deck
coordinates. `pvp_gunship_result` reports `seated` after the realm
confirms the cannon seat and action bar. It also includes the starting
and final deck positions for the approach.

Run `vehicle-state` to see the cannon's action slot, then
`vehicle-cast 1 at=X,Y,Z` to fire at a world position. The
`vehicle_cast_result` event reports `executed` when the realm confirms
the shot. Use `vehicle-exit` to leave the cannon seat.

Use `pvp-gunship jump` while standing on deck to descend to the island.
The command walks to a launch point and waits for the current flight
path to offer clear, walkable ground below. It needs the extracted
flight paths, ship VMAP models and ground navigation data. The
`pvp_gunship_progress` event reports `waiting_for_landing` and
`departed`. The final `pvp_gunship_result` includes the landing
position, the observed parachute aura and health before and after the
jump. Add `timeout=SECONDS` when you want to wait longer for a landing
window.

## Strand of the Ancients

Queue with `bg-join 9`. `pvp-status` reports the attacking and defending
teams, the owner of each capturable graveyard and the state of all six gates.
A gate can be `intact`, `damaged` or `destroyed`.

Nearby graveyard flags appear under `capture_banners` with their positions and
lock status. Use `pvp-capture left_graveyard`, `pvp-capture right_graveyard`
or `pvp-capture central_graveyard` on the attacking team. Either the green
or the blue gate must be destroyed for the side flags. The central flag
also needs the red or purple gate to fall. Taking the central flag also claims
any remaining side graveyard for the attackers. `captured` confirms the cast
and the new owner in the current round. The scoreboard tracks gate and
demolisher destruction.

When the round clock is active, `round_ends_at` holds the realm's Unix
timestamp and `round_seconds_remaining` is calculated using the client's
clock. During preparation the battle clock is hidden. After the halfway switch,
the same fields report the new roles and the gates for the next round.

After the Ancient Gate falls, the attackers can use `pvp-relic` to
claim the Titan Relic. `pvp-status` reports the relic's GUID, distance and
lock state under `titan_relic` while it is visible. From outside the
breached Ancient Gate, WoWCli uses the extracted `mmaps` and `vmaps`
to walk to a spot on the hall floor with a clear view of the relic
surface within interaction range. `pvp_relic_result` includes the
interaction position for this approach and reports the side switch or
the match winner when confirmed before the round's normal expiry.

Use `pvp-seaforium take` to walk to the nearest visible pickup, listed
under `seaforium_piles` in `pvp-status`. `combat-state` shows the carrying
aura `52415`. Run `pvp-seaforium plant green_gate` near the Green Gate,
or use `blue_gate`, `red_gate`, `purple_gate`, `yellow_gate` or
`ancient_gate`. The command approaches the gate from the beach side when
its approach is on the extracted navigation mesh. It aims the ground
action at the gate. The `pvp_seaforium_result` event reports damage,
including a health change while the gate remains damaged. It confirms
destruction with the player's `gates_destroyed` counter.

During an active round, `pvp-status` lists the observed attack vehicles
and defense cannons under `siege_vehicles`, with their team, position,
health, and clickability. Use `pvp-siege board` to approach and board the
nearest usable vehicle for your side. Pass a listed GUID to select a
specific vehicle.

Attackers can drive with `goto-path`, then use `pvp-siege fire green_gate`
or another named gate to hurl a boulder. Defenders can use
`pvp-siege fire DEMOLISHER_GUID` from a cannon to fire a rocket at the
demolisher's observed position. The `pvp_siege_result` reports the cast
and the observed health change. Destruction is confirmed by the
corresponding personal scoreboard counter. Use `vehicle-exit` to leave
the seat.

On an isolated 5.4.8 realm, Alliance and Horde attackers each boarded
a beach demolisher, drove to the Green Gate, and earned gate
destruction credit. Both factions boarded the defense cannon and
landed rocket hits. The final run reduced the demolisher's health and
confirmed the defending player's destruction credit and the driver's
ejection. The fixture reduced the Green Gate's health to shorten
both runs.

Use `pvp-status refresh` for each player's `gates_destroyed` and
`demolishers_destroyed`. The final result appears in `last_result`.

## Alterac Valley

Queue with `bg-join 1`. `pvp-status` reports both teams' reinforcement
counts, the ownership and assault status of all seven graveyards and eight
bunkers or towers, and the owners of Irondeep and Coldtooth mines. A tower
that finishes burning is shown as `destroyed`. Snowfall Graveyard and the
mines can be `neutral`. Changes emit `pvp_objective`.

Nearby interactive flags appear under `capture_banners`. Use
`pvp-capture snowfall_graveyard`, `pvp-capture stoneheart_bunker` or
`pvp-capture iceblood_tower` to walk up and use the flag. The command
accepts all seven graveyards and eight bunkers or towers, using their names
from `pvp-status`. An assault or defense is confirmed by the matching
realm ownership change and personal graveyard or tower counter. Enemy
attacks can interrupt Opening. Clear the guards or have a teammate draw
their attention before trying again. A burned tower reports
`objective_destroyed`. Use `pvp-status refresh` for the individual flag counters.

The `alterac_mines` list gives each mine's owner, position and current
foreman's entry. It includes the GUID when that foreman is visible.
Use `pvp-capture irondeep_mine` or `pvp-capture coldtooth_mine`
to follow the ground route to the mine and fight its current foreman.
`pvp_capture_result` reports `captured` when the realm confirms
control for your team. This build keeps the personal mine counter
unchanged when the foreman dies.
For a route from the starting caves, the client can connect the two
short gaps in the extracted navmesh at the Horde cave exit and the
Coldtooth tunnel mouth. It checks the supporting floor and clearance
against the extracted VMAP models. The cave route waits for the Horde
gate to open. The `ground_link_progress` event reports
`waiting_for_gate` and `crossed`. The same connections are available
to `travel-to 30 X,Y,Z`.

The `alterac_commanders` section in `pvp-status` lists Balinda Stonehearth,
Captain Galvangar, Vanndar Stormpike and Drek'Thar with their faction,
role and spawn position. A visible unit adds its GUID, current position,
distance and health. `unobserved` means the client has no current unit
state. A visible corpse is reported as `dead`. Check the reinforcement
counters and final scoreboard for the match outcome.

Use `pvp-supplies irondeep_mine accept` or
`pvp-supplies coldtooth_mine accept` to take the matching quest from
your faction's quartermaster. Use `collect` once your faction controls the
named mine, then `turn-in` after collecting ten supplies. The command
reports the number in your bags, the boxes looted and the quest reward
receipt. A partial collection can be resumed with another `collect`.

In this realm revision, two Coldtooth crates spawn in the south and ten
alongside Irondeep crates in the north. If collection stops after two,
keep Coldtooth under your faction's control and resume `collect` near the
remaining crates in Irondeep. Nearby enemies can interrupt opening a crate.

## Arena Shadow Sight

```text
pvp-sight status
pvp-sight wait
pvp-sight take
pvp-sight wait north timeout=90
pvp-sight take north timeout=25
```

`pvp-sight status` and `pvp-status` (under `shadow_sight`) show the two
spawn names, observed positions, distances in yards, preparation state
and your own Shadow Sight aura. Use `north` or `south` in Nagrand,
Ruins of Lordaeron and Ring of Valor. Use `east` or `west` in Blade's
Edge, Dalaran Sewers, Tol'viron and The Tiger's Peak.

`wait` stays in place until preparation ends and a point is visible.
Its 165-second default covers the starting countdown and the first
spawn. A visible object behind closed gates can still report
`preparing` on `take`. Use `take` after `wait` to walk to the nearest
visible pickup or specify a point. The walk has a 30-second default
and keeps the selected object even if a different one appears.

The aura reveals stealth and invisibility and increases damage taken
by 5% on build 18414. `take` is an explicit action.

Read `pvp_sight_result.status`. Both triggers grant spell `34709`.
`acquired` requires a new personal aura within five yards of the
selected point. `point_unconfirmed` means the aura appeared too far
away to attribute it to that point. `already_active` leaves the
character in place. If another player takes the pickup, a disappearance
without a personal aura reports `pickup_gone`.

## Dalaran Sewers

When the realm flushes the starting pipes, WoWCli acknowledges your
knockback and follows its direction and speeds. The client uses the
extracted `vmaps/` to find the first floor on the arc. It pauses normal
walking in the air and replans from the landing. `knockback_movement`
reports `started`, `landed` or `interrupted` on a position correction.
`landing_unknown` means no floor could be verified. Check that the
matching VMAP files are installed. The same handler also covers
[spell knockbacks on dry ground](travel/movement-forces.md#instant-knockbacks).

In a Dalaran Sewers arena, `pvp-status` includes the central waterfall
under `arena_hazards.waterfall`. Its `warning` phase means the water
curtain has appeared and collision is still off. In the `active` phase
the center blocks movement and the arena applies knockback. The
`clear` phase means the curtain and collision are both off.

`waiting_for_start` means the observed starting gates are closed.
`awaiting_objects` means the client has insufficient object updates
to identify the phase. `pvp_arena_hazard` events report changes as the
realm updates the waterfall objects.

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

Four ordinary level-90 characters queued for 2v2 skirmishes on an
isolated 18414 realm. The fixture selected the arena. Both Shadow
Sight positions were claimed on Nagrand, Blade's Edge, Ruins of
Lordaeron, Dalaran Sewers, Tol'viron and The Tiger's Peak. An early
`take` stayed behind the gates. Only the characters who reached the
pickups received the aura. A second `take` returned `already_active`
and leaving the arena cleared the pickup state.

In two Dalaran Sewers matches the four characters left the pipes
under the realm's knockback and landed on the two ramps. Before the
second pickup run each teammate checked their partner's landing with
`nearby`. All four observations agreed to within 0.01 yard.

Ring of Valor is disabled in the tested database. Enabling it in the
temporary database reproduced an early draw with both teams alive.
The server could not create elevator `194582` because its animation
was missing from `TransportAnimation.dbc`. The default start records
`1966` and `1967` also placed the teams near the map origin. Testing
with in-arena locations `1364` and `1365` reproduced the same elevator
error. The point names for this map come from `BattlegroundRV.cpp`.
A live pickup remains unverified there.

Four ordinary characters joined a 2v2 Dalaran Sewers match on an isolated
build 18414 realm. All four received the 60-second preparation timer.
The remaining time decreased between requests and cleared on leaving
while the countdown was still active.

On a separate isolated realm, two ordinary players entered Strand of the
Ancients and received the 120-second preparation timer. The attackers
breached the gates and used the Titan Relic. Both sides received the
60-second preparation timer after the swap. Preparation cleared when
each round's battle clock started. The fixture reduced the minimum team
size and gate durability and placed characters near the objectives.

Three ordinary characters on the isolated 5.4.8 realm walked to the Goblin,
Central and Pandaren mine targets and contested them with `pvp-capture`.
A test GM shortened travel between the locations. After the mines became
controlled, Horde contested Central and Alliance took it back. The
scoreboard confirmed each player's mine assaults and the Central defense.

On an isolated 5.4.8 realm, four ordinary characters used `pvp-capture`
at Blacksmith in Arathi Basin and Waterworks in Battle for Gilneas. A
test GM shortened the approach. On each map, Alliance walked into range,
assaulted the neutral point, and waited for the realm to grant control.
Horde then contested it and Alliance took it back. The scoreboard
credited both Alliance players with one assault and one defense.

Two ordinary players used `pvp-gunship board` on an isolated 5.4.8
realm. A test GM set their starting positions near the hangar.
Alliance captured the hangar, then walked to its portal and boarded.
Horde was refused until it captured the same hangar, then walked to
its own portal and boarded its own ship. The realm sent two different
transport GUIDs and the corresponding ships were visible. A repeated
command on each deck reported `already_aboard`. Each player saw five
cannons belonging to their own ship.

In separate runs on an isolated 5.4.8 realm, an ordinary player on
each side used `pvp-gunship cannon` to walk about 28 to 30 yards from the
portal arrival point, then received seat 0 and the Airship Cannon
action. The realm confirmed a shot from each cannon GUID
(66518 for Alliance and 66529 for Horde). The shots used test coordinates.
Horde also used `vehicle-exit` and confirmed the release of its seat.

Two ordinary players used `pvp-gunship jump` in an isolated 5.4.8 match.
The Alliance character waited for open ground below before jumping and
descended about 90 yards. The Horde character descended about 151 yards.
Both received the realm's Parachute aura (66657) and retained their
pre-jump health through landing.
Both then used ordinary ground travel for about 7.5 yards. The test
realm's saved character positions matched both endpoints and recorded
no transport attachment after the jump.

Two ordinary players used `pvp-seaforium` in Isle of Conquest on an
isolated 5.4.8 realm. They walked to visible stockpiles and approached
each gate on foot. Both the workshop bomb and the huge bomb appeared
in bags and were consumed by the normal ground-targeted item action.
The Horde front gate retained stock durability in the damage check.
In a separate breach check the fixture seeded all six gates with
9,000 health so both factions could finish the test in one match.
The players breached all six gates, and each side assaulted the enemy
keep flag after its western gate opened. A test GM set the starting
positions between objectives.

Two ordinary players used `pvp-relic` from outside the breached Ancient
Gate on an isolated 5.4.8 realm. A test GM placed each attacker at the
same starting point outside the gate. The players walked the remaining
65 yards through the gate and reached the relic from the hall floor.
In both rounds the defending client's ordinary player updates showed
the attacker at the same position reported by `pvp_relic_result`. The
first capture swapped sides and the second settled the match. The same
ground route is included in the offline navigation validator.

Two ordinary players used `pvp-seaforium` during both Strand rounds on
an isolated 5.4.8 realm. A test GM shortened travel between objectives.
On the first approach the attacker walked to pick up the charge and
again to place it at the Green Gate. The two players destroyed all six
named gates across the match, including both Ancient Gates. Three
charges took the Red Gate from 100% health to 65.1%, 30.6% and 0%.
The realm credited each destroyed gate to its attacker. The defender
could not pick up seaforium, and the command refused to plant without
a charge. Both Titan Relic captures resolved the expected round outcomes.

Two ordinary players ran `pvp-relic` on an isolated 5.4.8 realm. The
command rejected the defender and rejected the attacker while the
Ancient Gate was intact. Each faction used seaforium to breach the
gates during its attack. A test GM shortened travel between objectives
and placed the attackers within range of the relic. The Horde capture
swapped sides and reset the gates. The faster Alliance capture
settled the match, and both clients received the Alliance win.

Six ordinary characters used `pvp-ctf` on an isolated 5.4.8 realm. Test
GM positioning set up the initial flag pickups and drops. In Warsong
Gulch and Twin Peaks, a carrier could deliver only after the team's own
flag had been returned. On each map, the carrier returned the dropped
friendly flag, then walked the full route from the opposing base into
the team's capture area. The realm credited one return and one capture
to each carrier. In Eye of the Storm, Alliance retook the neutral flag
from the ground and delivered it to the nearest Alliance-controlled
tower, Fel Reaver Ruins. The realm credited one capture. The named Mage
Tower was unavailable to Alliance while Horde controlled it.

Six ordinary players used the GUIDs from `flag_objects` on an isolated
5.4.8 realm. A test GM shortened travel to the flag rooms and the center
stand. In Warsong Gulch and Twin Peaks, Alliance picked up and dropped
the Horde flag. Horde used the dropped flag's GUID and the scoreboard
recorded one return on each map. In Eye of the Storm, Horde took the
neutral flag from the ground, dropped it, and watched it return to the
center. The temporary objects disappeared and the stands reappeared.

Two ordinary players entered Eye of the Storm on an isolated 5.4.8 realm.
A test GM shortened travel to the center and to Fel Reaver Ruins. The
Alliance player picked up the flag, walked, and dropped it by cancelling
the aura. Both clients saw one carrier and the Horde client received the
position change and drop. After the flag returned, the Horde player took
it to the Horde-controlled Fel Reaver Ruins. Delivery cleared the carrier
and the realm's scoreboard recorded one flag capture.

Four ordinary characters entered Warsong Gulch and Twin Peaks on an
isolated 5.4.8 realm. A test GM shortened travel to the flag rooms. On
each map, both players picked up the opposing flag and saw the same
carrier records. Moving a carrier updated the coordinates on the other
player's client. Each drop removed only its own carrier, and leaving
removed the battleground's carrier list.

The isolated 5.4.8 realm admitted one player per side for Warsong Gulch.
A test GM shortened travel between the flag rooms. An ordinary player
picked up and captured the flag three times. Each pickup was observed and
each capture cleared the carrier. Both players received the 3–0 settlement,
and the result stayed available after leaving.

A rated Ring of Valor match returned an early draw. WoWCli decoded the
draw and the rated scoreboard. The fixture selected the arena map.

A rated Dalaran Sewers match started with two players alive on each
side. As one side left one player at a time, WoWCli showed the 2–1
alive count and then the server's winner and team rating fields.

A separate rated 2v2 match on the isolated realm confirmed the full
waterfall cycle. Ordinary characters on both sides observed the clear,
warning, active and clear phases. The collision flag became true only
during the active phase. Leaving the arena cleared the hazard from
`pvp-status`. The fixture selected the arena map and used the realm's
native timers.

On the isolated realm, one player per faction entered Arathi Basin and
Battle for Gilneas. A test GM shortened travel to the flags. Ordinary
players used `Opening` to contest Blacksmith and Waterworks. The client
reported both captures, resource ticks, opposing assaults, and successful
defenses. After the opposing players left, the realm settled both matches
using a 15-second test timer.

Four ordinary players on an isolated 5.4.8 realm walked into the four capture
areas using `pvp-capture` and took two towers per team. At Mage Tower, one
player from each team held the bar at 71. Alliance left the area and
a second Horde player arrived. The tower became neutral, then Horde
controlled it at progress 29, changing the tower count from 2–2 to 1–3.
The local progress cleared on departure. The fixture used GM positioning
to shorten travel to points outside the capture zones.

In a live Eye of the Storm match, the two players saw their own capture
bars while taking Mage Tower and Blood Elf Tower. Both sides saw the tower
owners and resource gains. A Horde player picked up the central flag and
dropped it by removing its aura. After it returned, the Alliance player
took it to Mage Tower, earning the flag capture and its resource bonus.
The flag returned again and the realm settled the match after the
opposing player left. The isolated fixture used one player per side and
GM positioning to shorten travel.

A live Twin Peaks match tested pickup, drop, player return, and timed
return. The players received the countdown and three flag captures
through to the 3–0 settlement. The scoreboard also confirmed the
defender's player return. A separate Warsong Gulch match confirmed the
countdown and timed return of a single dropped flag. The isolated realm
used one player per faction, with GM positioning to shorten travel.

Five ordinary characters joined an isolated 5.4.8 match. Four used
`pvp-orb` to walk to and pick up the orange, purple, green and blue orbs.
Each pickup increased the holder's personal count, and both teams scored
while carrying. The command reported when a player already held an orb or
when their target had been taken. A melee defeat returned the purple orb.
The fifth character picked it up, then left the match and the orb returned
again. The fixture used GM positioning to shorten travel and set the purple
holder to one health before the ordinary player's attack.

Four ordinary players joined a live Temple of Kotmogu match and picked up
the four orbs out of color order. Both teams saw each orb matched to its
carrier, team and map position. Resource points accrued on both sides,
and the scoreboard showed one pickup and positive orb points per player.
When the purple carrier left, the orb returned and the three remaining
carrier records stayed matched. The realm settled the match after the
other Horde player left. The isolated fixture used two players per side
and GM positioning to shorten travel.

Four ordinary players left their starting platforms on an isolated 5.4.8
realm after the gates opened. Horde set the east switch to Lava and
escorted cart 1 there. Alliance delivered cart 2 to Waterfall and set the
north switch to Diamond before delivering cart 3 there. The personal
scoreboard confirmed one capture for each escort. Both switches were then
set back to their original routes. A GM enabled battleground testing mode
to start the match with four players. All four characters moved from the
starting platforms through ordinary movement packets.

Four ordinary players entered Silvershard Mines on an isolated 5.4.8 realm.
The client observed the three neutral carts, tracked Alliance control of cart 2
and Horde control of cart 3, and saw team resources increase on both sides.
Cart 2 reached the Waterfall depot. The client received the Alliance delivery
event, observed the score increase and read the escort's cart capture from the
scoreboard. The fixture used GM positioning to shorten player travel.

Four ordinary players entered Deepwind Gorge on an isolated 5.4.8 realm.
All three mines passed through contested and controlled states, and both
teams received gold. The client tracked an Alliance player stealing the Horde
cart, the carrier position, and the Horde's reduced gold. The Alliance carrier dropped the cart by cancelling its aura.
A Horde player returned the dropped cart and recovered its gold. Another
Alliance player captured the cart by walking into the Alliance depot trigger.
The live scoreboard confirmed a Horde return and an Alliance capture.
The fixture used GM positioning to shorten player travel.

Two ordinary players used `pvp-cart take`, `pvp-cart return` and
`pvp-cart deliver` on an isolated 5.4.8 realm. A test GM set the starting
positions. Horde returned its dropped cart and gained one return.
Both players then stole the opposing cart and began delivery while their
own cart was still away. Each walked from the opposing cart stand into
their own depot, roughly 600 yards away in a straight line. Both players
gained one capture. The realm's cart follower emitted repeated spell
52595 result 29 messages in transit, and both depot entries still resolved.

Three ordinary players used `pvp-capture` to assault all five neutral flags
and both keeps in Isle of Conquest. The command reported each keep as locked
before its western gate was breached with a Huge Seaforium Bomb. Alliance
defended the docks after a Horde assault. The scoreboard confirmed eight
assaults and one defense across the three players. The fixture used GM
positioning to shorten travel and reduced both western gates to 9,000 health.

Four ordinary players entered Isle of Conquest on an isolated 5.4.8 realm.
The refinery, quarry, workshop and docks each transitioned from contested to
controlled after the players captured their flags. Both teams started with
300 reinforcements and gained reinforcements from the refinery or quarry.
The scoreboard recorded one assault for each player. An Alliance player used
two native siege charges to breach the Horde's west gate. Both teams saw the
west gate update, and the other five gates remained unbreached. The isolated
fixture used GM positioning and lowered the west gate's health to 18,000.

Two ordinary players tested named graveyard captures in both rounds on an
isolated 5.4.8 realm. Horde opened the green and purple gates, captured the
left and central flags, and observed the central capture award the right
graveyard as well. The Titan Relic swapped the roles and reset the flags and
gates. Alliance then opened the blue gate and captured the right flag while
the other graveyards stayed with Horde. The fixture used GM positioning to
shorten travel and reduced the five tested gates to 4,000 health each.

Four ordinary players entered Strand of the Ancients on an isolated 5.4.8
realm. The first attacker used seaforium to damage and then destroy the green
gate, captured the left graveyard, and broke the purple, yellow and ancient
gates. After the Titan Relic was activated, the teams swapped roles and all
gates reset. The second round counted down from the time set by the first
capture. The final scoreboard awarded the match to the first attacker when
the second attacker ran out of time. The fixture used GM positioning to
shorten travel and reduced the health of the four tested gates.

Four ordinary players used `pvp-capture` on all fifteen Alterac Valley
flags. Snowfall changed sides twice while contested and later came under
Alliance control. Alliance defended Stoneheart Graveyard and Stoneheart
Bunker. The scoreboard confirmed seventeen assaults and two defenses.
Iceblood Tower burned on the original timer, after which the command
reported `objective_destroyed`. The isolated realm used GM positioning to
shorten travel and set the guards to passive for the full capture run.
A separate run with active guards confirmed that an interrupted Opening
returned `cast_rejected`.

In a separate 5.4.8 match, an Arms warrior from each faction used
`pvp-capture` to take a neutral mine. Alliance and Horde then retook the
opposing mines with an Arms warrior and a Protection warrior on each
side. All four captures confirmed the new owner and replacement
foreman. The personal mine counter stayed at zero on both teams.
A test GM provided level-appropriate gear and set the starting
positions about 25 yards from the foremen. The foremen and their
guards used the realm's normal health and combat settings.

In the route checks, ordinary Alliance and Horde players used
`travel-to` from their original spawns to the same point in neutral
Coldtooth. Horde waited at the closed cave gate and crossed both ground
links. Alliance crossed the mine entrance after the longer surface
route. The realm saved both players at the reported destination. In a
separate run, an ordinary Horde player used `pvp-capture coldtooth_mine`
from the starting cave, crossed both links and captured the mine.
The isolated navigation realm reduced automatic creature aggro.
The players started at their native positions, and the gate opened
through the realm's battleground start.

In isolated 5.4.8 matches, the client observed all four Alterac commanders
alive, and reported Drek'Thar as unobserved before he came into range.
Ordinary players killed Captain Galvangar and Balinda Stonehearth. Each
corpse had the same GUID as the living unit, and its faction's reinforcements
fell from 600 to 500. In a separate match, an ordinary Alliance character
used a direct attack to kill Drek'Thar, and the scoreboard confirmed the
Alliance victory. The fixture provided gear, used GM positioning, and
reduced commander health and automatic creature aggro to isolate the checks.

In separate isolated 5.4.8 matches, ordinary Alliance and Horde characters
accepted all four mine supply quests. The command refused early turn-ins
and pickup from neutral mines. Alliance looted ten Irondeep boxes and
completed quest 5892. Horde looted two Coldtooth boxes in the south, captured
Irondeep, looted eight more in the north, and completed quest 5893.
Both characters received a server reward receipt, and all ten quest items
were removed from each bag. A test GM provided gear and positioned the
characters near the mines and quartermasters. The fixture reduced automatic
creature aggro and kept the original crate spawns and loot.

Four ordinary players entered Alterac Valley on an isolated 5.4.8 realm.
Alliance captured Snowfall Graveyard and defended Stoneheart Bunker after a
Horde assault. Alliance and Horde defeated the original bosses of Irondeep
and Coldtooth mines respectively, and both teams gained reinforcements.
When Iceblood Tower burned, the client reported it as destroyed and observed
Horde's 75-point reinforcement loss. The test used GM positioning to shorten
player travel and reduced the health of the two mine bosses in the isolated
realm. It used the realm's original capture timers.

On an isolated 5.4.8 realm, an ordinary Alliance player observed the
Tol Barad truce and preparations, accepted the battlefield invitation,
and captured Ironclad Garrison. The client received the capture bar,
the change of ownership and the updated capture count. A test GM used
the realm's building-state spells to damage and destroy East Spire.
The ordinary player received both tower updates, the destroyed-tower
count and the five-minute deadline extension. After the battle ended,
the client showed the next start time and cleared all battlefield
fields on entering Tol Barad Peninsula on the same map. The fixture
used GM positioning and shortened the capture timer.

Two ordinary characters entered Wintergrasp on an isolated 5.4.8 realm.
A Horde character took the Sunken Ring workshop. Both clients saw the
change of ownership, and the faction vehicle limits shifted from Horde
8 and Alliance 16 to 12 each. The capturing character saw its capture
bar and the bar cleared after leaving the workshop. A test GM triggered
the tower and gate damage with building-state spells, then summoned a
temporary catapult inside Wintergrasp. The ordinary Alliance character
saw the southern tower and fortress gate become damaged and destroyed,
and the Alliance vehicle count rise from zero to one. After the battle,
the client showed the next start time and cleared all battlefield
fields on arrival in Dalaran. The fixture used GM positioning and
shortened the workshop capture timer.

On an isolated 5.4.8 PvP realm, ordinary Alliance and Horde characters
captured the three Hellfire towers. Alliance first took Broken Hill
and The Overlook. Horde took Broken Hill from Alliance and captured
The Stadium. Both sides received the final Alliance 1, Horde 2
counts, and players near the flags received the capture bar. The
fixture shortened capture times and positioned the characters at
the objectives. Moving from Hellfire Peninsula to Shattrath cleared
the snapshot and produced no spurious ownership or count changes.

On an isolated 5.4.8 PvE realm, an ordinary character enabled the
manual PvP flag and captured Broken Hill. Back in a friendly zone,
the off request started the realm's timer and the on request cancelled
it. After a second off request, the first off status was observed at
the 305-second poll. The fixture positioned the character and shortened
the tower capture timer. The PvP disable timer ran at its native length.

On an isolated 5.4.8 realm, an ordinary Alliance character captured
Halaa from neutral. A Horde character used Opening on the destroyed
south wyvern roost, and an Alliance character used Opening on the
bomb wagon to destroy it again. The Horde character then defeated a
guard. Both sides received the change from 11 to 10 guards. The Alliance
character entered Hellfire Peninsula and saw its tower states instead
of Halaa's objectives. The fixture positioned the characters, shortened
the capture timer and reduced guard health.

A later isolated live check used `pvp-halaa` on ordinary characters.
Horde repaired the south roost, boarded taxi path 520 and received its
native arrival at the southwest landing point. Alliance sabotaged the
roost, and both clients read the destroyed state. Repeating the repair
or sabotage reported the existing state. The fixture positioned the
characters and shortened the capture timer.

On an isolated 5.4.8 realm, an ordinary Alliance character captured
both Zangarmarsh beacons. The scout indicator became ready and the scout
offered the flag option. Selecting it produced no flag aura. In this
realm's `OPvPCapturePointZM_GraveYard::HandleGossipOption`, the server
compares creature entry IDs with scout slot values 0 and 1.

The fixture then gave that character the standard spell for the rest
of the live test. WoWCli read the active Alliance standard aura.
The character used Opening on the neutral graveyard banner, the realm
changed the graveyard to Alliance, and the character's flag aura
cleared. A Horde observer received the ownership change. Entering
Nagrand cleared the Zangarmarsh state. The fixture positioned the
characters and shortened the beacon capture time.

On an isolated 5.4.8 PvE realm, two ordinary characters enabled their
manual PvP flags. Horde captured the northwest Spirit Tower. Alliance
retook it and captured the other four towers. Both characters saw the
lock and its owning faction, and the timer advanced from 360 to 359
minutes. The Alliance character received the victory aura. Horde could
no longer contest the northwest tower during the lock. A move to
Zangarmarsh cleared Terokkar's objectives and lock state. The fixture
used GM positioning and shortened tower capture times. The lock timer
ran at its native rate.

On an isolated 5.4.8 realm, ordinary Alliance and Horde characters each
used a Silithyst Geyser and walked into their faction's delivery point.
Each pickup set the carrying aura. Each delivery removed it, applied
Traces of Silithyst and increased that faction's count. Both players saw
the 1–1 total against the 200 delivery goal. When the Alliance player
entered Tanaris, WoWCli cleared the local display without reporting a
score reset. The Horde player still saw 1–1. The fixture positioned
the characters and placed a stock geyser near each delivery point.
