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

## Live check

On an isolated build 18414 realm, a warrior walked onto the first
Dark Winds bridge before Horridon on map 1098. The client received an
apply packet with type 1 and strength 5.8. A short wait for removal
timed out on the bridge. Walking back to the approach produced a removal
for the same force ID while aura 139485 remained visible. A map change
during a second wait returned `map_changed`. On the new map the status
was `not_observed`.
