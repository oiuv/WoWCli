# Hellfire and Immolation Aura

The Demonology Warlock's Hellfire damages enemies around the caster.
In Metamorphosis, the same spell button activates Immolation Aura.

```text
hellfire on preview=1
hellfire on wait=3
hellfire status
hellfire off
```

Preview reports visible enemies within the base radius. The realm resolves
actual hits. Hellfire channels and can damage the caster. Immolation Aura
runs as an aura while you use other spells. `off` ends the active channel
or dismisses the aura, depending on the form used to start it.

The default command returns after confirming activation. Add `wait=SECONDS`
to `on` or `status` to see new hits. The result separates enemy damage
from damage you dealt to yourself. The Fury change is the net change
observed during the command, which includes any other sources of Fury.

## Live check

An ordinary Demonology Warlock on a local build 18414 realm channeled
Hellfire against three nearby enemies. The client recorded damage to the
enemies and the caster, along with a net Fury gain. The stop command
interrupted the channel and cleared the effect.

In Metamorphosis, the same command activated Immolation Aura. The client
recorded nearby damage and a net Fury decrease during the observation
window. Touch of Chaos hit while the aura was active. The stop command
dismissed the aura, and the Warlock then left Metamorphosis.
