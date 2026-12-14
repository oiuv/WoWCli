# Scenario progress

Run `scenario-state` after entering a scenario. The result includes the map,
scenario ID, current zero-based stage, objectives, and progress observed in
earlier stages. The client reads objective names and required counts from
the extracted build 18414 data. An objective quantity of `null` means the
realm has yet to send credit for that objective.

```text
lfg-join 511 roles=dps
lfg-status
lfg-accept auto
scenario-state
```

- `scenario_update` reports the latest stage from the realm.
- `scenario_progress` reports a server objective update and its stage when known.
  The `progress` list in each stage preserves the raw objective ID and count.
- `scenario_completion` carries the Dungeon Finder settlement for the active
  scenario, including the actual dungeon entry and any reported rewards.

The status is `waiting` before the realm starts the first stage, `active` during
the run, and `completed` after the matching Dungeon Finder settlement arrives.
Outside the instance, `scenario-state` reports `unobserved` and retains the last
confirmed settlement for the current character session.

The client data lookups use `Scenario.dbc`, `ScenarioStep.dbc`, and
`CriteriaTree.dbc` for names and objectives, and `LfgDungeons.dbc` to match
the settlement to the current map.

### Battle on the High Seas

Walking on map `1099` requires a complete path on the deck. A path that
stops at the edge of a different ship returns `deck_unreachable`. This
also applies to automatic recovery before a gameplay action. As a ghost,
use `corpse-location` and `corpse-return` to check whether the body is
reachable. `no_path` leaves the character in place.

On an isolated realm, two ghosts separated from their bodies by open
water stopped in place. A test character placed back at the ship entrance
reclaimed the corpse and walked upstairs and back. A direct walk to a
different ship stopped on the upper deck.

#### Climb back aboard

