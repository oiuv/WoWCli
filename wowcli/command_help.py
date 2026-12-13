"""Searchable in-game commands and their repository guides."""

from difflib import get_close_matches
import re

from wowcli.gameplay import unit_references


COMMAND_HELP = {
    "Session": ["help [topics|TOPIC|COMMAND]", "help docs [WORDS [page=N]] [show=N]", "state", "wait SECONDS",
                "characters [refresh]", "character-switch NAME_OR_GUID", "create NAME RACE CLASS [GENDER]",
                "character-options [race=ID] [class=ID]",
                "server-notices [limit=N]", "resume", "plugins", "exit",
                "relog [wait=SECONDS]", "wait-level LEVEL [timeout=SECONDS]"],
    "Quests": ["quest-nearby [RADIUS]", "quest-list NPC_ENTRY", "quest-info QUEST_ID",
               "quest-track [QUEST_ID|off]", "quest-choice [pve|pvp confirm=1]",
               "quest-journal [QUEST_ID]", "quest-turnins [QUEST_ID ...]", "quest-poi QUEST_ID", "quest-go QUEST_ID [OBJECTIVE_INDEX]",
               "quest-from-item ENTRY|ITEM_GUID [accept=QUEST_ID]", "quest-from-item BAG SLOT [accept=QUEST_ID]",
               "quest-item QUEST_ID", "quest-use QUEST_ID [GUID|self|at=X,Y,Z] [timeout=SECONDS]",
               "accept GIVER_ENTRY QUEST_ID", "abandon QUEST_ID [timeout=SECONDS]",
               "quest-offer GIVER_ENTRY QUEST_ID [go=1]", "quest-claim QUEST_ID [ITEM_ID]",
               "quest-share QUEST_ID", "quest-share-state", "quest-share-accept [QUEST_ID]",
               "quest-share-decline [QUEST_ID]", "scene status | complete [INSTANCE_ID] | skip [INSTANCE_ID]",
               "accept-go ENTRY QUEST_ID", "turnin ENTRY QUEST_ID [reward=INDEX] [go=1]",
               "turnin-go ENTRY QUEST_ID [reward=INDEX]", "choose-reward [INDEX]",
               "collect ITEM_ENTRY count=N [from=ENTRY [rest=SECONDS]|go=ENTRY] [quest=ID] [timeout=SECONDS]", "quest-log",
               "wait-quest QUEST_ID complete|rewarded|accepted [timeout=SECONDS]"],
    "Character": ["character-stats", "played-time", "server-time", "experience [limit=N]", "inventory-state [expiring]", "talents", "talent-learn TALENT_ID",
                  "talent-unlearn TALENT_ID [confirm=1]", "glyphs", "glyph-learn ITEM_ID",
                  "glyph-apply SPELL_ID [SLOT]", "glyph-clear SLOT [confirm=1]", "professions", "profession-unlearn SKILL_ID [confirm=1]",
                  "profession-specializations [SKILL_ID]", "profession-spec-unlearn SPELL_ID [confirm=1]",
                  "profession-inspect NAME_OR_GUID SKILL_ID [spell=RECIPE_ID]",
                  "profession-recipes SKILL_ID [spell=ID]", "craft SPELL_ID [count=N]", "combat-state [GUID]", "cooldowns [item=ID|spell=ID]",
                  "cooldown-modifiers [spell=ID|category=ID]", "spell-info SPELL_ID [NAME_OR_GUID]",
                  "spell-cost SPELL_ID", "spell-charges [spell=ID|category=ID]", "combat-log [GUID|all] [limit=N] [type=damage|heal|kill|summon]",
                  "kill ENTRY [guid=GUID|rest=SECONDS] [count=N] [quest=Q] [loot=1] [timeout=SECONDS]",
                  "threat [GUID] [wait=SECONDS] | threat all", "cast SPELL_ID [GUID]",
                  "cast-confirm SPELL_ID [GUID|at=X,Y,Z] [timeout=SECONDS]", "cast-state [NAME_OR_GUID] [wait=SECONDS]",
                  "nearby-casts [range=YARDS]", "cast-stop [SPELL_ID]", "interrupts",
                  "interrupt SPELL_ID NAME_OR_GUID [if-spell=ID] [wait=SECONDS]",
                  "auras [NAME_OR_GUID] [helpful|harmful] [mine] [spell=ID] [dispel=TYPE] [wait=SECONDS|wait-gone=SECONDS]",
                  "dispels", "dispel SPELL_ID NAME_OR_GUID [if-aura=ID]",
                  "aura-cancel SPELL_ID_OR_NAME", "totems", "totem-dismiss SLOT [guid=GUID]", "face-target GUID",
                  "reputation [NAME_OR_ID|index=N|all=1]", "reputation-watch [NAME_OR_ID|index=N|off]",
                  "reputation-flag NAME_OR_ID|index=N war|inactive on|off", "reputation-reactions",
                  "currencies [NAME_OR_ID]", "currency-flag NAME_OR_ID backpack|inactive on|off",
                  "achievements [ID_OR_NAME]",
                  "achievement-info ACHIEVEMENT_ID", "achievement-progress [CRITERION_ID]",
                  "specializations", "spec-select ID_OR_NAME", "spec-switch primary|secondary|0|1",
                  "respec-confirm talents|specialization COST_COPPER", "loot-spec [current|ID_OR_NAME]",
                  "spellbook [NAME_OR_ID]", "action-bar [SLOT]", "action-set SLOT SPELL_ID", "action-clear SLOT",
                  "action-cast SLOT [GUID] [timeout=SECONDS]",
                  "spec [TAB]", "target NAME_OR_GUID|self|clear", "target-state [NAME_OR_GUID]",
                  "assist [NAME_OR_GUID]", "focus [NAME_OR_GUID|@target|clear]", "select-nearest ENTRY",
                  "attack GUID", "attack-stop [wait=SECONDS]", "attack-state [NAME_OR_GUID] [wait=SECONDS]",
                  "attack-confirm NAME_OR_GUID [timeout=SECONDS]",
                  "auto-repeat-state [NAME_OR_GUID] [wait=SECONDS]", "auto-repeat-stop",
                  "cast-on SPELL_ID ENTRY [range=R] [min=M] [go=1]", "cast-at SPELL_ID X,Y,Z",
                  "probe-attack ENTRY at=X,Y,Z [seconds=S]", "react SECONDS map=KEY:SPELL,... [until=COND]",
                  "rest [full=F] [max=S]"],
    "Navigation": ["location", "map-zones [NAME_OR_ID]", "map-point ZONE_ID X,Y [map=ID]",
                   "exploration [ZONE_ID] [missing=1] [map=ID] [chart=ID]", "area-info AREA_ID",
                   "nearby [RADIUS] [kind=unit|player|go|area-trigger] [entry=ID] [limit=N] [from=player|focus]", "goto-path X,Y,Z [map=ID] [range=R] [preview=1] [timeout=S] [stuck=S] [walk=1|swim=1]",
                   "faction-select horde|alliance", "travel-route MAP_ID [X,Y,Z|checkpoint|window|throne]", "travel-to MAP_ID [X,Y,Z|checkpoint|window|throne] [timeout=SECONDS]", "transports [ENTRY]", "transport-take ENTRY MAP_ID|dock=NODE|quest=ID|npc=ENTRY|board|depart [timeout=SECONDS]", "npc-services [RADIUS]", "trainer-list NPC_ENTRY", "trainer-learn NPC_ENTRY SPELL_ID",
                   "taxi-status NPC_ENTRY", "taxi-learn NPC_ENTRY", "taxi-list NPC_ENTRY", "taxi-route NPC_ENTRY NODE_ID_OR_NAME",
                   "taxi-take NPC_ENTRY NODE_ID_OR_NAME", "home-location", "bind-home NPC_ENTRY",
                   "hearthstone [timeout=SECONDS]", "death-gate [timeout=SECONDS]",
                   "step left|right|back|forward YARDS [preview=1]",
                   "jump [forward] [preview=1]", "movement-force [wait=SECONDS|wait-gone=SECONDS]",
                   "mounts [SPELL_ID_OR_NAME]", "mount-state", "mount SPELL_ID_OR_NAME", "dismount",
                   "fly-state", "fly-takeoff [HEIGHT] [timeout=SECONDS]", "fly-to X,Y,Z [timeout=SECONDS]",
                   "fly-land [timeout=SECONDS]", "fly-route [MAP_ID] X,Y",
                   "fly-travel [MAP_ID] X,Y [mount=SPELL_ID] [timeout=SECONDS]",
                   "creature-info ENTRY", "object-info ENTRY", "object-read ENTRY|OBJECT_GUID", "objects [ENTRY]",
                   "goto-npc ENTRY [range=R] [near=X,Y,Z] [wait=S]",
                   "goto-go ENTRY [range=R] [near=X,Y,Z] [wait=S]", "swim-to X,Y,Z [timeout=SECONDS]",
                   "wait-map MAP_ID [timeout=SECONDS]", "face RADIANS",
                   "hold X,Y,Z seconds=S [fight=1] [entries=A,B] [radius=R] [until=COND]",
                   "follow ENTRY [range=R] [until=COND] [fight=1] [avoid=ENTRY:R]",
                   "leave-camp [entries=A,B] [radius=R] [dist=D]", "quest-ride QUEST_ID [timeout=SECONDS]",
                   "select-faction horde|alliance"],
    "Escort": ["escort-track NPC_GUID|off [quest=QUEST_ID]", "escort-state",
               "escort-follow [range=YARDS] [timeout=SECONDS] [lost=SECONDS] [fight=0|1]"],
    "Vehicles": ["vehicle-state", "spellclick ENTRY [vehicle=1]",
                 "vehicle-seats [GUID]",
                 "vehicle-board NAME|GUID [timeout=SECONDS]",
                 "vehicle-seat SEAT|next|prev [timeout=SECONDS]",
                 "vehicle-eject NAME|GUID [confirm=1]",
                 "vehicle-flight-state", "vehicle-fly X,Y,Z [timeout=SECONDS]",
                 "joust status|lance|mount [GUID]|defend", "joust challenge ENTRY_OR_GUID [timeout=SECONDS]",
                 "joust strike thrust|shield-breaker|charge [duel|charge]",
                 "vehicle-cast SLOT|SPELL [target=ENTRY] [at=X,Y,Z] [wait=SECONDS]", "vehicle-exit",
                 "vehicle-wait [on|off] [timeout=SECONDS]"],
    "Food and drink": ["refreshments [food|drink]", "eat [ITEM_ID_OR_NAME]", "drink [ITEM_ID_OR_NAME]"],
    "Posture": ["posture", "sit", "stand", "kneel", "sleep"],
    "Emotes": ["emotes [NAME_OR_ID]", "emote NAME_OR_ID [TARGET_GUID|self]"],
    "NPC conversations": ["gossip-open ENTRY [go=1]", "gossip-menu",
                          'gossip-choose ID|text="TEXT" [revision=N] [code="TEXT"]',
                          "talk ENTRY [option=TEXT] [go=1]", "use-go ENTRY [loot=1] [quest=ID]"],
    "Merchants": ["vendor-list NPC_ENTRY", "buy NPC_ENTRY ITEM_ID [slot=N] [count=N]",
                  "vendor-sell NPC_ENTRY BAG SLOT COUNT", "vendor-buyback-list NPC_ENTRY",
                  "vendor-buyback NPC_ENTRY SLOT", "vendor-refund ITEM_GUID [confirm=1]",
                  "sell VENDOR_ENTRY junk [except=A,B] [preview=1]",
                  "sell VENDOR_ENTRY items=A,B [except=A,B] [preview=1]",
                  "sell VENDOR_ENTRY all [except=A,B] [preview=1]"],
    "Auction house": [
        "auction-search AUCTIONEER_ENTRY [NAME] [offset=N] [quality=N] [usable=0|1]",
        "auction-scan AUCTIONEER_ENTRY [limit=1..100] [cursor=SCAN:LAST:END]",
        "auction-own AUCTIONEER_ENTRY", "auction-post AUCTIONEER_ENTRY BAG SLOT COUNT START_BID [buyout=N] [hours=N]",
        "auction-cancel AUCTIONEER_ENTRY AUCTION_ID", "auction-bids AUCTIONEER_ENTRY",
        "auction-bid AUCTIONEER_ENTRY AUCTION_ID AMOUNT", "auction-buyout AUCTIONEER_ENTRY AUCTION_ID AMOUNT",
        "black-market-list NPC_ENTRY [ITEM_ENTRY] [mine=1]", "black-market-bid NPC_ENTRY AUCTION_ID ITEM_ENTRY AMOUNT_COPPER",
    ],
    "Loot": ["open-item BAG SLOT [timeout=SECONDS]", "loot-nearby [RADIUS]", "loot-open SOURCE_GUID", "loot-state", "loot-take LOOT_GUID SLOT",
             "loot-money", "loot-close [SOURCE_GUID]", "loot-all [SECONDS]",
             "loot-rolls", "loot-auto-pass [on|off]", "loot-roll pass|need|greed|disenchant [LOOT_GUID SLOT]",
             "loot-master-list [LOOT_GUID]", "master-give LOOT_GUID SLOT NAME_OR_GUID",
             "bonus-rolls", "bonus-roll OFFER_ID confirm=1",
             "roll pass|need|greed|disenchant [LOOT_GUID SLOT]",
             "loot-method freeforall|roundrobin|master|group|needbeforegreed [MASTER]"],
    "Death recovery": ["death-state", "self-res [SPELL_ID]", "release-spirit", "graveyard-return", "corpse-location",
                       "corpse-return [via=water] [timeout=SECONDS]", "corpse-reclaim",
                       "spirit-healer [ENTRY]", "res-accept [decline]"],
    "Gathering": ["gather-nearby [RADIUS]", "gather TARGET_GUID"],
    "Fishing": ["fish [timeout=SECONDS]", "fish-state"],
    "Archaeology": ["archaeology-state", "archaeology-survey", "archaeology-loot",
                    "archaeology-solve PROJECT_ID [keystones=N]", "archaeology-history"],
    "Group": ["group-state [refresh]", "group-member NAME_OR_GUID", "group-combat [injured] [range=YARDS] [harmful] [dispel=TYPE]",
              "follow-member NAME_OR_GUID [range=YARDS] [seconds=N]",
              "group-role tank|healer|dps|none", "invite NAME", "accept [INVITER]", "decline [INVITER]",
              "leader NAME_OR_GUID", "raid [raid|group]", "raid-assistant NAME_OR_GUID|@all on|off", "raid-subgroup NAME_OR_GUID 1..8",
              "minimap-ping [here|X,Y|wait=SECONDS]", "random-roll [MAX | MIN MAX]", "role-poll", "ready-check", "ready [yes|no]", "leave", "instance-lockouts [MAP_ID]",
              "raid-difficulty [10-normal|25-normal|10-heroic|25-heroic]",
              "instance-exit-warning", "instance-lock-warning", "instance-lock-response accept|decline confirm=1", "instance-reset confirm=1",
              "uninvite NAME_OR_GUID [REASON]", "disband", "icon list", "icon ICON NAME_OR_GUID", "icon clear ICON",
              "raid-marker", "raid-marker blue|green|purple|red|yellow [at=X,Y,Z]", "raid-marker clear COLOR|all",
              "summon-accept [decline]",
              "dungeon-difficulty normal|heroic|challenge [timeout=SECONDS]"],
    "Challenge mode": ["difficulty normal|heroic|challenge", "challenge-status", "challenge-records [MAP_ID]",
                       "challenge-leaders MAP_ID", "challenge-rewards [MAP_ID]", "challenge-reset confirm=1"],
    "Dungeon finder": ["lfg-list [ID_OR_NAME]", "lfr-progress [ID_OR_NAME]", "lfg-locks [ID_OR_NAME]", "lfg-party-locks [ID_OR_NAME]",
                       "lfg-status [QUEUE_ID] [refresh=1]", "lfg-bonus [NAME_OR_ID|index=N|off]", "instance-encounters", "instance-progress", "instance-history [MAP_ID] [limit=N]",
                       "instance-visit VISIT_ID", "culling-crates", "violet-hold status|start|reenter [timeout=SECONDS]", "violet-hold crystal [GUID] [timeout=SECONDS]",
                       "chess status|release", "chess reward [timeout=SECONDS]", "chess control|move|face SQUARE", "chess cast SLOT [target=SQUARE]",
                       "scenario-state", "scenario-pois [all]", "high-seas status | climb [ENTRY] | cross [ENTRY] | zip [ENTRY] [timeout=SECONDS] | land",
                       "zanvess status | board [GUID] [timeout=SECONDS] | wait quarry|stones|pits [timeout=SECONDS] | land [timeout=SECONDS]",
                       "halion status | enter|leave [GUID] [timeout=SECONDS]",
                       "kalecgos status | enter [GUID] [timeout=SECONDS]",
                       "gate-signal status | light [timeout=SECONDS]", "raigonn status | board [GUID] [timeout=SECONDS]", "jikun-wings status | collect [GUID] | activate", "tortos status | aim [GUID] | kick [GUID] | interrupt [GUID]", "pavalak status | pickup [GUID] | throw [X,Y,Z]", "baine status | pickup [GUID] | throw", "murozond status | rewind [timeout=SECONDS]", "immerseus status | damage SPELL_ID [GUID] | heal SPELL_ID [GUID] | wait-reform", "feng status | claim barrier|reversal | barrier | shroud GUID | reflect [GUID]", "garajal status | enter SPELL_ID [GUID] | return | sever SPELL_ID [GUID]", "spirit-kings status | approach | wait-active qiang|subetai|meng|zian | wait-complete | free SPELL_ID [ALLY] | break-shout SPELL_ID ALLY [timeout=SECONDS]", "elegon status | start | clear-overcharge | charge SPELL_ID [LANE|GUID] | focus SPELL_ID LANE|GUID | wait-platform present|absent", "emperor status | start | wait-bosses | dodge [qin|jan] | combo qin|jan | strike qin|jan", "garalon status | handoff ALLY | aim LEG | break SPELL_ID [LEG] | wait-repair LEG",
                       "meljarak status | take-spear [RACK_GUID] | spear ADD_GUID | free ALLY_OR_PRISON_GUID | clear-resin X,Y,Z",
                       "unsok status | swap [timeout=SECONDS] | strike [boss|monstrosity|GUID] | interrupt | struggle | consume | break-free",
                       "tayak status | spread | stack | cross [timeout=SECONDS]",
                       "shekzeer status | shelter [FIELD_GUID] | pickup [POOL_GUID] | merge ALLY | deposit [RESIN_GUID] | lure GUARD_GUID [TRAP_GUID]", "vojak status | start | pickup [GUID] | throw X,Y,Z|GUID", "lfg-join DUNGEON_ID roles=ROLE[,ROLE]", "lfg-roles ROLE[,ROLE]|none",
                       "lfg-accept PROPOSAL_ID|auto [decline]", "lfg-vote [yes|no] [NAME_OR_GUID]",
                       "lfg-vote start NAME_OR_GUID [REASON]", "lfg-teleport [in|out]", "lfg-leave [QUEUE_ID]"],
    "PvP": ["pvp-status [refresh]", "pvp-honor [limit=N]", "pvp-record [rules]", "battlefield-leave [confirm=1]",
            "pvp-capture POINT [approach=1] [timeout=SECONDS]",
            "pvp-supplies MINE accept|collect|turn-in [timeout=SECONDS]",
            "pvp-halaa status|land [timeout=SECONDS]",
            "pvp-halaa repair|fly|sabotage north|south|east|west [timeout=SECONDS]",
            "pvp-ctf take|return|deliver [POINT] [timeout=SECONDS]",
            "pvp-sight status | wait|take [POINT] [timeout=SECONDS]",
            "pvp-relic [timeout=SECONDS]",
            "pvp-gunship board|cannon|jump [timeout=SECONDS]",
            "pvp-seaforium take|plant [GATE] [timeout=SECONDS]",
            "pvp-siege board [GUID] | fire GATE_OR_DEMOLISHER_GUID [timeout=SECONDS]",
            "pvp-seaforium take [keep|workshop] / plant GATE [keep|workshop] (Isle of Conquest)",
            "pvp-orb COLOR [timeout=SECONDS]", "pvp-cart 1|2|3 [timeout=SECONDS]",
            "pvp-cart take|return|deliver [timeout=SECONDS] (Deepwind Gorge)",
            "pvp-switch east|north DEPOT [timeout=SECONDS]",
            "bg-list [NAME_OR_ID]", "bg-info NAME_OR_ID",
            "bg-join BATTLEGROUND_ID [group]", "bg-join rated", "bg-queues [refresh]", "bg-accept [SLOT]", "bg-leave",
            "bg-queue-leave [SLOT]", "bg-resurrect [timeout=SECONDS]", "arena-join SLOT",
            "pvp-flag [on|off]", "duel NAME_OR_GUID", "duel-state", "duel-accept [decline]",
            "duel-cancel", "duel-forfeit"],
    "Calendar": ["calendar-list", "calendar-pending", "calendar-event EVENT_ID",
                 'calendar-create "TITLE" at=YYYY-MM-DDTHH:MM [type=TYPE] [description="TEXT"] [dungeon=ID] [scope=personal|guild]',
                 'calendar-edit EVENT_ID [title="TITLE"] [at=YYYY-MM-DDTHH:MM] [type=TYPE] [description="TEXT"] [dungeon=ID]',
                 "calendar-invite EVENT_ID PLAYER", "calendar-rsvp EVENT_ID accept|tentative|decline",
                 "calendar-signup EVENT_ID [tentative]", "calendar-uninvite EVENT_ID INVITE_ID",
                 "calendar-cancel EVENT_ID confirm=1"],
    "Guild Finder": ['guild-find [roles=ROLES] [availability=DAYS] [interests=INTERESTS] [name="TEXT"]',
                     "guild-recruit-post",
                     'guild-recruit-post-set [listed=yes|no] [roles=ROLES] [availability=DAYS] [interests=INTERESTS] [level=any|max] [comment="TEXT"]',
                     "guild-recruits"],
    "Guild charter": ["guild-charter-quote NPC_ENTRY", 'guild-charter-buy NPC_ENTRY "GUILD NAME" confirm=1 [replace=1]',
                       "guild-charter [CHARTER_GUID]", 'guild-charter-rename "GUILD NAME" [CHARTER_GUID]',
                       "guild-charter-offer PLAYER_OR_GUID [CHARTER_GUID]", "guild-charter-offers",
                       "guild-charter-sign [CHARTER_GUID]", "guild-charter-decline [CHARTER_GUID]",
                       "guild-charter-turn-in NPC_ENTRY confirm=1 [CHARTER_GUID]"],
    "Guild administration": ["guild-ranks [RANK_ID]", 'guild-rank-add "NAME"',
                             'guild-rank-edit RANK_ID [name="NAME"] [rights=RIGHT[,RIGHT]|none] [gold=GOLD] [tab=N:RIGHTS:SLOTS]...',
                             "guild-rank-delete RANK_ID confirm=1", "guild-rank-move RANK_ID up|down",
                             "guild-disband confirm=1"],
    "Guild bank": ["guild-bank BANK_ENTRY [TAB]", "guild-bank-buy-tab BANK_ENTRY confirm=1",
                   "guild-bank-redeem-voucher BANK_ENTRY TAB confirm=1",
                   "guild-bank-deposit-money BANK_ENTRY COPPER", "guild-bank-withdraw-money BANK_ENTRY COPPER",
                   "guild-bank-deposit BANK_ENTRY BAG BAG_SLOT TAB BANK_SLOT [count=N]",
                   "guild-bank-withdraw BANK_ENTRY TAB BANK_SLOT [count=N]",
                   "guild-bank-move BANK_ENTRY FROM_TAB FROM_SLOT TO_TAB TO_SLOT [count=N]",
                   "guild-bank-tab BANK_ENTRY TAB NAME ICON", "guild-bank-note BANK_ENTRY TAB [TEXT]",
                   "guild-bank-log BANK_ENTRY TAB|money"],
    "Guild": ["guild-info", "guild-roster [online] [officer]", "guild-permissions", "guild-chat TEXT",
              "guild-invite NAME", "guild-invitation", "guild-accept", "guild-decline",
              "guild-promote MEMBER", "guild-demote MEMBER", "guild-rank MEMBER RANK_ID",
              "guild-note MEMBER public|officer TEXT", "guild-kick MEMBER confirm=1",
              "guild-leave confirm=1", "guild-lead MEMBER confirm=1"],
    "Channels": ["channels", "join-channel NAME [ID]", "leave-channel NAME", "channel-members NAME",
                 "channel-say NAME TEXT", "channel-history [NAME]"],
    "Social": ['who [NAME] [min=N] [max=N] [zone=ID[,ID]] [class=ID[,ID]] [race=ID[,ID]] [guild="NAME"] [text="TERM"]',
               "inspect PLAYER_NAME_OR_GUID", "contacts", "friend-add NAME", "friend-remove NAME_OR_GUID", "ignore-add NAME",
               "ignore-remove NAME_OR_GUID", 'contact-note NAME_OR_GUID "NOTE"',
               "whisper NAME TEXT", "reply TEXT", "whispers [NAME_OR_GUID]",
               "say TEXT", "party TEXT", "raid-chat TEXT"],
    "Trade": ["trade-open TARGET", "trade-begin PARTNER_GUID", "trade-state",
              "trade-item TRADE_SLOT BAG SLOT", "trade-clear TRADE_SLOT", "trade-gold COPPER",
              "trade-enchant SPELL_ID [replace=1]",
              "trade-accept [REVISION]", "trade-unaccept", "trade-cancel"],
    "Mail": ["mail-unread", "mail-list MAILBOX_ENTRY", "mail-mark-read MAILBOX_ENTRY MAIL_ID",
             "mail-take MAILBOX_ENTRY MAIL_ID ATTACHMENT_ID [cod=N]",
             "mail-money MAILBOX_ENTRY MAIL_ID", "mail-copy MAILBOX_ENTRY MAIL_ID [confirm=1]",
             "mail-return MAILBOX_ENTRY MAIL_ID [confirm=1]", "mail-delete MAILBOX_ENTRY MAIL_ID [confirm=1]",
             'mail-send MAILBOX_ENTRY RECIPIENT "SUBJECT" [body="TEXT"] [money=N] [items=BAG:SLOT,...] [cod=N]'],
    "Bags": ["use-item-confirm BAG SLOT [at=X,Y,Z] [timeout=SECONDS]", "item-move SOURCE_BAG SOURCE_SLOT DEST_BAG DEST_SLOT",
             "item-split SOURCE_BAG SOURCE_SLOT DEST_BAG DEST_SLOT COUNT",
             "inventory", "use-item ITEM_ENTRY [on=ENTRY|on=go:ENTRY|at=X,Y,Z|self]",
             "item-read ENTRY|ITEM_GUID", "item-read BAG SLOT",
             "destroy ITEM_ENTRY [count=N] [guid=ITEM_GUID] [preview=1]"],
    "Equipment": ["equip ITEM_ENTRY", "equip-from BAG SLOT [to=EQUIPMENT_SLOT]",
                  "equip-from ITEM_GUID_OR_SLOT_NAME to=EQUIPMENT_SLOT", "unequip EQUIPMENT_SLOT [bag=BAG]",
                  "gear-sets [NAME_OR_INDEX]", "gear-set-save NAME [ignore=SLOT,...|none] [replace=1]",
                  "gear-set-use NAME_OR_INDEX [preview=1]", "gear-set-delete NAME_OR_INDEX [confirm=1]",
                  "item-info ENTRY|ITEM_GUID|EQUIPMENT_SLOT", "item-info BAG SLOT",
                  "item-sockets ITEM_GUID|EQUIPMENT_SLOT", "item-enchants ITEM_GUID|EQUIPMENT_SLOT",
                  "enchant-cancel-temp ITEM_GUID|EQUIPMENT_SLOT [confirm=1]",
                  "enchant-preview ENCHANT_ID|spell=SPELL_ID|scroll=ITEM_GUID [level=N]",
                  "enchant-spell SPELL_ID ITEM_GUID|EQUIPMENT_SLOT [replace=1]",
                  "enchant-scroll SCROLL_GUID ITEM_GUID|EQUIPMENT_SLOT [replace=1]", "enchant-vellum SPELL_ID VELLUM_GUID",
                  "socket-gems ITEM_GUID|EQUIPMENT_SLOT N=GEM_GUID [N=GEM_GUID ...] [replace=1]",
                  "reforge-options ITEM_GUID|EQUIPMENT_SLOT", "reforge-item NPC_ENTRY ITEM_GUID|EQUIPMENT_SLOT FROM TO",
                  "reforge-remove NPC_ENTRY ITEM_GUID|EQUIPMENT_SLOT",
                  "transmog-state SLOT", "transmog-options SLOT", "transmog-item NPC_ENTRY SLOT SOURCE_GUID|void:GUID",
                  "transmog-remove NPC_ENTRY SLOT",
                  "void-storage-list NPC_ENTRY", "void-storage-unlock NPC_ENTRY",
                  "void-storage-deposit NPC_ENTRY ITEM_GUID [ITEM_GUID ...] [confirm=1]",
                  "void-storage-withdraw NPC_ENTRY SLOT|void:GUID [SLOT|void:GUID ...]",
                  "void-storage-move NPC_ENTRY SLOT|void:GUID DESTINATION_SLOT",
                  "upgrade-options ITEM_GUID|EQUIPMENT_SLOT",
                  "upgrade-item NPC_ENTRY ITEM_GUID|EQUIPMENT_SLOT [upgrade=UPGRADE_ID]",
                  "repair-list", "repair-item NPC_ENTRY EQUIPMENT_SLOT", "repair-item NPC_ENTRY BAG SLOT",
                  "repair-all NPC_ENTRY",
                  "gear-up [preview=1] [bind=1] [junk-below=N]", "repair NPC_ENTRY"],
    "Bank": ["bank-list BANKER_ENTRY", "bank-buy-slot BANKER_ENTRY [SLOT PRICE_COPPER]",
             "bank-deposit BANKER_ENTRY BAG SLOT", "bank-withdraw BANKER_ENTRY BAG SLOT",
             "bank-move BANKER_ENTRY FROM_BAG FROM_SLOT TO_BAG TO_SLOT [bind=1]"],
    "Combat pets": ["combat-pet", "pet-spells [SPELL_ID|NAME]", "pet-autocast SPELL_ID on|off",
                    "pet-bar [SLOT SPELL_ID|clear]", "hunter-pets", "hunter-spec [ferocity|tenacity|cunning]",
                    "hunter-tame CREATURE_ENTRY", "hunter-call SLOT",
                    "hunter-dismiss", "hunter-rename NAME", "hunter-mend", "hunter-revive",
                    "hunter-abandon PET_ID confirm=1", "stable-list NPC_ENTRY",
                    "stable-move NPC_ENTRY PET_ID active:N|stable:N",
                    "pet-auras", "pet-aura-cancel SPELL_ID_OR_NAME",
                    "pet-attack [target=ENTRY]", "pet-stop", "pet-cast SLOT|SPELL [target=ENTRY|at=X,Y,Z]", "pet-follow",
                    "pet-stay", "pet-passive", "pet-defensive", "pet-assist"],
    "Battle pets": ["pet-lineup", "pet-equip SLOT PET_ID", "pet-training", "pet-train NPC_ENTRY",
                    "pet-heal", "pet-bandage [ITEM_GUID]", "pet-stable-heal NPC_ENTRY",
                    "pet-rename PET_ID NAME", "pet-favorite PET_ID on|off", "pet-abilities PET_ID",
                    "pet-ability PET_ID ABILITY_ID", "pet-companion", "pet-summon PET_ID", "pet-dismiss",
                    "pet-learn-items", "pet-learn ITEM_GUID",
                    "pet-cages", "pet-cage PET_ID confirm=1", "pet-uncage ITEM_GUID",
                    "pet-release PET_ID confirm=1", "pet-battle-find [RADIUS] [entry=ID] [limit=N]",
                    "pet-battle-start [CREATURE_ENTRY|guid=GUID]", "pet-battle-state", "pet-battle-log [N]",
                    "pet-journal", "pet-battle-cast ABILITY_ID_OR_NAME", "pet-battle-swap SLOT", "pet-battle-pass",
                    "pet-battle-catch", "pet-battle-forfeit"],
}

