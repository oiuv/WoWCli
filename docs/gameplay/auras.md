# Auras

Use `auras` to inspect effects on your character. Give a visible unit's
GUID, a teammate's name or a [unit reference](casting.md#use-a-unit-reference)
to inspect another unit. Filters can be combined.

```text
auras
auras @focus helpful mine
auras @target harmful dispel=magic
auras @self harmful dispel=poison wait=5
auras @self spell=118253 wait-gone=10
```

- `helpful` and `harmful` use the realm's positive and negative flags.
  `mine` means the current character cast the aura.
- `spell=ID` matches the applied aura. Its ID can differ from the spell
  used to apply it.
- `dispel=TYPE` matches a category in the local Spell and SpellCategories
  tables. Common types include `magic`, `curse`, `disease`, `poison`,
  `enrage` and `none`. Class skills, talents and immunity can affect
  whether an aura can actually be removed.
- `wait=5` waits up to five seconds for a match. `wait-gone=10` waits up
  to ten seconds for all matches to be absent. Each wait uses the original
  unit and reads server updates. A local timer reaching zero does not
  remove the aura.

The `auras` event includes slots, spell IDs, caster GUIDs, remaining
milliseconds and stack or charge counts. `baseline_received` identifies
a full snapshot. `observed` means at least one match is visible. An empty
result is `absent` after a full snapshot or disappearance of a previously
seen match during a wait. Otherwise it is `not_observed`. When filtering
by dispel type, `unknown_dispel_count` counts effects skipped because
their data was unavailable. If they prevent an absence check, the result
is `data_unavailable`. A wait can also report `timed_out` or `left_view`.

To drop one of your own benefits, see [combat observations](../combat-state.md)
and use `aura-cancel SPELL_ID_OR_NAME`.

