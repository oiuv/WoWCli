# Zen Pilgrimage

[All guides](../README.md#travel) · [Travel commands](../travel.md)

A monk who knows Zen Pilgrimage can travel to the Peak of Serenity.
Run the following after entering the world.

```text
zen-pilgrimage preview=1
zen-pilgrimage
zen-pilgrimage return preview=1
zen-pilgrimage return
```

`preview=1` shows the active spell and expected destination without casting.
Use `return` after the realm activates the return version. Both trips use
the learned spell, and WoWCli reads the return replacement from the active
aura using the build 18414 client data.

`zen_pilgrimage_result` reports `arrived` when the realm sends a fresh
teleport that matches the destination. The return is checked against the
departure recorded during the same WoWCli session. If the original point
is unavailable, `return_point_unverified` includes the observed landing.
`arrival_unconfirmed` means the cast was confirmed but the teleport was
not observed. `cooldown` shows the timer for the active direction.

The timeout covers the cast and its transfer. The default is 25 seconds.
Use `timeout=SECONDS` to change it.

## Live check

An ordinary monk traveled from Goldshire to the Peak of Serenity on the
isolated 18414 realm and returned to the recorded departure point.
The preview showed the return replacement on the summit and the outward
spell's cooldown after returning.
