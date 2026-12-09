"""Persistent command input for one authenticated WoWCli play session."""

import json
import queue
import threading
import time


COMMAND_HELP = {
    "Session": ["help", "state", "wait SECONDS", "characters", "character-switch NAME_OR_GUID",
                "plugins", "exit"],
    "Quests": ["quest-nearby [RADIUS]", "quest-list NPC_ENTRY", "quest-info QUEST_ID",
               "quest-journal [QUEST_ID]", "quest-poi QUEST_ID", "quest-go QUEST_ID [OBJECTIVE_INDEX]",
               "quest-item QUEST_ID", "quest-use QUEST_ID [GUID|self|at=X,Y,Z] [timeout=SECONDS]",
               "accept GIVER_ENTRY QUEST_ID", "abandon QUEST_ID [timeout=SECONDS]",
               "quest-offer GIVER_ENTRY QUEST_ID [go=1]", "quest-claim QUEST_ID [ITEM_ID]",
               "quest-share QUEST_ID", "quest-share-state", "quest-share-accept [QUEST_ID]",
               "quest-share-decline [QUEST_ID]"],
    "Character": ["character-stats", "inventory-state", "talents", "talent-learn TALENT_ID", "professions", "profession-recipes SKILL_ID", "craft SPELL_ID [count=N]", "combat-state [GUID]", "cooldowns [item=ID|spell=ID]", "spell-charges [spell=ID|category=ID]", "combat-log [GUID|all] [limit=N] [type=damage|heal|kill]",
                  "cast SPELL_ID [GUID]",
                  "cast-confirm SPELL_ID [GUID] [timeout=SECONDS]", "cast-state", "cast-stop [SPELL_ID]",
                  "aura-cancel SPELL_ID_OR_NAME", "face-target GUID",
                  "reputation [NAME_OR_ID|index=N|all=1]", "currencies [NAME_OR_ID]", "achievements [ID_OR_NAME]",
                  "achievement-info ACHIEVEMENT_ID", "achievement-progress [CRITERION_ID]",
                  "specializations", "spec-select ID_OR_NAME", "loot-spec [current|ID_OR_NAME]",
                  "spellbook [NAME_OR_ID]", "action-bar [SLOT]", "action-set SLOT SPELL_ID", "action-clear SLOT",
                  "action-cast SLOT [GUID] [timeout=SECONDS]"],
    "Navigation": ["nearby [RADIUS] [kind=unit|player|go] [entry=ID] [limit=N]", "goto-path X,Y,Z", "npc-services [RADIUS]", "trainer-list NPC_ENTRY", "trainer-learn NPC_ENTRY SPELL_ID",
                   "taxi-list NPC_ENTRY", "taxi-route NPC_ENTRY NODE_ID_OR_NAME",
                   "taxi-take NPC_ENTRY NODE_ID_OR_NAME", "home-location", "bind-home NPC_ENTRY",
                   "hearthstone [timeout=SECONDS]",
                   "mounts [SPELL_ID_OR_NAME]", "mount-state", "mount SPELL_ID_OR_NAME", "dismount"],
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
    ],
    "Loot": ["open-item BAG SLOT [timeout=SECONDS]", "loot-nearby [RADIUS]", "loot-open SOURCE_GUID", "loot-state", "loot-take LOOT_GUID SLOT",
             "loot-money", "loot-close [SOURCE_GUID]", "loot-all [SECONDS]"],
    "Death recovery": ["death-state", "release-spirit", "corpse-location",
                       "corpse-return [timeout=SECONDS]", "corpse-reclaim"],
    "Gathering": ["gather-nearby [RADIUS]", "gather TARGET_GUID"],
    "Fishing": ["fish [timeout=SECONDS]", "fish-state"],
    "Group": ["group-state", "invite NAME", "accept [INVITER]", "decline [INVITER]",
              "leader NAME_OR_GUID", "ready-check", "ready [yes|no]", "leave", "instance-lockouts [MAP_ID]"],
    "Dungeon finder": ["lfg-list [ID_OR_NAME]", "lfg-locks [ID_OR_NAME]", "lfg-party-locks [ID_OR_NAME]",
                       "lfg-status [QUEUE_ID]", "instance-encounters", "lfg-join DUNGEON_ID roles=ROLE[,ROLE]", "lfg-roles ROLE[,ROLE]|none",
                       "lfg-accept PROPOSAL_ID|auto [decline]", "lfg-teleport [in|out]", "lfg-leave [QUEUE_ID]"],
    "Guild": ["guild-info", "guild-roster [online]", "guild-chat TEXT", "guild-accept"],
    "Channels": ["channels", "join-channel NAME [ID]", "leave-channel NAME", "channel-members NAME",
                 "channel-say NAME TEXT", "channel-history [NAME]"],
    "Social": ['who [NAME] [min=N] [max=N] [zone=ID[,ID]] [class=ID[,ID]] [race=ID[,ID]] [guild="NAME"] [text="TERM"]',
               "inspect PLAYER_NAME_OR_GUID", "contacts", "friend-add NAME", "friend-remove NAME_OR_GUID", "ignore-add NAME",
               "ignore-remove NAME_OR_GUID", 'contact-note NAME_OR_GUID "NOTE"',
               "whisper NAME TEXT", "reply TEXT", "whispers [NAME_OR_GUID]"],
    "Trade": ["trade-open TARGET", "trade-begin PARTNER_GUID", "trade-state",
              "trade-item TRADE_SLOT BAG SLOT", "trade-clear TRADE_SLOT", "trade-gold COPPER",
              "trade-accept [REVISION]", "trade-unaccept", "trade-cancel"],
    "Mail": ["mail-list MAILBOX_ENTRY", "mail-take MAILBOX_ENTRY MAIL_ID ATTACHMENT_ID [cod=N]",
             "mail-money MAILBOX_ENTRY MAIL_ID",
             'mail-send MAILBOX_ENTRY RECIPIENT "SUBJECT" [body="TEXT"] [money=N] [items=BAG:SLOT,...] [cod=N]'],
    "Bags": ["use-item-confirm BAG SLOT [timeout=SECONDS]", "item-move SOURCE_BAG SOURCE_SLOT DEST_BAG DEST_SLOT",
             "item-split SOURCE_BAG SOURCE_SLOT DEST_BAG DEST_SLOT COUNT"],
    "Equipment": ["equip ITEM_ENTRY", "equip-from BAG SLOT [to=EQUIPMENT_SLOT]", "unequip EQUIPMENT_SLOT [bag=BAG]",
                  "repair-list", "repair-item NPC_ENTRY EQUIPMENT_SLOT", "repair-item NPC_ENTRY BAG SLOT",
                  "repair-all NPC_ENTRY"],
    "Bank": ["bank-list BANKER_ENTRY", "bank-deposit BANKER_ENTRY BAG SLOT", "bank-withdraw BANKER_ENTRY BAG SLOT"],
    "Battle pets": ["pet-lineup", "pet-equip SLOT PET_ID", "pet-battle-start [CREATURE_ENTRY]"],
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


