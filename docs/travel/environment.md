# Breath and fatigue

Use `environment` to check how much time you have to surface or return to shore.
A diver in deep water can have both bars active. Use [swim-to](../travel.md#open-water-movement)
for short segments and check again before the next one.

```text
environment
environment limit=0
environment limit=5
```

Read `timers` for the current map. A draining `breath` bar calls for an
ascent, while a draining `fatigue` bar calls for a return to coastal water.
Surfacing alone may leave fatigue running. The realm can suppress timers
in some zones or while a water breathing effect is active.

Each `environment_timer` update reports the bar, status and map. A running
bar includes the realm's `value_ms`, `maximum_ms` and signed `scale`.
The client estimates `estimated_ms` and `seconds_to_limit` from the last
update. The limit is empty for a draining bar and full for a refilling
bar. Paused timers have no estimated time to the limit. Reaching an
estimate of zero leaves the timer visible until a new update arrives.

The `recent` list keeps the last ten updates by default, including
`stopped` for observed timers. Use `limit=0` to omit it or request up to
50 events. Changing maps clears the displayed bars. Leaving the character
clears the history.

## Live check

An ordinary character swam from coastal water into deep water west of
Stormwind on an isolated build 18414 realm. The realm started a
180-second breath bar and a 60-second fatigue bar. Ascending to 0.4 yards
below the surface refilled breath while fatigue continued to drain.
Swimming back across the boundary refilled fatigue. Each bar received
a scale of 10 during recovery and then a separate stop message.
