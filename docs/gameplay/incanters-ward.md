# Incanter's Ward

Learn the Incanter's Ward talent on a Mage. Cast the ward before
taking damage to gain its absorb and mana return. When the shield
ends, the server can grant a spell damage bonus based on how much it
absorbed.

    incanters-ward preview=1
    incanters-ward
    incanters-ward wait=10
    incanters-ward status

Preview checks the cooldown without casting. A successful cast confirms
the aura and shows its remaining absorb and maximum mana return
percentage. Use `status` to inspect the currently visible ward,
cooldown marker, and damage bonus.

Set `wait` to collect damage and mana receipts through the shield's
end. The command uses the shield's reported capacity changes for
`minimum_capacity_spent`. `incoming_absorbed_total` is the absorb
amount across the incoming damage receipts and can include other
shields. `mana_reported` sums the ward's own mana receipts.

`damage_bonus` reports a new or refreshed bonus aura observed during
the wait. Damage absorption can produce a bonus when the shield
expires, depletes, or is canceled.

## Live check

On a local build 18414 realm, an untouched ward expired without a
mana return or damage bonus. A ward depleted in combat absorbed
1,268 damage, produced 53,998 reported mana, and granted 15% spell
damage. In a separate cast, canceling the ward after it spent 500
of its 1,268 absorb capacity granted a 5% spell damage bonus.