Use [group-combat](group-combat.md#find-harmful-effects-on-teammates) to
scan visible party or raid members in one query.

## Find out what stopped your character

```text
control-state
control-state limit=0
auras @self harmful
```

`control_state.auras` lists the character's observed loss-of-control effects.
Each row joins a control type and mechanic to an aura slot, spell, caster and
estimated remaining time. Use `auras @self spell=ID wait-gone=10` to watch
the slot clear. A timer reaching zero alone does not confirm removal.
`not_observed` means no current aura matched a control notice. The realm
can omit notices for hidden effects and existing auras on login.

`recent` includes the last 10 `control_notice` events in arrival order.
Use `limit=0` for just the current effects or request up to 50 events.
A spell interrupt carries the interrupting spell and caster, plus its base
and maximum durations. Actual school lockout can differ. An early removal
carries a mechanic and damage class but no spell ID. Compare the current
auras to see which effect ended. Natural expiration can be silent.

In two isolated duels, Hammer of Justice (853) stunned the target for up
to 6 seconds. Every Man for Himself (59752) cleared it early and produced
a removal notice. Frost Nova (122) reused the same slot, showed a root
for up to 8 seconds and expired without a removal notice. Pummel (6552)
interrupted Fireball (133) and reported a base duration of 4000 ms.
The caster also received `INTERRUPTED` (43).

## Wait for movement control

```text
control-state limit=0
control-state wait-mover=12
vehicle-state
```

Read `movement` to see which unit the realm has assigned to this client.
The top-level `control_state.status` still describes loss-of-control auras.
A root, a passenger seat and a fear effect can affect movement differently.
Check the auras and the [vehicle seat](../travel/vehicles.md) before moving.

| `movement.status` | What the client observed |
| --- | --- |
| `not_observed` | No movement assignment or control message yet. |
| `pending` | A grant arrived. The active mover has yet to follow. |
| `active` | The assigned `active_guid` matches the local `client_guid`. |
| `revoked` | The realm withdrew control of `guid`. |
| `mismatch` | The active mover differs from the GUID used for movement. |

`allow_move` is the explicit permission for this unit. It can be null at
login, where the realm can assign the player directly. Changes produce
`movement_control` events. The client ignores duplicate assignments.

`wait-mover` waits for the original local mover to be active. Check
`wait_mover` for `active`, `timed_out` or `mover_changed`. If a seat
change switched the local mover, read `vehicle-state` before continuing.
Waiting sends no movement requests. A [path walk](../travel.md#resume-walking-after-fear)
can wait and replan on its own.

On an isolated realm both characters received an active mover at login.
In a duel, Fear (5782) applied aura 118699 and revoked the target's
control. A 0.35-second wait timed out. A second wait returned `active`
after the realm restored control and the aura disappeared. Two players
then exchanged the driver seat of Demolisher 34775. The driver received
the vehicle GUID and the passenger retained the character GUID. Both
characters regained their own mover on dismount.

## Control one creature

```text
crowd-control @target preview=1
crowd-control @target
crowd-control-state @target
crowd-control-state @target wait=10
```

Use a visible creature's GUID or select it with `@target`. The command
chooses a learned spell that fits the reported creature type. Set `spell=ID`
to choose explicitly. For example, a shaman with both spells uses Hex on
humanoids and beasts and Bind Elemental on elementals.

| Spell | ID | Eligible creatures |
| --- | --- | --- |
| Polymorph | 118 and learned variants | Beasts, humanoids, critters and wild pets |
| Hex | 51514 | Beasts and humanoids |
| Sap | 6770 | Beasts, dragonkin, demons and humanoids outside combat. Requires stealth. |
| Banish | 710 | Demons, elementals and aberrations |
| Shackle Undead | 9484 | Undead |
| Bind Elemental | 76780 | Elementals |
| Fear | 5782 | Attackable creatures that the realm allows Fear to affect |

The preview checks range, the reported creature type and the requirements
available to the client. Use `spell=ID` if the creature type is unknown
and more than one learned spell could be chosen. The realm decides whether
the cast can affect its target.

Banish makes the creature immune to attacks. The client returns
`already_banished` when it observes an existing Banish. To wait for
Banish to clear, use `crowd-control-state @target wait=35`. The tested
realm returned `IMMUNE` when Banish was recast and kept the aura active.
See [waiting for server fixes](../../FEATURES.md#等待服务端修复).

`crowd_control_result` reports `controlled` after the creature receives
a fresh matching aura from the caster. It includes the aura with its remaining
time. `target_not_hit` means the cast reply omitted the creature from its
hits. `aura_unconfirmed` means the cast hit without a confirmed aura.
The default cast and observation window is six seconds.

Any character can use `crowd-control-state` on a visible creature. It
reports control auras the client receives from the realm. `not_observed`
means there is no matching aura in the local state and the realm has yet
to send a full aura list for that creature.
`wait=SECONDS` watches the creature that is already controlled and returns
`ended` when all listed control auras are removed. A local duration estimate
reaching zero alone does not count as removal. `timed_out` means a listed
effect remained when the observation window closed. If the creature dies or
leaves view, the result identifies that event.

On a local build 18414 realm, ordinary mage, shaman and rogue characters
controlled three creatures with Polymorph, Hex and Sap. A separate player
observed each aura. The priest broke Polymorph and Sap by dealing damage,
and Hex ended naturally after its 60-second duration. The rogue's Sap
preview also caught both missing stealth and a creature in combat.

An ordinary warlock, priest and shaman also controlled a Felhound,
Skeletal Raider and Burning Exile on a local build 18414 realm. Other
clients confirmed that damage ended both bindings and that Banish ended
when its aura expired.

### Warlock Fear

```text
crowd-control @target spell=5782 preview=1
crowd-control @target spell=5782
crowd-control-state @target wait=22
```

`expected_fear_mode` describes the behavior expected from the equipped glyph.
After casting, `aura.fear_mode` describes the effect the realm applied.
`fleeing` is ordinary Fear and `trembling_in_place` is Glyph of Fear.
Damage can break either effect. Fear can control one creature at a time.

On a local build 18414 realm, a Warlock confirmed the fleeing aura and
observed an affected creature move. Casting on another creature removed
the first Fear. With Glyph of Fear equipped, the creature stayed in place.
The client observed both variants ending when their auras expired.
Against an immune Writhing Terror, the realm reported the cast hitting
without sending a Fear aura. The client reported `aura_unconfirmed`.

## Knock back nearby creatures

```text
typhoon preview=1
typhoon timeout=5
thunderstorm preview=1
thunderstorm
```

Typhoon uses a 30-yard cone that spans 90 degrees in front of the druid.
Thunderstorm affects enemies within 10 yards around the shaman. Preview
shows visible creature candidates based on the caster's current position
and facing. Obstacles and spell immunities can change which of them the
realm hits. Use `face-target GUID` first to aim Typhoon.

Both commands emit `area_knockback`. Read `cast` for the original spell
reply. Typhoon identifies affected creatures by the newly applied daze
aura from your character. Thunderstorm uses the hit list in its cast
reply. Each observed creature has a separate result. `landed` includes the
server movement destination. `movement_started` means the jump was observed before the
deadline. `movement_unconfirmed` means the realm reported a hit and the
client could not confirm displacement. The Glyph of Thunderstorm keeps
the spell's damage while suppressing movement, reported as
`glyph_suppressed` for hit creatures.

## Draw a patrol's attention

```text
distract at=X,Y,Z preview=1
distract at=X,Y,Z timeout=4
```

Choose a point away from the route you want to take. Preview lists visible
creatures within about 10 yards of the point and identifies those already
fighting. The base cast range is 30 yards.

Read `distract_result` for the cast and each creature's result. A `turned`
row includes the creature's server-reported facing. A `turn_unconfirmed`
row means the cast hit that creature and WoWCli could not observe it
turning toward the point. Check `stealth_before` and `stealth_after` when
using Distract during a stealth approach.

## Hunter traps

```text
hunter-traps
hunter-traps place freezing
hunter-traps launcher on
hunter-traps place explosive on=@target preview=1
hunter-traps place explosive on=@target
hunter-traps effects explosive @target wait=5
hunter-traps launcher off
```

The available traps are Freezing, Ice, Explosive, and Snake. With Trap
Launcher off, `place` uses your current position. With it on, use
`at=X,Y,Z` or `on=TARGET` for a remote ground position. `on` takes a
snapshot of the target's location. The command reports the observed
owned trap and the difference between its position and the requested
point. The realm still checks line of sight and terrain.

The effects command reads matching combat events and visible auras for
the given target. Ice Trap's slow can appear as a self-cast from the
slowed unit, in which case the event does not identify the hunter.
Snake Trap also lists visible snakes whose ownership is known. Use
`wait=SECONDS` to wait for new evidence.

On an isolated build 18414 realm, a hunter placed Snake Trap at their feet
and observed eight owned snakes. With Trap Launcher active, the same
placement workflow confirmed Freezing Trap's control aura, Explosive
Trap's damage, and Ice Trap's 50 percent slow on a creature. The hunter
then disabled Trap Launcher.

## Cleanse a teammate

```text
cleanse @party1 preview=1
cleanse @party1 aura=118253
cleanse self
```

Choose yourself or a visible party or raid member. Give an aura ID to
check a specific effect, or omit it to consider all observed harmful effects.
The client selects a learned friendly dispel whose category matches an
observed aura. It prefers a usable spell that can cover more of the observed
auras. The preview includes the matched aura IDs, available range and
cooldown checks, and the selected spell ID. No cast is sent from a preview.

`cleanse_result` uses the same realm logs as `dispel_result`. The realm
chooses which eligible aura to remove. When you supply `aura=ID`, the client
requires a removal log for that ID to report `dispelled`.
`no_matching_spell` means none of the observed harmful effects matched a
learned friendly dispel. `not_observed` means the client has yet to see
the relevant aura and has no full aura snapshot for the target.

On an isolated 18414 realm, a creature applied four harmful auras to a
warrior. A paladin removed Serpent Sting (118253), a mage removed Curse
of the Elements (1490), and a priest removed Frostbolt (116) and Blood
Plague (55078). The realm reported each removal. A monk without Internal
Medicine received no magic dispel match for Frostbolt and sent no cast.

## Place Mass Dispel

```text
mass-dispel @party1 preview=1
mass-dispel self
mass-dispel at=120.0,74.0,56.5 timeout=6
```

A priest who has learned Mass Dispel can choose a ground point within 30
yards. Coordinates refer to the current map. A visible unit name, GUID or
reference uses that unit's current position as the center of the cast.
The spell searches an area with a 15-yard radius around the point.

A preview sends no cast. It shows harmful magic on visible group members,
helpful magic on visible creatures observed targeting the group, and magic
auras on other nearby units whose relationship is uncertain. The realm
decides each unit's actual eligibility, including immunities and glyphs.

The `mass_dispel` event includes the selected point, the cast reply and
per-target spell dispel logs. The friendly effect uses spell ID `32375`
and the triggered hostile effect uses `32592`. `dispelled` means at least
one removal was logged. `partially_dispelled` means the logs also include
a failed removal. `unconfirmed` means the cast executed without a
matching removal or failure log within the observation window.

On an isolated 18414 realm, one cast removed Frost Nova from two teammates
and Blessing of Kings from two creatures around the selected point. The
second creature was 12 yards from the center. A creature 25 yards away
retained its blessing, and the tank retained Serpent Sting. Each confirmed
removal appeared in the spell dispel log and in a separate aura check.

## Confirm a dispel or spell steal

```text
dispels
auras @self harmful dispel=poison
dispel 4987 @self if-aura=118253
auras @self spell=118253 wait-gone=3
```

`dispels` lists learned single-target dispels and spell steals from the base
effects in `SpellEffect.dbc`. Check the displayed ally or enemy target and
the dispel categories. Specialization, immunities and scripts can affect
the result. Area and indirect dispels fall outside this list.

Use `dispel SPELL_ID NAME_OR_GUID [if-aura=ID]` to attempt one cast. With
`if-aura`, an unobserved effect skips the request. Use the aura ID on the
target. The realm decides which eligible effect to remove. Each
`spell_dispel` event includes the caster, target, ability and affected
aura IDs. `dispel_result` retains the matching logs and cast result.

- `dispelled` or `stolen` confirms a successful log, including the specified
  aura when you give one. Check `auras` afterwards for remaining stacks.
- `other_aura` indicates a successful removal of a different effect.
- `failed`, `missed`, `rejected` and `unconfirmed` distinguish a failure
  log, a target miss, cast rejection and missing confirmation.

## Rogue poisons

```text
rogue-poisons
rogue-poisons apply deadly preview=1
rogue-poisons apply deadly
rogue-poisons apply crippling
rogue-poisons effects @target wait=8
```

`rogue-poisons` lists learned and active poisons separately for the lethal
and nonlethal categories. The apply command previews or applies one poison.
The result reports which existing poison in that category will be replaced
and confirms the new aura and the old aura's removal. The other category
can stay active. Use `wound`, `mind-numbing`, `leeching`, or `paralytic`
to choose another learned poison.

`rogue-poisons effects TARGET` shows visible poison auras applied by your
rogue and recent matching damage or miss events. With `wait=SECONDS` it
waits for a fresh application, refresh, stack change, damage, or miss on
that target. It leaves combat actions to you.

On an isolated 18414 realm, an ordinary rogue applied all six poisons.
Switching from Deadly to Wound Poison left Crippling Poison active.
Melee attacks on a PvE target produced Deadly, Crippling, Wound and
Paralytic Poison receipts for that rogue.

## Live check

On an isolated 18414 realm, a warrior and paladin both saw Blessing of
Might (19740) on the warrior. Only the paladin matched `mine`. During
a duel both players saw Hammer of Justice (853) as harmful magic. The
warrior's wait for removal ended when the stun expired.

A hunter used Tranquilizing Shot (19801) to remove Blessing of Kings
(20217). An earlier guard for a missing enrage skipped the cast. The
hunter's Serpent Sting (1978) applied poison **118253**, which the paladin
removed with Cleanse (4987). In a second duel, Spellsteal (30449) removed
Blessing of Might (19740) from the paladin and gave it to the mage for
about two minutes. The failed-dispel packet is covered by offline tests.
