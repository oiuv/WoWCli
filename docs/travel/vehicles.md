# Vehicle controls

## Click one unit or board a vehicle

```text
nearby 40 kind=unit entry=34775
spellclick 34775 guid=17388547518765204550 vehicle=1 timeout=30
vehicle-state
vehicle-exit
```

Copy a current GUID from `nearby`. With `guid=`, WoWCli walks to that live
unit only, even when a closer one has the same entry. You can reuse the
same GUID. Without it, WoWCli prefers unused spawns. Set `fresh=0` to
choose the nearest. `optional=1` skips a missing target immediately.
`range=` defaults to 3.5 yards. `wait=` limits each search and boarding
wait (defaults of 8 and 10 seconds respectively). `timeout=` limits the
whole operation, including walking.

Read `spellclick_result` for the requested GUID, selected `guid`, `sent`
and observed `vehicle`. For a [quest map](../gameplay/quest-progress.md#choose-an-isle-of-thunder-assignment),
`sent` confirms only that WoWCli issued the click. Check `quest-choice`
separately. With `vehicle=1`, `boarded` requires a vehicle GUID and a valid
seat. A quest NPC can put the character on a different unit. Compare
`same_vehicle` and `vehicle.vehicle_guid` with the clicked GUID.

| Result | Next step |
| --- | --- |
| `already_boarded` | Continue from the current seat. No second click was sent. |
| `different_vehicle`, `boarding_in_progress` | Check `vehicle-state` before exiting or trying again. |
| `not_visible`, `target_gone`, `approach_failed` | Inspect nearby units and the route. |
| `not_boarded`, `timed_out` | Check `sent` and the current seat before retrying. |

On the isolated realm a player passed a Demolisher 4 yards away, boarded
the selected one 14.7 yards away in seat 0 and switched to the first one
after exiting. Neither a repeated click nor a second target while seated
sent another request.

## Check the current vehicle

Use `nearby` to locate a clickable vehicle. Then run
`spellclick ENTRY vehicle=1` and `vehicle-state`. The client reports the
observed seat number and whether the realm granted movement control.
`driver` and `passenger` describe a confirmed vehicle. `boarding` means
the vehicle seat or vehicle action bar is still to arrive. `controlling`
covers a controlled unit whose vehicle status is unconfirmed.

Use [movement control](../gameplay/auras.md#wait-for-movement-control)
to check the assigned mover after changing seats. In `vehicle-state`,
compare `movement.active_guid` with `vehicle_guid` and check `can_drive`.
A passenger can have an active character GUID without permission to
drive the vehicle.

The `actions` list contains the numbered buttons sent for the vehicle or
controlled unit. A matching action bar is indicated by `action_bar_received`.
Names come from the extracted client spell table when available.

`vehicle-state` also reads the current vehicle's `vitals`. Use `health`
and `max_health` for its condition. `display_power_type` and
`display_resource` identify its displayed resource when reported.
`power_slots` and `max_power_slots` contain the five raw unit slots.
A missing field is null. A confirmed zero stays zero. Do not index the
slots by the power type. No visible vehicle means `vitals` is null.
The `vehicle_changed` event remains limited to control, seat and action
bar changes.

On an isolated realm, drake 30161 showed 467004 health. Casting
Revivify on the drake took its first energy slot from 100 to 90,
then regeneration returned it to 100. Quest drake 32535 displayed
energy but reported neither a value nor a maximum. Both entries
returned to `vitals: null` after the rider exited.

Run `vehicle-seats` while riding, or pass a visible vehicle GUID from
`nearby` to inspect it before boarding. When a vehicle record is known,
`nearby` also includes its `vehicle_id`. The `vehicle_seats` event reports
the zero-based seat indices defined by `Vehicle.dbc` and the control,
enter/exit and switch flags from `VehicleSeat.dbc`.

The `passengers` list reports occupants seen in the realm's object and
movement updates. A seat absent from the list has no observed rider.
The realm decides whether a switch can use that seat. A missing client
table or vehicle record gives `layout_unavailable` with any observed
passengers still included. A vehicle outside the current view gives
`not_visible`.

Use `vehicle-board NAME|GUID [timeout=SECONDS]` to ride an observed
teammate's multi-passenger mount. Join the same party, then use the
teammate's name or player GUID from `group-state`. WoWCli walks into
interaction range when needed. The realm chooses the seat and sends
the passenger state. The timeout covers both the approach and the
boarding confirmation, and defaults to 15 seconds.

`vehicle_board_result` reports `boarded` after the realm confirms a
seat on the requested mount. `already_boarded` means the character is
already riding that teammate's mount. The result includes the observed
vehicle and seat. To get off, use `vehicle-exit`.

While riding as a passenger, `state` follows the observed carrier position.
The client rotates the seat offset with the carrier heading and adds it
to the carrier coordinates. Leaving the seat ends this tracking and
`state` follows the character movement updates again.

While driving, `state` follows server-directed movement such as a
training mount's Charge. If `goto-path` starts during that movement, it
waits for the realm's path to finish and plans from the resulting
position.

## Wait for boarding or departure

Use `vehicle-wait on` after boarding or `vehicle-wait off` after leaving.
The command watches the character's vehicle state without requesting a
seat change. The defaults are `on` and `timeout=60` seconds.

## Free a passenger seat

On your own multi-passenger mount, check `vehicle-seats`. Match a
passenger's `seat` to a seat with `can_eject` set to true. Use the
passenger's GUID for a mounted vendor or a group member's name for a
player. A rider who wants to get off can simply use `vehicle-exit`.

```text
vehicle-seats
vehicle-eject PASSENGER_GUID
vehicle-eject PASSENGER_GUID confirm=1
```

`vehicle_eject_result` previews the passenger type and seat. The returned
confirmation command uses the passenger GUID. Each request checks that
this specific passenger is still on your mount and the seat permits
removal. Missing seat data, a non-passenger or another player's mount
stops the operation locally.

`ejected` requires an observed detachment while the same mount is active.
If the result is `unconfirmed`, check the passengers again. Simply losing
sight of a rider is insufficient.

## Change seats

```text
vehicle-seats
vehicle-seat next
vehicle-seat prev
vehicle-seat 2 timeout=3
```

Choose a seat from 0 to 7 or cycle in either direction. `next` and
`prev` wrap around the layout, skipping missing indices, observed
occupants and seats without entry or override permission. They send
one numbered request. The realm makes the final decision.

A directional request includes `direction` and the selected numeric
`requested_seat`. If WoWCli cannot select a seat, the number is null
and no switch request is sent. Check `vehicle-seats` for missing data
(`layout_unavailable` or `not_visible`), restrictions on the current
seat (`cannot_switch`) or a full vehicle (`no_open_seat`). Explicit
seat numbers still work without local tables.

`vehicle_seat_result` includes the previous seat, requested seat and
current vehicle state. `switched` requires the realm to report the requested
seat on the same vehicle. `already_in_seat` and `not_seated` are handled
locally. `timed_out` means the requested seat was unconfirmed after
four seconds by default, which can happen when it is occupied. If the
character left or changed vehicles during the request, the result is
`vehicle_changed`. Use `vehicle-state` or observe `vehicle_changed`
events for the movement control and action bar sent by the realm.

## Use a vehicle action

Use `vehicle-cast SLOT` to activate a listed action. You can also supply its
spell ID. For targeted actions, add `target=ENTRY` or `at=X,Y,Z`. Aimed vehicle
spells can also use `aim=PITCH` and `speed=YARDS_PER_SECOND`.

Use `target=vehicle` for a unit spell on the vehicle you are riding.
This keeps your selected target and facing. A numeric `target=ENTRY`
searches for another matching unit. Ground and trajectory options, area
targeting and search filters cannot be combined with `target=vehicle`.

On a Wyrmrest Skytalon (30161), keep the enemy selected and use
`vehicle-cast 3 target=vehicle` to cast Revivify on your drake.
Check [combo points](../gameplay/spell-costs.md#check-combo-points) before
`vehicle-cast 4 target=vehicle` for Life Burst. In an isolated test,
two Revivify casts earned two points on the drake. Life Burst spent
both, and the enemy stayed selected.

With build 18414 `SpellEffect.dbc`, a spell whose base effects only
require a ground destination sends just the selected point. Specify
`at=X,Y,Z` or use `target=ENTRY` to take the position of a visible unit.
Explicit `aim` or `speed` options take precedence. Without matching client
data, the previous targeting behavior is preserved.

In isolated Horde and Alliance runs of Assault on Zan'vess, both
`vehicle-cast 1 target=67279` and `vehicle-cast 133556 at=X,Y,Z` changed
the scenario target's health. The cast acknowledgement can precede the
effect. Check the target or scenario progress separately.

Read `vehicle_cast_result` for the result. `executed` matches the observed
caster, spell, and cast sequence. `rejected` carries a realm failure code.
`timed_out` means the result is still unknown. To wait longer, use
`wait=SECONDS`. The default is 3 seconds.

Use `vehicle-exit` to dismount. `vehicle_changed` events track control, seat,
and action-bar changes during normal play. They are also written to an enabled
JSONL event log.

## Check vehicle cooldowns

With an action bar, use `vehicle-cooldowns` to refresh all reported
timers or `vehicle-cooldowns 67441` to check Ram on a Demolisher.
Use the `spell_id` from `vehicle-state`.

The `vehicle_cooldowns` result includes the vehicle GUID. Each active row
shows the spell and category timers in milliseconds and their maximum as
`remaining_ms`. An empty list with `status=ok` means the fresh bar reported
no active timer for the query. Resource, target and range requirements
still apply. Leaving, changing seats or missing the response leaves
`cooldowns` null. A passenger without a bar sends no request.

Some realms leave vehicle timers out of the action bar. Check
`estimated_spells` as well. WoWCli starts those estimates only after an
observed cast by that vehicle, using local client data. A reported timer
takes precedence. Estimates never block a cast.

On an isolated realm Ram (67441 on 34775 and 60206 on 28781)
executed, but fresh bars showed no timers. Retrying after 1.4 seconds
timed out. With build 18414 data, both vehicles showed a decreasing
four-second estimate and both cast again after it expired.
`Player::VehicleSpellInitialize` reads `m_CreatureSpellCooldowns`,
while ordinary casts start timers in `SpellHistory`.

## Flying vehicles

Use `vehicle-flight-state` while driving a flying vehicle. The event shows
the vehicle GUID, position, observed flight permission, airborne state,
and flight speed in yards per second.

Use `vehicle-fly X,Y,Z [timeout=SECONDS]` to fly a straight segment on the
current map. Coordinates use world yards and Z sets the altitude. For
longer routes, use separate segments for the climb, crossing, and descent.
The command uses the speed observed for the vehicle and checks the
segment against extracted terrain and model data before moving.

`vehicle_flight_result` reports `arrived` when the client finishes sending
the paced movement to the destination. If the path crosses terrain or
a model, the client reports `terrain_clearance` or `model_clearance`.
A passenger gets `not_driver`. A ground vehicle gets `flight_unavailable`.
After approaching a landing surface, use `vehicle-exit` to dismount.

## Argent Tournament training

Enroll at the Argent Tournament Grounds in Icecrown and accept the
Mastery training quests from your faction's trainers. Near a lance rack,
run `joust lance` and equip the returned item with `equip ITEM_ENTRY`.
Then use `joust mount` near your faction's stabled training mount.
`joust status` lists the mounts, training targets, shield layers, and
the live strike counter for each accepted training quest.

| Action | Command |
| --- | --- |
| Add a shield layer to your mount | `joust defend` |
| Strike a Melee Target | `joust strike thrust` |
| Strip shields and hit an exposed Ranged Target | `joust strike shield-breaker` |
| Strip a Charge Target's shield | `joust strike shield-breaker charge` |
| Charge the exposed Charge Target | `joust strike charge` |

Shield-Breaker and Charge need room between the mount and the target.
A `shield_removed` result reports a drop in the target's shield layers.
`credit_earned` requires an increase in the appropriate quest counter.
If a strike returns `target_too_close`, back away with `goto-path`
before trying again. Charge closes the distance to the target.
Use `vehicle-exit` to dismount before speaking to a trainer.

On an isolated 5.4.8 realm, ordinary Alliance and Horde characters
enrolled, took their faction's lance from the rack, and boarded their
training mounts. Both applied Defend. The Alliance character earned
credit for Thrust, Shield-Breaker, and a Charge against an exposed
dummy. The test placed the characters near the tournament and skipped
their character creation cinematics.

A separate isolated run repeated Charge and used `goto-path` to back
away between strikes. The driver's settled positions matched both
an independent observer and the realm's position command. The final
retreat ended within 0.001 yard of the realm's reported position.

## Argent Tournament rival duels

With an eligible tournament quest active, equip a lance and ride a
tournament mount to the Valiant or Champion ring. The `rivals` list in
`joust status` shows each visible opponent's entry, GUID, rank, shields,
and whether your character has already bested that city.

Run `joust challenge ENTRY_OR_GUID` to use the opponent's native
challenge dialogue. Once the status is `active`, use `joust defend`
and choose attacks with `joust strike shield-breaker duel`,
`joust strike charge duel`, or `joust strike thrust duel`. The
`duel` argument keeps the attack focused on the selected opponent.

The `duel` section of `joust status` reports victory when the realm
applies that city's Bested aura. `reward_received` counts new Marks of
the Valiant or Marks of the Champion observed in your bags.
When the opponent returns to neutral without a victory receipt, the
duel reports `ended` and you can challenge again when the NPC offers it.

On an isolated build 18414 realm, two ordinary Alliance characters
used the native challenges and mounted attacks to defeat a Stormwind
Valiant (33561) and the northern Stormwind Champion (33747). Each won
one Mark of the appropriate rank, confirmed in the character's bags.
The fixture placed the characters at the tournament, seeded their duel
quests, and reduced the opponents' health. In a separate Horde test,
the southern Stormwind Champion repeatedly returned to neutral and
full health after the first confirmed hit.

## Live check

The fixture spawned native vehicles in an isolated build 18414 realm.
An ordinary character entered a Battleground Demolisher (28781), read the
driver seat and both actions, and used Ram (60206). The realm confirmed the
vehicle as the caster. Leaving cleared the seat and action bar.

Two ordinary characters boarded a Demolisher (34775). The driver in seat 0
received both actions and executed Ram (67441). The passenger in seat 2 had
no movement control or action bar. The passenger dismounted independently
while the driver stayed aboard. Both players left the vehicle and logged out
with realm confirmation.

Two ordinary characters tested seat changes on a stock Demolisher (34775)
spawned in the isolated realm. The driver requested occupied seat 2 and
remained in seat 0. After the driver changed to seat 3, the passenger
took seat 0, gained control and executed Ram. They then returned to their
original seats, dismounted and logged out. Both characters were saved
with no active transport.

On a Traveler's Tundra Mammoth the owner removed vendor 32638. A
teammate boarded seat 1 and could not change seats until the owner
removed vendor 32639. The teammate switched to seat 2. After the owner
requested the teammate's removal, the teammate saw `off` and the owner
saw an empty mount. A passenger could not remove the host.

On an isolated realm, a Grand Ice Mammoth passenger used `next` and
`prev` to go from seat 0 to 1 and back. The mount owner saw both changes.
On a Demolisher (34775), `next` skipped missing seat 1 and occupied seat
2 to reach seat 3. The other player took control with `prev`. Both
directions wrapped around the layout. With all three seats occupied,
each rider received `no_open_seat` and remained in place.

Two ordinary characters inspected a stock Demolisher (34775), saw the
driver on reentering visibility, and observed each other's seat changes
and exits. One character then summoned a Traveler's Tundra Mammoth in
view of the other. The observer saw its two passenger seats and both
vendor occupants. Dismounting cleared the layout and the occupants.
The isolated fixture spawned the Demolisher, placed the characters and
provided the Mammoth spell and riding skills.

In an isolated build 18414 realm, two ordinary characters formed a party.
One summoned a Grand Ice Mammoth and the other approached from about
15 yards away. The passenger boarded by name, rode for about 19 yards,
and dismounted at the destination. Boarding again by GUID succeeded.
The host then dismounted and the realm removed the passenger from the
mount. Both characters logged out. The fixture placed the characters
and provided the mount spell and riding skills.

The same two ordinary player roles tested passenger positions on the
Grand Ice Mammoth and a stock Isle of Conquest Catapult (34793). The
fixture spawned the Catapult, whose passenger seat has a nonzero offset.
Passenger positions at boarding and after both travel legs, plus a
Catapult exit position, matched the realm GPS readings within 0.001 yard
at the sampled points.

A separate Wintergrasp Siege Engine (28312) scenario produced the expected
seat, cast, and exit events. All fixture clients lost their connections
after leaving the engine, before logout was confirmed.

An ordinary character flew Emerald, Ruby, and Amber Drakes in the Oculus on
an isolated build 18414 realm. The Amber Drake climbed from Drakos's platform,
crossed to the Varos platform, and descended above it. The client refused
a descent through the platform model. Realm saves confirmed the character's
coordinates while driving all three vehicles.

The fixture placed the character, reduced Drakos's health for the unlock
step, and opened Belgaristrasz's Ruby Essence submenu (9575) directly in
the isolated world data. The original menu (9708) did not advance to it.
