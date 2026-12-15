# Mirror Image

Use Mirror Image to summon three temporary copies of your Mage. They
assist in combat when they find a valid target. Casting the spell leaves
targeting and movement under your control.

    mirror-image preview=1
    mirror-image
    mirror-image status
    mirror-image status wait=8
    mirror-image status wait-gone=35

`preview=1` checks readiness and shows your current images.
`summoned` means the realm exposed three new, living images owned
by your character. If the spell executed and fewer appeared, the
result is `summons_unconfirmed` with any copies that were visible.

`status` shows the active aura and visible images. Each copy has a
GUID and its attack spell, based on the creature the realm created.
`glyph_equipped` checks the active glyph sockets. The reported
image school and attack receipts show what the realm actually used.

`wait` watches for a fresh offensive spell result from one of your
images. The result shows hits and misses from the cast packet.
`wait-gone` waits until your Mirror Image aura is no longer
active and no owned images remain visible. Moving out of sight can
also make an image disappear from the client's view.

## Live check

On an isolated build 18414 realm, a Mage spawned three Frost images
with a 30-second aura. An owned image landed Frostbolt while assisting
in PvE. The aura and all three images were gone after expiry.
Two nearby Mages with the glyph each saw their own Fire or Arcane
images. The realm also produced images when each Mage applied the
glyph. See the [server issue notes](../../FEATURES.md#等待服务端修复).
