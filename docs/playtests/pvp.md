# PvP playtests

[Match status](../gameplay/pvp.md) · [Arena actions](../instances/arenas.md) · [Battleground objectives](../instances/battleground-objectives.md) · [Outdoor PvP](../gameplay/outdoor-pvp.md)

- Arenas · [Arena pickups and starting areas](#arena-pickups-and-starting-areas) · [Arena scores and the Dalaran Sewers waterfall](#arena-scores-and-the-dalaran-sewers-waterfall)
- Battlegrounds · [Flag captures and returns](#flag-captures-and-returns) · [Arathi Basin and Battle for Gilneas points](#arathi-basin-and-battle-for-gilneas-points) · [Eye of the Storm flag and towers](#eye-of-the-storm-flag-and-towers) · [Temple of Kotmogu orbs](#temple-of-kotmogu-orbs) · [Silvershard Mines switches and escorts](#silvershard-mines-switches-and-escorts) · [Deepwind Gorge mines and carts](#deepwind-gorge-mines-and-carts)
- Sieges · [Isle of Conquest gunships and keeps](#isle-of-conquest-gunships-and-keeps) · [Strand of the Ancients round changes and gates](#strand-of-the-ancients-round-changes-and-gates) · [Alterac Valley banners and supplies](#alterac-valley-banners-and-supplies)
- Outdoor zones · [Tol Barad truce and capture](#tol-barad-truce-and-capture) · [Wintergrasp control changes](#wintergrasp-control-changes) · [Hellfire Peninsula and manual PvP flags](#hellfire-peninsula-and-manual-pvp-flags) · [Halaa roosts and flights](#halaa-roosts-and-flights) · [Zangarmarsh beacons and graveyard](#zangarmarsh-beacons-and-graveyard) · [Terokkar Forest tower lock](#terokkar-forest-tower-lock) · [Silithus deliveries](#silithus-deliveries)

## Arena pickups and starting areas

A rated 2v2 on map 572 checked preparation in two waves. One player per
team entered first. Each saw the teammate join, and all four players saw
the opposing pair's GUIDs and specializations match the other players'
own character panels (Arms and Holy against Protection and Marksmanship).
When one warrior left, the hunter saw that teammate's departure. After
settlement all four returned to their original maps with no retained
opponents or teammate changes.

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

## Arena scores and the Dalaran Sewers waterfall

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

## Flag captures and returns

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

A live Twin Peaks match tested pickup, drop, player return, and timed
return. The players received the countdown and three flag captures
through to the 3–0 settlement. The scoreboard also confirmed the
defender's player return. A separate Warsong Gulch match confirmed the
countdown and timed return of a single dropped flag. The isolated realm
used one player per faction, with GM positioning to shorten travel.

## Arathi Basin and Battle for Gilneas points

On an isolated 5.4.8 realm, four ordinary characters used `pvp-capture`
at Blacksmith in Arathi Basin and Waterworks in Battle for Gilneas. A
test GM shortened the approach. On each map, Alliance walked into range,
assaulted the neutral point, and waited for the realm to grant control.
Horde then contested it and Alliance took it back. The scoreboard
credited both Alliance players with one assault and one defense.

On the isolated realm, one player per faction entered Arathi Basin and
Battle for Gilneas. A test GM shortened travel to the flags. Ordinary
players used `Opening` to contest Blacksmith and Waterworks. The client
reported both captures, resource ticks, opposing assaults, and successful
defenses. After the opposing players left, the realm settled both matches
using a 15-second test timer.

## Eye of the Storm flag and towers

Two ordinary players entered Eye of the Storm on an isolated 5.4.8 realm.
A test GM shortened travel to the center and to Fel Reaver Ruins. The
Alliance player picked up the flag, walked, and dropped it by cancelling
the aura. Both clients saw one carrier and the Horde client received the
position change and drop. After the flag returned, the Horde player took
it to the Horde-controlled Fel Reaver Ruins. Delivery cleared the carrier
and the realm's scoreboard recorded one flag capture.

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

## Temple of Kotmogu orbs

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

## Silvershard Mines switches and escorts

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

## Deepwind Gorge mines and carts

Three ordinary characters on the isolated 5.4.8 realm walked to the Goblin,
Central and Pandaren mine targets and contested them with `pvp-capture`.
A test GM shortened travel between the locations. After the mines became
controlled, Horde contested Central and Alliance took it back. The
scoreboard confirmed each player's mine assaults and the Central defense.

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

## Isle of Conquest gunships and keeps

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

## Strand of the Ancients round changes and gates

After relogging on Strand, two characters saw the same Green Gate at
90.6% and the repaired Blue Gate at 59.6%. A later hit took the Green
Gate from 81.6% to 72.5% on the driver's display. Both clients showed
the same health byte (185) while the map icon still said `intact`.
On Isle of Conquest the three visible Alliance gates each showed a full
bar (255) and `unbreached`.

Four ordinary characters tested [building events](../combat-state.md#combat-log)
in a small match with the usual gate health. The driver reached the Green
Gate from the dock, triggered 1,000 damage and saw the bar fall from 100%
to 90.6%. The gate icon still said `intact`. The other attacker walked from
the opposite dock to the Blue Gate. The blast (52408) reported 4,500 damage
and the bar fell from 100% to 58.8%. Neither player received the other's
report. Both defenders saw the damaged Blue Gate without either damage
record.

A defender then walked to the Blue Gate. A test GM temporarily granted
Repair Building (57586) to check the protocol. One cast produced two
positive health deltas, 48 and 49, on the same gate GUID. Both records
carried spell ID 0. The GM removed the temporary spell after the check.

On a separate isolated realm, two ordinary players entered Strand of the
Ancients and received the 120-second preparation timer. The attackers
breached the gates and used the Titan Relic. Both sides received the
60-second preparation timer after the swap. Preparation cleared when
each round's battle clock started. The fixture reduced the minimum team
size and gate durability and placed characters near the objectives.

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

## Alterac Valley banners and supplies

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

## Tol Barad truce and capture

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

## Wintergrasp control changes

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

## Hellfire Peninsula and manual PvP flags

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

## Halaa roosts and flights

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

## Zangarmarsh beacons and graveyard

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

## Terokkar Forest tower lock

On an isolated 5.4.8 PvE realm, two ordinary characters enabled their
manual PvP flags. Horde captured the northwest Spirit Tower. Alliance
retook it and captured the other four towers. Both characters saw the
lock and its owning faction, and the timer advanced from 360 to 359
minutes. The Alliance character received the victory aura. Horde could
no longer contest the northwest tower during the lock. A move to
Zangarmarsh cleared Terokkar's objectives and lock state. The fixture
used GM positioning and shortened tower capture times. The lock timer
ran at its native rate.

## Silithus deliveries

On an isolated 5.4.8 realm, ordinary Alliance and Horde characters each
used a Silithyst Geyser and walked into their faction's delivery point.
Each pickup set the carrying aura. Each delivery removed it, applied
Traces of Silithyst and increased that faction's count. Both players saw
the 1–1 total against the 200 delivery goal. When the Alliance player
entered Tanaris, WoWCli cleared the local display without reporting a
score reset. The Horde player still saw 1–1. The fixture positioned
the characters and placed a stock geyser near each delivery point.
