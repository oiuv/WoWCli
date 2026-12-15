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
Spirit, Redemption or Resuscitate. In combat it selects Rebirth or Raise Ally
from the spells you know. Use `spell=ID` to choose one of these explicitly.

The `resurrect_result` event reports `offer_sent` once the realm logs the
resurrection effect for the chosen teammate. `wait=SECONDS` also gives the
client time to observe the teammate alive, reported as `resurrected`.
`timeout=SECONDS` sets the window for casting and checking the offer. It
defaults to 15 seconds. Add `preview=1` to check readiness without casting.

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
