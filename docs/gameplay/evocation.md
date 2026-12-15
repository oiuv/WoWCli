# Evocation

Use Evocation on a Mage to recover mana. The start command returns
once the realm confirms the channel, so you can issue a follow-up
command while it is running. If you have selected [Rune of Power](rune-of-power.md),
use its placement command in place of Evocation.

    evocation preview=1
    evocation
    evocation status
    evocation status wait=10

Preview shows your current health and mana, Invocation, the glyph, and
any observed cooldown. Use `cast-stop 12051` during the channel to
stop it early, then read `evocation status` for the outcome.

`channeling` means the channel is active. `ended` means the realm
reported its end. `interrupted` requires a separate interruption
receipt. `mana_change` is the difference between the observed mana
values. It can include ordinary regeneration. `mana_reported` sums
the amounts in Evocation's energize records, including periodic ticks.
These amounts can exceed the mana actually restored when the bar fills.

With Invocation, check `invokers_energy_gained` for a new or refreshed
Invoker's Energy aura. With Glyph of Evocation, check
`effective_healing` for actual healing. With both equipped, the
glyph's heal arrives at the end of a full channel. `arcane_charge_removed`
reports disappearance of a previously visible Arcane Charge aura.

## Live check

On a local build 18414 realm, an Arcane Mage received four periodic
mana reports of 39,000 each and lost the Arcane Charge aura.
Invocation with the glyph granted Invoker's Energy and healed for
14,734 after a full channel. The glyph on its own produced periodic
healing. Stopping the Invocation channel early produced an interruption
receipt and no completion heal or Invoker's Energy.
