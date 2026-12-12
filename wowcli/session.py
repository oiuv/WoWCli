"""Persistent command input and recovery for an authenticated play session."""

import json
import queue
import threading
import time


COMMAND_HELP = {
    "Session": ["help", "state", "wait SECONDS", "characters", "character-switch NAME_OR_GUID",
                "resume", "plugins", "exit"],
    "Quests": ["quest-nearby [RADIUS]", "quest-list NPC_ENTRY", "quest-info QUEST_ID",
               "quest-track [QUEST_ID|off]",
               "quest-journal [QUEST_ID]", "quest-poi QUEST_ID", "quest-go QUEST_ID [OBJECTIVE_INDEX]",
               "quest-item QUEST_ID", "quest-use QUEST_ID [GUID|self|at=X,Y,Z] [timeout=SECONDS]",
               "accept GIVER_ENTRY QUEST_ID", "abandon QUEST_ID [timeout=SECONDS]",
               "quest-offer GIVER_ENTRY QUEST_ID [go=1]", "quest-claim QUEST_ID [ITEM_ID]",
               "quest-share QUEST_ID", "quest-share-state", "quest-share-accept [QUEST_ID]",
               "quest-share-decline [QUEST_ID]", "scene status | complete [INSTANCE_ID] | skip [INSTANCE_ID]"],
    "Character": ["character-stats", "inventory-state", "talents", "talent-learn TALENT_ID",
                  "talent-unlearn TALENT_ID [confirm=1]", "glyphs", "glyph-learn ITEM_ID",
                  "glyph-apply SPELL_ID [SLOT]", "glyph-clear SLOT [confirm=1]", "professions", "profession-specializations [SKILL_ID]", "profession-recipes SKILL_ID [spell=ID]", "craft SPELL_ID [count=N]", "combat-state [GUID]", "cooldowns [item=ID|spell=ID]", "spell-cost SPELL_ID", "spell-charges [spell=ID|category=ID]", "combat-log [GUID|all] [limit=N] [type=damage|heal|kill|summon]",
                  "kill ENTRY [guid=GUID] [count=N] [quest=Q] [loot=1] [timeout=SECONDS]",
                  "cast SPELL_ID [GUID]",
                  "cast-confirm SPELL_ID [GUID|at=X,Y,Z] [timeout=SECONDS]", "cast-state", "cast-stop [SPELL_ID]",
                  "aura-cancel SPELL_ID_OR_NAME", "face-target GUID",
                  "reputation [NAME_OR_ID|index=N|all=1]", "currencies [NAME_OR_ID]", "achievements [ID_OR_NAME]",
                  "achievement-info ACHIEVEMENT_ID", "achievement-progress [CRITERION_ID]",
                  "specializations", "spec-select ID_OR_NAME", "spec-switch primary|secondary|0|1",
                  "respec-confirm talents|specialization COST_COPPER", "loot-spec [current|ID_OR_NAME]",
                  "spellbook [NAME_OR_ID]", "action-bar [SLOT]", "action-set SLOT SPELL_ID", "action-clear SLOT",
                  "action-cast SLOT [GUID] [timeout=SECONDS]"],
    "Navigation": ["nearby [RADIUS] [kind=unit|player|go|area-trigger] [entry=ID] [limit=N]", "goto-path X,Y,Z",
                   "faction-select horde|alliance", "travel-route MAP_ID [X,Y,Z|checkpoint|window|throne]", "travel-to MAP_ID [X,Y,Z|checkpoint|window|throne] [timeout=SECONDS]", "transports [ENTRY]", "transport-take ENTRY MAP_ID|dock=NODE|quest=ID|npc=ENTRY|board|depart [timeout=SECONDS]", "npc-services [RADIUS]", "trainer-list NPC_ENTRY", "trainer-learn NPC_ENTRY SPELL_ID",
                   "taxi-list NPC_ENTRY", "taxi-route NPC_ENTRY NODE_ID_OR_NAME",
                   "taxi-take NPC_ENTRY NODE_ID_OR_NAME", "home-location", "bind-home NPC_ENTRY",
                   "hearthstone [timeout=SECONDS]",
                   "mounts [SPELL_ID_OR_NAME]", "mount-state", "mount SPELL_ID_OR_NAME", "dismount",
                   "fly-state", "fly-takeoff [HEIGHT] [timeout=SECONDS]", "fly-to X,Y,Z [timeout=SECONDS]",
                   "fly-land [timeout=SECONDS]", "fly-route [MAP_ID] X,Y",
                   "fly-travel [MAP_ID] X,Y [mount=SPELL_ID] [timeout=SECONDS]"],
    "Escort": ["escort-track NPC_GUID|off [quest=QUEST_ID]", "escort-state",
               "escort-follow [range=YARDS] [timeout=SECONDS] [lost=SECONDS] [fight=0|1]"],
    "Vehicles": ["vehicle-state", "spellclick ENTRY [vehicle=1]",
                 "vehicle-seats [GUID]",
                 "vehicle-board NAME|GUID [timeout=SECONDS]",
                 "vehicle-seat SEAT [timeout=SECONDS]",
                 "vehicle-flight-state", "vehicle-fly X,Y,Z [timeout=SECONDS]",
                 "joust status|lance|mount [GUID]|defend", "joust challenge ENTRY_OR_GUID [timeout=SECONDS]",
                 "joust strike thrust|shield-breaker|charge [duel|charge]",
                 "vehicle-cast SLOT|SPELL [target=ENTRY] [at=X,Y,Z] [wait=SECONDS]", "vehicle-exit"],
    "Food and drink": ["refreshments [food|drink]", "eat [ITEM_ID_OR_NAME]", "drink [ITEM_ID_OR_NAME]"],
    "Posture": ["posture", "sit", "stand", "kneel", "sleep"],
    "Emotes": ["emotes [NAME_OR_ID]", "emote NAME_OR_ID [TARGET_GUID|self]"],
    "NPC conversations": ["gossip-open ENTRY [go=1]", "gossip-menu",
                          'gossip-choose ID|text="TEXT" [revision=N] [code="TEXT"]'],
    "Merchants": ["vendor-list NPC_ENTRY", "buy NPC_ENTRY ITEM_ID [slot=N] [count=N]",
                  "vendor-sell NPC_ENTRY BAG SLOT COUNT", "vendor-buyback-list NPC_ENTRY",
                  "vendor-buyback NPC_ENTRY SLOT"],
    "Auction house": [
        "auction-search AUCTIONEER_ENTRY [NAME] [offset=N] [quality=N] [usable=0|1]",
        "auction-own AUCTIONEER_ENTRY", "auction-post AUCTIONEER_ENTRY BAG SLOT COUNT START_BID [buyout=N] [hours=N]",
        "auction-cancel AUCTIONEER_ENTRY AUCTION_ID", "auction-bids AUCTIONEER_ENTRY",
        "auction-bid AUCTIONEER_ENTRY AUCTION_ID AMOUNT", "auction-buyout AUCTIONEER_ENTRY AUCTION_ID AMOUNT",
        "black-market-list NPC_ENTRY [ITEM_ENTRY] [mine=1]", "black-market-bid NPC_ENTRY AUCTION_ID ITEM_ENTRY AMOUNT_COPPER",
    ],
    "Loot": ["open-item BAG SLOT [timeout=SECONDS]", "loot-nearby [RADIUS]", "loot-open SOURCE_GUID", "loot-state", "loot-take LOOT_GUID SLOT",
             "loot-money", "loot-close [SOURCE_GUID]", "loot-all [SECONDS]",
             "loot-rolls", "loot-roll pass|need|greed|disenchant [LOOT_GUID SLOT]",
             "loot-master-list [LOOT_GUID]", "master-give LOOT_GUID SLOT NAME_OR_GUID",
             "bonus-rolls", "bonus-roll OFFER_ID confirm=1"],
    "Death recovery": ["death-state", "release-spirit", "corpse-location",
                       "corpse-return [via=water] [timeout=SECONDS]", "corpse-reclaim"],
    "Gathering": ["gather-nearby [RADIUS]", "gather TARGET_GUID"],
    "Fishing": ["fish [timeout=SECONDS]", "fish-state"],
    "Archaeology": ["archaeology-state", "archaeology-survey", "archaeology-loot",
                    "archaeology-solve PROJECT_ID [keystones=N]", "archaeology-history"],
    "Group": ["group-state", "invite NAME", "accept [INVITER]", "decline [INVITER]",
              "leader NAME_OR_GUID", "raid [raid|group]", "ready-check", "ready [yes|no]", "leave", "instance-lockouts [MAP_ID]",
              "raid-difficulty [10-normal|25-normal|10-heroic|25-heroic]",
              "instance-lock-warning", "instance-lock-response accept|decline confirm=1", "instance-reset confirm=1"],
    "Challenge mode": ["difficulty normal|heroic|challenge", "challenge-status", "challenge-records [MAP_ID]",
                       "challenge-leaders MAP_ID", "challenge-rewards [MAP_ID]", "challenge-reset confirm=1"],
    "Dungeon finder": ["lfg-list [ID_OR_NAME]", "lfr-progress [ID_OR_NAME]", "lfg-locks [ID_OR_NAME]", "lfg-party-locks [ID_OR_NAME]",
                       "lfg-status [QUEUE_ID]", "instance-encounters", "instance-progress", "instance-history [MAP_ID] [limit=N]",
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
                       "lfg-accept PROPOSAL_ID|auto [decline]", "lfg-teleport [in|out]", "lfg-leave [QUEUE_ID]"],
    "PvP": ["pvp-status [refresh]", "pvp-capture POINT [timeout=SECONDS]",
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
            "bg-join BATTLEGROUND_ID [group]", "bg-accept", "bg-leave",
            "bg-queue-leave [SLOT]", "bg-resurrect [timeout=SECONDS]", "arena-join SLOT"],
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
               "whisper NAME TEXT", "reply TEXT", "whispers [NAME_OR_GUID]"],
    "Trade": ["trade-open TARGET", "trade-begin PARTNER_GUID", "trade-state",
              "trade-item TRADE_SLOT BAG SLOT", "trade-clear TRADE_SLOT", "trade-gold COPPER",
              "trade-enchant SPELL_ID [replace=1]",
              "trade-accept [REVISION]", "trade-unaccept", "trade-cancel"],
    "Mail": ["mail-list MAILBOX_ENTRY", "mail-take MAILBOX_ENTRY MAIL_ID ATTACHMENT_ID [cod=N]",
             "mail-money MAILBOX_ENTRY MAIL_ID",
             'mail-send MAILBOX_ENTRY RECIPIENT "SUBJECT" [body="TEXT"] [money=N] [items=BAG:SLOT,...] [cod=N]'],
    "Bags": ["use-item-confirm BAG SLOT [at=X,Y,Z] [timeout=SECONDS]", "item-move SOURCE_BAG SOURCE_SLOT DEST_BAG DEST_SLOT",
             "item-split SOURCE_BAG SOURCE_SLOT DEST_BAG DEST_SLOT COUNT"],
    "Equipment": ["equip ITEM_ENTRY", "equip-from BAG SLOT [to=EQUIPMENT_SLOT]", "unequip EQUIPMENT_SLOT [bag=BAG]",
                  "gear-sets [NAME_OR_INDEX]", "gear-set-save NAME [ignore=SLOT,...|none] [replace=1]",
                  "gear-set-use NAME_OR_INDEX [preview=1]", "gear-set-delete NAME_OR_INDEX [confirm=1]",
                  "item-sockets ITEM_GUID|EQUIPMENT_SLOT", "item-enchants ITEM_GUID|EQUIPMENT_SLOT",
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
                  "repair-all NPC_ENTRY"],
    "Bank": ["bank-list BANKER_ENTRY", "bank-deposit BANKER_ENTRY BAG SLOT", "bank-withdraw BANKER_ENTRY BAG SLOT"],
    "Combat pets": ["combat-pet", "hunter-pets", "hunter-tame CREATURE_ENTRY", "hunter-call SLOT",
                    "hunter-dismiss", "hunter-rename NAME", "hunter-mend", "hunter-revive",
                    "hunter-abandon PET_ID confirm=1", "stable-list NPC_ENTRY",
                    "stable-move NPC_ENTRY PET_ID active:N|stable:N"],
    "Battle pets": ["pet-lineup", "pet-equip SLOT PET_ID", "pet-training", "pet-train NPC_ENTRY",
                    "pet-heal", "pet-bandage [ITEM_GUID]", "pet-stable-heal NPC_ENTRY",
                    "pet-rename PET_ID NAME", "pet-favorite PET_ID on|off", "pet-abilities PET_ID",
                    "pet-ability PET_ID ABILITY_ID", "pet-companion", "pet-summon PET_ID", "pet-dismiss",
                    "pet-learn-items", "pet-learn ITEM_GUID",
                    "pet-cages", "pet-cage PET_ID confirm=1", "pet-uncage ITEM_GUID",
                    "pet-release PET_ID confirm=1", "pet-battle-start [CREATURE_ENTRY]"],
}


