# Reputation

Run these commands in an active play session.

```text
reputation
reputation Stormwind
reputation 72
reputation index=19
reputation all=1
```

The default view shows visible factions. Search by part of a faction name or
by its faction ID to view a specific entry. Use `index=N` to query a slot in
the realm's reputation list. Use `all=1` to include hidden factions.

The realm sends `standing_offset`. WoWCli adds `base_standing` from
`Faction.dbc` for the character's race and class to calculate `standing`.
`rank_progress` reports how many points the character has earned in the
current rank and how many points that rank spans. The flags show the
realm's visible, at-war, inactive, and bonus reputation states.

The realm's slot, flags, and offset remain available with `index=N` when
the local faction data is unavailable. Names, faction IDs, and absolute
standings require the client data.

`reputation_changed` reports live standing updates. Each row includes
`change`, the difference from the last observed offset for that faction.
A visibility update is reported separately as `reputation_visibility`.

## Live check

A human character on the 5.4.8 test realm started with 6,475 Stormwind
reputation. After turning in *Harlan Needs a Resupply* (333),
`reputation_changed` reported +247 and the next query showed 6,722.
A fresh login showed the same 6,722 and Friendly rank. Querying Orgrimmar by
ID also showed the hidden opposing faction at -42,000 and Hated.
