# Renewing Mist and Uplift

Use Stance of the Wise Serpent before casting these Mistweaver spells.

    cast-confirm 115070 @self
    renewing-mist @party1 preview=1
    renewing-mist @party1
    renewing-mist status since=SEQUENCE wait=4
    uplift preview=1
    uplift

Renewing Mist returns a `history_checkpoint`. Use it for `since` to read
aura applications, jumps, charge changes, and periodic heals. Use
`last_sequence` to continue. The carrier list shows currently visible
recipients of your Renewing Mist and its remaining duration on each.

Uplift preview shows the observed carriers, current Chi, and Chi cost.
The cast reports the realm's hit list, actual healing recipients, and
Chi afterward. If Thunder Focus Tea is active, the result also lists
carrier GUIDs whose Renewing Mist duration was observed to refresh.

    cast-confirm 116680 @self
    uplift

Build up three Chi before using Tea and Uplift together. Tea spends one
Chi and Uplift spends two. Chi can decay outside combat.

## Live check

On a local build 18414 realm, Renewing Mist spread to the monk and two
party members. Uplift spent two Chi and produced healing packets for all
three. During creature combat, Thunder Focus Tea spent one Chi, and the
next Uplift healed the three carriers and refreshed all three auras.
