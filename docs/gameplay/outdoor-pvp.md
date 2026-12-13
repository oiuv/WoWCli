# Outdoor PvP

[PvP scores and status](../pvp.md) · [Queue for a match](../instances/battlegrounds.md) · [Live checks](../playtests/pvp.md)

[Leave an outdoor battlefield](#leave-an-outdoor-battlefield) · [Tol Barad](#tol-barad) · [Wintergrasp](#wintergrasp) · [Hellfire Peninsula](#hellfire-peninsula) · [Halaa](#halaa) · [Zangarmarsh](#zangarmarsh) · [Terokkar Forest](#terokkar-forest) · [Silithus](#silithus)

## Leave an outdoor battlefield

```text
pvp-status
battlefield-leave
battlefield-leave confirm=1
location
```

Use this command in Wintergrasp or Tol Barad. Preview the battlefield
and confirm when ready to travel. The realm selects the destination.
For an instanced battleground or a queue, see
[`bg-leave` and `bg-queue-leave`](../instances/battlegrounds.md#accept-or-leave).

The `battlefield_leave` event reports `left` only after a new player
teleport on the same map and an updated zone outside the original
battlefield. If either is missing, check `pvp-status` and `location`
before retrying. No request is sent from another zone, while on a
transport or when the realm has yet to send battlefield world states.

On an isolated 18414 realm, two ordinary characters left Wintergrasp
for Icecrown (4197 to 210) and Tol Barad for Tol Barad Peninsula (5095
to 5389). Both destinations persisted after relogging. With Tol Barad
disabled, the island still had a zone ID but the client reported
`awaiting_world_states` and sent no exit request.

## Tol Barad

On a realm with the Tol Barad battlefield enabled, enter the battlefield on
the southern island and run `pvp-status`. The battlefield snapshot reports
peace, preparations or battle, the announced attacker and defender, the
active deadline and remaining seconds. It also reports the state of Ironclad
Garrison, Warden's Vigil, Slagworks, the three spires, and the total captured
bases and destroyed towers.

`pvp_objectives` reports full battlefield updates. Nearby capture points send
contesting, controlling and capture-bar updates as `pvp_objective` events.
The capture bar runs from 0 for Horde to 100 for Alliance. A point outside the
character's capture area shows its latest observed state. The normal battlefield
invite can be accepted by starting the session with `--bf-accept`. World
states arrive from the realm without requesting a scoreboard
(`pvp-status refresh` reports `passive`). Moving onto Tol Barad Peninsula
clears the active battlefield view even though the map ID stays the same.

## Wintergrasp

In Wintergrasp on Northrend, `pvp-status` reports
`mode: outdoor_battlefield` and `battlefield: wintergrasp`. The
`objectives` include the fortress defender, the attacking team during
battle, and `seconds_remaining` based on the realm's published deadline.
The phase is `peace` or `battle` as reported by the realm.

The snapshot names all six workshops, the southern and fortress towers,
the fortress and vault gates, and each faction's current vehicle count
and limit. Workshop values indicate ownership. Buildings report their
faction and whether they are intact, damaged or destroyed. The realm
broadcasts ownership changes and resulting vehicle limits, and
`pvp_objective` records each change when it arrives. Near a workshop,
the realm also supplies the character's capture bar and progress.
Refresh is passive.
Leaving Wintergrasp clears its objective fields, including on a move
to another zone on the same map.

## Hellfire Peninsula

In Hellfire Peninsula, `pvp-status` reports `battlefield: hellfire_peninsula`.
The snapshot names Broken Hill, The Overlook and The Stadium, with their
displayed faction and each side's confirmed tower count. Near a tower, the
capture bar gives `capture_bar_progress` from 0 (Horde) to 100 (Alliance)
and the neutral band percentage. The realm broadcasts ownership and counts,
while capture progress is local to the character. Refresh is passive.

On a realm that supplies only the default tower icons, the client reports
`awaiting_world_states`. Crossing into another Outland zone clears the
Hellfire snapshot even though the map ID stays unchanged.

## Halaa

In Nagrand, `pvp-status` reports `battlefield: halaa`. The snapshot
shows Halaa's map icon, its defending faction, its remaining guards
and guard limit. While Halaa is neutral, `guards_remaining` is `null`.
The snapshot also names the north, south, west and east wyvern roosts. Roost labels distinguish which faction can use a restored
roost and which faction can repair a destroyed one. During a challenge
the Halaa icon can be contested while the defending faction stays the
same. Capture progress appears near the objective when the realm
shows its bar. Refresh is passive.

A realm that supplies only the default Nagrand world states reports
`awaiting_world_states`. Entering another Outland zone clears the
Halaa objectives and selects any objectives that belong to the new zone.

The attacking faction can repair a destroyed roost and board a wyvern.
The defending faction can sabotage the restored roost using its bomb
wagon. Move within sight of the roost or wagon, then select its direction
with `east`, `north`, `south`, or `west`. The client walks into interaction
range when needed.

```text
pvp-halaa status
pvp-halaa repair south
pvp-halaa fly south
pvp-halaa land
pvp-halaa sabotage south
```

The `pvp_halaa_result` event reports the Opening cast and resulting roost
state after repair or sabotage. `fly` confirms the server's taxi spline
and reports the observed Fire Bomb count separately. `status` reports the
estimated position and remaining time during the flight. Use `land` while
in flight to wait for arrival at the reported landing point.

On the isolated realm, boarding returned `EQUIP_ERR_ITEM_NOT_FOUND`
(23). The character's bag and saved server inventory both showed
zero Fire Bombs (24538), so the bombing interaction remains pending.

## Zangarmarsh

In Zangarmarsh, `pvp-status` names the East and West Beacons, the Twin
Spire Graveyard and each faction's scout flag indicator. The real-time
capture bar belongs to the beacon nearest the current player. Its
percentage runs from 0 (Horde) to 100 (Alliance).

The scout indicator reports the realm's map state. To verify a flag
pickup, read `personal_standard`. The field reports a faction and spell
ID when the character's aura is active. It reports `not_active` when
the realm has supplied a full aura baseline and the flag is absent.
The graveyard owner changes when the realm accepts the flag capture.
Refresh is passive, and leaving the zone clears its objectives.

## Terokkar Forest

In Terokkar Forest, `pvp-status` names the five Spirit Towers, each
side's server-reported count, and the local capture bar. When the
realm locks the towers, `phase` becomes `locked` and `locked_by`
identifies the faction. `lock_remaining_minutes` shows the realm's
minute display. The client combines the separate timer fields before
publishing a change.

A realm that sends the default display without tower states reports
`awaiting_world_states`. Entering another zone clears Terokkar's
objectives. Refresh is passive.

## Silithus

In Silithus, `pvp-status` shows each faction's delivered Silithyst and
the realm's delivery goal. An inactive realm reports
`awaiting_world_states`. The live counters are also available as
`pvp_objective` events.

With PvP enabled, approach a Silithyst Geyser. Use
`nearby 10 kind=go entry=181598` to find its GUID, then use
`gameobject-use GUID` within interaction range. Read
`personal_silithyst.carrying` to confirm the pickup before travelling
to your faction's delivery point. Alliance delivers at
`-7142.04,1397.92,4.33` (trigger 4162), and Horde delivers at
`-7588.48,756.81,-16.42` (trigger 4168). Walk into the point with the
18414 client data configured. Check that `carrying` clears, the
faction's count increases, and `traces_of_silithyst` is active.
A personal field can be `null` until the character's aura list arrives.
