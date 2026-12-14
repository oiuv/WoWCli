# WoWCli documentation

Start with the [quick start](../README.md#quick-start) and
[connection settings](../README.md#pointing-it-at-a-server).
[Browse commands offline](../README.md#browse-commands-offline) with
`python -m wowcli help`. During a session use `help topics`. Try
`help gear-set` or `help pet-battle-catch` for matching commands and their
guides. The [feature list](../FEATURES.md) tracks verified behavior and
known realm issues.

Find a section by name, command or ID with `help docs Dalaran well`,
`help docs jump forward` or `help docs 5273`. Add `python -m wowcli`
before the command to [search offline](../README.md#find-a-guide-section).
Search a heading by keywords in either order. For example,
`help docs stance stealth show=1` opens [Check stance and stealth](gameplay/spell-info.md#check-stance-and-stealth).
For more than ten results, add a page number as in `help docs cast page=2`.
Read a result with `help docs Dalaran well show=1` or browse a category
with `help docs show=1`. Numbers start at 1 on each page.

[Client and plugins](#client-and-plugins) · [Gameplay](#gameplay) · [Travel](#travel) · [Groups and PvP](#groups-instances-and-pvp) · [Items](#items-and-equipment) · [Economy](#economy) · [Social](#social-and-guilds) · [Playtests](#playtests)

## Client and plugins

- [Choose a character](client/characters.md) · [Login selectors](client/characters.md#choose-a-login-character) · [Required rename](client/characters.md#complete-a-required-rename)
- [Race and class combinations](client/characters.md#check-race-and-class-combinations) · [Preview a name](client/characters.md#preview-a-name) · [Add a character while playing](client/characters.md#create-during-a-session)
- [Interactive commands](../README.md#interactive-gameplay) · [Script steps](../README.md#step-verbs) · [Wait for state or events](client/waiting.md) · [Connection recovery](session-recovery.md) · [Realm notices](session-recovery.md#realm-notices)
- [Plugin development](plugins.md) · [个人插件入门与示例](../plugins_local/README.md)
- [Static client data](../README.md#static-client-data) · [Realm hotfixes](client/realm-data.md) · [Navigation data](../README.md#prepare-navigation-data) · [Detour tools](../navpath/README.md)

## Gameplay

- [Find and complete quests](quest-discovery.md) · [Read a quest dialog](gameplay/quest-dialog.md) · [Find turn-ins](quest-discovery.md#find-quest-turn-ins)
- [Quest items and world objects](gameplay/quest-items.md) · [Use a quest item on approach](gameplay/quest-items.md#approach-a-target-with-a-quest-item) · [Collect items](gameplay/quest-items.md#collect-quest-objects) · [Track and share quests](gameplay/quest-progress.md) · [Wait for one objective](gameplay/quest-progress.md#wait-for-one-objective)
- [Talk to NPCs](gossip.md) · [Escort an NPC](escort.md) · [Use NPC services](npc-services.md)
- [Character sheet](gameplay/character-sheet.md) · [Experience](gameplay/character-sheet.md#experience-and-level-gains) · [Server time](gameplay/character-sheet.md#server-time-and-the-daily-quest-reset) · [Spellbook and action bar](gameplay/character-sheet.md#spellbook-and-action-bar)
- [Talents and specializations](talents.md) · [Glyphs](talents.md#learn-a-glyph) · [Achievements](achievements.md) · [Reputation](reputation.md)
- [Combat](combat-state.md) · [Melee auto-attacks](combat-state.md#check-melee-auto-attacks) · [Ranged auto-attacks](combat-state.md#stop-ranged-auto-attacks) · [Creature threat](combat-state.md#read-creature-threat) · [Misses and immunity](combat-state.md#check-for-a-miss-after-launch)
- [Automatic combat](gameplay/automatic-combat.md) · [Preview the next spell](gameplay/rotations.md) · [Rest between fights](gameplay/automatic-combat.md#rest-between-fights) · [Time limits](gameplay/automatic-combat.md#bound-an-automatic-fight) · [Kill results](gameplay/automatic-combat.md#check-the-result-of-automatic-combat)
- [Casting and interrupts](gameplay/casting.md) · [Aim a spell](gameplay/casting.md#select-a-unit-and-aim-a-spell) · [Approach a spell target](gameplay/casting.md#approach-a-spell-target) · [Watch a cast](gameplay/casting.md#watch-another-unit-cast) · [Interrupt a spell](gameplay/casting.md#confirm-an-interrupt)
- [Spell costs and cooldowns](gameplay/spell-costs.md) · [Runes](gameplay/spell-costs.md#death-knight-runes) · [Combo points](gameplay/spell-costs.md#check-combo-points) · [Spell equipment](gameplay/spell-costs.md#check-spell-equipment) · [Charges](gameplay/spell-costs.md#check-skill-charges)
- [Auras](gameplay/auras.md) · [Movement control](gameplay/auras.md#wait-for-movement-control) · [Resume after fear](travel.md#resume-walking-after-fear) · [Dispels and spell steals](gameplay/auras.md#confirm-a-dispel-or-spell-steal)
- [Spell details and range](gameplay/spell-info.md) · [Facing](gameplay/spell-info.md#check-facing-and-position) · [Aura checks](gameplay/spell-info.md#check-aura-requirements) · [Control checks](gameplay/spell-info.md#check-control-effects-before-casting) · [Stance and stealth](gameplay/spell-info.md#check-stance-and-stealth) · [Casting area](gameplay/spell-info.md#check-the-casting-area)- [Hunter pets](hunter-pets.md) · [Pet position and resources](hunter-pets.md#check-pet-position-and-resources) · [Shaman totems](gameplay/totems.md) · [Death and recovery](death-recovery.md) · [Spirit release](death-recovery.md#track-spirit-release) · [Dungeon corpse runs](death-recovery.md#return-through-an-instance-entrance) · [Durability after death](death-recovery.md#check-durability-after-death)
- [Battle Pet Journal](battle-pet-journal.md) · [Filter owned pets](battle-pet-journal.md#find-a-pet-in-your-journal) · [Find a wild pet](wild-pet-battle.md#choose-a-wild-pet) · [Find missing species](wild-pet-battle.md#find-species-missing-from-the-journal) · [Wild pet battles](wild-pet-battle.md) · [Resolve a refused start](wild-pet-battle.md#resolve-a-refused-start) · [Catch a rare pet](gameplay/pet-capture.md)
- [Compare attacks](wild-pet-battle.md#compare-attacks-before-moving) · [Battlefield layout](wild-pet-battle.md#read-the-battlefield-layout) · [Rounds and results](wild-pet-battle.md#check-a-round-or-result) · [Initiative](wild-pet-battle.md#check-which-team-moves-first) · [Choose a move](wild-pet-battle.md#choose-a-move) · [Round log](wild-pet-battle.md#read-the-battle-log) · [Damage types](wild-pet-battle.md#check-damage-types) · [Active effects](wild-pet-battle.md#check-active-effects)
- [Professions](professions.md) · [Preview a batch](professions.md#preview-a-batch) · [Materials and tools](gameplay/spell-info.md#check-materials-and-tools) · [Find a forge or fire](gameplay/spell-info.md#find-a-forge-or-other-spell-focus) · [Fishing](fishing.md) · [Archaeology](archaeology.md)

## Travel

- [Find your location](travel/locations.md) · [Check your phase](travel/locations.md#check-your-phase) · [Scout with a spell](travel/locations.md#scout-with-a-spell)
- [Exploration progress](travel/locations.md#check-exploration-progress) · [Convert a map pin](travel/locations.md#convert-a-guides-coordinates)
- [Plan a route](travel.md) · [Walk to coordinates](travel.md#walk-to-coordinates) · [Wait for travel](travel.md#face-a-direction-or-wait-for-travel)
- [Breath and fatigue](travel/environment.md) · [Weather](travel/environment.md#weather) · [Environmental damage](travel/environment.md#check-environmental-damage)
- [Enter a portal](travel.md#walk-through-a-local-portal) · [Swim](travel.md#open-water-movement) · [Check movement forces](travel/movement-forces.md) · [Knockbacks](travel/movement-forces.md#instant-knockbacks) · [Jump on foot](travel/movement-forces.md#jump-on-foot) · [Strafe or back up](travel/movement-forces.md#step-without-turning)
- [Ride a mount](travel/mounts.md#mounts-and-riding) · [Fly a mount](travel/mounts.md#flying-mounts) · [Fly from an inn](travel/indoor-takeoff.md) · [Use a flight master](npc-services.md#flight-masters) · [Return home](npc-services.md#hearthstone)
- [Death Gate](travel/death-gate.md) · [Capital portals for death knights](travel/death-gate.md#deliver-a-letter-to-a-capital) · [Acherus floor transfers](travel.md#acherus-floor-transfers) · [Fly back to the roof](travel/acherus.md)
- [World portals and dialogue routes](travel/world-portals.md) · [Ships, elevators and quest transport](travel/transport-quests.md)
- [Transport schedules](travel.md#scheduled-transport-data) · [Board a ship or zeppelin](travel.md#taking-a-scheduled-transport) · [Control a vehicle](vehicles.md)

## Groups, instances and PvP

- [Groups and raids](group.md) · [Roles](group.md#choose-your-group-role) · [Ready checks](group.md#ready-checks)
- [Teammates in combat](gameplay/group-combat.md) · [Party and role targets](gameplay/group-combat.md#target-a-party-slot-or-role) · [Group health and damage](gameplay/group-combat.md#check-the-group-in-combat) · [Assist a teammate](gameplay/group-combat.md#assist-a-teammate) · [Keep a focus](gameplay/group-combat.md#keep-a-focus)
- [Minimap pings](group.md#read-or-send-a-minimap-ping) · [Ground markers](group.md#place-a-ground-marker)
- [Dungeon and raid guides by expansion](instances/README.md) · [Pandaria boss mechanics](instances/README.md#mists-of-pandaria)
- [Dungeon bosses](instances/dungeon-bosses.md) · [Mogu'shan Vaults](instances/mogushan-vaults.md) · [Heart of Fear](instances/heart-of-fear.md) · [Other raid bosses](instances/raid-bosses.md)
- [Dungeon checkpoints and passages](instances/dungeon-travel.md) · [Raid shortcuts and teleporters](instances/raid-travel.md)
- [Difficulty and resets](instances/lockouts.md) · [Instance exit warning](instances/lockouts.md#check-an-instance-exit-warning) · [Reset schedule](instances/lockouts.md#check-the-scheduled-reset) · [Instance lockouts](instances/lockouts.md#instance-lockouts) · [Save notices](instances/lockouts.md#read-instance-save-notices)
- [Dungeon Finder](dungeon-finder.md) · [Replacement offers](dungeon-finder.md#check-for-a-replacement-offer) · [Removal votes](dungeon-finder.md#vote-to-remove-a-member)
- [Challenge mode](challenge-mode.md) · [Scenarios](scenarios.md) · [Proving Grounds](scenarios.md#proving-grounds)
- [PvP](pvp.md) · [Player duels](gameplay/duels.md)
- [Outdoor PvP](gameplay/outdoor-pvp.md) · [Leave an outdoor battlefield](gameplay/outdoor-pvp.md#leave-an-outdoor-battlefield)
- [Battleground and arena queues](instances/battlegrounds.md) · [Battleground objectives](instances/battleground-objectives.md) · [Arena opponents, pickups and hazards](instances/arenas.md)

## Items and equipment

- [Loot and rewards](loot.md) · [Bags](bags.md) · [Space for one item](bags.md#check-space-for-one-item) · [Personal bank](bank.md) · [Void storage](void-storage.md)
- [Equipment](equipment.md) · [Repair costs](equipment.md#repairs) · [Item set bonuses](gameplay/item-sets.md) · [Sockets](item-sockets.md) · [Enchantments](enchantments.md)
- [Reforging](reforging.md) · [Upgrades](item-upgrades.md) · [Transmogrification](transmog.md)

## Economy

- [Currencies](currencies.md) · [Merchants](gameplay/merchants.md#merchants) · [Player trading](trade.md) · [Mail](mail.md) · [Mailbox NPCs](mail.md#use-a-mailbox-npc)
- [Auction house](auction-house.md) · [Browse by cursor](auction-house.md#browse-by-server-cursor) · [Black market](black-market.md)

## Social and guilds

- [Contacts and chat](contacts.md) · [Calendar](calendar.md) · [Guild Finder](guild-finder.md)
- [Guild charters](guild-charter.md) · [Guild administration](guild-administration.md) · [Guild bank](guild-bank.md)

## Playtests

- [Portals, scheduled travel and quest routes](playtests/travel.md)
- [Battleground, arena and outdoor PvP checks](playtests/pvp.md)
- [Aldric's player session](playtests/2026-12-08-aldric.md) · [Wild pet capture and relog](wild-pet-battle.md#live-check--2026-12-08)