def event_fields(fields):
    data = {key: value for key, value in fields.items() if key != "account"}
    if isinstance(data.get("data"), str):
        try:
            data["data"] = json.loads(data["data"])
        except ValueError:
            pass
    return data


class EventLog:
    """Record the same gameplay events as stdout, with structured fields."""

    def __init__(self, stream):
        self.stream = stream
        self.started = time.monotonic()

    def write(self, event, fields):
        row = {"time_ms": int((time.monotonic() - self.started) * 1000),
               "event": event, "fields": event_fields(fields)}
        print(json.dumps(row, ensure_ascii=True, separators=(",", ":")), file=self.stream, flush=True)


def emit_data(world, event, data, **fields):
    world.emit(event, **fields, data=json.dumps(data, ensure_ascii=True, separators=(",", ":")))


def _command(line, number):
    if not line.startswith("{"):
        return number, line
    payload = json.loads(line)
    if not isinstance(payload, dict):
        raise ValueError("a command request must be an object")
    request_id = payload.get("id", number)
    command = payload.get("command")
    if not isinstance(request_id, (int, str)):
        raise ValueError("command id must be a string or integer")
    if not isinstance(command, str) or not command.strip() or "\n" in command or "\r" in command:
        raise ValueError("command must be a non-empty single line")
    return request_id, command.strip()


