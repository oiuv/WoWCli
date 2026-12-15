# Healing

Use `group-combat injured` to find injured party or raid members and
`heals` to see your learned direct single-target heals, including names,
base cast times and friendly ranges. Choose a spell from that list.

```text
heals
heal SPELL_ID @party1 preview=1
heal SPELL_ID NAME_OR_GUID
heal SPELL_ID self timeout=8
```

Run these commands in a [persistent play session](../../README.md#interactive-gameplay).
A preview reports the target's observed health, missing health, range
and cooldown without casting. Use a character name or GUID in a raid.
An explicit heal can be cast on a full-health ally.

`heal_result` confirms the direct healing log for the spell, healer and
target of that cast. Check `heal.effective_amount` for health restored,
`heal.overheal` for healing beyond the target's missing health, and
`heal.absorbed` for healing absorbed by effects. A heal can be confirmed
with zero effective recovery. Periodic ticks from spells such as Regrowth
are still available through [combat logs](../combat-state.md). The
confirmation matches the initial direct heal.

`heal_unconfirmed` means the cast hit but no matching direct healing
log arrived. Rejections and misses retain the cast reply. The default
cast and confirmation window is eight seconds.

Discipline Priests can [convert eligible healing into shields](spirit-shell.md) with Spirit Shell.

## Apply and refresh periodic healing

```text
heals periodic
heal 774 @party1 periodic=1 preview=1
heal 774 @party1 periodic=1 wait-tick=5
heal 33763 @party1 periodic=1
```

Use `heals periodic` to list learned spells that apply a periodic heal
directly to one selected ally. Add `periodic=1` when you want to confirm the
aura. For spells with both effects, such as Regrowth and Riptide, the default
action continues to confirm direct healing. A periodic preview shows the
caster's existing aura on the selected player if observed.

`heal_result.status` is `applied` when the new aura arrives, `refreshed`
when the aura's expiration moves later, or `stacked` when its observed
stack count increases. `aura_unconfirmed` means the cast hit but the
client could not confirm one of those changes.

Add `wait-tick=SECONDS` to wait after the aura confirmation for a
subsequent periodic log for the same caster, target and spell.
`tick_status=observed` includes that tick's effective healing, overheal
and absorption. `tick_delay_ms` measures the interval after the observed
aura update. `timed_out` and `aura_ended` describe the tick observation.
The aura result is retained even if a tick could not be confirmed.

## Heal a group around a teammate

```text
heals group
group-heal 596 @party1 preview=1
group-heal 1064 NAME_OR_GUID
```

`heals group` lists learned Prayer of Healing, Chain Heal, Circle of
Healing and Holy Radiance. Choose a visible player in your party or raid
as the anchor, or use `self`. A preview checks the range to the anchor and
shows visible candidates, their distances and missing health.

Prayer of Healing previews the anchor's own party or raid subgroup.
Circle of Healing and Holy Radiance preview nearby group members around
the anchor. Chain Heal previews the anchor and its possible first bounce.
The realm chooses the actual recipients, taking range, line of sight
and spell effects into account.

`group_heal_result.heals` contains the confirmed direct healing logs for
each recipient. `effective_amount`, `overheal` and `absorbed` are totals
across those logs. `unconfirmed_guids` lists units named in the cast hits
whose healing log did not arrive. A result with some confirmed healing and
some missing records reports `partially_confirmed`.

## Place ground healing

```text
heals ground
ground-heal 73920 @party1 preview=1
ground-heal 73920 at=-9446,74,56.77 wait=8
```

This command supports Healing Rain and Holy Word: Sanctuary. Use the
`spell_id` from `heals ground`. Activate Chakra: Sanctuary (81206) to use Holy Word: Sanctuary. A unit
reference uses that unit's current position when you start the command. `at=` takes map coordinates in yards.

`preview=1` checks the destination against the nominal cast range and
lists visible group members near the point, along with their missing
health. Members can move between ticks. The realm checks line of sight,
chooses whom to heal and may prioritize injured players.

`timeout=` sets the cast confirmation limit (8 seconds by default). After
the cast completes, `wait=` sets how long to collect heals (5 seconds by
default). `cast.destination` shows the point returned by the realm.
`recipients` totals effective healing, overheal and absorption per
recipient. `heals` lists the individual events in the observation window.
`heal_unconfirmed` means the cast completed and no matching healing
event arrived in that window.

## Track channeled healing

```text
channel-heal
channel-heal 64843 preview=1
channel-heal 64843
channel-heal wait timeout=10
cast-stop 64843
```

Use `740` for Tranquility or `64843` for Divine Hymn. A preview lists
visible party or raid members near you and checks the cooldown. The realm
chooses the actual recipients.

A cast returns when the realm confirms the start of the channel. The
prompt stays available. Use `channel-heal` to inspect the last tracked
channel and the learned channel spells, `channel-heal wait` to wait for
a server end update, or `cast-stop SPELL_ID` to cancel it. The `ended`
status reflects the channel end update. `interrupted` reflects a matching
failure for that cast. A wait timeout leaves the channel available for
later checks.

`heals` contains matching combat log records observed during the channel.
`recipients` totals effective healing, overheal and absorption. Tranquility's
effect can heal through both direct hits and periodic ticks. Remaining
ticks after the channel ends are available through `combat-log`.

## Apply and monitor damage shields

```text
shields
shield 17 @party1 preview=1
shield 17 @party1
shield 116849 @party1
shields @party1 wait=5
```

`shields` lists supported casts learned by your character and the observed
damage shields on the selected unit. It defaults to yourself. Cast Power
Word: Shield or Life Cocoon on yourself or a visible group member. The
preview checks range and cooldown. Ordinary Power Word: Shield
checks for Weakened Soul. The Divine Insight version has its own spell ID
and eligibility. Use Stance of the Wise Serpent (115070) for Life Cocoon. Use the
[Sacred Shield guide](sacred-shield.md) for the Paladin talent and its periodic absorb.

`shield_result` confirms a fresh aura after the realm reports a hit.
`remaining_absorb` is the capacity sent for that aura effect. A null value
means the realm did not report a finite amount. `shields TARGET wait=5`
waits up to five seconds for an aura, capacity or Weakened Soul change.
It returns the previous and current shield lists. The target's combat
log provides total damage absorbed across all sources.

## Live check

On a local 18414 realm, a priest's Flash Heal at full health produced zero
effective healing and 14,080 overhealing. During a creature fight, the
paladin's Flash of Light and Lay on Hands, the priest's Flash Heal, and
the druid's Regrowth restored health to the tank. The tank's separate combat
log agreed with the healer's results. Regrowth's later periodic healing was
recorded separately.

In a separate creature fight, a priest refreshed Renew on a tank and
confirmed the next healing tick. A druid applied Rejuvenation and stacked
Lifebloom from one to two, then confirmed healing from both effects. A
shaman's Riptide produced an initial direct heal and a separate periodic
healing event. The tank's own log confirmed the amounts.

On an isolated build 18414 realm, three healers used their spells in a
six-player raid during creature combat. Prayer of Healing reached the
selected tank's subgroup. Circle of Healing also reached an injured
player in the other subgroup. Chain Heal bounced to multiple players,
and Holy Radiance healed the group around its selected tank. Recipients'
own combat logs matched the effective healing and overheal for each spell.

On a local 18414 realm, a shaman cast Healing Rain at coordinates during
creature combat. A priest activated Chakra: Sanctuary and cast Holy Word
at a teammate's position. The realm returned both ground locations.
Injured teammates received repeated heals, and their own combat logs
matched the amounts reported by the casters.

On an isolated build 18414 realm, a priest finished Divine Hymn during
creature combat and a druid used `cast-stop` before Tranquility finished.
Both clients accepted commands during the channels. Divine Hymn healed
five recipients across four ticks apiece. Tranquility recorded both
direct and periodic healing before the interrupt. The injured teammates'
combat logs matched the records returned by `channel-heal`.

On a local build 18414 realm, Power Word: Shield began with 19,834
capacity. Two creature attacks absorbed 10,956 and 8,878 damage in the
recipient's combat log and consumed the shield. A Discipline priest
used Penance to trigger Divine Insight and shielded a target with
Weakened Soul. A monk entered Serpent Stance and applied Life Cocoon.
Its capacity fell from 81,753 to 71,521, matching 10,232 absorbed
damage in the recipient's combat log. The shield readout also identified
a mage's Ice Barrier from the extracted spell data.
Use the [Ice Barrier guide](ice-barrier.md) for casting and monitoring that shield.
