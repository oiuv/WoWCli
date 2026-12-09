# Scenario progress

Run `scenario-state` after entering a scenario. The result includes the map,
scenario ID, current zero-based stage, objectives, and progress observed in
earlier stages. The client reads objective names and required counts from
the extracted build 18414 data. An objective quantity of `null` means the
realm has yet to send credit for that objective.

```text
lfg-join 511 roles=dps
lfg-status
lfg-accept auto
scenario-state
```

- `scenario_update` reports the latest stage from the realm.
- `scenario_progress` reports a server objective update and its stage when known.
  The `progress` list in each stage preserves the raw objective ID and count.
- `scenario_completion` carries the Dungeon Finder settlement for the active
  scenario, including the actual dungeon entry and any reported rewards.

The status is `waiting` before the realm starts the first stage, `active` during
the run, and `completed` after the matching Dungeon Finder settlement arrives.
Outside the instance, `scenario-state` reports `unobserved` and retains the last
confirmed settlement for the current character session.

The client data lookups use `Scenario.dbc`, `ScenarioStep.dbc`, and
`CriteriaTree.dbc` for names and objectives, and `LfgDungeons.dbc` to match
the settlement to the current map.

### Optional objectives and map markers

The `bonus_steps` list identifies optional steps from `ScenarioStep.dbc`.
Each step has its own criteria and progress. An optional objective's update
uses `bonus_step_id` in `scenario_progress`. A `null` quantity means the client
has yet to receive matching credit. Regular stage changes and Dungeon Finder
settlement preserve that distinction.

Run `scenario-pois` to request markers for the current stage and optional
objectives. Run `scenario-pois all` to include other stages. The
`scenario_pois` event groups markers by criteria tree and names the associated
stages or optional steps. Each marker includes the map, world map area, floor,
and ordered X/Y points supplied by the realm. A confirmed response can be empty
when the realm has no markers for the requested trees. After leaving the
instance, the command reports `unobserved` until it sees a scenario again.

Each returned group identifies its `source`. The client prefers markers from
the `realm`. It uses `local_world_data` for trees that receive no markers from
the realm, when an exported local bundle is present.

Export a bundle from an offline 18414 `world.sql` or a ZIP containing it.

```powershell
python -m wowcli data scenario-pois "C:\path\world-database.zip" --output data/scenario-pois.json
```

Keep `scenario-pois.json` beside the `dbc/` directory in the WoWCli data
root. If you override that root with `WOWCLI_DATA`, use the same directory for
the bundle. The export reads the dump and writes only marker metadata.

## Live check

Three ordinary level 90 characters queued for Arena of Annihilation on an
isolated 5.4.8 realm. The test lowered the entry item-level requirement and
boss health and damage to shorten the run. One character rang the gong and
defeated the boss in all five rounds through normal game commands. Each round
reported its own gong and boss credit. All three characters received the
server settlement and showed `completed`.

Three ordinary characters queued for A Brewing Storm on an isolated 5.4.8
realm. They saw the timed objective and current-stage markers alongside an
optional marker added to the test bundle. The all-stages query included the
later-stage markers. Leaving cleared the scenario state, and returning
restored the current query.

This core returned an empty marker reply even with the rows present in its
world database. It defines the loader but does not call it. For this check,
the client displayed the exported world markers with their local source
label. A Brewing Storm's script sends main-stage credit and currently lacks
the timed objective's completion update.
