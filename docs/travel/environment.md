# Breath and fatigue

Use `environment` to check how much time you have to surface or return to shore.
A diver in deep water can have both bars active. Use [`swim-surface`](../travel.md#open-water-movement)
for a vertical ascent or `swim-to` for short submerged segments. Check both
bars again before continuing.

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

## Weather

`environment limit=0` shows the latest `weather` on this map, even when
no hazard bars are active. For example, a `heavy_rain` report can include
`intensity` 0.85. `abrupt` is the realm's transition flag. Unknown weather
states keep their numeric `state_id`. A null report means no observation
since entering the map. Clear skies have the explicit state `fine`.

Watch `weather_changed` or use `environment limit=5` for the last five
changes in `recent_weather`, each tagged by map. The weather message has
no zone ID. It can describe an encounter effect as well as outdoor weather.

On a local test realm, an observer in Goldshire received heavy rain,
medium snow, a light sandstorm and clear skies in sequence. A move
to Northrend cleared the current observation and kept the past changes.
Returning to Goldshire produced a fresh clear report.

## Check environmental damage

Use `environment limit=5` for the last five timer updates and up to five
environmental damage reports for your character. Check `recent_damage`
for the cause, amount, absorbed and resisted points. The two lists are
limited independently. A timer reaching zero alone cannot confirm an injury.

```text
environment limit=5
combat-log type=damage limit=5
combat-log all type=damage limit=10
```

The [combat log](../combat-state.md#combat-log) includes the same reports
with `method=environment`. Use `all` to include nearby players and match
`target_guid` before taking action. The realm sends no attacker or overkill
value. Compare `state` health readings to check the result.

## Live check

An ordinary character swam from coastal water into deep water west of
Stormwind on an isolated build 18414 realm. The realm started a
180-second breath bar and a 60-second fatigue bar. Ascending to 0.4 yards
below the surface refilled breath while fatigue continued to drain.
Swimming back across the boundary refilled fatigue. Each bar received
a scale of 10 during recovery and then a separate stop message.

In a second swim the realm reported 142,824 points of fatigue damage.
The swimmer and a nearby player saw the same target and amount in
`combat-log all`. Only the swimmer's `recent_damage` contained the hit.
Health changed from 713,725 before the dive to 578,038 on returning
to coastal water.
