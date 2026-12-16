# WoWCli documentation

**[Find quests](quest-discovery.md) · [Combat](combat-state.md) · [Plan a route](travel.md)**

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

[Client and plugins](#client-and-plugins) · [Gameplay](#gameplay) · [Travel](#travel) · [Groups and PvP](#groups-instances-and-pvp) · [Items](#items-and-equipment) · [Professions](#professions) · [Economy](#economy) · [Pets](#pets) · [Social](#social-and-guilds) · [Playtests](#playtests)

## Client and plugins

- [Choose a character](client/characters.md) · [Login selectors](client/characters.md#choose-a-login-character) · [Required rename](client/characters.md#complete-a-required-rename)
- [Race and class combinations](client/characters.md#check-race-and-class-combinations) · [Preview a name](client/characters.md#preview-a-name) · [Add a character while playing](client/characters.md#create-during-a-session)
- [Interactive commands](../README.md#interactive-gameplay) · [Script steps](../README.md#step-verbs) · [Wait for state or events](client/waiting.md) · [Connection recovery](client/session-recovery.md) · [Realm notices](client/session-recovery.md#realm-notices)
- [Plugin development](client/plugins.md) · [个人插件入门与示例](../plugins_local/README.md)
- [Static client data](../README.md#static-client-data) · [Realm hotfixes](client/realm-data.md) · [Navigation data](../README.md#prepare-navigation-data) · [Detour tools](../navpath/README.md)

## Gameplay

- [Find and complete quests](quest-discovery.md) · [Read a quest dialog](gameplay/quest-dialog.md) · [Find turn-ins](quest-discovery.md#find-quest-turn-ins)
- [Quest items and world objects](gameplay/quest-items.md) · [Use a quest item on approach](gameplay/quest-items.md#approach-a-target-with-a-quest-item) · [Collect items](gameplay/quest-items.md#collect-quest-objects)
- [Track and share quests](gameplay/quest-progress.md) · [Wait for one objective](gameplay/quest-progress.md#wait-for-one-objective)
- [Talk to NPCs](gameplay/gossip.md) · [Escort an NPC](gameplay/escort.md) · [Use NPC services](gameplay/npc-services.md)
- [Character sheet](gameplay/character-sheet.md) · [Experience](gameplay/character-sheet.md#experience-and-level-gains) · [Server time](gameplay/character-sheet.md#server-time-and-the-daily-quest-reset) · [Spellbook and action bar](gameplay/character-sheet.md#spellbook-and-action-bar)
- [Talents and specializations](gameplay/talents.md) · [Glyphs](gameplay/talents.md#learn-a-glyph) · [Achievements](gameplay/achievements.md) · [Reputation](gameplay/reputation.md)
- [Combat](combat-state.md) · [Melee auto-attacks](combat-state.md#check-melee-auto-attacks) · [Ranged auto-attacks](combat-state.md#stop-ranged-auto-attacks) · [Creature threat](combat-state.md#read-creature-threat) · [Misses and immunity](combat-state.md#check-for-a-miss-after-launch)
- [Automatic combat](gameplay/automatic-combat.md) · [Preview the next spell](gameplay/rotations.md) · [Rest between fights](gameplay/automatic-combat.md#rest-between-fights) · [Time limits](gameplay/automatic-combat.md#bound-an-automatic-fight) · [Kill results](gameplay/automatic-combat.md#check-the-result-of-automatic-combat)
- [Casting and interrupts](gameplay/casting.md) · [Aim a spell](gameplay/casting.md#select-a-unit-and-aim-a-spell) · [Creature reactions](gameplay/casting.md#check-a-creatures-reaction) · [Approach a spell target](gameplay/casting.md#approach-a-spell-target)
- [Watch a cast](gameplay/casting.md#watch-another-unit-cast) · [Interrupt a spell](gameplay/casting.md#confirm-an-interrupt)
- [Spell costs and cooldowns](gameplay/spell-costs.md) · [Runes](gameplay/spell-costs.md#death-knight-runes) · [Combo points](gameplay/spell-costs.md#check-combo-points) · [Spell equipment](gameplay/spell-costs.md#check-spell-equipment) · [Charges](gameplay/spell-costs.md#check-skill-charges)
- [Auras](gameplay/auras.md) · [Crowd control](gameplay/auras.md#control-one-creature) · [Creature knockbacks](gameplay/auras.md#knock-back-nearby-creatures) · [Movement control](gameplay/auras.md#wait-for-movement-control) · [Resume after fear](travel.md#resume-walking-after-fear) · [Cleanse a teammate](gameplay/auras.md#cleanse-a-teammate) · [Mass Dispel](gameplay/auras.md#place-mass-dispel) · [Dispels and spell steals](gameplay/auras.md#confirm-a-dispel-or-spell-steal)
- [Spell details and range](gameplay/spell-info.md) · [Facing](gameplay/spell-info.md#check-facing-and-position) · [Aura checks](gameplay/spell-info.md#check-aura-requirements)
- [Control checks](gameplay/spell-info.md#check-control-effects-before-casting) · [Stance and stealth](gameplay/spell-info.md#check-stance-and-stealth) · [Casting area](gameplay/spell-info.md#check-the-casting-area) · [Shaman totems](gameplay/totems.md)
- [Healthstones and Soulwells](gameplay/healthstone.md) · [Conjured food and Refreshment Tables](gameplay/conjured-food.md)
- [Leap of Faith](gameplay/leap-of-faith.md) · [Intervene and Safeguard](gameplay/intervene.md)
- [Escape combat](gameplay/combat-escape.md) · [Camouflage and Shroud](gameplay/concealment.md) · [Raid debuffs on an enemy](gameplay/raid-debuffs.md) · [Ring of Frost](gameplay/ring-of-frost.md) · [Solar Beam](gameplay/solar-beam.md) · [Shadowfury](gameplay/shadowfury.md) · [Mortal Coil](gameplay/mortal-coil.md) · [Havoc](gameplay/havoc.md) · [Shadowburn](gameplay/shadowburn.md) · [Fire and Brimstone](gameplay/fire-and-brimstone.md) · [Soul Swap](gameplay/soul-swap.md) · [Seed of Corruption](gameplay/seed-of-corruption.md)
- [Resurrect a teammate](gameplay/party-resurrection.md) · [Soulstone](gameplay/party-resurrection.md#store-a-soulstone-or-resurrect-with-it) · [Party and raid buffs](gameplay/raid-buffs.md) · [Raid haste](gameplay/raid-haste.md) · [Raid defenses](gameplay/raid-defense.md) · [Tank taunts](gameplay/taunt.md) · [Vigilance](gameplay/vigilance.md) · [Warrior banners](gameplay/war-banners.md)
- [Healing](gameplay/healing.md) · [Group healing](gameplay/healing.md#heal-a-group-around-a-teammate) · [Holy Prism](gameplay/holy-prism.md) · [Light's Hammer](gameplay/lights-hammer.md) · [Lightwell](gameplay/lightwell.md) · [Ground healing](gameplay/healing.md#place-ground-healing) · [Wild Mushroom](gameplay/wild-mushroom.md) · [Channeled healing](gameplay/healing.md#track-channeled-healing) · [Damage shields](gameplay/healing.md#apply-and-monitor-damage-shields) · [Spirit Shell](gameplay/spirit-shell.md) · [Atonement](gameplay/atonement.md) · [Void Shift](gameplay/void-shift.md) · [Prayer of Mending](gameplay/prayer-of-mending.md) · [Earth Shield](gameplay/earth-shield.md) · [Renewing Mist and Uplift](gameplay/mistweaver.md) · [Beacon of Light](gameplay/beacon-of-light.md) · [Sacred Shield](gameplay/sacred-shield.md) · [Divine Protection](gameplay/divine-protection.md) · [Divine Shield](gameplay/divine-shield.md) · [Ice Block](gameplay/ice-block.md) · [Deterrence](gameplay/deterrence.md) · [Unending Resolve](gameplay/unending-resolve.md) · [Twilight Ward](gameplay/twilight-ward.md) · [Sacrificial Pact](gameplay/sacrificial-pact.md) · [Dark Bargain](gameplay/dark-bargain.md) · [Evasion and Die by the Sword](gameplay/melee-defense.md) · [Cloak of Shadows](gameplay/cloak-of-shadows.md) · [Diffuse Magic](gameplay/diffuse-magic.md) · [Dampen Harm](gameplay/dampen-harm.md) · [Touch of Karma](gameplay/touch-of-karma.md) · [Zen Meditation](gameplay/zen-meditation.md) · [Storm, Earth, and Fire](gameplay/storm-earth-fire.md) · [Health Funnel](gameplay/health-funnel.md) · [Drain Life](gameplay/drain-life.md) · [Drain Soul](gameplay/drain-soul.md) · [Malefic Grasp](gameplay/malefic-grasp.md) · [Haunt](gameplay/haunt.md) · [Affliction damage over time](gameplay/affliction-dots.md) · [Dark Soul](gameplay/dark-soul.md) · [Metamorphosis](gameplay/metamorphosis.md) · [Hand of Gul'dan](gameplay/hand-of-guldan.md) · [Hellfire and Immolation Aura](gameplay/hellfire.md) · [Burning Rush](gameplay/burning-rush.md) · [Void Ray](gameplay/void-ray.md) · [Shadow Bolt](gameplay/shadow-bolt.md) · [Soul Fire](gameplay/soul-fire.md) · [Chaos Bolt](gameplay/chaos-bolt.md) · [Conflagrate and Incinerate](gameplay/ember-builders.md) · [Rain of Fire](gameplay/rain-of-fire.md) · [Immolate](gameplay/immolate.md) · [Fel Flame](gameplay/fel-flame.md) · [Doom](gameplay/doom.md) · [Imp Swarm](gameplay/imp-swarm.md) · [Life Tap](gameplay/life-tap.md) · [Ember Tap](gameplay/ember-tap.md) · [Mend Pet](gameplay/mend-pet.md) · [Cold Snap](gameplay/cold-snap.md) · [Evocation](gameplay/evocation.md) · [Rune of Power](gameplay/rune-of-power.md) · [Incanter's Ward](gameplay/incanters-ward.md) · [Ice Barrier](gameplay/ice-barrier.md) · [Temporal Shield](gameplay/temporal-shield.md) · [Alter Time](gameplay/alter-time.md) · [Mirror Image](gameplay/mirror-image.md) · [Frozen Orb](gameplay/frozen-orb.md) · [Vampiric Embrace](gameplay/vampiric-embrace.md) · [Paladin Hands](gameplay/paladin-hand.md) · [Guardian Spirit](gameplay/guardian-spirit.md) · [Pain Suppression](gameplay/pain-suppression.md) · [Ironbark](gameplay/ironbark.md) · [Anti-Magic Shell](gameplay/anti-magic-shell.md) · [Anti-Magic Zone](gameplay/anti-magic-zone.md) · [Power Word: Barrier](gameplay/power-word-barrier.md) · [Vampiric Blood](gameplay/vampiric-blood.md)
- [Death and recovery](gameplay/death-recovery.md) · [Spirit release](gameplay/death-recovery.md#track-spirit-release) · [Dungeon corpse runs](gameplay/death-recovery.md#return-through-an-instance-entrance) · [Durability after death](gameplay/death-recovery.md#check-durability-after-death)

## Travel

- [Find your location](travel/locations.md) · [Check your phase](travel/locations.md#check-your-phase) · [Scout with a spell](travel/locations.md#scout-with-a-spell)
- [Exploration progress](travel/locations.md#check-exploration-progress) · [Convert a map pin](travel/locations.md#convert-a-guides-coordinates)
- [Plan a route](travel.md) · [Walk to coordinates](travel.md#walk-to-coordinates) · [Wait for travel](travel.md#face-a-direction-or-wait-for-travel)
- [Breath and fatigue](travel/environment.md) · [Weather](travel/environment.md#weather) · [Environmental damage](travel/environment.md#check-environmental-damage)
- [Enter a portal](travel.md#walk-through-a-local-portal) · [Swim](travel.md#open-water-movement) · [Check movement forces](travel/movement-forces.md)
- [Knockbacks](travel/movement-forces.md#instant-knockbacks) · [Jump on foot](travel/movement-forces.md#jump-on-foot) · [Strafe or back up](travel/movement-forces.md#step-without-turning)
- [Ride a mount](travel/mounts.md#mounts-and-riding) · [Fly a mount](travel/mounts.md#flying-mounts) · [Fly from an inn](travel/indoor-takeoff.md) · [Use a flight master](gameplay/npc-services.md#flight-masters) · [Return home](gameplay/npc-services.md#hearthstone)
- [Mage city travel](travel/mage-travel.md)
- [Zen Pilgrimage](travel/zen-pilgrimage.md) · [Transcendence](travel/transcendence.md) · [Demonic Circle](travel/demonic-circle.md) · [Demonic Gateway](travel/demonic-gateway.md) · [Blink](travel/blink.md)
- [Death Gate](travel/death-gate.md) · [Capital portals for death knights](travel/death-gate.md#deliver-a-letter-to-a-capital) · [Acherus floor transfers](travel.md#acherus-floor-transfers) · [Fly back to the roof](travel/acherus.md)
- [World portals and dialogue routes](travel/world-portals.md) · [Ships, elevators and quest transport](travel/transport-quests.md)
- [Transport schedules](travel.md#scheduled-transport-data) · [Board a ship or zeppelin](travel.md#taking-a-scheduled-transport) · [Control a vehicle](travel/vehicles.md)

## Groups, instances and PvP

- [Groups and raids](gameplay/group.md) · [Roles](gameplay/group.md#choose-your-group-role) · [Ready checks](gameplay/group.md#ready-checks)
- [Teammates in combat](gameplay/group-combat.md) · [Party and role targets](gameplay/group-combat.md#target-a-party-slot-or-role) · [Group health and damage](gameplay/group-combat.md#check-the-group-in-combat) · [Assist a teammate](gameplay/group-combat.md#assist-a-teammate) · [Keep a focus](gameplay/group-combat.md#keep-a-focus)
- [Minimap pings](gameplay/group.md#read-or-send-a-minimap-ping) · [Ground markers](gameplay/group.md#place-a-ground-marker)
- [Encounter Journal](instances/encounter-journal.md)
- [Dungeon and raid guides by expansion](instances/README.md) · [Pandaria boss mechanics](instances/README.md#mists-of-pandaria)
- [Dungeon bosses](instances/dungeon-bosses.md) · [Mogu'shan Vaults](instances/mogushan-vaults.md) · [Heart of Fear](instances/heart-of-fear.md) · [Other raid bosses](instances/raid-bosses.md)
- [Dungeon checkpoints and passages](instances/dungeon-travel.md) · [Raid shortcuts and teleporters](instances/raid-travel.md)
- [Difficulty and resets](instances/lockouts.md) · [Instance exit warning](instances/lockouts.md#check-an-instance-exit-warning) · [Reset schedule](instances/lockouts.md#check-the-scheduled-reset)
- [Instance lockouts](instances/lockouts.md#instance-lockouts) · [Save notices](instances/lockouts.md#read-instance-save-notices)
- [Dungeon Finder](instances/dungeon-finder.md) · [Replacement offers](instances/dungeon-finder.md#check-for-a-replacement-offer) · [Removal votes](instances/dungeon-finder.md#vote-to-remove-a-member)
- [Challenge mode](instances/challenge-mode.md) · [Scenarios](instances/scenarios.md) · [Proving Grounds](instances/scenarios.md#proving-grounds)
- [PvP](gameplay/pvp.md) · [Player duels](gameplay/duels.md)
- [Outdoor PvP](gameplay/outdoor-pvp.md) · [Leave an outdoor battlefield](gameplay/outdoor-pvp.md#leave-an-outdoor-battlefield)
- [Battleground and arena queues](instances/battlegrounds.md) · [Battleground objectives](instances/battleground-objectives.md) · [Arena opponents, pickups and hazards](instances/arenas.md)

## Items and equipment

- [Loot and rewards](items/loot.md) · [Bags](items/bags.md) · [Space for one item](items/bags.md#check-space-for-one-item) · [Personal bank](items/bank.md) · [Void storage](items/void-storage.md)
- [Equipment](items/equipment.md) · [Repair costs](items/equipment.md#repairs) · [Item set bonuses](items/item-sets.md) · [Sockets](items/item-sockets.md) · [Enchantments](items/enchantments.md)
- [Reforging](items/reforging.md) · [Upgrades](items/item-upgrades.md) · [Transmogrification](items/transmog.md)

## Professions

- [Professions](professions/README.md) · [Preview a batch](professions/README.md#preview-a-batch) · [Materials and tools](gameplay/spell-info.md#check-materials-and-tools) · [Find a forge or fire](gameplay/spell-info.md#find-a-forge-or-other-spell-focus)
- [Fishing](professions/fishing.md) · [Archaeology](professions/archaeology.md)

## Economy

- [Currencies](economy/currencies.md) · [Merchants](economy/merchants.md#merchants) · [Player trading](economy/trade.md) · [Mail](economy/mail.md) · [Mailbox NPCs](economy/mail.md#use-a-mailbox-npc)
- [Auction house](economy/auction-house.md) · [Browse by cursor](economy/auction-house.md#browse-by-server-cursor) · [Black market](economy/black-market.md)

## Pets

- [Hunter pets](pets/hunter-pets.md) · [Pet position and resources](pets/hunter-pets.md#check-pet-position-and-resources)
- [Battle Pet Journal](pets/battle-pet-journal.md) · [Filter owned pets](pets/battle-pet-journal.md#find-a-pet-in-your-journal) · [Find a wild pet](pets/wild-pet-battle.md#choose-a-wild-pet) · [Find missing species](pets/wild-pet-battle.md#find-species-missing-from-the-journal)
- [Wild pet battles](pets/wild-pet-battle.md) · [Resolve a refused start](pets/wild-pet-battle.md#resolve-a-refused-start) · [Catch a rare pet](pets/pet-capture.md)
- [Compare attacks](pets/wild-pet-battle.md#compare-attacks-before-moving) · [Battlefield layout](pets/wild-pet-battle.md#read-the-battlefield-layout) · [Rounds and results](pets/wild-pet-battle.md#check-a-round-or-result) · [Initiative](pets/wild-pet-battle.md#check-which-team-moves-first)
- [Choose a move](pets/wild-pet-battle.md#choose-a-move) · [Round log](pets/wild-pet-battle.md#read-the-battle-log) · [Damage types](pets/wild-pet-battle.md#check-damage-types) · [Active effects](pets/wild-pet-battle.md#check-active-effects)

## Social and guilds

- [Contacts and chat](social/contacts.md) · [Calendar](social/calendar.md) · [Guild Finder](social/guild-finder.md)
- [Guild charters](social/guild-charter.md) · [Guild administration](social/guild-administration.md) · [Guild bank](social/guild-bank.md)

## Playtests

- [Portals, scheduled travel and quest routes](playtests/travel.md)
- [Battleground, arena and outdoor PvP checks](playtests/pvp.md)
- [Aldric's player session](playtests/2026-12-08-aldric.md) · [Wild pet capture and relog](pets/wild-pet-battle.md#live-check--2026-12-08)
