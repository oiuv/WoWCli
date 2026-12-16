# Zen Meditation

Channel Zen Meditation to reduce your incoming damage by 90% and redirect
up to five eligible hostile spells aimed at nearby party or raid members.
The channel lasts up to eight seconds and can end early when a melee
attack hits you.

    help zen-meditation
    zen-meditation preview=1
    zen-meditation
    cast-state
    cast-stop 115176
    zen-meditation wait=9

Preview checks the cooldown and lists nearby party candidates within the
spell's estimated radius. The cast reports the channel, the monk's aura,
party auras observed for this monk, and available redirect charges.

Use `wait` instead of issuing a second command to collect the channel
outcome, charge changes, and damage received by the monk. Charge changes
confirm that redirect charges were consumed. Use the damage entries
to inspect individual hits.

## Live check

On a local 18414 realm, a Defias Smuggler was attacking a party member.
Its Fireballs hit the monk during Zen Meditation and used one redirect
charge each. The same creature's Fireball hit for 1,638 before channeling
and 144 to 152 after redirection. In a separate controlled
duel, a melee hit ended the channel early and appeared in the same
observation.
