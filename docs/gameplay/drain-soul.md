# Drain Soul

Use Drain Soul as an Affliction Warlock to regenerate Soul Shards and
finish low-health enemies. Select the enemy or pass its GUID.

```text
drain-soul @target preview=1
drain-soul @target wait=13
```

The preview shows the enemy's health, the 20% execute threshold, range,
and your observed Soul Shard balance. The realm determines whether the
target is below the threshold when each tick occurs.

With `wait=SECONDS`, the command reports observed channel ticks as
`damage_ticks`, and immediate damage triggered from your existing damage
over time as `triggered_damage`. It also reports the channel ending,
the enemy's visible health or death, and the shard combat events.

`reported_shard_units` sums the matching shard events during the channel.
`reported_death_shard_units` counts the separate death reward.
`net_shard_units` is the actual change in the character's balance and
can include the resource cap or other effects. One Soul Shard is 100 units.

With no `wait`, the command returns when the channel starts so you can
continue the session. Use `cast-state` to inspect it or `cast-stop 1120`
to stop it. The base channel lasts 12 seconds. Set `wait` to observe
the ending or to collect receipts for a shorter window.

## Live check

On a local build 18414 realm, one full channel produced six damage ticks
and three shard grants. On a target below 20% health, each base channel
tick did twice as much damage and triggered the Warlock's Agony,
Corruption, and Unstable Affliction. The client also observed a separate
three-shard grant when a target died during the channel and confirmed a
manual interruption through `cast-stop 1120`.
