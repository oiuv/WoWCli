# Fel Flame

Fel Flame is an instant Shadowflame attack. Use it on an enemy you can
see, including while you reposition on foot. In Metamorphosis, use
[Void Ray](void-ray.md) for the replacement ability.

```text
fel-flame @target preview=1
fel-flame @target
face-target @target
fel-flame @target move=left,6 preview=1
fel-flame @target move=left,6
```

Use `move=DIRECTION,YARDS` for a checked move of up to 20 yards.
Directions are `left`, `right`, `back`, and `forward` relative to your
current facing. WoWCli uses the same route and collision checks as
[Cast while moving](casting.md#cast-while-moving). Preview checks the
current target, estimated cost, cooldown and route without sending a cast
or movement. The realm still checks spell range at release.

The result reports direct damage and critical hits. With
[Havoc](havoc.md) active, check the separate hit receipts for the main and
marked targets. Fel Flame is a single-target attack under
[Fire and Brimstone](fire-and-brimstone.md).

Check `resource` for the observed Burning Ember or Demonic Fury balance.
`net` includes any other resource changes received during the same command.
For a move, `movement` reports its outcome separately from the spell.
`confirmed_while_moving` means the realm confirmed the cast after
horizontal movement had begun and before it ended.

## Live check

Ordinary Warlocks of all three specializations hit the selected enemy on
a local build 18414 realm. Destruction gained one Ember unit on a normal
hit and two on a critical hit. Demonology gained 15 Fury from an initial
zero balance. The Affliction cast reported direct damage.

Havoc copied the hit to a second enemy. With Fire and Brimstone active,
Fel Flame kept its normal spell ID and left the effect active. On a
six-yard strafe, the realm confirmed the hit after the first movement
update and before the move ended.
