# Cold Snap

Use Cold Snap after learning the Mage talent to heal yourself and
reset the cooldowns of Ice Block (45438), Frost Nova (122), and
Cone of Cold (120).

    cold-snap preview=1
    cold-snap

Preview sends no cast request. It shows your health, the observed
cooldowns Cold Snap can reset, and any active Hypothermia. Its base heal
is 30% of maximum health. Read `heal.effective_amount` for the amount
actually restored when a healing event arrives.

Each cooldown row contains its timer before and after the cast.
`reset` means a timer was visible before the server's clear
packet. `clear_confirmed` means the packet arrived for a spell whose
timer was already absent from the client. `unconfirmed` means the
client did not receive a clear for that spell before the timeout.
A naturally expiring timer does not count as a confirmed clear.

Hypothermia stays active after an Ice Block cooldown reset. The
`hypothermia` field reports the remaining lockout when observed.

## Live check

An injured Mage on a local build 18414 realm recovered 44,202 health.
The server cleared all three active cooldowns. Frost Nova and Cone of
Cold could be cast again immediately after the global cooldown. Ice
Block was still blocked by Hypothermia. A full-health cast reported
zero effective healing and confirmed the three clear packets with no
previous timers.
