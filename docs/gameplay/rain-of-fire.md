# Rain of Fire

Place the spell on the ground at a visible unit's position or at explicit
coordinates. Preview reports the range and visible enemies within the base
eight-yard radius. It estimates the cost when the client data supports it.
The actual area radius comes from the realm.

```text
rain-of-fire @target preview=1
rain-of-fire @target wait=3
rain-of-fire at=X,Y,Z wait=0
rain-of-fire status
```

Affliction channels the spell. Use `rain-of-fire status` or `cast-state` to
see the active channel and `cast-stop` to end it. Destruction places a ground
effect and can keep casting while it burns. Its damage can generate Burning
Embers, so the result reports the net change observed during the wait.

The default wait is 2.5 seconds. Use `wait=0` to return as soon as the cast
receipt arrives. `damage_observed` includes the actual damage events received
during the window. `placed` reports a new ground effect with no damage observed
yet. `cast_confirmed` reports a confirmed cast when the ground effect and damage
have yet to be observed. `status` shows your visible Rain of Fire areas and the
current channel without sending a cast.

Damage events identify the caster and spell. When multiple areas are active,
use the target and damage data to track overall hits. The realm does not label
each damage event with a ground-effect GUID.

## Live check

On a local build 18414 realm, an ordinary Affliction Warlock previewed an
enemy's position, placed the eight-yard effect, and received damage on
multiple enemies. Stopping the channel removed the ground effect.

An ordinary Destruction Warlock placed two effects at the same position.
The client tracked both areas through their distinct GUIDs and recorded
damage and a two-unit net Ember gain. The Warlock cast Immolate while the
areas were still active. Both areas disappeared after expiry.
