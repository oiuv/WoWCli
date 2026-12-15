# Lightwell

Holy Priests can place a Lightwell at their feet, under a visible unit,
or at explicit map coordinates.

    lightwell place on=@party1 preview=1
    lightwell place at=X,Y,Z wait=7
    lightwell
    lightwell click GUID preview=1
    lightwell click GUID

Run `lightwell` to find nearby wells, their owners, their modes, and
their remaining charges when the realm has sent the charge aura.

An automatic well heals nearby party or raid members below half health.
The Glyph of Lightwell changes the well to clickable mode. Walk up to a
clickable well owned by a member of your group, then use its exact GUID.
The click result includes a fresh healing aura when observed and the
healing packets received during the wait. A request with no observed aura
or healing returns `unconfirmed`.

## Live check

On a local build 18414 realm, the automatic well healed an injured party
member without a click. With the glyph equipped, a separate well held all
15 charges until the Shaman clicked it. The click consumed one charge
and produced three healing ticks for that Shaman.
