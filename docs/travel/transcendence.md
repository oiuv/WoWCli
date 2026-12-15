# Monk Transcendence

Transcendence (101643) places your spirit. Transcendence: Transfer (119996)
swaps positions with that spirit. Transfer works within 40 yards, with
the realm accounting for the size of both units.

```text
transcendence
transcendence place preview=1
transcendence place
transcendence transfer preview=1
transcendence transfer
```

Run `transcendence` by itself to see your spirit's GUID and position,
distance, and whether Transfer is ready. A preview sends no request.

The `transcendence_result` event reports `placed` after the realm shows
a newly owned spirit. `swapped` confirms both your arrival and the same
spirit's movement to your previous position. `spirit_movement_unconfirmed`
includes your confirmed arrival while the spirit's teleport is still
unconfirmed. A transfer keeps the spirit, so it can be used again
after the cooldown.

On a local build 18414 realm an ordinary monk placed a spirit, moved
away, and swapped with the same spirit in both directions. The preview
reported the cooldown before the return and an out-of-range result
at 46 yards.
