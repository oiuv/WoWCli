# Heart of Fear

[All guides](../README.md) · [Instances](README.md) · [Combat](../combat-state.md)

Use [group combat](../gameplay/group-combat.md#check-the-group-in-combat) to check health, targets and effects. The commands below cover movement, transformations and rescues.

- **Movement and positioning**  [Blade Lord Ta'yak's spread, shared strike, and storm](#blade-lord-tayaks-spread-shared-strike-and-storm) · [Garalon's Pheromones and legs](#garalons-pheromones-and-legs)
- **Prisons, transformations and traps**  [Wind Lord Mel'jarak's spears, prisons, and resin](#wind-lord-meljaraks-spears-prisons-and-resin) · [Amber-Shaper Un'sok's Mutated Construct](#amber-shaper-unsoks-mutated-construct) · [Grand Empress Shek'zeer's fields and resin traps](#grand-empress-shekzeers-fields-and-resin-traps)

## Blade Lord Ta'yak's spread, shared strike, and storm

`tayak status` reports the visible boss phase, the active storm end,
the Unseen Strike target, visible party debuffs, and observed tornadoes.

```text
tayak status
tayak spread
tayak stack timeout=45
tayak cross timeout=90
```

`spread` finds a walkable position at least ten yards from visible
party members to limit Wind Step splash. It stops if an Unseen Strike
mark appears or a Tempest Slash tornado approaches the route.

`stack` waits for a party member to be marked by Unseen Strike. The
marked player holds position while other players close in. The result
is `strike_shared` once the server reports Ta'yak's strike damage to
the local player and at least one visible teammate. Marks and hits
from the instructors are ignored even when the spell ID matches.

`cross` walks the storm hall in short steps and uses storm tornado
trajectories to avoid occupied lanes. If a tornado catches the character,
the command waits for the server to release the passenger and then
replans. An observed reversal returns `storm_reversed` during a crossing.
Run `cross` again to follow the storm to the new end. The client can
use the winds and tornado trajectories while Ta'yak is out of sight.
It reports `storm_crossed` only within seven yards of the destination
with the boss present there and a storm aura active. If the server
does not release a passenger, `vehicle_release_unconfirmed` includes
the vehicle entry.

Two ordinary characters tested these commands in an isolated 5.4.8
10-player Normal instance. The fixture set the intro event to SPECIAL,
cleared the instructors, raised player health, reduced creature damage,
and advanced the boss to the two storm thresholds. The characters
spread beyond ten yards and observed the self-applied Wind Step bleed.
An independent client confirmed both endpoints in the same storm.

During natural Unseen Strike attempts both players were alive when
the instance changed to FAIL after the mark appeared. The clients
reported `strike_unconfirmed`. For a separate check, the fixture made
Ta'yak cast the mark (123017) and cone attack (122994) directly. Both
clients observed the group stack and the same two damage events.

## Garalon's Pheromones and legs

`garalon status` shows the visible Pheromone carriers, Pungency stacks
and duration, Pheromone Trails, and the state of each leg. The body GUID
is available for a normal pull after the encounter opens.

```text
garalon status
garalon handoff ALLY
garalon aim LEG
garalon break SPELL_ID [LEG]
garalon wait-repair LEG
```

Supply the other party member's name or GUID for `handoff`. Run it as
either the carrier or the intended receiver. WoWCli walks into range
for the server's periodic transfer and confirms both aura changes.
Keep other players clear of the handoff.

The legs are `front-right`, `front-left`, `back-left`, and `back-right`.
You can also use a leg GUID. `aim` walks toward the chosen leg and
waits for its Weak Points aura. `break` casts one known damage spell.
A hit and a broken leg have separate results. `wait-repair` waits for
a previously broken leg to become attackable again.

Two ordinary party members tested the encounter on an isolated 5.4.8
realm in 10-player Normal. They verified handoffs initiated by the
recipient and by the carrier in separate runs. They identified all
four legs, obtained the front-left Weak Points aura, broke that leg,
and observed the same leg become attackable after Mend Leg.
The fixture preset earlier encounters, adjusted Garalon's initial
spawn and combat stats, and used administrator placement before the
pull.

## Wind Lord Mel'jarak's spears, prisons, and resin

`meljarak status` shows weapon racks, nearby adds, spear control,
Amber Prisons and their visible party members, personal debuffs, and
the positions of resin pools and Wind Bombs.

```text
meljarak status
meljarak take-spear [RACK_GUID]
meljarak spear ADD_GUID
meljarak free ALLY_OR_PRISON_GUID
meljarak clear-resin X,Y,Z
```

Actions accept `timeout=SECONDS`. `take-spear` walks to the nearest
available rack unless a GUID is supplied. A ready result confirms the
extra-action aura. For `spear`, choose an add GUID from the status output.
The result confirms that the spear aura stays on the target through a
brief interval in which Watchful Eye can clear it during combat. `control_limits` shows the encounter's limit for
its observed aura and difficulty. `speared_count` counts visible
Impaling Spear auras. Include other crowd-control effects when
coordinating the raid's total.

WoWCli matches each prison to a visible trapped party member. If the
server omits the creator, the prison must be next to exactly one
visible trapped player for the client to resolve it.

Use the trapped party member's name or GUID, or the prison's GUID, with
`free`. Rescue is confirmed when the prison despawns, the ally loses
the prison aura, and the rescuer gains Amber Residue. A trapped player
or a player with residue has to wait for another party member to act.

With Corrosive Resin, choose a reachable destination away from the
group, existing pools, and bombs. The selected route is where the new
pools will drop. `clear-resin` stops when the aura clears or the
destination is reached. The result reports the remaining stacks if the
route ends with the aura active, including when an Amber-Trapper
reapplies it during movement.

Two ordinary party members tested these actions on an isolated 5.4.8
realm in 10-player Normal. They took a spear from a native rack,
controlled a Battle-Mender, identified the same prison from both
clients, and confirmed the escape and the rescuer's Amber Residue.
They moved to clear five resin stacks and observed five new pools.
The fixture preset earlier encounters, adjusted combat stats, and
used administrator placement before the pull.

## Amber-Shaper Un'sok's Mutated Construct

`unsok status` reports the encounter phase it can see, the character's
incoming Reshape Life, mutation, Willpower, health, Break Free
availability, Amber Explosion casts, and nearby Burning Amber.

```text
unsok status
unsok swap [timeout=35]
unsok strike [boss|monstrosity|GUID]
unsok interrupt
unsok struggle
unsok consume
unsok break-free
```

In phase one, run `unsok swap` on both tanks just after the pull, before
Amber Scalpel. The current tank uses the cast to walk out to about
34 yards on a complete navigation path. This gives the construct time
to gain Willpower before a melee hit can trigger Destroy Will. The
other tank stays in taunt range. If needed, that tank taunts as soon
as the transformation lands. Within 25 yards, the client tries earlier
during the last 1.25 seconds of the channel. Use `unsok status` to
check `boss_target_guid` and visible teammates in `party`.

The transformed player receives `construct_ready` after gaining
Willpower. The other player receives `tank_swap_confirmed` after the
taunt hits, the boss targets them, and their teammate survives with
positive Willpower. `tank_held` means the player kept the boss without
using a taunt. If the target dies, `ally_dead` can include a successful
cast receipt.

Use `strike` for Amber Strike. Its result distinguishes a hit from a
confirmed Destabilize aura. `interrupt` waits for the Amber
Monstrosity's explosion cast and strikes to interrupt it. `struggle`
waits for the explosion cast on your own construct and uses Struggle
for Control. Both commands check the server's cast outcome. Struggle
for Control briefly stuns the construct. Resume other actions after
the stun ends.

`consume` walks into range of nearby Burning Amber when needed and
observes the pool despawn and the construct gain a buff or Willpower.
The result includes the previous and current Willpower when observed.
`break-free` verifies the character survives and loses the mutation.
The server permits it at 20 percent health or lower in the first two
phases. All actions accept `timeout=SECONDS`.

Two ordinary characters verified the construct actions in an isolated
5.4.8 10-player Normal instance. The fixture preset the earlier
encounters, adjusted combat stats, applied the native transformation
aura, and set up a Living Amber, a Monstrosity, and the health
threshold. The ordinary character applied Destabilize, interrupted
both explosion casts, consumed the pool left by the Living Amber,
and broke free. Willpower rose from 83 to 99 after the pool was
consumed.

Two separate 10-player Normal checks reversed the roles of a
Protection warrior and a Protection paladin. The fixture preset the
four preceding bosses and adjusted combat stats. Both tanks used
`swap` during the natural opening phase. In each check the transformed
tank received 99 Willpower, and both clients and an independent observer
confirmed the new boss target. A control run in melee range recorded a
successful taunt and a dead teammate.

## Grand Empress Shek'zeer's fields and resin traps

`shekzeer status` shows the boss's observed energy and target, party
members with Eyes of the Empress or Cry of Terror, and the positions of
fields, resin, traps, and royal guards.

```text
shekzeer status
shekzeer shelter [FIELD_GUID]
shekzeer pickup [POOL_GUID]
shekzeer merge ALLY
shekzeer deposit [RESIN_GUID]
shekzeer lure GUARD_GUID [TRAP_GUID]
```

`shelter` walks a character affected by Cry of Terror into a visible
Dissonance Field and verifies that the character reached the field
while still carrying the debuff. A field's health and corruption
appear in the status output.

Use `pickup` to walk onto a Sticky Resin pool. Two carriers can use
`merge ALLY`, where `ALLY` is the other party member's name or GUID,
to form Bubbling Resin. Both players lose their carrying aura when
the new resin appears. Use `deposit` with additional resin to build
its stacks until the Amber Trap becomes active.

`lure` moves past a trap while the specified guard is targeting you.
The result checks the guard's Trapped aura near the trap. All actions
accept `timeout=SECONDS`.

Two ordinary group members tested the commands in an isolated
5.4.8 10-player Normal instance. In the encounter they observed Eyes
of the Empress, both fields, and the retreat with royal guards. The
fixture also placed native encounter objects and applied the Cry of
Terror aura for a controlled comparison. The same Cry damaged a
nearby ally before entering the field and after leaving. No damage
from that Cry was recorded during 4.4 seconds inside while the aura
was active. The pair picked up and merged resin, armed the trap, and
lured a Reaver until the server applied the Trapped aura.
