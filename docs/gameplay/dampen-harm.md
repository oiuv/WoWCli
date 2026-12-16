# Dampen Harm

Use Dampen Harm when you expect large hits. It reduces the damage of the
next three hits that reach 20% of maximum health by half. The aura lasts
up to 45 seconds and can be cast while stunned.

    help dampen-harm
    dampen-harm preview=1
    dampen-harm
    dampen-harm status
    dampen-harm wait=10

Preview checks the spell and cooldown without a cast. It includes
`threshold_damage` calculated from the character's reported maximum
health. `dampen-harm status` reads the active aura and remaining charges.

Use `wait` when you expect hits soon. `observation` shows charge changes
and incoming damage from the cast request through aura removal or the
end of the wait. Activation reports the first observed charge count,
which can already be below three when you cast under attack. The damage events carry the server's total absorbed
amount for each hit. Use the accompanying charge changes to track Dampen
Harm's consumption.

## Live check

On a local 18414 realm, an ordinary monk with a test threshold of
1,260 took three Fireballs from a Defias Smuggler. The damage and absorbed
amounts were 767 and 767, 802 and 802, and 726 and 725. The charge count
went from three to two, then one, then the aura ended. Smaller melee
hits passed through without consuming a charge. Preview reported the
cooldown after all charges were consumed.