# A topic uses its own guide unless it spans several gameplay modules.
_TOPIC_GUIDES = {
    "Session": "README.md", "Quests": "quest-discovery", "Character": "combat-state",
    "Navigation": "travel", "Food and drink": "bags", "Posture": "combat-state",
    "Emotes": "contacts", "NPC conversations": "gossip", "Merchants": "npc-services",
    "Gathering": "professions", "Guild": "contacts", "Channels": "contacts",
    "Social": "contacts", "Combat pets": "hunter-pets", "Battle pets": "battle-pet-journal",
}
_COMMAND_GUIDES = {
    "client/characters": ("characters", "character-switch", "create", "character-options"),
    "session-recovery": ("server-notices", "resume", "relog", "exit"),
    "quest-discovery": ("creature-info", "object-info", "object-read"),
    "plugins": ("plugin", "plugins"),
    "talents": ("talent", "glyph", "spec", "respec-", "loot-spec"),
    "professions": ("profession", "craft"),
    "bags": ("inventory-state",),
    "reputation": ("reputation",),
    "achievements": ("achievement",),
    "currencies": ("currencies", "currency-flag"),
    "npc-services": ("npc-services", "trainer-", "taxi-", "home-location", "bind-home",
                     "hearthstone", "mount", "dismount", "fly-"),
    "black-market": ("black-market-",),
    "item-sockets": ("item-sockets", "socket-"),
    "enchantments": ("item-enchants", "enchant-"),
    "reforging": ("reforge-",),
    "item-upgrades": ("upgrade-",),
    "transmog": ("transmog-",),
    "void-storage": ("void-storage-",),
    "wild-pet-battle": ("pet-battle-", "pet-equip", "pet-train", "pet-heal", "pet-bandage", "pet-stable-heal"),
    "death-recovery": ("bg-resurrect",),
    "scenarios": ("scenario-", "high-seas", "zanvess"),
    "instances/battlegrounds": ("pvp-record", "bg-list", "bg-info", "bg-join", "bg-queues", "bg-queue-leave", "bg-accept", "bg-leave", "arena-join"),
    "gameplay/auras": ("auras", "dispel"),
    "gameplay/duels": ("duel",),
    "gameplay/totems": ("totems", "totem-dismiss"),
    "travel": ("gate-signal", "raigonn", "jikun-wings", "culling-crates", "violet-hold"),
    "group": ("target", "assist", "focus"),
    "combat-state": ("nearby-casts", "halion", "kalecgos", "tortos", "pavalak", "baine", "murozond", "immerseus", "feng",
                     "garajal", "spirit-kings", "elegon", "emperor", "garalon", "meljarak", "unsok",
                     "tayak", "shekzeer", "vojak"),
    "travel/movement-forces": ("jump", "step", "movement-force"),
    "travel/death-gate": ("death-gate",),
    "travel/locations": ("location", "map-zones", "map-point", "exploration", "area-info", "nearby"),
}


