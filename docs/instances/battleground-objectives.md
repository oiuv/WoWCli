# Battleground objectives

[PvP scores and status](../gameplay/pvp.md) · [Queue for a match](../instances/battlegrounds.md) · [Live checks](../playtests/pvp.md)

[Take, return and deliver flags](#take-return-and-deliver-flags) · [Capture-point battlegrounds](#capture-point-battlegrounds) · [Eye of the Storm](#eye-of-the-storm) · [Temple of Kotmogu](#temple-of-kotmogu) · [Silvershard Mines](#silvershard-mines) · [Deepwind Gorge](#deepwind-gorge) · [Isle of Conquest](#isle-of-conquest) · [Strand of the Ancients](#strand-of-the-ancients) · [Alterac Valley](#alterac-valley)

## Take, return and deliver flags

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

For gate health, check `pvp-status` under `visible_gates`. Each loaded
gate has a name, entry, GUID, position and distance. `health_byte` is the
0–255 bar and `health_pct` is the rounded percentage. Both are null
when no health field is available. `state` comes from the map icon.
Off-screen gates may still have a known state in `objectives`.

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
A gate can be `intact`, `damaged` or `destroyed`. As on
[Isle of Conquest](#isle-of-conquest), `visible_gates` gives the health
bar separately. A partially damaged gate can still show `intact` on the map.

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
corresponding personal scoreboard counter. Check [building events](../combat-state.md#combat-log)
with `combat-log type=building` for the actual hit credited to your
character. Use `vehicle-exit` to leave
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
