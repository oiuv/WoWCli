# Diffuse Magic

Use Diffuse Magic to clear harmful magic from yourself and reduce spell
damage by 90% for six seconds. Eligible effects can return to their
original caster within 40 yards.

    help diffuse-magic
    diffuse-magic preview=1
    diffuse-magic
    diffuse-magic wait=6

Preview checks the spell and cooldown without casting. An activated
cast reports `applied` and the amount the server sent in
`observed_spell_damage_reduction_pct`.

`harmful_auras_removed` shows effects that disappeared from the monk
during activation. `returned_auras` confirms effects that appeared or
refreshed on a visible original caster during the same activation.
An empty list means the client observed no return. Set `wait` to
collect direct and periodic damage while the protection remains active.

## Live check

On a local 18414 realm, an ordinary monk received the six-second
90% spell-damage reduction aura and removed the Defias Smuggler's
Shadow Word: Pain. The same smuggler's Fireball hit for 1,471 before
activation and 140 to 167 during it. In a controlled duel, the priest's Shadow Word: Pain
disappeared from the monk and appeared on the priest with its remaining
duration. Both clients observed the returned aura.
