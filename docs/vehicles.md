# Vehicle controls

Use `nearby` to locate a clickable vehicle. Then run
`spellclick ENTRY vehicle=1` and `vehicle-state`. The client reports the
observed seat number and whether the realm granted movement control.
`driver` and `passenger` describe a confirmed vehicle. `boarding` means
the vehicle seat or vehicle action bar is still to arrive. `controlling`
covers a controlled unit whose vehicle status is unconfirmed.

The `actions` list contains the numbered buttons sent for the vehicle or
controlled unit. A matching action bar is indicated by `action_bar_received`.
Names come from the extracted client spell table when available.

Use `vehicle-cast SLOT` to activate a listed action. You can also supply its
spell ID. For targeted actions, add `target=ENTRY` or `at=X,Y,Z`. Aimed vehicle
spells can also use `aim=PITCH` and `speed=YARDS_PER_SECOND`.

Read `vehicle_cast_result` for the result. `executed` matches the observed
caster, spell, and cast sequence. `rejected` carries a realm failure code.
`timed_out` means the result is still unknown. To wait longer, use
`wait=SECONDS`. The default is 3 seconds.

Use `vehicle-exit` to dismount. `vehicle_changed` events track control, seat,
and action-bar changes during normal play. They are also written to an enabled
JSONL event log.

## Live check

The fixture spawned native vehicles in an isolated build 18414 realm.
An ordinary character entered a Battleground Demolisher (28781), read the
driver seat and both actions, and used Ram (60206). The realm confirmed the
vehicle as the caster. Leaving cleared the seat and action bar.

Two ordinary characters boarded a Demolisher (34775). The driver in seat 0
received both actions and executed Ram (67441). The passenger in seat 2 had
no movement control or action bar. The passenger dismounted independently
while the driver stayed aboard. Both players left the vehicle and logged out
with realm confirmation.

A separate Wintergrasp Siege Engine (28312) scenario produced the expected
seat, cast, and exit events. All fixture clients lost their connections
after leaving the engine, before logout was confirmed.
