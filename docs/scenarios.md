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
the settlement to the current map. This command covers regular scenario stages.
Optional objectives and map markers remain in the project feature list.

## Live check

Three ordinary level 90 characters queued for Arena of Annihilation on an
isolated 5.4.8 realm. The test lowered the entry item-level requirement and
boss health and damage to shorten the run. One character rang the gong and
defeated the boss in all five rounds through normal game commands. Each round
reported its own gong and boss credit. All three characters received the
server settlement and showed `completed`.
