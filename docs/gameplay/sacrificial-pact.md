# Sacrificial Pact

Learn Sacrificial Pact in the Warlock talent tree. The spell spends 25%
of a summoned demon's current health. Without a summoned demon, the
Warlock pays the cost. The shield absorbs damage up to four times the
health sacrificed and has a base duration of 20 seconds.

```text
sacrificial-pact preview=1
sacrificial-pact
sacrificial-pact status
sacrificial-pact wait=5
```

Preview shows the expected payer, health cost and shield capacity from
current health. If the demon's health is outside the client's view,
the cost estimate is unavailable.

After a cast, the result includes the shield capacity and the observed
health change around the cast. Incoming damage or healing can also
affect that health change. The `status` command reads the current aura
and cooldown. `wait=SECONDS` records absorbed hits and any changes to the
shield capacity. The combat log's absorbed amount can include other
active shields.

## Live check

On a local build 18414 realm, a summoned imp paid 12,211 health
and the shield started at 48,844. The Warlock's health stayed at the
same value. A second Warlock dismissed the summoned demon and cast
in combat. The spell spent 21,280 of the Warlock's current 85,121
health. The first visible shield capacity was 85,118 after an incoming
hit, and subsequent hits reduced it further.
