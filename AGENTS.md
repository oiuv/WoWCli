# WoWCli project guidelines

WoWCli is a command-line toolkit for AI development around World of Warcraft: Mists of Pandaria 5.4.8 (build 18414). Its scope includes a real game client and tools for extracting and analyzing client data. Agents can use these capabilities for AI gameplay evaluation, regression testing, and data collection for mobile client development. The initial client comes from [LoA-Pandaria-Playerbots](https://github.com/oiuv/LoA-Pandaria-Playerbots).

## Project layout

- Run `python -m wowcli` from the repository root for a persistent play session. Keep one process and its stdin open across gameplay commands. Use `--batch` for a finite in-game check or select an explicit handshake mode. `wowcli/__main__.py` is the package entry point.
- `wowcli/cli.py` currently hosts authentication, the world session, command dispatch, and gameplay actions that have yet to move into their own modules.
- `wowcli/session.py` provides persistent stdin commands. `wowcli/command_help.py` catalogs their usage and guide paths. Update it alongside new verbs and moved guides. `wowcli/client_data.py` reads extracted tables.
- `wowcli/packet.py` holds the shared bit writer, byte reader and packed GUID helpers. Import these from the packet module in new protocol code.
- `wowcli/characters.py` manages the roster and character selection. Create characters only at selection after confirmed logout. Keep playback completion ahead of the logout request when leaving a new character.
- `wowcli/gameplay/quests.py` handles discovery and quest queries. `wowcli/gameplay/combat_state.py` tracks observed resources, auras, and cooldowns. `wowcli/gameplay/rotation.py` defines the starter class rotations and their spell selection rules.
- `wowcli/gameplay/services.py` handles trainer and flight master interactions. `wowcli/gameplay/inventory.py` provides bag and equipment observations.
- `wowcli/gameplay/pets/` contains the built-in Battle Pet Journal and wild pet battle modules.
- `wowcli/plugins/` contains the opt-in extension API and bundled plugins. Keep personal plugins in `plugins_local/` at the repository root. Git tracks only its ignore rules, [quick start](plugins_local/README.md) and the shipped example. See the [plugin guide](docs/client/plugins.md).
- Use the [documentation index](docs/README.md) to find guides by topic. Keep only the index, [quests](docs/quest-discovery.md), [combat](docs/combat-state.md) and [travel](docs/travel.md) in the documentation root. Put new guides in the appropriate topic folder. Link them from the index and update relative links and command help when moving pages. Run `python -B -m unittest discover -s tests -p test_documentation.py` to check the index, links and heading anchors.
- `navpath/` contains the native Detour pathfinding tool, its Python wrapper, and the offline route validator.
- `third_party/recastnavigation/` contains the vendored Detour source and license. Keep ordinary client changes in this repository and preserve the dependency's license and notices.

## Development direction

- Keep [FEATURES.md](FEATURES.md) current. Add new in-scope work when discovered, mark active work in the pending section, move verified work to the matching topic under completed work, and record native client features deferred until after the core work. Track specific client and data-tool capabilities in the list. Move work blocked by the server to the waiting-for-server-fixes subsection under pending work. Keep a short note on the observed failure and name the handler or data involved when known.
- Use the same gameplay operations for people and AI scripts. Follow the [development priorities](FEATURES.md#开发优先级) when adding or triaging work. Prioritize the RP and PvE features ordinary players use to play, including the communication and group coordination those activities rely on.
- Keep existing PvP commands available. Defer further PvP features, the paid storefront, social calendar extensions, and guild administration and recruitment workflows with limited direct impact on ordinary RP and PvE play.
- Record server issues briefly in `FEATURES.md`. Wait for the operator to fix them before resuming that work or retesting. Preserve notes on deferred PvP issues under deferred work.
- Prefer machine-readable output for analysis and gameplay events. Identify the client build and data source where relevant. Preserve the distinction between the action requested, the client observation, and the server result.
- Define repeatable scenarios with a starting state, objective, and observable outcome. Use the [wild pet battle playtest](docs/pets/wild-pet-battle.md#live-check--2026-12-08) as the first end-to-end example, including a blue-quality capture verified after relogging.

## Client architecture and compatibility

- Treat the headless client as the AI-facing game client within the WoWCli toolkit. Organize connection, session, state, gameplay actions, and event output as modules with clear responsibilities.
- Keep core modules and basic gameplay built in. A player or an AI agent must be able to use built-in gameplay with zero plugins enabled.
- Develop enhancements as opt-in plugins that use the client's documented observations, actions, and events. Keep core gameplay independent of plugin installation and availability.
- WoWCli defines its own interfaces during the foundation phase. When a foundational CLI, configuration, or event contract changes, update its callers, tests, and documentation together. Preserve interfaces once the project has declared them stable. Give each new CLI option a single canonical spelling. Add an alias when both spellings are established in actual user workflows.
- Support increasingly capable AI planning, decision-making, and recovery through the same gameplay operations. Verify protocol changes against the 18414 server implementation.

## Client behavior and local data

- Keep game commands usable with an ordinary player account. The existing GM and SOAP commands are test helpers.
- Use `data/mmaps/` or set `MOP_NAV_DATA` to the parent directory of `mmaps/`. The client catalog uses `dbc/` under `WOWCLI_DATA`, `MOP_NAV_DATA`, or the local `data/` directory. Extract compatible data with the tools and client version described in [Prepare navigation data](README.md#prepare-navigation-data).
- Keep extracted assets, build output, credentials, and `wowcli.local.json` local.
- Use repository-relative paths or configurable locations in tracked files. Keep machine-specific paths in ignored local configuration or local test tooling. Link to the public server source at https://github.com/oiuv/LoA-Pandaria-Playerbots.

## Verification

Run the relevant commands from the project root. Keep client code and tests compatible with the documented Python 3.10 minimum. For navigation changes on Windows, build the native helper before running the validator.

```powershell
python -B -m unittest discover -s tests
python -B -m wowcli --help
.\navpath\build.cmd
python -B .\navpath\validate.py
```

When plugin support is introduced, verify the affected built-in gameplay with no plugins enabled and test the extension independently.

Report offline route results and any live-server checks separately. An offline path query validates route generation. Testing character movement requires a compatible realm and a test account.