def guide(topic, usage):
    verb = usage.split()[0]
    for page, prefixes in _COMMAND_GUIDES.items():
        if verb.startswith(prefixes):
            return f"docs/{page}.md"
    page = _TOPIC_GUIDES.get(topic, topic.lower().replace(" ", "-"))
    return page if page.endswith(".md") else f"docs/{page}.md"


def lookup(args, plugins=None):
    catalog = dict(COMMAND_HELP)
    if plugins is not None:
        catalog["Plugins"] = [usage for plugin in plugins.describe() for usage in plugin["commands"]
                              if isinstance(usage, str) and usage.strip()]
    if not args:
        return {"commands": catalog}

    query = " ".join(args).strip().strip('"').strip()
    if not query:
        raise ValueError("usage: help [topics|TOPIC|COMMAND]")
    needle = query.casefold()
    if needle == "docs" or needle.startswith("docs "):
        from wowcli import guide_search

        words = query[4:].strip().strip('"').strip()
        return {"query": query, "commands": {}, **guide_search.search(words)}
    if needle == "topics":
        return {"commands": {}, "topics": {topic: len(rows) for topic, rows in catalog.items()},
                "guides": ["docs/README.md"]}

    # Keep all signatures for an exact verb, such as repair-item or accept.
    found = {}
    for topic, rows in catalog.items():
        matches = [row for row in rows if row.split()[0].casefold() == needle]
        if needle in unit_references.REFERENCES:
            matches = [row for row in rows if row.split()[0] in unit_references.COMMANDS]
        elif topic.casefold() == needle:
            matches = rows
        if matches:
            found[topic] = matches
    if not found:
        match = re.compile(r"\b" + re.escape(needle.replace("-", " ")))
        for topic, rows in catalog.items():
            matches = [row for row in rows if match.search(row.casefold().replace("-", " "))]
            if match.search(topic.casefold()):
                matches = rows
            if matches:
                found[topic] = matches

    guides = sorted({guide(topic, row) for topic, rows in found.items() for row in rows})
    result = {"query": query, "commands": found, "guides": guides}
    if needle in unit_references.REFERENCES or needle in unit_references.COMMANDS:
        result["target_references"] = unit_references.REFERENCES
    if not found:
        terms = {row.split()[0] for rows in catalog.values() for row in rows}
        result["suggestions"] = get_close_matches(needle, sorted(terms), n=3, cutoff=0.8)
    return result
