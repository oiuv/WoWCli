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