def _read_commands(stream, pending, generation):
    for number, raw in enumerate(stream, 1):
        line = raw.strip()
        if not line:
            continue
        try:
            request_id, command = _command(line, number)
        except ValueError as exc:
            pending.put((number, None, str(exc), generation()))
            continue
        pending.put((request_id, command, None, generation()))
        if command.lower() == "exit":
            return
    pending.put(None)


def _recover(world, reconnect, guid, attempts):
    if guid is None:
        return None, "no active character to recover"
    world.s.close()
    for attempt in range(1, attempts + 1):
        delay = 1 << min(attempt - 1, 3)
        emit_data(world, "session_reconnecting", {"attempt": attempt, "limit": attempts, "delay_seconds": delay})
        time.sleep(delay)
        try:
            return reconnect(world, guid), None
        except OSError as exc:
            error = str(exc)
        except (RuntimeError, ValueError) as exc:
            return None, str(exc)
    return None, error


def run_interactive(world, dispatch, stream, *, reconnect=None, attempts=0):
    """Keep stdin open while world connections are replaced."""
    pending = queue.Queue(maxsize=16)
    generation = 0
    paused = False

    def current_generation():
        return generation

    threading.Thread(target=_read_commands, args=(stream, pending, current_generation), daemon=True).start()
    emit_data(world, "session_ready", {"interactive": True})
    active_guid = world.char_guid
    last_dispatched = None
    while True:
        in_flight = None
        try:
            try:
                request = pending.get_nowait()
            except queue.Empty:
                world.pump(0.25)
                continue
            if request is None:
                return 0
            request_id, command, error, received = request
            result = {"id": request_id}
            if error is not None:
                emit_data(world, "command_result", dict(result, status="error", error=error))
                continue
            if command.lower() == "exit":
                emit_data(world, "command_result", dict(result, status="dispatched"))
                return 0
            if received != generation:
                emit_data(world, "command_result", dict(result, status="not_dispatched", error="session changed"))
                continue
            if command.lower() == "resume":
                if not paused:
                    emit_data(world, "command_result", dict(result, status="error", error="session is already active"))
                    continue
                generation += 1
                paused = False
                emit_data(world, "session_resumed", {"character_guid": str(active_guid)})
            elif paused:
                emit_data(world, "command_result", dict(result, status="not_dispatched",
                                                      error="type resume after reconnecting"))
                continue
            else:
                in_flight = result
                try:
                    dispatch(world, command)
                except (SystemExit, ValueError) as exc:
                    emit_data(world, "command_result", dict(result, status="error", error=str(exc)))
                    continue
                active_guid = world.char_guid or active_guid
                last_dispatched = request_id
                in_flight = None
            emit_data(world, "command_result", dict(result, status="dispatched"))
            world.pump(0.1)
        except OSError as exc:
            if in_flight is not None:
                emit_data(world, "command_result", dict(in_flight, status="unconfirmed", error=str(exc)))
            error = str(exc)
            if reconnect is not None and attempts and isinstance(exc, ConnectionError):
                emit_data(world, "session_disconnected", {"character_guid": str(active_guid) if active_guid else None,
                                                         "last_dispatched_id": last_dispatched,
                                                         "unconfirmed_id": in_flight["id"] if in_flight else None,
                                                         "error": error})
                replacement, error = _recover(world, reconnect, active_guid, attempts)
                if replacement is not None:
                    world = replacement
                    paused = True
                    generation += 1
                    last_dispatched = None
                    emit_data(world, "session_reconnected", {"character_guid": str(active_guid),
                                                            "character": world.char_name, "map": world.map_id,
                                                            "paused": True, "next_command": "resume"})
                    continue
            emit_data(world, "session_end", {"status": "connection_lost", "error": error})
            return 1
