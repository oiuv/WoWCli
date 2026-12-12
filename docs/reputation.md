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

## Watch a faction

```text
reputation Stormwind
reputation-watch 72
reputation-watch
reputation-watch index=19
reputation-watch off
```

Use `reputation-watch` alone to read the current selection, or supply
a visible faction's ID, an unambiguous name, or its list index.
The client sends the list index and checks the character's watched
faction field. `reputation_watch` reports `changed`, `cleared` or
`unchanged`. If the result is `unconfirmed`, check the selection again
before retrying. A null index means no faction is selected.

On an isolated build 18414 realm, an Alliance character selected
Stormwind (ID 72, index 19). A hidden faction and an ambiguous search
left the choice intact. The index survived a relog. Switching to
Ironforge and clearing the selection left it empty on the next login.

## Change faction flags

```text
reputation-flag Booty Bay war on
reputation-flag 72 inactive on
reputation 21
reputation-flag 21 war off
reputation-flag Stormwind inactive off
```

Select one visible faction by name, ID or `index=N`. Use `war` for
hostility and `inactive` for the reputation list. The command blocks
a declaration of war on a faction with forced peace.

The realm sends the full flags at login. `reputation_flag` reports
`requested` after sending a change and `pending` on an identical retry.
Until the next login, `reputation` keeps the last observed `at_war`
and `inactive` values and lists requests in `pending_flags`.
Sign in again and check the faction to verify persistence.

On an isolated realm, the operator made Booty Bay visible. A player
enabled war with Booty Bay and marked Stormwind inactive. Both flags
were set after relogging. The character cleared both flags and verified
the original state on the next login. War with Stormwind returned
`peace_forced`.

To choose a faction for the first eligible random heroic reward, use
[`lfg-bonus`](dungeon-finder.md#choose-a-bonus-reputation-faction). That
selection is independent of the faction tracked by `reputation-watch`.

## Live check

A human character on the 5.4.8 test realm started with 6,475 Stormwind
reputation. After turning in *Harlan Needs a Resupply* (333),
`reputation_changed` reported +247 and the next query showed 6,722.
A fresh login showed the same 6,722 and Friendly rank. Querying Orgrimmar by
ID also showed the hidden opposing faction at -42,000 and Hated.
