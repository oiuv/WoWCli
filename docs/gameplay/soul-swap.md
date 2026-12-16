# Soul Swap

An Affliction Warlock can copy their existing damage-over-time effects from
one enemy to another. Use `focus SOURCE_GUID` to save the source and select
the destination. The copy command handles both casts within the three-second
hold and accounts for the global cooldown.

```text
soul-swap status
soul-swap copy @focus @target preview=1
soul-swap copy @focus @target
```

`source_effects` shows the effects observed before inhaling. `effects` shows
the new or changed auras observed on the destination. The original enemy
keeps its effects. The copy preserves the remaining durations and can
replace an aura on the destination with a shorter duration.

Use `soul-swap inhale SOURCE` and `soul-swap exhale TARGET` for manual
control. The destination must be a different enemy. `status` reports any
held aura and its remaining duration. The source GUID is available when the
client observed the inhale through this command.

```text
soul-swap soulburn @target preview=1
soul-swap soulburn @target
```

Soulburn spends one Soul Shard and applies fresh Agony, Corruption, and
Unstable Affliction directly to the selected target. The command uses an
existing Soulburn: Soul Swap effect when it is already active. `shard_units`
reports the balance before the command, with 100 units per Soul Shard.

The client reports `partially_observed` when it saw only some of the
expected effects or could not confirm that the held effect was consumed.
`effects_unconfirmed` means the cast receipt arrived without a confirmed
effect on the destination. `timeout=SECONDS` bounds the full command
and defaults to eight seconds.

## Live check

On a local build 18414 realm, an ordinary Affliction Warlock copied Agony,
Corruption, and Unstable Affliction in one command. The destination auras
used the captured remaining durations, and the source kept its three auras.
The separate inhale and exhale commands copied the two effects present in
that test. The Soulburn command spent one Soul Shard, applied all three
fresh effects, and consumed the empowerment.
