# Encounter Journal

Use the Encounter Journal to prepare for a dungeon or raid. It reads the
original 5.4.8 client tables from the [extracted data directory](../../README.md#prepare-navigation-data).

## Find a dungeon and its bosses

In a play session, run the command with no arguments to open the current
instance. Inside a dungeon or raid, it uses the difficulty the client can
infer from the active Finder entry, the current selection, or the map's
only supported difficulty. The result includes its `difficulty_source`.
In the open world it lists the journal.

```text
encounter-journal
encounter-journal instances name="Jade Serpent"
encounter-journal map 960
encounter-journal instance 313 difficulty=2
```

Use the returned `instance_id` or `encounter_id` for the next query. These
are the journal's record IDs. The separate `map_id` identifies the zone.

## Read mechanics and drops

```text
encounter-journal boss 672 difficulty=2 role=healer
encounter-journal loot 672 difficulty=2
```

Select a difficulty ID from the instance's `difficulties` list. Omit
`difficulty` to include all journal difficulties. A difficulty unavailable
for the chosen map or encounter returns `difficulty_unavailable`. Individual entries
include their exact difficulty IDs, with `null` for entries shared by all
difficulties. Boss sections preserve the client order, with a parent ID and
depth for nested mechanics. A role filter keeps untagged mechanics and the
parents of relevant sections. Loot includes item IDs and localized names
when present in the extracted item table. Native spell value references such
as `$115167s1` are preserved for effects whose displayed values depend on the
difficulty.

Each result carries `source=client_dbc`. For current server progress use
[instance-progress](dungeon-finder.md#boss-frames-and-completion).
For a description of the build-specific table layouts see the
[WoWDBDefs Journal definitions](https://github.com/wowdev/WoWDBDefs/tree/master/definitions).

## Browse offline

```powershell
python -m wowcli data encounter-journal instances "name=Jade Serpent"
python -m wowcli data encounter-journal boss 672 difficulty=2 role=healer
python -m wowcli data encounter-journal --locale zhCN loot 672 difficulty=2
```

## Live check

An ordinary character walked into Temple of the Jade Serpent on a local
5.4.8 realm. The session detected Normal difficulty and listed all four
bosses. Wise Mari's journal showed his phases and three Normal drops versus
five Heroic drops. The Heroic Immerseus healer view included Contaminated
Puddle, and requests for Flexible difficulty in the dungeon returned
`difficulty_unavailable`.
