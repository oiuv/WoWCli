# WoWCli

WoWCli is a command-line toolkit for AI development around World of Warcraft: Mists of Pandaria
5.4.8 (build 18414). The toolkit includes a playable game client and tools for working with
client data. AI agents can use the game client and its structured output to repeat gameplay
and evaluate their performance, check for gameplay regressions, and collect data for mobile
client development.

The built-in game client uses Python 3 and connects directly over TCP. It performs SRP6
account authentication, the world-server handshake, character selection, and entry into the world.
It can run scripted gameplay actions such as quests, grouping, LFG, and duels. Navigation uses
the included `navpath` tool and separately extracted `mmaps`. Login, entry into the world,
and clean logout have been verified on a live realm. Route generation has been validated offline.

[Documentation by topic](docs/README.md) · [Feature list](FEATURES.md)

## Project scope

| Area | Current capability and direction |
| --- | --- |
| Game client | Log in as a player and run game commands. Expand the commands people and AI agents can use for movement, interaction, combat, and other gameplay. |
| Client data | Inspect extracted spell, item, battle pet, and flight node tables offline. The map extraction workflow reuses the server's extractors. |

Prioritize the features ordinary players use for roleplay (RP) and PvE. This
includes character expression, NPC dialogue, quests, exploration, combat,
dungeons, raids, wild pet battles, and the communication and group coordination
that support those activities. Existing PvP commands remain available. Further
PvP development, the paid storefront, social calendar extensions, and guild
administration and recruitment workflows are deferred. See the
[development priorities](FEATURES.md#开发优先级).

Ordinary in-game trade includes NPC merchants, player auctions, and the Black Market Auction House.

## AI-first headless client

The headless client is WoWCli's game client for AI agents. Its design follows the relationship
between the desktop WoW client and its addons. The built-in client can play on its own, and
optional plugins make gameplay more convenient or support more capable autonomous agents.

| Layer | Design |
| --- | --- |
| Core modules | Build in the game connection, character session, world state, gameplay commands, and structured events. Keep these responsibilities modular so they can evolve independently. |
| Basic gameplay | Build in ordinary movement, NPC and object interaction, combat, and quest actions. A session with no plugins can use all built-in gameplay. |
| Optional plugins | Extend the client through shared observations and gameplay actions. Enable extensions explicitly with `--plugin`. [Plugin guide](docs/client/plugins.md) · [个人插件入门](plugins_local/README.md) |

WoWCli is an independent project in its foundation phase. Establish the CLI, configuration, and
event contracts as the package takes shape. Update callers, tests, and documentation together
when a foundation interface changes. Preserve public contracts once they are declared stable.

Develop toward agents that can observe the game, make multi-step plans, act, check outcomes, and
recover when a plan fails. A shared set of gameplay actions and structured events gives more
capable strategies room to improve while the basic client remains usable on its own.

## Development priorities

1. **Standardize structured events.** Use the same gameplay operations for human-driven commands
   and AI scripts. Record the action, target, client observation, server response, and result so
   downstream tools can trace what happened.
2. **Verify gameplay with repeatable scenarios.** Specify the starting state, objective, and
   pass condition. Record the evidence needed to reproduce a failure. The wild pet battle
   playtest covers starting a battle, casting, trapping a blue-quality pet, and finding the
   capture in the journal after logging back in. [Protocol and live check](docs/pets/wild-pet-battle.md)

## Quick start

The game client was originally ported from
[LoA-Pandaria-Playerbots at 847d6744](https://github.com/oiuv/LoA-Pandaria-Playerbots/tree/847d6744e6f82735d73d8bef3f25cb7bde581e3e/contrib/headless-client).
The bundled Detour sources and their license are in `third_party/recastnavigation/`.

Run `python -m wowcli --help` from the repository root for startup options.
To explore game commands before setting up a connection, try
[`python -m wowcli help`](#browse-commands-offline).

For automatic navigation, [prepare the map data](#prepare-navigation-data) first.
The same extraction workflow produces the `dbc/` folder used by [static client data lookups](#static-client-data).

## Prepare navigation data

WoWCli pathfinding reads the `mmaps/` generated from a World of Warcraft 5.4.8 client
(build 18414). Use the server revision that matches the realm you plan to connect to.

1. Download or reconstruct a complete 5.4.8 (18414) client using
   [WoWClientRebuilder](https://github.com/oiuv/WoWClientRebuilder). Locate the client root
   containing the original `Data/` directory and its game archives.
2. Build the four extraction tools from
   [LoA-Pandaria-Playerbots](https://github.com/oiuv/LoA-Pandaria-Playerbots).
   After setting up that project's Windows build dependencies, run the following in PowerShell.

```powershell
git clone --branch oiuvbot https://github.com/oiuv/LoA-Pandaria-Playerbots.git
Set-Location .\LoA-Pandaria-Playerbots
cmake -S . -B build-extractors -G "Visual Studio 17 2022" -A x64 -DTOOLS=ON
cmake --build build-extractors --config RelWithDebInfo --target mapextractor vmap4extractor vmap4assembler mmaps_generator
$extractors = (Resolve-Path .\build-extractors\bin\RelWithDebInfo).Path
```

Use a fresh client directory or fresh extraction output folders for the following commands.
Run them in order from the **client root**, keeping `$extractors` set in the same PowerShell session. Continue after each tool completes successfully.

```powershell
$clientRoot = (Resolve-Path -LiteralPath (Read-Host 'Path to the WoW 5.4.8 client directory')).Path
Set-Location -LiteralPath $clientRoot
& (Join-Path $extractors 'mapextractor.exe')
& (Join-Path $extractors 'vmap4extractor.exe')
New-Item -ItemType Directory -Force -Path .\vmaps, .\mmaps | Out-Null
& (Join-Path $extractors 'vmap4assembler.exe') Buildings vmaps
& (Join-Path $extractors 'mmaps_generator.exe')
```

`mapextractor` extracts `maps/`, `dbc/`, and `cameras/`. `vmap4extractor` writes
`Buildings/`, which `vmap4assembler` converts into `vmaps/`. `mmaps_generator` uses
`maps/` and `vmaps/` to generate `mmaps/`. Generating a full set can take several hours.

For WoWCli, copy the generated `mmaps/` into the project's `data/` directory. The result
should contain files such as `data/mmaps/0000.mmap` and `data/mmaps/0000_*.mmtile`.
To keep the generated files in place instead, set the environment variable to the **parent**
directory of `mmaps/`. The original client `Data/` directory supplies the game archives for
the extraction tools. `MOP_NAV_DATA` points to wherever the generated `mmaps/` actually resides.

```powershell
$env:MOP_NAV_DATA = $clientRoot
```

Return to the WoWCli project root, then build and validate navigation.

```powershell
.\navpath\build.cmd
python .\navpath\validate.py
```

See the [navigation guide](navpath/README.md) for build options and direct path queries.

## Static client data

Use the extracted `dbc/` directory for offline lookups. Set `WOWCLI_DATA` to its parent,
pass `--data PATH`, or use the project's `data/` directory. `--locale` prefers a locale
subdirectory when present.

```powershell
python -m wowcli data lookup spell 6603
python -m wowcli data lookup item 6948
python -m wowcli data lookup item-set 189
python -m wowcli data lookup item-limit 44
python -m wowcli data lookup pet 378
python -m wowcli data lookup taxi-node 582
python -m wowcli data lookup currency 81
python -m wowcli data lookup faction 942
python -m wowcli data lookup battleground 2
python -m wowcli data lookup item-extended-cost 3934
```

Results are JSON with the record ID and source table. Pet records include their creature
entry. Use `creature-info ENTRY` in a live session to resolve the localized creature name.

## Requirements

- Python 3.10 or newer. Check the interpreter with `python --version`. On Windows, `py -0p` lists the installed interpreters.
- A running 5.4.8 authserver and worldserver such as [LoA-Pandaria-Playerbots](https://github.com/oiuv/LoA-Pandaria-Playerbots).
- A game account with at least one character (or use `--cmd create` to make one).
- For the GM verbs (see below): SOAP enabled in `worldserver.conf` (`SOAP.Enabled = 1`,
  `SOAP.IP`, `SOAP.Port`) and an account with GM level 3 (administrator) for SOAP.

## Pointing it at a server

Every connection setting can be given on the command line or through an environment variable.
There is no built-in account or password.

| Option | Environment variable | Default |
|---|---|---|
| `--host` | `MOP_HOST` | `127.0.0.1` |
| `--auth-port` | `MOP_AUTH_PORT` | `3724` |
| `--world-port` | `MOP_WORLD_PORT` | `8085` |
| `--realm` | | `1` |
| `--account` | `MOP_ACCOUNT` | none (required) |
| `--password` | `MOP_PASSWORD` | none (required) |
| `--char` | `MOP_CHAR_GUID` | `auto` (first listed character). [Other selectors](docs/client/characters.md#choose-a-login-character) |
| `--soap-host` | `MOP_SOAP_HOST` | `127.0.0.1` |
| `--soap-port` | `MOP_SOAP_PORT` | `7878` |
| `--soap-user` | `MOP_SOAP_USER` | none (needed only for SOAP verbs) |
| `--soap-pass` | `MOP_SOAP_PASSWORD` | none (needed only for SOAP verbs) |
| `--server-log` | `MOP_SERVER_LOG` | `Server.log` (read by `wait-for-server-pos`) |

Precedence is: command line, then environment variable, then an optional local JSON file, then
the default above. The JSON file is `wowcli.local.json` in the repository root, or the path in
`WOWCLI_CONFIG`. It holds the same keys in lower case (`account`, `password`, `host`,
`auth_port`, `world_port`, `soap_host`, `soap_port`, `soap_user`, `soap_pass`, `server_log`).
It is ignored by git; keep credentials out of version control.

## Usage

```
# log in once and keep sending commands to this process
python -m wowcli --char NAME

# run one in-game command, then log out
python -m wowcli --batch --char NAME --step "state"

# check the auth handshake only
python -m wowcli --cmd test

# check the auth and world handshakes without entering as a character
python -m wowcli --cmd login

# list the classes for a neutral Pandaren
python -m wowcli --cmd character-options --create-race 24

# preview a name without creating a character
python -m wowcli --cmd character-name --create-race 24 --create-gender 1

# create a character from the character-select screen
python -m wowcli --cmd create --create-name Testone --create-race 2 --create-class 1

# run startup steps, then keep reading commands from stdin
python -m wowcli --step "state" --step "quest-journal"

# run a finite test script and optionally wait before logging out
python -m wowcli --batch --script steps.txt --hold 10
```

`--cmd play` is the default. It enters the world and reads commands from stdin
until you send `exit` or close the input stream. `--interactive` is an optional
spelling of the same mode. Use `--batch` to log out after the startup commands
and any explicit `--hold` time. `--batch` and `--interactive` apply only to play
mode. When both `--script` and `--step` are supplied, the script runs first.
Startup commands keep the default play session online once they finish.

Other modes include `test` (auth only), `login` (auth and world handshake), [`characters`, `character-options`, `character-name` or `create`](docs/client/characters.md)
(list the roster, check race and class choices, preview a name or create a character), [`rename`](docs/client/characters.md#complete-a-required-rename)
(complete a rename required by the realm), or `botchecks` (record bot interactions with
`--duel-guid` and `--events-out`). `--trace` logs every packet,
`--invite NAME` invites a character before anything else, `--bf-accept` accepts Wintergrasp and
Tol Barad battlefield invites, `--max-session N` caps a scripted session at N seconds, and
`--log-movement all|units|names` logs every movement packet received for other units as
`MOVEPKT` lines (`--log-movement-out FILE` writes them to a file).

Output is line based and meant to be grepped: `LOGIN-OK`, `LOGIN-MS`, `step: ...`, one line per
observed event, and a JSON summary of battleground world states at the end of a battleground
session. Exit code 0 means the session ran to the end; non-zero means a login failure, a failed
gate (`wait-for-server-pos`) or a session timeout.

## Browse commands offline

Run these commands from the repository root. They read the built-in
catalog without opening a session, loading plugins or reading game data.

```powershell
python -m wowcli help
python -m wowcli help battle pets
python -m wowcli help docs Dalaran well
python -m wowcli help docs 5273 --json
python -m wowcli help docs cast page=2
python -m wowcli help jump
python -m wowcli help '@target'
python -m wowcli help gear set --json
python -m wowcli help --all --json
```

With no query you get the topic list. Use `--all` for every built-in
signature. A filtered query includes paths to the relevant guides.
Quote unit references such as `'@target'` in PowerShell.
Use `--json` for the same object as the corresponding in-session
`command_help` event. Exit codes are 0 for a match, 1 for no matches
and 2 for invalid arguments. For enabled plugin commands, use
`help plugin` inside the game session.

### Find a guide section

Use `python -m wowcli help docs` for the local [guide index](docs/README.md)
or add a name, command, or ID. During a session use `help docs` with
the same words. For example, `help docs jump forward` finds the jump
examples. `help docs Dalaran well` points to the well in the travel guide.

The search uses the Markdown files in this checkout. It matches a phrase
on a single line, ignoring case. Exact titles and title phrases come first.
With two or more words made of letters, it also finds headings containing
all those words in any order. For example, `help docs stance stealth show=1`
opens “Check stance and stealth”. Body text, commands with punctuation
and numeric IDs still use phrase matching. Command examples come before
other body text. `sections` includes up to ten hits with a repository-relative
`guide`, `anchor`, heading `line` and an `excerpt` for body matches.
Use `help docs cast page=2` for the second page of a broad search.
The default is page 1. For scripts, read `page`, `page_size`,
`total_pages` and `total_sections`. Repeat the same search with
`page=N` using the number in `next_page` until it is null. A page
past the end has no sections and keeps the totals. The category list
from `help docs` is always shown in full.

To read a section in place, append `show=N` with the result number
on the current page. For example, try these two commands.

```text
help docs Dalaran well
help docs Dalaran well show=1
```

The second command prints the directions and the complete command
example. Use `help docs show=1` to read the first category of the index
or `help docs cast page=2 show=3` for the third hit on page two.
In JSON the chosen entry is the only item in `sections`. Its `markdown`
runs from the original heading up to the next heading. Each query works
independently, so scripts can request a section in one step.

## Interactive gameplay

Start `python -m wowcli` using the normal account settings.
Use `--char NAME` for a specific character. `--char first-ready` skips characters
that require attention. Enter one command per line.
Start with `help topics` for a short list of categories or `help` for the full catalog.

| In-session query | Result |
| --- | --- |
| `help battle pets` | List the commands in one category. |
| `help gear-set` | Find related commands by keyword. |
| `help docs jump` | Locate guide sections with examples and line numbers. |
| `help repair-item` | Show both signatures for this exact command. |
| `help plugin` | Find commands exposed by enabled plugins. |

The `command_help` event groups matching usages under `commands`. A filtered
query includes `guides` with repository-relative paths. A miss returns an
empty command map and `suggestions` for close spellings. `help topics`
returns the number of usages in each category under `topics`.

Launch WoWCli once for the play session. An agent can keep that process and
its stdin pipe open, send JSON requests one at a time, and read the results
before sending the next action.

```text
{"id":"player","command":"state"}
{"id":"nearby","command":"nearby 60 kind=unit"}
{"id":"quests","command":"quest-nearby 100"}
{"id":"bags","command":"inventory-state"}
{"id":"combat","command":"combat-state"}
{"id":"pause","command":"wait 1"}
{"id":"quit","command":"exit"}
```

`state` includes the character's current experience, the next-level threshold,
the live balance in copper, `orientation` in radians, `rooted` and `in_combat`.
Read `walk_speed_yards_per_second`, `run_speed_yards_per_second`,
`runback_speed_yards_per_second` and `swim_speed_yards_per_second` before moving.
Check `rooted` before treating an unchanged position as a navigation failure.

Use UTF-8 when piping commands or reading redirected output. For example,
pass `encoding="utf-8"` to Python's `subprocess.Popen`. An explicit
`PYTHONIOENCODING` takes precedence. The first input line, a `--script`
file and `wowcli.local.json` can start with a UTF-8 byte order mark.
With the default pipe settings, a malformed line returns a
`command_result` error and the session reads the next line. A [gameplay stop](docs/client/session-recovery.md#gameplay-stops)
includes the reason, verb, map, position and any related quest ID.

Watch for `EVT ... session_ready` before sending the first command. The client echoes each
request ID in `command_result`. A `dispatched` result means the client processed the command.
Use [expect-event](docs/client/waiting.md#require-a-commands-result) when the next step
depends on a particular gameplay result.
Use `nearby` to find visible objects, sorted by distance. It reports the total number
of matches and returns up to 20 by default. Use [`nearby 30 kind=player`](docs/travel/locations.md#identify-nearby-players)
to look up character names. Use `face-target GUID` before a cast that requires facing.
[Unit references](docs/gameplay/casting.md#use-a-unit-reference) such as `@target` and `@targettarget`
work across commands. Use `help @target` to list them. During Eagle Eye, Far Sight or Mind Vision, use [`nearby 30 from=focus`](docs/travel/locations.md#scout-with-a-spell)
to scout around the focus. Read gameplay events for quest completion, rewards, and cast failures. Game observations
are emitted as `EVT ... EVENT data={...}`. Send `exit` or close stdin to log out.
Check [`session_logout`](docs/client/session-recovery.md#exit-and-relog) for confirmation.
An interactive exit returns code 1 if the realm refuses logout or confirmation never arrives.

Run `python -m wowcli --cmd characters` to list the account's characters
without entering the world. Inside the interactive client, run
`characters` to view the latest roster sent by the realm and see which
character is active. Use [`characters refresh` or `create NAME RACE CLASS [GENDER]`](docs/client/characters.md#create-during-a-session)
to fetch a new roster or add a character. Both log out to selection and reenter the previous character.
Run `character-switch NAME_OR_GUID` to log out and enter
another character on the same account while keeping the interactive session
open. The command waits for the realm's logout confirmation and refreshes
the roster before selecting the next character. Check `character_switch_result`
for the outcome. `character_left` marks the end of the previous character's
state in the event stream.

To recover an interactive connection, start with `--reconnect 3` to allow up to
three login attempts per outage. After `session_reconnected`, enter `resume`
and query the realm for the state of any uncertain operation. See
[interactive recovery](docs/client/session-recovery.md) for automation and event details.

Record structured gameplay events during a test run with
`python -m wowcli --event-log playtest.jsonl`.
The file contains one JSON event per line, with elapsed milliseconds and typed
fields. Choose a new filename for each run. Console output is still available.

[Quest discovery and navigation](docs/quest-discovery.md) · [Combat observations](docs/combat-state.md) · [Reputation](docs/gameplay/reputation.md) · [NPC services](docs/gameplay/npc-services.md) · [Auction house](docs/economy/auction-house.md) · [Mail](docs/economy/mail.md) · [Bags](docs/items/bags.md) · [Personal bank](docs/items/bank.md) · [Equipment](docs/items/equipment.md) · [Professions](docs/professions/README.md) · [Fishing](docs/professions/fishing.md) · [Talents](docs/gameplay/talents.md) · [Battle pets](docs/pets/wild-pet-battle.md)

## Step verbs

A step is one line: a verb followed by its arguments. `npc` in an argument means the guid cached
by the last `npcguid` verb. The exact argument forms are documented in comments next to each
verb in `wowcli/cli.py`.

| Area | Verbs |
|---|---|
| Waiting and control | [`wait-for group members=N \| map=ID \| evt=KIND [timeout=S] [required=1]`](docs/client/waiting.md), `wait-for-server-pos NAME x,y,z [tol=] [timeout=]`, `wait-file PATH [timeout=S]`, `soap COMMAND...` |
| Targeting and group | `select`, `target NAME_OR_GUID\|self\|clear`, [`target-state [NAME_OR_GUID]`, `assist [NAME_OR_GUID]`](docs/gameplay/group-combat.md#assist-a-teammate), [`focus [NAME_OR_GUID\|@target\|clear]`](docs/gameplay/group-combat.md#keep-a-focus), `group-state [refresh]`, `group-member NAME_OR_GUID`, [`group-combat [injured] [range=YARDS] [harmful] [dispel=TYPE]`](docs/gameplay/group-combat.md#check-the-group-in-combat), [`follow-member NAME_OR_GUID [range=YARDS] [seconds=N]`](docs/gameplay/group-combat.md#follow-a-teammate), `group-role tank\|healer\|dps\|none`, `invite NAME`, `accept [INVITER]`, `decline [INVITER]`, `leave` / `disband`, `uninvite`, `leader NAME_OR_GUID`, `loot-method`, [`dungeon-difficulty status`, `difficulty normal\|heroic\|challenge`](docs/instances/lockouts.md#dungeon-difficulty), `raid-difficulty [10-normal\|25-normal\|10-heroic\|25-heroic]`, `raid`, `raid group`, [`raid-marker`](docs/gameplay/group.md#place-a-ground-marker), `raid-assistant NAME_OR_GUID\|@all on\|off`, `raid-subgroup NAME_OR_GUID 1..8`, [`icon list`, `icon ICON NAME_OR_GUID`, `icon clear ICON`](docs/gameplay/group.md#refresh-the-roster-and-mark-targets), [`minimap-ping [here\|X,Y\|wait=SECONDS]`](docs/gameplay/group.md#read-or-send-a-minimap-ping), `random-roll [MAX \| MIN MAX]`, `role-poll`, `ready-check`, `ready [yes\|no]`. [Group guide](docs/gameplay/group.md) |
| Challenge mode | `difficulty challenge`, `challenge-status`, `challenge-records [MAP_ID]`, `challenge-leaders MAP_ID`, `challenge-rewards [MAP_ID]`, `challenge-reset confirm=1`. [Challenge mode guide](docs/instances/challenge-mode.md) |
| Ground travel | `travel-route MAP_ID [X,Y,Z]`, `travel-to MAP_ID [X,Y,Z] [timeout=SECONDS]`. Use `671 checkpoint` in the Bastion of Twilight, `409 window` at the [Molten Core window](docs/instances/raid-travel.md#molten-core-window), or `631 throne` for [the Frozen Throne](docs/instances/raid-travel.md#the-frozen-throne). [Travel guide](docs/travel.md) |
| Scheduled transport arrivals | `transports [ENTRY]`. [Transport data](docs/travel.md#scheduled-transport-data) |
| Scheduled transport ride | `transport-take ENTRY MAP_ID\|dock=NODE\|quest=ID\|npc=ENTRY\|board\|depart [timeout=SECONDS]`. [Transport commands](docs/travel.md#taking-a-scheduled-transport), [shipboard quests](docs/travel/transport-quests.md#visiting-captain-ellis-on-the-sister-mercy) and [airship decks](docs/travel/transport-quests.md#entering-the-admirals-cabin) |
| Scripted quest ride | `quest-ride QUEST_ID [timeout=SECONDS]`. [Gilneas](docs/travel.md#gilneas-gunship), [Deepholm](docs/travel.md#the-maelstrom-to-deepholm) and [Isle of Thunder](docs/travel.md#the-isle-of-thunder) |
| Saved instances | `instance-lockouts [MAP_ID]`, [`instance-exit-warning`](docs/instances/lockouts.md#check-an-instance-exit-warning), `instance-lock-warning`, `instance-lock-response`, [`instance-reset-time`](docs/instances/lockouts.md#check-the-scheduled-reset), `instance-reset confirm=1`. [Instance lockouts](docs/instances/lockouts.md#instance-lockouts) |
| Chat | `say`, `party`, `raid-chat`, `whisper NAME TEXT` |
| Guild | `guild-info`, `guild-roster [online] [officer]`, `guild-permissions`, `guild-invite`, `guild-accept`, `guild-decline`, `guild-rank`, `guild-note`, `guild-kick`, `guild-leave`, `guild-lead`. [Guild guide](docs/social/contacts.md#guild) |
| Guild charters | `guild-charter-buy`, `guild-charter-offer`, `guild-charter-sign`, `guild-charter-turn-in`. [Guild charter guide](docs/social/guild-charter.md) |
| Guild administration | `guild-ranks`, `guild-rank-add`, `guild-rank-edit`, `guild-rank-move`, `guild-rank-delete`, `guild-disband`. [Guild administration guide](docs/social/guild-administration.md) |
| In-game calendar | `calendar-list`, `calendar-create`, `calendar-invite`, `calendar-rsvp`, `calendar-signup`. [Calendar guide](docs/social/calendar.md) |
| Guild Finder | `guild-find`, `guild-recruit-post`, `guild-recruits`. [Guild Finder guide](docs/social/guild-finder.md) |
| Bag space | [`bag-space ITEM_ENTRY [count=N]`](docs/items/bags.md#check-space-for-one-item) estimates how many more copies fit in stacks and compatible bags, subject to possession limits. |
| Personal bank | `bank-list`, `bank-buy-slot`, `bank-deposit`, `bank-withdraw`, [`bank-move`](docs/items/bank.md#move-to-a-specific-slot). [Personal bank and bag slots](docs/items/bank.md) |
| Guild bank | `guild-bank`, item and money transfers, tab purchases and voucher redemption, tab notes and logs. [Guild bank guide](docs/social/guild-bank.md) |
| Chat channels | `channels`, `join-channel NAME [ID]`, `leave-channel NAME`, `channel-members NAME`, `channel-say NAME TEXT`, `channel-history [NAME]`. [Channel guide](docs/social/contacts.md#chat-channels) |
| Online players | `who [NAME] [min=N] [max=N] [zone=ID[,ID]] [class=ID[,ID]] [race=ID[,ID]] [guild="NAME"] [text="TERM"]`. [Player search](docs/social/contacts.md#find-online-players) |
| Roleplay speech | [`me TEXT`, `yell TEXT`](docs/social/contacts.md#roleplay-speech) |
| Text emotes | `emotes [NAME_OR_ID]`, `emote NAME_OR_ID [TARGET_GUID\|self]`. [Text emotes](docs/social/contacts.md#text-emotes) |
| Player whispers | `whisper NAME TEXT`, `reply TEXT`, `whispers [NAME_OR_GUID]`. [Private messages](docs/social/contacts.md#player-whispers) |
| Inspect | `inspect PLAYER_NAME_OR_GUID`. [Player inspection](docs/social/contacts.md#inspect-a-nearby-player) |
| Contacts | `contacts`, `friend-add NAME`, `friend-remove NAME_OR_GUID`, `ignore-add NAME`, `ignore-remove NAME_OR_GUID`, `contact-note NAME_OR_GUID "NOTE"`. [Contacts guide](docs/social/contacts.md) |
| Exploration | `exploration [ZONE_ID] [missing=1] [map=ID] [chart=ID]`, `area-info AREA_ID`. [Check exploration progress](docs/travel/locations.md#check-exploration-progress) |
| Step | [`step left\|right\|back\|forward YARDS [preview=1]`](docs/travel/movement-forces.md#step-without-turning) moves up to 20 yards while keeping your facing. |
| Jump | [`jump [forward] [preview=1]`](docs/travel/movement-forces.md#jump-on-foot) checks clearance and jumps in place or along the current heading. |
| Movement forces | [`movement-force [wait=SECONDS\|wait-gone=SECONDS]`](docs/travel/movement-forces.md) checks sustained pushes or pulls. [Instant knockbacks](docs/travel/movement-forces.md#instant-knockbacks) report their own landing. |
| Map coordinates | `location`, `map-zones [NAME_OR_ID]`, `map-point ZONE_ID X,Y [map=ID]`. [Find a zone and translate a pin](docs/travel/locations.md) |
| Movement | `setpos`, `goto`, `walk [speed=] x,y,z ...`, `mover NPC\|off`, `face`, `stop`, `taxi`, `areatrigger ID` |
| NPC services | `npc-services 100 service=trainer` lists nearby trainers. Use [the same entry and GUID](docs/gameplay/npc-services.md#choose-a-specific-service-npc) to choose a trainer, innkeeper or flight master. |
| Trainers | `trainer-list NPC_ENTRY state=available affordable=1`, `trainer-learn NPC_ENTRY SPELL_ID`. [Find a lesson](docs/gameplay/npc-services.md#find-a-lesson) |
| Flight masters | `taxi-status NPC_ENTRY`, `taxi-learn NPC_ENTRY`, `taxi-list NPC_ENTRY`, `taxi-route NPC_ENTRY NODE_ID_OR_NAME`, `taxi-take NPC_ENTRY NODE_ID_OR_NAME`. [Flight routing](docs/gameplay/npc-services.md#flight-masters) |
| Mounts | `mounts [SPELL_ID_OR_NAME]`, `mount SPELL_ID_OR_NAME`, `mount-state`, `dismount`. [Riding](docs/travel/mounts.md#mounts-and-riding) |
| Flying mounts | `fly-state`, `fly-takeoff [HEIGHT]`, `fly-to X,Y,Z`, `fly-land`, `fly-route [MAP_ID] X,Y`, `fly-travel [MAP_ID] X,Y`. [Flight controls](docs/travel/mounts.md#flying-mounts) · [Acherus roof](docs/travel/acherus.md) |
| Death knight | [`death-gate [timeout=SECONDS]`](docs/travel/death-gate.md) opens and uses your own gate to visit Acherus or return. |
| Hearthstone | `hearthstone [timeout=SECONDS]`, `home-location`, `bind-home NPC_ENTRY`. [NPC services](docs/gameplay/npc-services.md#hearthstone) |
| Transports | `board-walk ENTRY [seat]`, `board-natural`, `leave-transport` |
| Escort | `escort-track NPC_GUID [quest=QUEST_ID]`, `escort-state`, `escort-follow`. [Escort controls](docs/gameplay/escort.md) |
| Quests and NPCs | `quest-journal [QUEST_ID]`, [`quest-turnins [QUEST_ID ...]`](docs/quest-discovery.md#find-quest-turn-ins), [`scene status`, `scene complete [INSTANCE_ID]`, `scene skip [INSTANCE_ID]`](docs/gameplay/quest-progress.md#scripted-quest-scenes), `quest-track [QUEST_ID\|off]`, `quest-item QUEST_ID`, `quest-use QUEST_ID [NAME_OR_GUID\|self\|at=X,Y,Z]`, [`quest-list GIVER_ENTRY [go=1] [guid=GUID]`](docs/quest-discovery.md#choose-a-particular-quest-giver), `quest-offer GIVER_ENTRY QUEST_ID [go=1] [guid=GUID]`, `quest-claim QUEST_ID [ITEM_ID]`, `quest-accept`, [`quest-choice`](docs/gameplay/quest-progress.md#choose-an-isle-of-thunder-assignment), `quest-share QUEST_ID`, [`quest-share-state`](docs/gameplay/quest-progress.md#share-quests-with-the-group), `quest-share-accept [QUEST_ID]`, `quest-share-decline [QUEST_ID]`, `quest-complete`, `quest-reward`, `faction-select horde\|alliance` ([Wandering Isle](docs/travel.md#leaving-the-wandering-isle)), `spellclick NPC`, `gameobject-use` / `gameobject-report-use GUID\|entry:spawnId` |
| NPC conversations | `gossip-open ENTRY [go=1]`, `gossip-menu`, `gossip-choose ID\|text="TEXT" [revision=N]`. [NPC conversations](docs/gameplay/gossip.md) |
| Loot | `open-item BAG SLOT [timeout=SECONDS]`, `loot-nearby [RADIUS]`, `loot-open SOURCE_GUID`, `loot-state`, `loot-take LOOT_GUID SLOT`, `loot-money`, `loot-close [SOURCE_GUID]`, `loot-all [SECONDS]`, `loot-rolls`, `loot-auto-pass [on\|off]`, `loot-roll`, `bonus-rolls`, `bonus-roll OFFER_ID confirm=1`, `loot-master-list [LOOT_GUID]`, `master-give LOOT_GUID SLOT NAME_OR_GUID`. [Loot guide](docs/items/loot.md) |
| Reputation | `reputation [NAME_OR_ID\|index=N\|all=1]`, [`reputation-watch`](docs/gameplay/reputation.md#watch-a-faction), [`reputation-flag`](docs/gameplay/reputation.md#change-faction-flags), [`reputation-reactions`](docs/gameplay/reputation.md#check-temporary-reactions). |
| Mail | `mail-unread`, `mail-list MAILBOX_ENTRY`, `mail-mark-read MAILBOX_ENTRY MAIL_ID`, [`mail-copy`](docs/economy/mail.md#save-a-letter), [`mail-return`](docs/economy/mail.md#return-a-message), [`mail-delete`](docs/economy/mail.md#delete-an-empty-message), `mail-take`, `mail-money`, `mail-send`. [Personal mail](docs/economy/mail.md) |
| Currencies | `currencies [NAME_OR_ID]`, `currency-flag NAME_OR_ID backpack\|inactive on\|off`. [Balances and tracking](docs/economy/currencies.md) |
| Death recovery | `death-state`, [`self-res [SPELL_ID]`](docs/gameplay/death-recovery.md#resurrect-in-place), `release-spirit`, [`graveyard-return`](docs/gameplay/death-recovery.md#return-to-a-graveyard), `corpse-location`, `corpse-return [via=water] [timeout=SECONDS]`, [`corpse-return via=entrance [preview=1]`](docs/gameplay/death-recovery.md#return-through-an-instance-entrance), `corpse-reclaim`. [Corpse recovery](docs/gameplay/death-recovery.md) |
| Professions | `professions`, `profession-specializations [SKILL_ID]`, [`profession-spec-unlearn`](docs/professions/README.md#professional-specialties), `profession-recipes SKILL_ID [spell=ID]`, [`profession-inspect NAME_OR_GUID SKILL_ID [spell=RECIPE_ID]`](docs/professions/README.md#check-a-teammates-recipes), [`craft SPELL_ID [count=N] [preview=1]`](docs/professions/README.md#preview-a-batch), [`spell-focus SPELL_ID`](docs/gameplay/spell-info.md#find-a-forge-or-other-spell-focus), [`profession-unlearn`](docs/professions/README.md#unlearn-a-primary-profession) |
| Gathering | `gather-nearby [RADIUS]`, `gather TARGET_GUID`. [Herbs and ore](docs/professions/README.md#gather-herbs-and-ore) · [Skinning](docs/professions/README.md#skin-a-corpse) |
| Fishing | `fish [timeout=SECONDS]`, `fish-state`. [Fishing guide](docs/professions/fishing.md) |
| Archaeology | `archaeology-state`, `archaeology-survey`, `archaeology-loot`, `archaeology-solve PROJECT_ID [keystones=N]`, `archaeology-history`. [Archaeology guide](docs/professions/archaeology.md) |
| Trade | `trade-open PLAYER_GUID`, `trade-begin PARTNER_GUID`, `trade-state`, `trade-item TRADE_SLOT BAG SLOT`, `trade-clear TRADE_SLOT`, `trade-gold COPPER`, `trade-enchant SPELL_ID [replace=1]`, `trade-accept REVISION`, `trade-unaccept`, `trade-cancel`. [Trade guide](docs/economy/trade.md) |
| Shaman totems | [`totems`, `totem-dismiss SLOT [guid=GUID]`](docs/gameplay/totems.md) |
| Auras | [`auras [NAME_OR_GUID] [helpful\|harmful] [mine] [spell=ID] [dispel=TYPE] [wait=SECONDS\|wait-gone=SECONDS]`](docs/gameplay/auras.md), [`dispels`, `dispel SPELL_ID NAME_OR_GUID [if-aura=ID]`](docs/gameplay/auras.md#confirm-a-dispel-or-spell-steal), `aura-cancel SPELL_ID_OR_NAME`, [`control-state [limit=N] [wait-mover=SECONDS]`](docs/gameplay/auras.md#wait-for-movement-control) |
| Combat and spells | [`cast-state [NAME_OR_GUID] [wait=SECONDS]`, `nearby-casts [range=YARDS]`](docs/gameplay/casting.md#watch-another-unit-cast), `cast-stop [SPELL_ID]`, [`interrupts`, `interrupt SPELL_ID NAME_OR_GUID [if-spell=ID] [wait=SECONDS]`](docs/gameplay/casting.md#confirm-an-interrupt), `cooldowns [item=ID\|spell=ID]`, `cooldown-modifiers [spell=ID\|category=ID]`, `spell-cost SPELL_ID`, `spell-charges [spell=ID\|category=ID]`, [`attack GUID`, `attack-stop [wait=SECONDS]`, `attack-state [NAME_OR_GUID] [wait=SECONDS]`](docs/combat-state.md#check-melee-auto-attacks), [`attack-confirm NAME_OR_GUID [timeout=SECONDS]`](docs/combat-state.md#confirm-a-melee-swing), `cast SPELL [target]`, [`cast-confirm SPELL_ID [GUID\|at=X,Y,Z] [timeout=SECONDS]`](docs/gameplay/casting.md#confirm-a-cast), `cast-at SPELL x y z`, `cast-at-near SPELL ENTRY`, `use-item-confirm BAG SLOT [NAME_OR_GUID\|self\|at=X,Y,Z] [timeout=SECONDS]`, `use-item BAG SLOT`, `use-item-at BAG SLOT x y z`, `use-item-on ...`, [`duel NAME_OR_GUID`](docs/gameplay/duels.md), `duel-state`, `duel-accept [decline]`, `duel-cancel`, `duel-forfeit` |
| Ranged auto-attacks | [`auto-repeat-state [NAME_OR_GUID] [wait=SECONDS]`, `auto-repeat-stop`](docs/combat-state.md#stop-ranged-auto-attacks) |
| Threat and combat log | [`threat [GUID] [wait=SECONDS]`, `threat all`](docs/combat-state.md#read-creature-threat), [`combat-log [GUID\|all] [limit=N] [type=damage\|heal\|kill\|summon\|miss\|instakill\|building]`](docs/combat-state.md#combat-log) |
| Spellbook and action bar | `spellbook [NAME_OR_ID]`, [`spell-info SPELL_ID [NAME_OR_GUID]`](docs/gameplay/spell-info.md), `action-bar [SLOT]`, `action-set SLOT SPELL_ID`, `action-clear SLOT`, `action-cast SLOT [GUID] [timeout=SECONDS]`. [Commands and results](docs/gameplay/character-sheet.md#spellbook-and-action-bar) |
| Death | `die`, `release`, `reclaim`, `res-accept`, `summon-accept` |
| Dungeon finder | `lfg-list [ID_OR_NAME]`, [`lfg-bonus`](docs/instances/dungeon-finder.md#choose-a-bonus-reputation-faction), `lfr-progress [ID_OR_NAME]`, `lfg-locks [ID_OR_NAME]`, `lfg-party-locks [ID_OR_NAME]`, `lfg-status [QUEUE_ID] [refresh=1]`, `instance-encounters`, `instance-progress`, `instance-history`, `instance-visit`, `culling-crates`, `violet-hold`, `chess`, `scenario-state`, `scenario-pois [all]`, `high-seas status`, `high-seas climb [ENTRY]`, `high-seas cross [ENTRY]`, `high-seas zip [ENTRY]`, `high-seas land`, `zanvess status`, `zanvess board [GUID]`, `zanvess wait PATROL`, `zanvess land`, `lfg-join`, `lfg-roles`, `lfg-accept`, [`lfg-vote`](docs/instances/dungeon-finder.md#vote-to-remove-a-member), `lfg-teleport`, `lfg-leave`. [Dungeon Finder guide](docs/instances/dungeon-finder.md), [Scenario guide](docs/instances/scenarios.md) |
| PvP | `pvp-flag [on/off]`, `pvp-status [refresh]`, [`battlefield-leave`](docs/gameplay/outdoor-pvp.md#leave-an-outdoor-battlefield), [`pvp-inspect [NAME_OR_GUID]`](docs/instances/battlegrounds.md#inspect-a-players-season), [`pvp-record [rules]`](docs/instances/battlegrounds.md#check-your-rating-and-weekly-conquest), [`pvp-capture POINT [approach=1]`](docs/instances/battleground-objectives.md#capture-point-battlegrounds), `pvp-halaa`, `pvp-sight`, `bg-list [NAME_OR_ID]`, `bg-info NAME_OR_ID`, `bg-join ID [group]`, [`bg-join rated`](docs/instances/battlegrounds.md#queue-for-a-rated-battleground), [`bg-queues [refresh]`](docs/instances/battlegrounds.md#return-to-a-match), `bg-accept [SLOT]`, `bg-leave`, `bg-queue-leave [SLOT]`, `arena-join SLOT`. [PvP guide](docs/gameplay/pvp.md) |
| Achievements | `achievements [ID_OR_NAME]`, `achievement-info ACHIEVEMENT_ID`, `achievement-progress [CRITERION_ID]`. [Achievement journal](docs/gameplay/achievements.md) |
| Character | `character-stats`, `played-time`, [`server-time`](docs/gameplay/character-sheet.md#server-time-and-the-daily-quest-reset), [`experience [limit=N]`](docs/gameplay/character-sheet.md#experience-and-level-gains), `create NAME RACE CLASS [gender]`. [Character sheet](docs/gameplay/character-sheet.md#character-sheet) |
| Food and drink | `refreshments [food\|drink]`, `eat [ITEM_ID_OR_NAME]`, `drink [ITEM_ID_OR_NAME]`. [Recovery food and drink](docs/items/bags.md#recovery-food-and-drink) |
| Posture | `posture`, `sit`, `stand`, `kneel`, `sleep`. [Character posture](docs/gameplay/character-sheet.md#character-posture) |
| Talents and glyphs | `talents`, `talent-learn TALENT_ID`, `talent-unlearn TALENT_ID [confirm=1]`, `glyphs`, `glyph-learn ITEM_ID`, `glyph-apply SPELL_ID [SLOT]`, `glyph-clear SLOT [confirm=1]`. [Glyph guide](docs/gameplay/talents.md#learn-a-glyph) |
| Specializations | `specializations`, `spec-select ID_OR_NAME`, `spec-switch primary\|secondary`, `respec-confirm talents\|specialization COST_COPPER`, `loot-spec [current\|ID_OR_NAME]`. [Specialization guide](docs/gameplay/talents.md#combat-and-loot-specialization) |
| Quests from carried items | `quest-from-item 1357`, `quest-from-item 1357 accept=26353`. [Preview and accept](docs/gameplay/quest-items.md#start-a-quest-from-an-item) |
| Books and signs in the world | `object-info ENTRY`, `object-read ENTRY\|OBJECT_GUID`. [Approach a readable object](docs/gameplay/quest-items.md#read-a-book-or-sign-in-the-world) |
| Read a carried book | `item-read 889`, `item-read ITEM_GUID`, `item-read 255 23`. [Read quest letters and journals](docs/items/bags.md#read-a-book-or-letter) |
| Item details | `item-info 10045`, `item-info chest`, `item-info ITEM_GUID`, `item-info 255 23`. [Compare with equipped items](docs/items/equipment.md#inspect-an-item) |
| Equip an item | `equip-from BAG SLOT [to=SLOT]`, `equip-from ITEM_GUID_OR_SLOT_NAME to=SLOT`, `unequip SLOT [bag=BAG]`. [Choose a specific item](docs/items/equipment.md#equip-a-specific-copy) |
| Gear upgrades | `gear-up preview=1`, `gear-up [bind=1] [junk-below=N]`. [Choose gear and fill bag slots](docs/items/equipment.md#choose-gear-from-the-bags) |
| Gear sets | `gear-sets [NAME_OR_INDEX]`, `gear-set-save NAME [ignore=SLOTS] [replace=1]`, `gear-set-use NAME_OR_INDEX [preview=1]`, `gear-set-delete NAME_OR_INDEX [confirm=1]`. [Equipment manager](docs/items/equipment.md#gear-sets) |
| Repairs | `repair-list [NPC_ENTRY [guid=GUID]]`, `repair-item NPC_ENTRY SLOT`, `repair-item NPC_ENTRY BAG SLOT`, `repair-all NPC_ENTRY`. [Estimate costs and repair](docs/items/equipment.md#repairs) |
| GM verbs (over SOAP) | `npcguid`, `goguid`, `nearcorpse`, `kill`, `board`, `equip`, `learn`, `masterprobe`, `castself`, `cansee`, `tele-near MAP ENTRY [off=]` |

The real-player verbs, which need no GM help, are described in "Playing without GM help" below.
`kill` with no entry, `accept` with no arguments, `use-item BAG SLOT` and `spellclick npc|GUID`
keep their old meanings.

The GM verbs are sent to the worldserver as `.botscenario <this character> <verb> ...` through
SOAP, so they need the SOAP settings above. `.botscenario` is the playerbots test command set
(`modules/mod_playerbots/src/Scenario/`); it is a GM-only debugging aid. `npcguid`, `goguid` and
`nearcorpse` replies are parsed for `guid=<n>` and cached for later verbs.

## Playing without GM help

A second verb set plays the character like a normal player. These verbs never call a GM verb or SOAP,
and never write to a database. Everything the client knows comes from packets the real 5.4.8 client
receives:

- objects from `SMSG_UPDATE_OBJECT`: type, entry, position (moving units follow their
  `SMSG_MONSTER_MOVE` spline), health, level, unit/NPC/dynamic flags. `SMSG_DESTROY_OBJECT` and
  out-of-range blocks remove them;
- the character's own state: level, health, quest log (`PLAYER_FIELD_QUEST_LOG`), and inventory
  (`PLAYER_FIELD_INV_SLOTS` plus the bag slots, so an item entry resolves to its bag and slot);
- known spells (`SMSG_INITIAL_SPELLS`, `SMSG_LEARNED_SPELL`), the pet, charm or vehicle action bar
  (`SMSG_PET_SPELLS_MESSAGE`), and quest, cast and loot replies.

Everything it does goes out as packets a real client sends: movement opcodes at the character's run
speed, `CMSG_QUESTGIVER_*`, gossip, `CMSG_ATTACKSWING`, `CMSG_CAST_SPELL`, `CMSG_USE_ITEM`,
`CMSG_GAMEOBJ_USE`, `CMSG_SPELLCLICK`, `CMSG_PET_ACTION`, loot, release spirit and reclaim corpse.

Movement follows navmesh paths from `navpath/nav.py` (see the [navigation guide](navpath/README.md)).
On foot, `goto-path` returns `no_path` when the mesh is unavailable or the route falls short of
the requested range without a verified connection. Check a direct ground route with `preview=1`.
Other actions that permit straight-line movement can log `NAV-FALLBACK`. Positions normally use
a 0.5-yard lift above the mesh. On a transfer, `goto-path` stops so you can plan from the landing.

Every verb logs `OK <verb> ...` when it succeeds. When a verb stops making progress, it logs one
line and the run exits with code 3:

```
STUCK verb=<verb> args=<a,b,...> reason=<why> pos=<map x y z> quest=<id:state(counts)>
```

Causes include no position progress, no path, no visible target, no damage dealt, a failed cast or
use, or a quest that does not reach the expected state. Quest events are logged as
`[QUEST] id=<q> event=accepted|progress i=<a>/<b>|complete|rewarded|failed|removed`. Kills are
logged as `[KILL]`, deaths as `[DEATH]`, and vehicle changes as `[VEHICLE]`.

`ENTRY` is a creature or gameobject template entry. A verb picks the nearest visible object of that
entry. `spellclick` and `use-item on=` prefer an object they have not used yet (`fresh=0` turns
this off). Shared options: `timeout=S` (whole verb), `stuck=S` (no-progress window, default 30),
`quest=Q` (logged with STUCK; ends `kill` early), `range=R` (how close to get), `near=x,y,z`
(where to look when the target is out of view, about 100 yd), `deaths=N` (a `kill` or `collect`
that dies more than N times logs STUCK, default 3) and `dry=N` (`collect from=` logs STUCK after N
kills without the item count changing, default 10). An object that leaves view is remembered at
its last position, so a later verb for the same entry walks back there.

| Verb | What it does |
|---|---|
| `goto-path x,y,z [map=M] [range=R] [preview=1] [walk=1\|swim=1]` | Follow the navmesh path or preview a ground route. `walk=1` slows this trip to a walk. `swim=1` sends the swimming movement flag. Check [`goto_result`](docs/travel.md#walk-to-coordinates) before continuing after a transfer. |
| `swim-to X,Y,Z [timeout=SECONDS]` | Swim directly to a submerged point after checking terrain and collision. [Open-water movement](docs/travel.md#open-water-movement) |
| `swim-surface [timeout=SECONDS]` | Ascend in place to the local water surface and check the realm's breath and fatigue bars. [Open-water movement](docs/travel.md#open-water-movement) |
| `swim-ashore X,Y [preview=1] [timeout=SECONDS]` | Swim up to a nearby dry bank, then continue on foot. [Open-water movement](docs/travel.md#open-water-movement) |
| `goto-npc ENTRY [range=R] [near=x,y,z] [wait=S]` / `goto-go ENTRY [...]` | Walk to the nearest creature / gameobject of that entry and re-target it if it moves. When nothing is in view, walk to `near=`, or to the nearest spawn from the optional read-only DB lookup (below). |
| `kill ENTRY guid=GUID [loot=1] [timeout=SECONDS]` | Fight [one specific creature](docs/gameplay/automatic-combat.md#fight-one-specific-creature) without switching targets. Check `kill_result` for the outcome and observed killer. |
| `kill ENTRY [count=N] [quest=Q] [loot=1] [rest=SECONDS] [timeout=SECONDS]` | Check [the result and partial progress](docs/gameplay/automatic-combat.md#check-the-result-of-automatic-combat). Set [low-health rest and the overall time budget](docs/gameplay/automatic-combat.md#bound-an-automatic-fight). Fight the nearest live, attackable unit of ENTRY that no one else has tapped. Approach, face, auto-attack, pet attack, then a starter class rotation built from the known spells. Fights back when attacked, loots, and after a death releases, walks back and reclaims the corpse. Stops after N kills, or when the quest (or this entry's objective) is complete. |
| `collect ITEM count=N from=ENTRY\|go=ENTRY [loot=all\|target] [timeout=SECONDS]` | Collect until the bags hold N. Use `loot=target` for the requested item and money only. `rest=SECONDS` limits rest during combat. Objects have a 90 s reuse delay. |
| `accept ENTRY QUEST [go=1] [guid=GUID]` / `accept-go ENTRY QUEST [guid=GUID]` | Walk to the quest giver, `CMSG_QUESTGIVER_HELLO` (or `CMSG_GAMEOBJ_USE` for a gameobject giver), query and accept. Check [`quest_accept_result`](docs/quest-discovery.md#accept-a-quest) for confirmation or the first refusal. |
| `turnin ENTRY QUEST [reward=i] [go=1] [guid=GUID]` / `turnin-go ENTRY QUEST [guid=GUID]` | Complete the quest, hand in the requested items, choose reward `i` (0-based) and wait for the reward packet. |
| `choose-reward [i]` | Answer a pending reward offer (for example an auto-complete quest). |
| `talk ENTRY [option=text_substring]` | Gossip hello, then optionally select the option whose text contains the substring (`_` stands for a space). |
| `use-go ENTRY [loot=1]` | Walk to the gameobject, use it (`USE` + `REPORT_USE`) and loot any window that opens. |
| `use-item ITEM [on=ENTRY\|on=go:ENTRY\|at=x,y,z\|self]` | Find the item in the bags and use it, on a unit or gameobject (walks into `range=`, default 5), at a ground point, or on yourself. `use-item BAG SLOT` keeps its old meaning. |
| `equip ITEM` | Equip a carried item by its entry and confirm the resulting equipment slot. |
| `pet-journal` | Read the Battle Pet Journal and loadout with structured events. [Protocol reference](docs/pets/battle-pet-journal.md) |
| `pet-rename`, `pet-favorite`, `pet-abilities`, `pet-ability`, `pet-summon`, `pet-dismiss` | Manage collection names, favorites, battle ability choices, and the summoned companion. [Journal commands](docs/pets/battle-pet-journal.md#managing-the-collection) |
| `pet-learn-items`, `pet-learn ITEM_GUID` | Find teaching items in the bags and add their pets to the journal. |
| `pet-cages`, `pet-cage`, `pet-uncage`, `pet-release` | Manage cages and release eligible pets. |
| `pet-training`, `pet-train NPC_ENTRY` | Check and unlock account-wide battle pet training. [Training and healing](docs/pets/wild-pet-battle.md#training-and-healing) |
| `pet-heal`, `pet-bandage [ITEM_GUID]`, `pet-stable-heal NPC_ENTRY` | Revive and heal the collection with the spell, a carried bandage, or a paid NPC service. |
| `pet-battle-log [N]` | Inspect the [last 1–20 battle rounds](docs/pets/wild-pet-battle.md#read-the-battle-log), including skills, targets and health changes. |
| `pet-battle-state` | Check the [current round or final result](docs/pets/wild-pet-battle.md#check-a-round-or-result), including health, level and XP. |
| `pet-battle-find [RADIUS] [entry=ID] [limit=N]` | List visible wild pets, battle levels and world GUIDs. |
| `pet-battle-start [ENTRY]` or `pet-battle-start guid=GUID` | Challenge the nearest match or a specific [wild pet](docs/pets/wild-pet-battle.md#choose-a-wild-pet). |
| `pet-battle-cast ABILITY_ID_OR_NAME`, `pet-battle-pass`, `pet-battle-swap SLOT` | Choose a move from [available commands](docs/pets/wild-pet-battle.md#choose-a-move) or cast by name. |
| `pet-battle-catch`, `pet-battle-forfeit` | Use the trap when enabled or request a standard forfeit. |
| `combat-pet`, [`pet-spells [SPELL_ID\|NAME]`](docs/pets/hunter-pets.md#inspect-pet-spells), `hunter-pets`, [`hunter-spec`](docs/pets/hunter-pets.md#choose-a-pet-specialization), `hunter-tame ENTRY`, `hunter-call SLOT`, `hunter-dismiss` | Inspect, tame, call, and dismiss hunter pets. [Hunter pet commands](docs/pets/hunter-pets.md) |
| `hunter-rename NAME`, `hunter-mend`, `hunter-revive`, `hunter-abandon PET_ID confirm=1` | Rename, heal, revive, or permanently abandon the active hunter pet. |
| `stable-list NPC_ENTRY`, `stable-move NPC_ENTRY PET_ID SLOT` | Read the hunter's stable and move or swap pets between slots. |
| `pet-auras`, [`pet-aura-cancel SPELL_ID_OR_NAME`](docs/pets/hunter-pets.md#inspect-and-cancel-pet-buffs) | Inspect or remove an observed beneficial aura on the controlled pet. |
| [`pet-stop`](docs/pets/hunter-pets.md#stop-an-attack) | Stop the controlled pet's current attack and check the attacker and target in the reply. |
| `pet-attack [target=ENTRY]`, `pet-follow`, `pet-stay` | Pet or charm commands through `CMSG_PET_ACTION`. With no `target=`, `pet-attack` attacks what is attacking you. |
| `vehicle-state` | Shows the vehicle, seat, movement control, and observed actions. |
| `vehicle-seats [GUID]` | Shows defined seats and observed passengers for your vehicle or a visible one. |
| `vehicle-board NAME\|GUID [timeout=SECONDS]` | Approaches and boards a teammate's multi-passenger mount with realm seat confirmation. |
| [`vehicle-eject NAME\|GUID [confirm=1]`](docs/travel/vehicles.md#free-a-passenger-seat) | Previews or confirms removing a passenger from your own mount. |
| `vehicle-seat SEAT\|next\|prev [timeout=SECONDS]` | Requests a numbered seat or cycles through available seats and waits for realm confirmation. |
| `vehicle-flight-state` | Shows flight permission, speed, altitude, and airborne state for the controlled vehicle. |
| `vehicle-fly X,Y,Z [timeout=SECONDS]` | Flies a collision-checked straight segment using the observed vehicle speed. |
| `vehicle-exit` | `CMSG_REQUEST_VEHICLE_EXIT`, then wait until you are off the vehicle. When the server gives this client control of a vehicle (`SMSG_CLIENT_CONTROL_UPDATE`), `goto-path` and the other walking verbs drive the vehicle. |
| `relog` | Log out, then log the same character back in within the same run. |
| `sell VENDOR junk` / `sell VENDOR items=a,b` / `sell VENDOR all` | [Sell whole stacks](docs/economy/merchants.md#selling-whole-stacks). Use `preview=1` to check the items and price first, and `except=a,b` to keep selected entries. Only `junk` checks active quest requirements. |
| `destroy ITEM_ENTRY [count=N] [guid=ITEM_GUID] [preview=1]` | [Preview or permanently destroy carried items](docs/items/bags.md#destroy-carried-items). The count is a total across stacks. Omitting it destroys all matching copies. |
| `spirit-healer [ENTRY]` | As a ghost (it releases first if needed), walk to the spirit healer (default 6491), talk to it and accept the resurrection (`CMSG_SPIRIT_HEALER_ACTIVATE`). |
| `cast-on SPELL ENTRY [guid=GUID] [range=R] [min=M] [go=1]` | [Approach a spell target](docs/gameplay/casting.md#approach-a-spell-target), filter by aura and check the result. Range and line-of-sight retries keep the same target. |
| [`spellclick ENTRY [guid=GUID] [vehicle=1]`](docs/travel/vehicles.md#click-one-unit-or-board-a-vehicle) | Walk to a specific unit and click it. `vehicle=1` waits for an observed seat. |
| `vehicle-cast SLOT\|SPELL [target=ENTRY] [at=x,y,z] [aim=PITCH] [speed=S]` | Cast an action-bar spell of the vehicle. For destination-only spells, `target=` uses the object's position and `at=` supplies the point directly. See [vehicle commands](docs/travel/vehicles.md) for state and cast results. |
| [`pet-bar [SLOT SPELL_ID\|clear]`](docs/pets/hunter-pets.md#arrange-pet-spell-slots) | Inspect, replace or clear combat pet spell buttons. |
| [`pet-autocast SPELL_ID on\|off`](docs/pets/hunter-pets.md#toggle-pet-autocast) | Change a combat pet spell's automatic casting and confirm the result. |
| `pet-cast SLOT\|SPELL [target=ENTRY\|at=x,y,z]` | `CMSG_PET_ACTION` with a button from the pet or charm bar. |
| `hold x,y,z seconds=S [fight=1] [entries=a,b] [radius=R] [until=COND]` | Stay at a spot and fight what attacks you (and any `entries` in `radius`), until S seconds pass or COND is met. |
| `leave-camp [entries=a,b] [radius=R] [dist=D]` | When live hostile units (of `entries`, else any attackable unit without NPC flags) are within R yd (default 30), walk D yd (default 35) to the side farthest from all of them, even when one is already hitting, then fight what followed out there. For a login spot or a step start inside a camp. |
| `follow ENTRY [range=R] [until=COND] [fight=1] [avoid=ENTRY:R]` | Stay within R of a moving NPC (escort, summoned guide). Fights what attacks you or the NPC. `avoid=` keeps the character more than R yd from every live unit of that entry (comma list allowed); when the escort stands inside that radius it holds at the nearest point outside. `sticky=1` keeps the same unit across follow steps and walks to where it was last seen when it is out of view (instead of taking another unit of that entry). |
| [`wait-quest QUEST objective=ID [count=N] [timeout=S]`](docs/gameplay/quest-progress.md#wait-for-one-objective) | Wait for one objective or an intermediate count in your active quest. |
| `wait-quest QUEST complete\|rewarded\|accepted [timeout=S]`, `wait-level N`, `wait-map MAP`, `vehicle-wait [on\|off]` | Wait for the state from the packets, or STUCK. |
| `item-sockets ITEM_GUID\|EQUIPMENT_SLOT` | Inspect the colors, installed gems and socket bonus of a worn or carried item. [Equipment sockets](docs/items/item-sockets.md) |
| `socket-gems ITEM_GUID\|EQUIPMENT_SLOT N=GEM_GUID ... [replace=1]` | Install gems from the bags and observe the realm's result. [Equipment sockets](docs/items/item-sockets.md) |
| `reforge-options ITEM_GUID\|EQUIPMENT_SLOT` | List stats, the current reforge, and available conversions. [Equipment reforging](docs/items/reforging.md) |
| `reforge-item NPC_ENTRY ITEM_GUID\|EQUIPMENT_SLOT FROM TO` | Apply a reforge and verify the realm's result and wallet debit. [Equipment reforging](docs/items/reforging.md) |
| `reforge-remove NPC_ENTRY ITEM_GUID\|EQUIPMENT_SLOT` | Restore the item's original stats. [Equipment reforging](docs/items/reforging.md) |
| `transmog-state SLOT / transmog-options SLOT` | Inspect the current appearance, compatible sources, and fee. [Equipment transmogrification](docs/items/transmog.md) |
| `transmog-item NPC_ENTRY SLOT SOURCE_GUID\|void:GUID` | Apply an appearance from inventory or void storage. [Equipment transmogrification](docs/items/transmog.md) |
| `transmog-remove NPC_ENTRY SLOT` | Restore the equipped item's original appearance. [Equipment transmogrification](docs/items/transmog.md) |
| `void-storage-list NPC_ENTRY` | List vault slots and appearance selectors. [Void storage](docs/items/void-storage.md) |
| `void-storage-unlock NPC_ENTRY` | Unlock the current character's vault. [Void storage](docs/items/void-storage.md) |
| `void-storage-deposit NPC_ENTRY ITEM_GUID ... [confirm=1]` | Move carried items to the vault. [Void storage](docs/items/void-storage.md) |
| `void-storage-withdraw NPC_ENTRY SLOT\|void:GUID ...` | Return items to the carried bags. [Void storage](docs/items/void-storage.md) |
| `void-storage-move NPC_ENTRY SLOT\|void:GUID DESTINATION_SLOT` | Move or swap stored items. [Void storage](docs/items/void-storage.md) |
| `upgrade-options ITEM_GUID\|EQUIPMENT_SLOT` | Inspect item level, the next upgrade and its cost. [Equipment upgrades](docs/items/item-upgrades.md) |
| `upgrade-item NPC_ENTRY ITEM_GUID\|EQUIPMENT_SLOT [upgrade=UPGRADE_ID]` | Apply the item's next upgrade and verify the result. [Equipment upgrades](docs/items/item-upgrades.md) |
| [`auction-scan AUCTIONEER_ENTRY [limit=N] [cursor=SCAN:LAST:END]`](docs/economy/auction-house.md#browse-by-server-cursor) | Read one batch of public listings and get the next command, when available. |
| `black-market-list NPC_ENTRY [ITEM_ENTRY] [mine=1]` | Read live black market listings and your highest bids. [Black market auctions](docs/economy/black-market.md) |
| `black-market-bid NPC_ENTRY AUCTION_ID ITEM_ENTRY AMOUNT_COPPER` | Place an explicit bid and verify the reply and wallet debit. [Black market auctions](docs/economy/black-market.md) |
| `item-enchants ITEM_GUID\|EQUIPMENT_SLOT` | Inspect the installed enchantments and any temporary timers. [Equipment enchantments](docs/items/enchantments.md) |
| `enchant-cancel-temp ITEM_GUID\|EQUIPMENT_SLOT [confirm=1]` | [Preview or remove a temporary enchant on equipped gear](docs/items/enchantments.md#cancel-a-temporary-enchantment) |
| `enchant-preview ENCHANT_ID\|spell=SPELL_ID\|scroll=GUID [level=N]` | Preview the level-scaled effect. [Equipment enchantments](docs/items/enchantments.md) |
| `enchant-spell SPELL_ID ITEM_GUID\|EQUIPMENT_SLOT [replace=1]` | Apply a known spell to owned equipment. [Equipment enchantments](docs/items/enchantments.md) |
| `enchant-scroll SCROLL_GUID ITEM_GUID\|EQUIPMENT_SLOT [replace=1]` | Apply a carried enhancement. [Equipment enchantments](docs/items/enchantments.md) |
| `enchant-vellum SPELL_ID VELLUM_GUID` | Craft an enchantment scroll from a learned recipe. [Equipment enchantments](docs/items/enchantments.md) |
| `quest-log`, `inventory`, `objects [ENTRY]` | Print what the client knows. `inventory` also lists worn items as `[EQUIP] slot=N`. |
| `vendor-list [VENDOR] [guid=GUID] [item=ID\|currency=ID] [name=TEXT] [limit=N] [page=N]` | [Search the current shop](docs/economy/merchants.md#find-an-offer) or open a vendor’s default list. [Choose a specific merchant](docs/economy/merchants.md#choose-a-specific-merchant). |
| `buy VENDOR ITEM [guid=GUID] [slot=N] [count=N] [revision=N] [preview=1]` | [Preview a purchase](docs/economy/merchants.md#preview-a-purchase) or buy items and check `vendor_buy` for the actual cost. |
| `vendor-refund ITEM_GUID [confirm=1]` | Preview the refund window and original cost, then [return the purchase](docs/economy/merchants.md#return-an-extended-cost-purchase) and check the refund. |
| `vendor-sell VENDOR BAG SLOT COUNT` | Sell a specific quantity from a carried stack and get its buyback slot. |
| `vendor-buyback-list VENDOR` / `vendor-buyback VENDOR SLOT` | Inspect and recover recently sold items. [Merchant commands](docs/economy/merchants.md#merchants) |
| `react SECONDS map=KEY:SPELL,... [until=COND]` | Watch incoming chat (whispers, emotes, raid-boss whispers) and cast the mapped spell (self or vehicle bar) when a new line contains KEY (`_` = space). For prompts such as "Use your Blastcrackers!". |
| `abandon QUEST_ID [timeout=SECONDS]` | Abandon an active quest. `quest_abandon_result` reports the realm-confirmed result. |
| `pet-passive`, `pet-defensive`, `pet-assist` | The pet bar reaction buttons (`CMSG_PET_ACTION`, ACT_REACTION). |
| `cast SPELL pet`, `cast SPELL item=mainhand`/`offhand`/`ITEM` | `cast` on the character's own pet, or with an item target (for example a runeforge rune on the equipped weapon). |
| `guild-chat TEXT...` | Guild chat (`CMSG_MESSAGECHAT_GUILD`). |
| `join-channel NAME [ID]` | Join a channel and wait for the realm's response. Use a `ChatChannels.dbc` ID for a built-in channel or omit it for a custom channel. |
| `channel-say NAME TEXT...` | Send a channel message and report whether the realm echoed it. |
| `guild-accept` | Accept the pending guild invite (`CMSG_GUILD_ACCEPT`). An incoming `SMSG_GUILD_INVITE` is logged as `[GUILD] SMSG_GUILD_INVITE from=NAME guild=NAME`. |

More options: `kill ... until=COND` (ends when the objective is already done), `kill ... nopet=1` (the pet is not sent in),
`kill ... vehicle=1` (keep a vehicle seat; otherwise a seated character steps out first, or logs STUCK `in-vehicle`),
`kill ... deaths=N`. `kill` counts a target that yields with quest credit (a faction swap or "not attackable") or vanishes right
after the credit as a kill, fights the unit it last swung at (else the most damaged attacker) before a fresh one, and rests out of combat before the next pull when health is below 60 % (`HEADLESS_REST_S`, default 45 s).
`cast-on ... fresh=1` (skip targets with confirmed casts), `use-item ... at=go:ENTRY|npc:ENTRY` (ground target at the nearest such object),
`use-item ... fail=ok` (a failed use is logged, not STUCK; `on=` never picks a dead unit or one whose use already failed),
`spellclick ... optional=1` and `talk ... optional=1` (nothing to click / no gossip is OK), `talk ... go=1` (a gameobject
with a gossip menu). `talk` accepts a quest window (quest list, details) as the NPC's answer. `equip` of an item that is
already worn is OK. When `pump()` has not run for `HEADLESS_STALL_DUMP` seconds (default 45, 0 = off), the client prints
`STALL-DUMP` with every thread's Python stack.

Control lines:

```
repeat N                 ...  end      run the block N times
repeat until=COND [max=N] ...  end      run the block until COND is met (STUCK if it never is)
retry VERB ARGS... until=COND [every=S] [max=N]   run VERB, wait up to S s for COND, up to N tries
repeat until=COND { VERB ... ; VERB ... } end      a block on one line (`;` separates the lines)
```

`repeat` and `end` each go on their own line, and blocks can be nested. The `until=`, `every=` and
`max=` tokens of a `retry` line belong to `retry`; every other token goes to the inner verb. A STUCK
inside a retried verb counts as one failed try.

Conditions: `quest:Q:complete|rewarded|accepted|none`, `obj:Q:i:COUNT` (objective counter `i` of
quest Q has reached COUNT), `level:N`, `item:ENTRY:N`, `vehicle:on|off`, `map:M`, `dead:0|1`,
`visible:ENTRY`, `gone:ENTRY`.

Use `cutscene status` to see cinematic and movie IDs, available camera
metadata and recent playback responses. WoWCli sends playback completion
after three seconds or when you use `cutscene skip`.
See [Cinematics and movies](docs/gameplay/quest-progress.md#cinematics-and-movies).

Optional read-only spawn hints: if `MOP_MYSQL_BIN` (path of the `mysql` client) and `MOP_DB_HOST`,
`MOP_DB_PORT`, `MOP_DB_USER`, `MOP_DB_PASS` and `MOP_DB_WORLD` are set, `goto-npc`, `goto-go` and
`kill` look up the spawn positions of an entry that is not in view. The lookup only runs a
`SELECT` on the `creature` / `gameobject` table, and the verbs still act only on objects the client
can see.

`--cmd create` reports [`character_create_result`](docs/client/characters.md#create-during-a-session)
and prints `CREATE-RESULT code=<n> name=<ResponseCodes name>`. The exit code is 0 for
`CHAR_CREATE_SUCCESS`, 1 for a rejection and 2 for an unconfirmed outcome.

## Logging out

Send `exit` or close stdin to leave a live play session. `--batch` requests the
same logout after its startup steps and optional hold. Wait for the
`session_logout` event before starting a new session for that character.
An ordinary character may need to wait for the realm's logout countdown.
The separate `--cmd botchecks` harness supports `WOWCLI_LOGOUT=1` for a clean logout.
