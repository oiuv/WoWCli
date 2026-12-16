# Movement forces

Use `movement-force` to check for a sustained push or pull on your
character. Check it separately from roots, spell auras and knockbacks.

```text
movement-force
movement-force wait=5
movement-force wait-gone=5
state
```

- `active` includes the force's source coordinates, signed strength,
  type, ID and movement counter. `state.movement_force` carries the same
  current force or null.
- `removed` means the client received a removal. `not_observed` means
  neither message has arrived for this character on this map.
- `wait` waits for an active force. `wait-gone` waits for an observed
  removal. A matching current state returns immediately. A timeout
  reports `timed_out` and keeps the last known fields. A transfer
  interrupts the wait with `map_changed`.

The `movement_force_update` event records each change. The query returns
`movement_force`. Both report the age of the latest update in milliseconds.
The realm's `Player::SendApplyMovementForce` sends one force at a time.
The source point may be far from the player. Use the character's actual
position for navigation. The client reports the force without simulating
drift.

## Check movement effects

```text
movement-effects
movement-effects limit=0
state
```

Read `water_walking`, `slow_fall` and `hover` from the current character's
movement flags in `movement_effects`. A null value means the client has no
observation yet. `rooted` reports whether the current mover is rooted.
The `state` result includes the same three personal flags under
`movement_effects`. Use `auras` to identify the spell or check its duration.

The client acknowledges effect changes and carries personal flags on
movement and turns. `recent` shows the last 10 `movement_effect` changes on
this map, or use `limit=0` through `limit=50`. These flags do not select a
route, calculate a safe landing or authorize flight.

On an isolated realm, casting Levitate (1706) enabled all three flags.
A second player saw the caster move four yards backwards while they
were active. `aura-cancel 111758` cleared all three. Use the active
aura ID, which differs from the cast ID here. Casting Water Walking
(546) alone set just `water_walking`. Cancelling it cleared that flag.

## Step without turning

Use `step left|right|back|forward YARDS [preview=1]` for a short move
while keeping the same facing. Left and right are relative to your
character. The distance is horizontal, in yards, up to 20.

```text
face-target @target
step left 4 preview=1
step left 4
step right 4
step back 3
step forward 3
```

A preview returns `step_result` with `status=ready`, the destination,
starting speed in yards per second and estimated duration in milliseconds.
It leaves your position and posture unchanged. Use `state` to read the
current `orientation` in radians. The move keeps this angle fixed even
if the target moves. Use `face-target @target` again to turn toward it.

- `moved` reports the distance sent in `moved_yards` and the client's
  final `position`. There is no separate server receipt for each step.
- `interrupted` means the motion stopped early or control changed.
  Check `state` before continuing after a correction or a transfer.
- `no_path`, `no_straight_path`, `obstacle` and `in_water` leave you
  in place. Choose a shorter distance or use [ground navigation](../travel.md)
  for a detour. A step needs the local navigation and static collision data.
- Dismount before stepping. A root, knockback or active movement force
  can also prevent a step. The client follows speed changes during the move.

### Check the movement from a second client

On an isolated build 18414 realm, a second character observed an ordinary
hunter move 5.5 yards left, right, back and forward. Each move kept a
facing of 0.4 radians and ended with the movement flags cleared. The
observer's final positions agreed within 0.001 yard. The preview sent
no movement. In a duel, Concussive Shot reduced the warrior's backward
speed from 4.5 to 2.25 yards per second. The preview for a 4.5-yard
backstep showed two seconds. The speed returned to 4.5 when the effect expired.

## Jump on foot

Run `jump` to jump in place or `jump forward` to move in the direction
you face. Choose a heading with `face RADIANS` or `face-target @target`.

```text
jump preview=1
jump
face 0
jump forward preview=1
jump forward
```

Read `jump_result` after each command. A preview with `status=ready`
includes `expected_landing`, duration in milliseconds and horizontal
distance in yards. It leaves the character still. A real jump stands
up if needed. `landed` reports the position sent to the realm.
A transfer, correction or loss of control can return `interrupted`.
Check `movement_sent` and `state` before retrying.