def emit_data(world, event, data):
    world.emit(event, data=json.dumps(data, ensure_ascii=True, separators=(",", ":")))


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


def _read_commands(stream, pending):
    for number, raw in enumerate(stream, 1):
        line = raw.strip()
        if not line:
            continue
        try:
            request_id, command = _command(line, number)
        except ValueError as exc:
            pending.put((number, None, str(exc)))
            continue
        pending.put((request_id, command, None))
        if command.lower() == "exit":
            return
    pending.put(None)


def run_interactive(world, dispatch, stream):
    """Read commands while the session thread services incoming game packets."""
    pending = queue.Queue(maxsize=16)
    threading.Thread(target=_read_commands, args=(stream, pending), daemon=True).start()
    emit_data(world, "session_ready", {"interactive": True})
    try:
        while True:
            try:
                request = pending.get_nowait()
            except queue.Empty:
                world.pump(0.25)
                continue
            if request is None:
                return 0
            request_id, command, error = request
            if error is not None:
                emit_data(world, "command_result", {"id": request_id, "status": "error", "error": error})
                continue
            if command.lower() == "exit":
                emit_data(world, "command_result", {"id": request_id, "status": "dispatched"})
                return 0
            try:
                dispatch(command)
            except (SystemExit, ValueError) as exc:
                emit_data(world, "command_result", {"id": request_id, "status": "error", "error": str(exc)})
            else:
                emit_data(world, "command_result", {"id": request_id, "status": "dispatched"})
            world.pump(0.1)
    except OSError as exc:
        emit_data(world, "session_end", {"status": "connection_lost", "error": str(exc)})
        return 1
