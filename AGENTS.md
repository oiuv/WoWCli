# WoWCli project guidelines

WoWCli is a command-line toolkit for AI development around World of Warcraft: Mists of Pandaria 5.4.8 (build 18414). Its scope includes a real game client, client data extraction and analysis, AI evaluation, gameplay QA, and data collection for mobile client development. The initial client comes from [LoA-Pandaria-Playerbots](https://github.com/oiuv/LoA-Pandaria-Playerbots).

## Project layout

- `headless.py` contains authentication, the world session, command dispatch, and gameplay actions.
- `navpath/` contains the native Detour pathfinding tool, its Python wrapper, and the offline route validator.
- `third_party/recastnavigation/` contains the vendored Detour source and license. Keep ordinary client changes in this repository and preserve the dependency's license and notices.

## Development direction

- Use the same gameplay operations for people and AI scripts. Follow the [project scope and priorities](README.md#project-scope) when extending the toolkit.
- Prefer machine-readable output for analysis and gameplay events. Identify the client build and data source where relevant. Preserve the distinction between the action requested, the client observation, and the server result.
- Define repeatable scenarios with a starting state, objective, and observable outcome. Use the [wild pet battle playtest](docs/wild-pet-battle.md#live-check--2026-12-08) as the first end-to-end example, including a blue-quality capture verified after relogging.

## Client architecture and compatibility

- Treat the headless client as the AI-facing game client within the WoWCli toolkit. Organize connection, session, state, gameplay actions, and event output as modules with clear responsibilities.
- Keep core modules and basic gameplay built in. A player or an AI agent must be able to use built-in gameplay with zero plugins enabled.
- Develop enhancements as opt-in plugins that use the client's documented observations, actions, and events. Keep core gameplay independent of plugin installation and availability.
- Keep existing CLI flags, `--step` and `--script` behavior, configuration keys and defaults, and documented output compatible. Extend public interfaces additively and preserve them when refactoring.
- Support increasingly capable AI planning, decision-making, and recovery through the same gameplay operations. Verify protocol changes against the 18414 server implementation.

## Client behavior and local data

- Keep game commands usable with an ordinary player account. The existing GM and SOAP commands are test helpers.
- Use `data/mmaps/` or set `MOP_NAV_DATA` to the parent directory of `mmaps/`. Extract compatible data with the tools and client version described in [Prepare navigation data](README.md#prepare-navigation-data).
- Keep extracted assets, build output, credentials, and `headless.local.json` local.

## Verification

Run the relevant commands from the project root. For navigation changes on Windows, build the native helper before running the validator.

```powershell
python -B .\headless.py --help
.\navpath\build.cmd
python -B .\navpath\validate.py
```

When plugin support is introduced, verify the affected built-in gameplay with no plugins enabled and test the extension independently.

Report offline route results and any live-server checks separately. An offline path query validates route generation. Testing character movement requires a compatible realm and a test account.
