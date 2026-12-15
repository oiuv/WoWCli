# Earth Shield

Restoration Shamans can put Earth Shield on an ally or on themselves.
When the shielded character takes damage, the shield can spend a
charge to heal them. Placing your shield on a different character
moves your protection to that character.

    earth-shield @party1 preview=1
    earth-shield @party1
    earth-shield status since=SEQUENCE wait=4
    earth-shield

The cast returns a `history_checkpoint`. Use it as `since` to read
applications, charge changes, removals, and healing. Use `last_sequence`
to continue reading incrementally. Running the command without arguments
lists your currently visible shield targets and their remaining charges.

## Live check

On a local build 18414 realm, a Restoration Shaman placed a nine-charge
shield on a party member. Two hits consumed two charges and triggered
two heals. Casting on the Shaman moved the shield at nine charges and
removed the previous aura from the party member.
