# Vampiric Blood

Use Vampiric Blood on your Blood Death Knight. Preview reports current
health, the observed glyph selection, and any known cooldown.

```text
vampiric-blood preview=1
vampiric-blood
vampiric-blood wait=12
```

`status=applied` confirms the aura. The values in
`blood_observation.healing_received_pct` and `maximum_health_bonus`
come from the aura packet. If the realm omits an effect amount, its
reported value is null. The maximum health bonus is in health points.
Compare `health_before` and `health_active` for observed current and
maximum health.

Use `wait=SECONDS` to collect incoming healing events while the aura is
active. If the window includes the end of the aura, `health_after`
reports the observed health at the end. Health and healing observations
can also reflect other effects active on the character.

## Live check

On a local build 18414 realm, two ordinary Blood Death Knights used
Vampiric Blood while the same Holy Priest's Renew was active. With the
normal talent setup, maximum health rose from 151,793 to 174,561 and
returned to 151,793 after ten seconds. Renew rose from 3,156 to 3,945
per tick. With the glyph applied through the ordinary glyph command,
maximum health stayed at 151,793 and Renew rose from 3,156 to 4,418
per tick. Both previews showed the cooldown after the aura expired.