After [returning across the water](../gameplay/death-recovery.md#returning-across-the-water)
and reclaiming the body, use the net next to the starting ship.

```text
high-seas status
high-seas climb
```

`high-seas status` lists visible nets and rope ladders by distance. Each
row has its GUID, entry, position, interaction blocks and expected landing.
`high-seas climb [ENTRY] [timeout=SECONDS]` uses the nearest match once.
Move within five yards first. An unavailable or blocked object leaves the
character in place. If a teammate is already using the net, wait for
`in_use` to clear before trying again. The two ladders with entry `216077` lead to different
decks. Check the coordinates in `landing` to distinguish them.

`high_seas_progress` reports `boarded` after the character takes a seat.
The final `high_seas_result` reports `arrived` after leaving the vehicle
within two yards of the expected landing. If the wait expires, check
`vehicle-state` and `state` before retrying.

On a local Horde run of scenario `654`, a player climbed net `216076`
from the water after reclaiming a corpse. A second player tested both
nets (`216076` and `216078`) and both ladders from prepared water-level
positions. Each ride confirmed a seat on vehicle `67331` and the expected deck.

#### Cross to the second ship

After the first objective, inspect `transfers` and take the available
ride. Characters in a group should go one at a time.

```text
high-seas status
high-seas cross
```

`high-seas cross [ENTRY] [timeout=SECONDS]` walks to the selected transfer
on the current deck, checks that it is still usable and requests a ride
once. The timeout covers both walking and the ride. Use the final
`high_seas_result` to decide whether to continue.

- `transfer_unavailable` means the requested transfer is missing.
- `approach_failed` can occur when the object is visible on another ship.
- `boarding_unconfirmed` means no seat on the specific vehicle was observed.
- `arrived` requires boarding, leaving and reaching the expected deck.

On an isolated Horde run, entry `71331` appeared after the first stage.
One character walked from 20.81 yards away and reached
`2334.34,-4210.11,11.17` in 9.74 seconds. The position persisted after
a fresh login. Using the original transfer from across the water returned
`approach_failed` and left the character on the second ship.

The tested realm announced scenario `182` in place of `239` after the
first objective. On re-entry it reported stage zero again. Use the
visible interactions to decide which route is currently open.

#### Take the zipline

`high-seas status` lists the visible `ziplines` in distance order, including
their availability, expected vehicle, release point and deck surface.
Use `219270` for the outbound ride and `216074` to return. Each unlocks
as the party completes objectives.

```text
high-seas status
high-seas zip 219270
high-seas zip 216074 timeout=60
```

`high-seas zip [ENTRY] [timeout=SECONDS]` chooses the nearest match,
walks to it on the current deck and interacts once. The default budget
is 40 seconds. If the rope is locked or in use at
the start, `interaction_blocked` leaves the character in place. A teammate
using it mid-approach no longer interrupts the walk. The client checks
availability again at the rope before clicking.
`boarded` confirms a seat on the expected vehicle. `arrived` also requires
the passenger to exit and finish the short fall onto the destination deck.

If the ride outlasts the command, check `vehicle-state` and allow the
vehicle to finish. Run `high-seas status` again. When `landing_pending`
shows the zipline entry, use `high-seas land` to finish the descent
without taking another ride. Away from either release point it returns
`no_pending_landing`.

On an isolated Horde run, two players started 1.8 seconds apart. Both
reached the far deck at Z 14.311. A separate eight-second timeout left
a player in the passenger seat until release. `high-seas land` then
completed the descent. The return rope became available after the
party completed all three interactions in the hold. The three
players walked back up and reached the return deck at Z 11.147.

#### Reach the admiral's ship

After the return zipline, check `high-seas status` for transfer `71167`.
Wait for the route to appear before leaving the second ship. The first
transfer can still be visible across the water.

```text
high-seas status
high-seas cross 71167
```

On an isolated Horde run, `high-seas cross` chose the nearer transfer
from the return landing. A second player specified `71167`. The two rides
took 12.82 and 12.68 seconds including the walk up from the lower deck.
Both clients saw each other at `2176.30,-4230.66,14.13` after dismounting.
A third player tried `71331` from the same starting point, received
`approach_failed` without moving and then joined them via `71167`.

On the Horde run, the group defeated Admiral Hodgson (71327) on
the last ship. All three players received objective 23336 and both
`lfg_completion` and `scenario_completion` with `status=completed` for
dungeon 654. Use the settlement to confirm completion even if the
intermediate scenario ID changes.

### Assault on Zan'vess

Use `zanvess status` at the starting deck of scenario `537` (Horde) or
`593` (Alliance). Each row of `aircraft` includes a GUID and a `reachable`
flag. Routes use complete paths on map `1050`. With no navigation data,
move into boarding range before using the command.

```text
zanvess status
zanvess board
vehicle-state
```

`zanvess board [GUID] [timeout=SECONDS]` chooses the nearest reachable
aircraft unless you specify a GUID. An explicit unreachable choice returns
`deck_unreachable` without selecting another vehicle. The default 75 seconds
cover walking, boarding and the flight to Kyparite Quarry.

The realm creates a separate aircraft when the player boards. The
`zanvess_progress` event reports the original GUID and the vehicle GUID
after the player takes the driver's seat. `zanvess_result` reports
`arrived` when that vehicle reaches the first patrol area. If the budget
expires in flight, `flight_pending` leaves the player aboard. Resume with
`zanvess wait quarry` without boarding again.

In isolated three-player runs, Horde entry `67275` was reachable at
30.36 yards and Alliance entry `68849` at 36.93 yards. The first patrol
took 31.23 and 38.09 seconds respectively. A 13-second timeout preserved
the flight and a later status check showed the quarry. On re-entry the
tested realm sent stage zero even when a teammate was at stage one.
The patrol label uses the player's current vehicle and position.

Use `zanvess wait PATROL [timeout=SECONDS]` to observe a transition while
piloting. The three patrol names are `quarry` (Kyparite Quarry), `stones`
(Whispering Stones) and `pits` (Venomsting Pits). The default wait is
60 seconds. Your party still needs to complete each area's objectives.

```text
zanvess wait stones timeout=90
zanvess status
zanvess wait pits
```

The result gives the requested `destination` and the observed `patrol`.
Outside the patrol areas, `patrol` is null. A timeout returns `flight_pending`.
The command reports `not_piloting` on foot and `flight_interrupted` if
you lose control or switch aircraft during the wait.

In an isolated Alliance run a 14-second boarding timeout left the pilot
in flight. The same vehicle reached the quarry after another 24 seconds.
The pilot then reached the stones. An early wait for the pits expired
at the stones. Retrying as the party advanced confirmed the pits on
the same aircraft.

At the stones, check `combat-state GUID` on a tower. Each guardian
maintains a separate copy of aura `133615`. The tower loses that protection
when all its guardians have fallen.

After the last towers fall, use `zanvess land [timeout=SECONDS]` (default
60 seconds). The pilot stays aboard until the realm releases the character.
At the beach, the client reads the ground height at that character's actual
exit point from `maps/` and completes the short vertical drop. You can
also run this command after release.

```text
zanvess land
zanvess status
```

While still aboard, `flight_pending` means you can retry. After release,
`landing_pending: true` identifies a drop that can be resumed. If time is
too short to finish, `landing_unconfirmed` leaves the character in place.
`terrain_unavailable` means the client could not confirm the ground height.
`landing` gives the intended point and `position` the observed position.
An extra `land` on the ground returns `no_pending_landing`.

In an isolated Horde run three players left the aircraft at Z 12.17.
One character logged back in there. A teammate saw no movement during a
0.1-second attempt, then saw the same character at Z -0.104 after a retry.

An Alliance pilot waited through the last tower objective and the flight
to the beach. The pilot landed at Z -0.036. Teammates in both runs
confirmed the landing and the subsequent walk to the island.

#### Reach Commander Tel'vrak

After landing, walk to the enemy commander. Horde players face Team
Leader Scooter (67810). Alliance players face Squad Leader Bosh (68143).

```text
goto-path -1241.38,4258.88,58.39 range=3 timeout=118
```

Defeat that leader with your party, then walk up the island through
trigger 8683. Check the stage and engage Commander Tel'vrak (67879)
once the party is in position.

```text
goto-path -1251.42,4576.9,130.8 range=3 timeout=118
scenario-state
kill 67879 count=1
```

On the isolated realm all three players in each party received
`lfg_completion` with `status=completed` for 537 (Horde) or 593
(Alliance). A character logging back in can still receive stage zero
from this realm while a run is in progress.

### Proving Grounds

Queue for the solo instance, accept the proposal, and select an available
trial from Trial Master Rotun inside the instance. The queue accepts the
`dps` role. Rotun's menu determines the role and tier of the actual trial.

```text
lfg-join 658 roles=dps
lfg-accept auto
gossip-open 61636
gossip-choose text="Start Basic Damage (Bronze)"
scenario-state
```

In Proving Grounds, `scenario-state` adds a `proving_grounds` section.
`preparation` contains the total and estimated remaining milliseconds
before the first wave. `wave` contains the server's wave number, maximum,
medal tier, and timer. Endless trials use `null` for the maximum.

When Rotun offers another trial, `last_attempt` records the last observed
wave and any new Proving Grounds achievement IDs. A new achievement
confirms `completed`. An attempt that returns to trial selection without
a new achievement is recorded as `ended`. Use `achievement-info ID` to
inspect the server's persistent achievement record.
Use `leave` to leave the trial group and return to the entry map.

### Optional objectives and map markers

The `bonus_steps` list identifies optional steps from `ScenarioStep.dbc`.
Each step has its own criteria and progress. An optional objective's update
uses `bonus_step_id` in `scenario_progress`. A `null` quantity means the client
has yet to receive matching credit. Regular stage changes and Dungeon Finder
settlement preserve that distinction.

Run `scenario-pois` to request markers for the current stage and optional
objectives. Run `scenario-pois all` to include other stages. The
`scenario_pois` event groups markers by criteria tree and names the associated
stages or optional steps. Each marker includes the map, world map area, floor,
and ordered X/Y points supplied by the realm. A confirmed response can be empty
when the realm has no markers for the requested trees. After leaving the
instance, the command reports `unobserved` until it sees a scenario again.

Each returned group identifies its `source`. The client prefers markers from
the `realm`. It uses `local_world_data` for trees that receive no markers from
the realm, when an exported local bundle is present.

Export a bundle from an offline 18414 `world.sql` or a ZIP containing it.

```powershell
python -m wowcli data scenario-pois "C:\path\world-database.zip" --output data/scenario-pois.json
```

Keep `scenario-pois.json` beside the `dbc/` directory in the WoWCli data
root. If you override that root with `WOWCLI_DATA`, use the same directory for
the bundle. The export reads the dump and writes only marker metadata.

## Live check

An ordinary level 90 character entered Proving Grounds through the solo
queue on an isolated build 18414 realm. The character chose Bronze Damage,
observed the 10-second preparation and all five wave timers, and earned
achievement 8486 after defeating the illusions. The same character retried
and let the first wave expire. The trial reported `ended` with no new
achievement. A separate ordinary character left during preparation with
`leave`, and the trial state cleared on return to the entry map. The
fixture reduced the illusions' health and damage.

The outdoor Trial Master Rotun (72536) attacked a fresh Alliance test
character, preventing the entry conversation. The solo queue worked for
that faction from outside the instance.

Three ordinary level 90 characters queued for Arena of Annihilation on an
isolated 5.4.8 realm. The test lowered the entry item-level requirement and
boss health and damage to shorten the run. One character rang the gong and
defeated the boss in all five rounds through normal game commands. Each round
reported its own gong and boss credit. All three characters received the
server settlement and showed `completed`.

Three ordinary characters queued for A Brewing Storm on an isolated 5.4.8
realm. They saw the timed objective and current-stage markers alongside an
optional marker added to the test bundle. The all-stages query included the
later-stage markers. Leaving cleared the scenario state, and returning
restored the current query.

This core returned an empty marker reply even with the rows present in its
world database. It defines the loader but does not call it. For this check,
the client displayed the exported world markers with their local source
label. A Brewing Storm's script sends main-stage credit and currently lacks
the timed objective's completion update.
