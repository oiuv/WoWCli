# Resurrect a teammate

Use `resurrect` in a [persistent play session](../../README.md#interactive-gameplay).
Choose a party or raid member by name or GUID. Party slots such as `@party1`
follow the current roster. Stand near their body. If they released, the
command uses their visible corpse.

```text
resurrect @party1 preview=1
resurrect @party1
resurrect NAME_OR_GUID spell=20484 wait=12
```

Outside combat the command prefers a learned Revive, Resurrection, Ancestral
Spirit, Redemption or Resuscitate. In combat it selects Rebirth, Raise Ally
or Soulstone from the spells you know. Use `spell=ID` to choose one explicitly.

The `resurrect_result` event reports `offer_sent` once the realm logs the
resurrection effect for the chosen teammate. `wait=SECONDS` also gives the
client time to observe the teammate alive, reported as `resurrected`.
`timeout=SECONDS` sets the window for casting and checking the offer. It
defaults to 15 seconds. Add `preview=1` to check readiness without casting.

## Store a Soulstone or resurrect with it

A warlock can use `soulstone` to store their own soul or name a party or raid
member. The preview checks range and cooldown and reports whether the current
target would receive the 15-minute aura or a resurrection offer. The target
defaults to `self`.

```text
soulstone preview=1
soulstone
soulstone @party1 preview=1
soulstone @party1
soulstone @party1 wait=8
```

The `soulstone_result` event reports `stored` when the target receives the
aura. If they die with the aura, their session can use `death-state` to check
for spell 3026 and `self-res 3026` to revive. To send an offer to a dead teammate, cast
before they release their spirit. The teammate uses `res-accept`, and `wait=SECONDS`
allows the caster to observe them alive. `resurrect @party1 spell=20707`
requests the same revival and requires a dead target.

On an isolated build 18414 realm, ordinary warlocks confirmed the 15-minute
aura on themselves and teammates. A teammate killed by a creature revived
with spell 3026. A warlock in combat sent spell 95750 to a second fallen
teammate, and both sessions confirmed their recovery after acceptance.
A released teammate reported `target_released` without a cast request.

## Resurrect several teammates

A character who knows the Mass Resurrection guild perk can offer
resurrection to nearby party and raid members outside combat. Preview
lists the visible bodies, the 100-yard radius and observed restrictions.

```text
mass-resurrect preview=1
mass-resurrect
mass-resurrect wait=12
```

`mass_resurrect_result` lists the recipients of the offers reported by
the realm. Each player uses `res-accept` to recover. With `wait`, the
caster's session also checks which recipients have become visibly alive.
The realm applies the cooldown on each recipient, including the
Recently Mass Resurrected aura (`95223`).

On an isolated build 18414 realm, a single cast sent offers to
a dead teammate and to a second teammate who had released. Both
accepted, returned to life and gained the restricted aura. The
caster's result confirmed recovery for both recipients.

## Receive an offer

The receiving session emits `resurrection_offer` with the caster GUID and
spell ID.

```text
res-accept preview=1
res-accept wait=8
res-accept decline
```

`resurrection_response` reports `offer_pending` for a preview and
`resurrected` when an acceptance with `wait=SECONDS` sees the character alive.

## Live check

On a local build 18414 realm, ordinary druids resurrected two teammates
who had died in PvE and released their spirits. The first cast used Revive
outside combat. The second used Rebirth while the druid was fighting.
Both sends identified the released player's corpse, and both the caster
and recipient sessions confirmed the character alive after acceptance.