Jump on dry, walkable ground with `maps/`, `vmaps/`, `mmaps/` and the
[navigation helper](../../navpath/README.md) installed. WoWCli checks
body clearance and skips jumps with an unknown landing or a drop of
more than two yards. For the special descent through the
[Dalaran well](../travel.md#dalaran-well), use `travel-to`.

## Instant knockbacks

When a spell sends a launch direction and speeds for your character,
WoWCli checks the arc against extracted `maps/` terrain and `vmaps/`
static models. There is no extra command to send. Watch
`knockback_movement` in the session event stream.

- `started` includes `start` and the predicted `expected_landing`.
- `landed` reports the position sent by the client. A ground walk in
  progress can resume from that point. To verify the result independently,
  use `nearby 80 kind=player` on another character.
- `interrupted` ends an old trajectory after a correction or transfer.
- `landing_unknown` means WoWCli could not establish a dry landing in the
  first four seconds of the arc. This includes missing collision data,
  walls and water entries. Check `state` before moving again.

The handler applies to a living character under local ground control.
Taxi flights, vehicles, transports, swimming and mounted flight have their
own movement rules.

## Live check

In Durotar a seated warrior previewed a jump, stood up on takeoff
and landed in place. A second client observed the warrior 1.50 yards
above the starting point during the jump. A forward jump with
`face 0` covered the predicted 5.774 yards. The observer's landing
coordinates matched within 0.001 yards. The warrior then walked back.
A separate check on the paving by the Dalaran well completed an
in-place jump and a `travel-to` descent through trigger 5273.

On an isolated build 18414 realm, a warrior walked onto the first
Dark Winds bridge before Horridon on map 1098. The client received an
apply packet with type 1 and strength 5.8. A short wait for removal
timed out on the bridge. Walking back to the approach produced a removal
for the same force ID while aura 139485 remained visible. A map change
during a second wait returned `map_changed`. On the new map the status
was `not_observed`.

In a duel in Durotar, an Elemental shaman cast Thunderstorm (51490)
from five yards away. The warrior moved 22.26 yards. Both clients
reported the same landing within 0.001 yards. The warrior walked back
using `goto-path`. At the same spot a hunter faced the warrior and used
Disengage (781). Both clients observed the 14.47-yard backward jump
and the hunter walked back to the starting point.

## Disengage as a hunter

```text
disengage preview=1
disengage timeout=5
```

Face away from where you want to land. Preview checks the expected backward
arc and dry landing using your extracted navigation data and the equipped
Glyph of Disengage. If WoWCli cannot establish a clear arc or walkable
landing, it reports the reason before sending a cast.

Read `disengage_result` for the spell reply and the observed movement. A
`landed` result includes the position sent after the realm's launch
packet. Check `posthaste_aura` and the before and after root states when
using Posthaste. With Narrow Escape, `rooted_enemies` lists visible
creatures that gained your fresh web aura.

## Step off a ledge

Face the lower ground and use `drop preview=1` to inspect the first
ledge ahead. The command checks the approach, the descending path,
and the dry landing surface against extracted terrain and models.

```text
drop preview=1
drop
drop edge=12 max-drop=30 preview=1
```

`edge` sets how far to look ahead and defaults to 8 yards. The
command accepts at most 20 yards for this approach. `max-drop` sets
the allowed vertical distance and defaults to 14 yards. Set it
explicitly to plan a higher drop. Gravity follows the normal or
slow-fall movement state reported for your character.

Read `drop_result` for expected and final positions. `landed`
means the client sent its normal landing packet and kept the final
position through the observation period. `fall_damage` contains
any fall-damage packets received from the realm. Combat and
regeneration can also affect the health values.

On an isolated 18414 realm, the default limit stopped a planned
21-yard fall before movement. An explicit 30-yard limit allowed
the fall and the realm reported environmental damage. With Slow
Fall active, a second player took a longer route through the air
and landed without a fall-damage packet. A nearby player observed
both landing positions. When Slow Fall expired during a third
descent, the client recalculated the landing and the realm reported
normal fall damage.
