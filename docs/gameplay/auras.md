# Auras

Use `auras` to inspect effects on your character. Give a visible unit's
GUID, a teammate's name or a [unit reference](../combat-state.md#use-a-unit-reference)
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

Use [group-combat](../group.md#find-harmful-effects-on-teammates) to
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
