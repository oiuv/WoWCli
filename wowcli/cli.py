#!/usr/bin/env python3
"""WoWCli command-line client for World of Warcraft 5.4.8 (build 18414).

Logs in over a genuine TCP socket exactly like the game client does: SRP6 against the
auth server, then the world handshake, then character login. Because the resulting
session is a real socket session, the engine treats it like a manually logged-in
player (walked by Map::Update) - unlike the injected socketless PlayerbotMgr::LoginBot
sessions that the engine never dispatches for.

Typical use from the repository root (see README.md):
  python -m wowcli --account ACC --char NAME
  python -m wowcli --batch --step "state"
  python -m wowcli --cmd test

Connection settings come from, in order: the command line, environment variables
(MOP_ACCOUNT, MOP_PASSWORD, MOP_CHAR_GUID, MOP_HOST, MOP_AUTH_PORT, MOP_WORLD_PORT, MOP_SOAP_HOST,
MOP_SOAP_PORT, MOP_SOAP_USER, MOP_SOAP_PASSWORD, MOP_SERVER_LOG), an optional JSON file of local
defaults (WOWCLI_CONFIG, else wowcli.local.json in the repository root), then neutral
built-ins (127.0.0.1, ports 3724/8085/7878). There is no built-in account or password.

Protocol facts (verified against the SkyFire/Trinity 5.4.8 sources):
  * auth: SRP6 (N/g from SRP6.cpp), B/g/N/s/crc/flags challenge, 75-byte proof.
    Session key K = SHA1Interleave(S) (40 bytes); M1 = SHA1(H(N)^H(g) | H(I) | s | A | B | K).
  * world: 4-byte server header (uint16 size=payload+2, uint16 opcode); client pre-auth
    header is 6 bytes (uint16 size=payload+4, uint32 opcode). After CMSG_AUTH_SESSION all
    headers are 4 bytes: uint32 (size << 13 | opcode) encrypted with ARC4-drop1024 keyed by
    HMAC-SHA1(ServerEncryptionKey, K) for receive and HMAC-SHA1(ServerDecryptionKey, K) for
    send. Payloads are never encrypted.
  * digest = SHA1(account | 00000000 | clientSeed | serverSeed | K), sent scattered.
"""
import argparse
import atexit
import base64
import hashlib
import hmac
import http.client
import json
import math
import os
import random
import re
import select
import shlex
import socket
import sqlite3
import struct
import subprocess
import sys
import time
import threading
import zlib
import faulthandler
from contextlib import ExitStack, closing, contextmanager

from wowcli import character_appearance, character_delete, character_options, character_rename, characters, command_help, realm_notices, session
from wowcli.gameplay import item_collection, quest_navigation
from navpath import nav as navigation
from wowcli.session import ActionDeadlineExceeded as _ActionDeadlineExceeded
from wowcli.factions import FACTION_BY_RACE
from wowcli.plugins import runtime as plugins
from wowcli.client_data import ClientCatalog
from wowcli.gameplay import appearance, barber, directional_step, emote_animations, playerbots, step_packets, transmog_profiles
from wowcli.gameplay import auction_notices, bag_space, item_sets, loot_method, vignettes
from wowcli.gameplay import (
    alter_time, atonement, blink, cast_move, cold_snap, deterrence, disengage, evocation, frozen_orb, healing_auras, gifts, ground_protection, hunt, lightwell, mirror_image,
    rune_of_power, spell_areas, spell_click, uplift, void_shift,
)
from wowcli.gameplay import bank_moves, environment, experience, exploration, gear_up, quest_region, glyphs, item_destroy, item_info, jumping, knockback, ledge_drop, location, reactions, movement_effects, movement_force, npc_approach, npc_speech
from wowcli.gameplay import consumables, first_aid, hunter_traps, material_processing, rogue_poisons, spell_reflection
from wowcli.gameplay import auras, auto_repeat, combo_points, control, cutscenes, death_gate, dispels, dispel_packets, interrupts, melee, minimap_tracking, profession_inspection, runes, spell_equipment, spell_info, threat, threat_packets, titles
from wowcli.gameplay import affliction_channels, affliction_dots, area_knockback, brimstone, burning_rush, capacitor_totem, cast_on, chaos_bolt, combat_escape, concealment, conjured_food, crowd_control, damage_shields, dark_bargain, dark_soul, distract, demonic_circle, demonic_gateway, doom, drain_life, earth_totem, ember_builders, ember_tap, follow_member, grip, ground_healing, group_combat, group_healing, healing, healthstone, hand_of_guldan, hellfire, immolate, imp_swarm, haunt, havoc, holy_prism, intervene, leap_of_faith, life_tap, lights_hammer, mage_travel, mass_dispel, metamorphosis, mortal_coil, object_opening, paladin_hand, party_resurrection, rain_of_fire, ally_defense, raid_buffs, raid_debuffs, raid_defense, raid_haste, reading, resurrection_packets, ring_of_frost, sacrificial_pact, seed_of_corruption, shadow_bolt, shadowburn, shadowfury, smoke_bomb, solar_beam, soul_fire, soul_swap, storm_earth_fire, summoning, symbiosis, targeting, taunt, totems, touch_of_karma, transcendence, tremor_totem, twilight_ward, unending_resolve, unit_casts, unit_references, unstuck, void_ray, war_banners, wild_mushroom, windwalk_totem, zen_meditation, zen_pilgrimage
from wowcli.gameplay import vendor_exchange, vendor_purchase, vendor_refunds, vendor_sales
from wowcli.gameplay import chess, culling, duels, joust, joust_duel, pvp_strand_siege, violet_hold, world_states
from wowcli.gameplay import area_triggers
from wowcli.gameplay.area_triggers import AreaTrigger, AreaTriggerTracker
from wowcli.gameplay.spell_results import SPELL_FAILED_NAMES, failure_details as cast_failure_details
from wowcli.gameplay.lfg_queue_packets import PLAYER_REWARD, PROPOSAL_REPLY, encode_leave, encode_proposal_reply
from wowcli.packet import (BitWriter, ByteReader, guid_byte_seq, guid_mask_bits, packed_guid, player_guid,
                           read_raw_packed_guid)
from wowcli.gameplay import flight_route, flying_mount, gilneas_ship, ground_links, ground_walk, high_seas, isle_decks, movement_root, pandaren, pvp_capture, pvp_conquest, pvp_conquest_siege, pvp_ctf, pvp_alterac_supplies, pvp_gunship, pvp_halaa_actions, pvp_mine_actions, pvp_orb, pvp_seaforium, pvp_sight, pvp_strand_relic, quest_ride, swim_shore, swimming, transport_ride, transports, travel, vehicle_flight, water_walk, zanvess
from wowcli.gameplay import encounter_journal, fish_tackle
from wowcli.gameplay import achievements, archaeology, auction, auction_buyer, auction_sales, auction_scan, aura_cancel, bags, baine, bank, battleground_revive, black_market, bonus_rolls, cast_control, casting, challenge_mode, channel_healing, channels, character_stats, combat_log, combat_state, currencies, death_recovery, dialogue_text, elegon, emotes, emperor, enchantments, equipment, escort, feng, fishing, flight_routes, focused_combat, garajal, garalon, gate_signal, gathering, gear_sets, gossip, guild, halion, hearthstone, immerseus, inspection, instance_activity, instance_difficulty, instance_lockouts, instance_progress, inventory, item_sockets, item_templates, item_upgrades, item_use, jikun_wings, kalecgos, lfg_eligibility, lfg_queue, lockpicking, loot, loot_roll_packets, loot_rolls, mail, mail_send, meljarak, merchant, mounts, movement_speed, murozond, party, pavalak, pickpocket, posture, professions, pvp, pvp_flag, pvp_scoreboard, proving_grounds, quest_acceptance, quest_choice, quest_dialog, quest_items, quest_progress, quest_rewards, quest_sharing, quests, raigonn, reforging, refreshments, repair, reputation, roll_movement, scenario, services, shekzeer, social, specializations, speech, spell_charges, spellbook, spirit_kings, start_timer, talents, tayak, tortos, trade, transmog, unsok, vehicles, void_storage, void_storage_packets, vojak, whispers, who, world_view
from wowcli.gameplay import hotfixes, rotation
from wowcli.gameplay.rotation import CLASS_ROTATIONS, MELEE_RANGE, RANGED_CLASSES, UNIT_FLAG_STUNNED, finish_cast
from wowcli.gameplay.pets import actions as pet_actions
from wowcli.gameplay.pets import creature_charm, health_funnel, masters_call, mend_pet, warlock_summon
from wowcli.gameplay.pets import battle as pet_battle
from wowcli.gameplay.pets import battle_view as pet_battle_view
from wowcli.gameplay.pets import care as pet_care
from wowcli.gameplay.pets import casting as pet_casting
from wowcli.gameplay.pets import collection as pet_collection
from wowcli.gameplay.pets import changes as pet_changes
from wowcli.gameplay.pets import companion as pet_companion
from wowcli.gameplay import pvp_honor, pvp_inspection, pvp_record, raid_roster, waiting
from wowcli.gameplay import battleground_packets, battleground_queue, calendar, calendar_packets, combat_rest, far_sight, game_error, instance_attempts, instance_history, instance_preflight, scenes, story_journal, transfer_abort
from wowcli.gameplay import guild_admin, guild_bank, guild_bank_packets, guild_charter, guild_charter_packets, guild_finder, guild_finder_packets, guild_members
from wowcli.gameplay.pets import hunter as hunter_pets
from wowcli.gameplay.pets import hunter_care
from wowcli.gameplay.pets import journal as battle_pet
from wowcli.gameplay import instance_regroup, places, quest_focus
from wowcli.gameplay.pets import collection_gaps as pet_collection_gaps
from wowcli.gameplay.pets import presets as pet_presets
from wowcli.gameplay.pets import learning as pet_learning
from wowcli.gameplay.pets import orders as pet_orders
from wowcli.gameplay.pets import wild as wild_pets

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# Stall watchdog: a verb that spins without pumping the socket shows nothing in the log. When pump() has not run for
# HEADLESS_STALL_DUMP seconds (default 45, 0 = off), dump every thread's Python stack once per stall.
_STALL_LAST = [time.time(), False]


def _stall_watchdog_touch():
    _STALL_LAST[0] = time.time()
    _STALL_LAST[1] = False


def _stall_watchdog_start():
    limit = float(os.environ.get("HEADLESS_STALL_DUMP", "45") or 0)
    if limit <= 0:
        return

    def _run():
        while True:
            time.sleep(5)
            if not _STALL_LAST[1] and time.time() - _STALL_LAST[0] > limit:
                _STALL_LAST[1] = True
                print("STALL-DUMP: no socket pump for %.0f s - Python stacks follow" % (time.time() - _STALL_LAST[0]), flush=True)
                try:
                    faulthandler.dump_traceback(file=sys.stdout, all_threads=True)
                    sys.stdout.flush()
                except Exception as exc:  # noqa: BLE001 - diagnostics only
                    print("STALL-DUMP failed: %s" % exc, flush=True)
    threading.Thread(target=_run, name="stall-watchdog", daemon=True).start()

# w17: every print (log() and emit()) must survive characters the Windows console encoding cannot represent - a
# party-member-stats line with such characters killed two dungeon masters (UnicodeEncodeError in cp1252).
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass

# ---------------------------------------------------------------------------
# SRP6 / crypt constants (SkyFire src/server/shared/Cryptography/...)
# ---------------------------------------------------------------------------
N_HEX = "894B645E89E1535BBDAD5B8B290650530801B18EBFBF5E8FAB3C82872A3E9BB7"
N_BYTES_LE = bytes.fromhex(N_HEX)[::-1]          # SRP6::N is little-endian on the wire
N_INT = int.from_bytes(N_BYTES_LE, "little")
G_INT = 7
K_MULT = 3
SERVER_ENCRYPTION_KEY = bytes([0x08, 0xF1, 0x95, 0x9F, 0x47, 0xE5, 0xD2, 0xDB,
                               0xA1, 0x3D, 0x77, 0x8F, 0x3F, 0x3E, 0xE7, 0x00])
SERVER_DECRYPTION_KEY = bytes([0x40, 0xAA, 0xD3, 0x92, 0x26, 0x71, 0x43, 0x47,
                               0x3A, 0x31, 0x08, 0xA6, 0xE7, 0xDC, 0x98, 0x2A])

CLIENT_BUILD = 18414

# opcodes (Opcodes.cpp wire numbers, 5.4.8 18414)
CMSG_PING = 0x0012
CMSG_TIME_SYNC_RESPONSE = 0x01DB
CMSG_AUTH_SESSION = 0x00B2
CMSG_ENUM_CHARACTERS = 0x00E0
CMSG_PLAYER_LOGIN = 0x158F
CMSG_BATTLEMASTER_JOIN = 0x0769
CMSG_BATTLEMASTER_JOIN_ARENA = 0x02D2   # #570: body = uint8 slot (BattleGroundHandler.cpp:575-577)
CMSG_BATTLEFIELD_PORT = 0x1379
CMSG_DUEL_PROPOSED = 0x1A26
CMSG_GROUP_INVITE = 0x072D
CMSG_DUEL_RESPONSE = 0x03E2
MSG_VERIFY_CONNECTIVITY = 0x4F57
MSG_MOVE_WORLDPORT_ACK = 0x1FAD

SMSG_AUTH_CHALLENGE = 0x0949
SMSG_AUTH_RESPONSE = 0x0ABA
SMSG_ENUM_CHARACTERS_RESULT = 0x11C3
SMSG_LOGIN_VERIFY_WORLD = 0x1C0F
SMSG_TIME_SYNC_REQUEST = 0x1A8F
CMSG_LOGOUT_REQUEST = 0x1349     # Opcodes.h:277
SMSG_LOGOUT_RESPONSE = 0x008F    # Opcodes.h:843: u32 result (0 = ok), u8 instant
SMSG_LOGOUT_COMPLETE = 0x142F    # Opcodes.h:842
SMSG_PONG = 0x1969
SMSG_TRANSFER_PENDING = 0x061B
SMSG_NEW_WORLD = 0x1C3B
SMSG_BATTLEFIELD_STATUS = battleground_packets.CLEARED
SMSG_BATTLEFIELD_STATUS_QUEUED = battleground_packets.QUEUED
SMSG_BATTLEFIELD_STATUS_NEEDCONFIRMATION = battleground_packets.INVITED
SMSG_BATTLEFIELD_STATUS_ACTIVE = battleground_packets.ACTIVE
SMSG_BATTLEFIELD_STATUS_FAILED = battleground_packets.FAILED
SMSG_COMPRESSED_PACKET = 0x1568
SMSG_CAST_FAILED = 0x143A
SMSG_SPELL_GO = 0x09D8                       # Opcodes.h:1091
SMSG_INVENTORY_CHANGE_FAILURE = 0x0C1E      # Opcodes.h:804 (use-item rejected: ITEM_NOT_FOUND etc.)
SMSG_UPDATE_OBJECT = 0x1792     # bug fix (issue #165): was 0x1BAB; Opcodes.h:1162 says 0x1792
SMSG_UPDATE_WORLD_STATE = 0x121B

# --- S1a additions: near-teleport ack, chat, group, char create -----------
# Opcodes verified against src/server/game/{Handlers,Server/Protocol/Opcodes.h}
# on this repo, not from the doc alone (issue #165 asks for this).
CMSG_MOVE_TELEPORT_ACK = 0x0078
SMSG_MOVE_TELEPORT = 0x0B39

CMSG_MESSAGECHAT_SAY = 0x0A9A
CMSG_MESSAGECHAT_EMOTE = 0x103E
CMSG_MESSAGECHAT_YELL = 0x04AA
CMSG_MESSAGECHAT_PARTY = 0x109A
CMSG_MESSAGECHAT_RAID = 0x083E
CMSG_MESSAGECHAT_WHISPER = 0x123E
# channel + guild chat, channel join, guild invite accept (Opcodes.h:300,303,251,202,646,766)
CMSG_MESSAGECHAT_CHANNEL = 0x00BB
CMSG_MESSAGECHAT_GUILD = 0x0CAE
CMSG_JOIN_CHANNEL = 0x148E
SMSG_MESSAGECHAT = 0x1A9A

CMSG_GROUP_INVITE_RESPONSE = 0x0D61
CMSG_GROUP_UNINVITE_GUID = 0x0CE1
CMSG_GROUP_SET_LEADER = 0x15BB
CMSG_GROUP_SET_ROLES = 0x1A92
CMSG_GROUP_DISBAND = 0x1798
# #373: dungeon difficulty (Opcodes.h:459 CMSG, :1050 SMSG; handler MiscHandler.cpp:1950 reads one uint32 = Difficulty enum,
# DBCEnums.h:409-412: 1 = DUNGEON_DIFFICULTY_NORMAL, 2 = DUNGEON_DIFFICULTY_HEROIC). The server answers with
# SMSG_SET_DUNGEON_DIFFICULTY (Player.cpp:22163, one uint32) to every group member via Group::SetDungeonDifficulty (Group.cpp:2583).
CMSG_SET_DUNGEON_DIFFICULTY = instance_difficulty.DUNGEON_REQUEST
SMSG_SET_DUNGEON_DIFFICULTY = 0x1283
CMSG_LOOT_METHOD = 0x0DE1
CMSG_GROUP_RAID_CONVERT = 0x032C
CMSG_RAID_TARGET_UPDATE = 0x0886
CMSG_RAID_READY_CHECK = 0x0817
CMSG_RAID_READY_CHECK_CONFIRM = 0x158B
CMSG_REQUEST_PARTY_MEMBER_STATS = 0x0806


# --- S1b additions (issue #172): movement, mount/taxi, quest, loot, trade,
# LFG/BG group queue, death. Opcodes verified against src/server/game
# {Handlers,Server/Packets/MovementPackets.cpp,Server/Protocol/Opcodes.h}
# on this repo, not from the doc alone.
MSG_MOVE_START_FORWARD = 0x095A
MSG_MOVE_JUMP = 0x1153
MSG_MOVE_HEARTBEAT = 0x01F2
MSG_MOVE_STOP = 0x08F1
MSG_MOVE_SET_FACING = 0x1050

CMSG_CAST_SPELL = 0x0206
CMSG_CANCEL_AUTO_REPEAT_SPELL = 0x1272
CMSG_ACTIVATE_TAXI = 0x03C9

CMSG_PUSHQUESTTOPARTY = 0x03D2
CMSG_QUESTGIVER_ACCEPT_QUEST = 0x06D1
CMSG_QUESTGIVER_COMPLETE_QUEST = 0x0659
CMSG_QUESTGIVER_CHOOSE_REWARD = 0x07CB


CMSG_LFG_JOIN = 0x046B
CMSG_LFG_SET_ROLES = 0x08A2
CMSG_LFG_LEAVE = 0x01E0
CMSG_BATTLEFIELD_LEAVE = 0x0257

CMSG_SET_SELECTION = 0x0740
CMSG_REPOP_REQUEST = 0x134A
CMSG_RECLAIM_CORPSE = 0x03D3
CMSG_RESURRECT_RESPONSE = 0x0B0C
SMSG_RESURRECT_REQUEST = 0x1062

# --- S2 additions (issue #191): area triggers, transport-relative movement,
# duel step verb, item-on-item use. Opcodes verified against src/server/game/
# Server/Protocol/Opcodes.h (wire numbers match the enum values directly on
# this build, same convention already used above for every other opcode).
CMSG_AREATRIGGER = 0x1C44
CMSG_SELECT_FACTION = 0x0027   # Handlers/MiscHandler.cpp HandleSelectFactionOpcode: u32 choice (0 = Horde, 1 = Alliance)
CMSG_USE_ITEM = 0x1CC1
TARGET_FLAG_UNIT = 0x00000002
TARGET_FLAG_CORPSE_ALLY = 0x00008000
TARGET_FLAG_DEST_LOCATION = 0x00000040
TARGET_FLAG_ITEM = 0x00000010
TARGET_FLAG_TRADE_ITEM = 0x00001000
TARGET_FLAG_GLYPH_SLOT = 0x00020000
TARGET_FLAG_GAMEOBJECT = 0x00000800   # SpellDefines.h:198; targetGuid is a GO guid (HighGuid::GameObject 0xF11)

# --- #470 additions: start-zone quest-chain verbs. Opcode wire numbers from
# src/server/game/Server/Protocol/Opcodes.h; layouts replayed from the handler read order.
CMSG_GOSSIP_HELLO = 0x12F3
CMSG_GOSSIP_SELECT_OPTION = 0x0748
CMSG_SELECT_FACTION = 0x0027
CMSG_GAMEOBJ_USE = 0x06D8
CMSG_GAMEOBJ_REPORT_USE = 0x06D9
CMSG_ATTACKSWING = 0x02E7
CMSG_ATTACKSTOP = 0x0345
CMSG_SPELLCLICK = 0x067A
SMSG_GOSSIP_MESSAGE = gossip.MESSAGE
HIGHGUID_GAMEOBJECT = 0xF11
# #470 response observers (logged by name+size so a run can prove the server accepted the verb)
OBSERVED_470 = {0x0B01: "SMSG_TRIGGER_CINEMATIC", 0x1A9E: "SMSG_ATTACKSTART", 0x12AF: "SMSG_ATTACKSTOP", 0x06AA: "SMSG_ATTACKERSTATEUPDATE",
                0x128A: "SMSG_LOOT_RESPONSE", 0x123F: "SMSG_LOOT_RELEASE_RESPONSE",
                0x034E: "SMSG_GOSSIP_COMPLETE", 0x06AF: "SMSG_AI_REACTION",
                0x134C: "SMSG_QUESTGIVER_QUEST_DETAILS", 0x02D4: "SMSG_QUESTGIVER_QUEST_LIST",
                0x1AAE: "SMSG_LIST_INVENTORY", 0x189F: "SMSG_TRAINER_LIST", 0x09D8: "SMSG_SPELL_GO"}

# race -> racial language (SharedDefines.h LANG_ORCISH=1 Horde, LANG_COMMON=7
# Alliance; used so chat isn't sent in the rejected LANG_UNIVERSAL).
LANG_UNIVERSAL = 0
LANG_ORCISH = 1
LANG_COMMON = 7
RACE_LANGUAGE = {race: LANG_ORCISH if faction == "horde" else LANG_COMMON
                 for race, faction in FACTION_BY_RACE.items()}

# Battleground objective world states. These are what the client's scoreboard reads, so
# watching them is end-to-end proof that an objective actually changed hands - no server-side
# instrumentation required. Ids from src/server/game/Battlegrounds/Zones/Battleground{AB,WS,EY}.h.
WORLD_STATES = {
    # Arathi Basin (map 529)
    1776: "AB/alliance-resources", 1777: "AB/horde-resources",
    1778: "AB/horde-bases",        1779: "AB/alliance-bases",
    # Warsong Gulch (map 489)
    1581: "WS/alliance-captures",  1582: "WS/horde-captures",
    2338: "WS/horde-flag-state",   2339: "WS/alliance-flag-state",
    # Eye of the Storm (map 566)
    2749: "EY/alliance-resources", 2750: "EY/horde-resources",
    2752: "EY/alliance-bases",     2753: "EY/horde-bases",
    2757: "EY/netherstorm-flag",
    2769: "EY/flag-state-alliance", 2770: "EY/flag-state-horde",
}
# #898 Tol Barad (BattlefieldTB.h TolBaradWorldStates) so --trace / world_states show the TB war UI values.
for _id, _n in {
    5385: "alliance-controls-show", 5384: "horde-controls-show", 5546: "alliance-attacking-show",
    5547: "horde-attacking-show", 5348: "buildings-captured", 5349: "buildings-captured-show",
    5347: "towers-destroyed", 5350: "towers-destroyed-show", 5334: "faction-controlling",
    5332: "time-next-battle", 5387: "time-next-battle-show", 5333: "time-battle-end",
    5346: "time-battle-end-show", 5684: "state-preparations", 5344: "state-battle",
    5376: "progress-show", 5377: "progress", 5378: "progress-grey", 5469: "keep-horde",
    5470: "keep-alliance", 5418: "garrison-horde-controlled", 5419: "garrison-horde-capturing",
    5421: "garrison-alliance-capturing", 5422: "garrison-alliance-controlled",
    5423: "vigil-horde-controlled", 5424: "vigil-horde-capturing", 5426: "vigil-alliance-capturing",
    5427: "vigil-alliance-controlled", 5428: "slagworks-horde-controlled", 5429: "slagworks-horde-capturing",
    5431: "slagworks-alliance-capturing", 5432: "slagworks-alliance-controlled",
}.items():
    WORLD_STATES[_id] = "TB/" + _n

SMSG_COMPRESSED_UPDATE_OBJECT = 0x1BD0
# #900/#898 battlefield manager (Opcodes.h:68-71,574-578): entry invite = "join the war", queue invite = "join the queue"
CMSG_BATTLEFIELD_MGR_ENTRY_INVITE_RESPONSE = 0x1806
CMSG_BATTLEFIELD_MGR_QUEUE_INVITE_RESPONSE = 0x0A97
SMSG_BATTLEFIELD_MGR_ENTRY_INVITE = 0x1226
SMSG_BATTLEFIELD_MGR_QUEUE_INVITE = 0x142E
SMSG_BATTLEFIELD_MGR_ENTERED = 0x081B
SMSG_BATTLEFIELD_MGR_EJECTED = 0x18C2
SMSG_BATTLEFIELD_MGR_QUEUE_REQUEST_RESPONSE = 0x08BE

SOTA_BG_TYPE = 9          # strand_of_the_ancients
SOTA_MAP = 607

OPCODE_NAMES = {
    0x0ABA: "SMSG_AUTH_RESPONSE", 0x11C3: "SMSG_ENUM_CHARACTERS_RESULT",
    0x1C0F: "SMSG_LOGIN_VERIFY_WORLD", 0x1A8F: "SMSG_TIME_SYNC_REQUEST",
    0x1969: "SMSG_PONG", 0x061B: "SMSG_TRANSFER_PENDING", 0x1C3B: "SMSG_NEW_WORLD",
    scenes.PLAY: "SMSG_PLAY_SCENE", scenes.CANCEL: "SMSG_CANCEL_SCENE",
    transfer_abort.OPCODE: "SMSG_TRANSFER_ABORTED",
    0x1F9A: "SMSG_MOVE_WATER_WALK", 0x086A: "SMSG_MOVE_LAND_WALK",
    0x0C60: "SMSG_MOVE_FEATHER_FALL", 0x08E0: "SMSG_MOVE_NORMAL_FALL",
    0x1802: "SMSG_MOVE_SET_HOVER", 0x02D3: "SMSG_MOVE_UNSET_HOVER",
    targeting.BREAK_TARGET: "SMSG_BREAK_TARGET", targeting.CLEAR_TARGET: "SMSG_CLEAR_TARGET",
    runes.CONVERT: "SMSG_CONVERT_RUNE", runes.RESYNC: "SMSG_RESYNC_RUNES",
    combo_points.PLAYER: "SMSG_UPDATE_COMBO_POINTS", combo_points.MOVER: "SMSG_PET_UPDATE_COMBO_POINTS",
    control.ACTIVE_MOVER: "SMSG_MOVE_SET_ACTIVE_MOVER",
    control.CLIENT_CONTROL: "SMSG_CLIENT_CONTROL_UPDATE",
    control.AURA: "SMSG_LOSS_OF_CONTROL_AURA_UPDATE",
    control.ADD: "SMSG_ADD_LOSS_OF_CONTROL", control.REMOVE: "SMSG_REMOVE_LOSS_OF_CONTROL",
    titles.EARNED: "SMSG_TITLE_EARNED", titles.LOST: "SMSG_TITLE_LOST",
    loot.packets.ASSIGNMENT: "SMSG_LOOT_LIST",
    **pet_changes.MESSAGES,
    **spellbook.CHANGES,
    **character_stats.CLOCK_MESSAGES,
    character_stats.INEBRIATION: "SMSG_CROSSED_INEBRIATION_THRESHOLD",
    pet_companion.RESPONSE: "SMSG_BATTLE_PET_QUERY_NAME_RESPONSE",
    combat_log.DAMAGE_SHIELD: "SMSG_SPELL_DAMAGE_SHIELD",
    combat_log.ENERGIZE: "SMSG_SPELLENERGIZELOG",
    combat_log.BUILDING: "SMSG_DESTRUCTIBLE_BUILDING_DAMAGE",
    combat_log.IMMUNITY: "SMSG_SPELL_OR_DAMAGE_IMMUNE", combat_log.SPELL_MISS: "SMSG_SPELLLOGMISS",
    calendar_packets.LOCKOUT_ADDED: "SMSG_CALENDAR_RAID_LOCKOUT_ADDED",
    calendar_packets.LOCKOUT_REMOVED: "SMSG_CALENDAR_RAID_LOCKOUT_REMOVED",
    instance_lockouts.SAVE_CREATED: "SMSG_INSTANCE_SAVE_CREATED",
    instance_lockouts.OWNERSHIP: "SMSG_UPDATE_INSTANCE_OWNERSHIP",
    instance_lockouts.SAVED_MAP: "SMSG_UPDATE_LAST_INSTANCE",
    death_recovery.PRE_RESURRECT: "SMSG_PRE_RESURRECT",
    death_recovery.DURABILITY_DAMAGE: "SMSG_DURABILITY_DAMAGE_DEATH",
    environment.WEATHER: "SMSG_WEATHER",
    environment.DAMAGE: "SMSG_ENVIRONMENTALDAMAGELOG",
    environment.START: "SMSG_START_MIRROR_TIMER", environment.STOP: "SMSG_STOP_MIRROR_TIMER",
    location.PHASE_SHIFT: "SMSG_SET_PHASE_SHIFT",
    vignettes.UPDATE: "SMSG_VIGNETTE_UPDATE",
    area_triggers.DENIED: "SMSG_AREA_TRIGGER_DENIED",
    game_error.OPCODE: "SMSG_DISPLAY_GAME_ERROR",
    0x0433: "SMSG_BATTLEFIELD_STATUS", 0x122E: "SMSG_BATTLEFIELD_STATUS_QUEUED",
    0x1EAF: "SMSG_BATTLEFIELD_STATUS_NEEDCONFIRMATION",
    0x1AAF: "SMSG_BATTLEFIELD_STATUS_ACTIVE", 0x1140: "SMSG_BATTLEFIELD_STATUS_FAILED",
    0x1568: "SMSG_COMPRESSED_PACKET",
    0x1226: "SMSG_BATTLEFIELD_MGR_ENTRY_INVITE", 0x142E: "SMSG_BATTLEFIELD_MGR_QUEUE_INVITE",
    0x081B: "SMSG_BATTLEFIELD_MGR_ENTERED", 0x18C2: "SMSG_BATTLEFIELD_MGR_EJECTED",
    0x08BE: "SMSG_BATTLEFIELD_MGR_QUEUE_REQUEST_RESPONSE",
}


def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        # w17: a party-member-stats line with non-cp1252 characters killed the client (Windows console encoding).
        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        print(line.encode(enc, errors="replace").decode(enc, errors="replace"), flush=True)


TRACE = False


def sha1(data):
    return hashlib.sha1(data).digest()


# ---------------------------------------------------------------------------
# ARC4 (standard RC4, as EVP_rc4) and the world header crypt
# ---------------------------------------------------------------------------
class Arc4:
    def __init__(self, key):
        s = list(range(256))
        j = 0
        for i in range(256):
            j = (j + s[i] + key[i % len(key)]) & 0xFF
            s[i], s[j] = s[j], s[i]
        self.s = s
        self.i = 0
        self.j = 0

    def crypt(self, data):
        out = bytearray(data)
        s, i, j = self.s, self.i, self.j
        for n in range(len(out)):
            i = (i + 1) & 0xFF
            j = (j + s[i]) & 0xFF
            s[i], s[j] = s[j], s[i]
            out[n] ^= s[(s[i] + s[j]) & 0xFF]
        self.i, self.j = i, j
        return bytes(out)


class WorldCrypt:
    """Client side of AuthCrypt: receive key from ServerEncryptionKey, send key from
    ServerDecryptionKey; both ARC4-drop1024. Only the 4-byte headers are crypted."""

    def __init__(self, session_key):
        self.recv = Arc4(hmac.new(SERVER_ENCRYPTION_KEY, session_key, hashlib.sha1).digest())
        self.send = Arc4(hmac.new(SERVER_DECRYPTION_KEY, session_key, hashlib.sha1).digest())
        self.recv.crypt(bytes(1024))
        self.send.crypt(bytes(1024))
        self.enabled = False


# ---------------------------------------------------------------------------
# S1b (issue #172): table-driven MovementStatusElements encoder.
#
# 5.4.8 does not send a fixed MovementInfo layout: each MSG_MOVE_* opcode has
# its own field/bit ORDER (but the same field SET for the four opcodes used
# here), read back element-by-element by
# WorldPackets::Movement::ReadMovementInfo (Server/Packets/MovementPackets.cpp:
# 24-272) via GetMovementStatusElementsSequence(opcode) (Movement/
# MovementStructures.cpp:6670). The tables below are transcribed verbatim from
# MovementStructures.cpp (MovementHeartBeat:176, MovementSetFacing:330,
# MovementStartForward:561, MovementStop:946), with the MSE prefix stripped.
#
# Bit vs. byte semantics (verified against ByteBuffer.h): WriteBit/ReadBit bits
# accumulate in a single bitstream that is only flushed to a byte boundary when
# a raw (non-bit) field is read/written (ByteBuffer::read<T>() calls
# ResetBitPos() first; the real client's writer must FlushBits() at the same
# point). guid mask bits are inverted-free booleans; guid byte values use
# WriteByteSeq, which XORs the wire byte with 1 (ByteBuffer.h:186-196) - the
# same trick already used by packed_guid()/guid_mask_bits()/guid_byte_seq()
# for CMSG_GROUP_INVITE etc.
#
# "Has*" bit polarity (from ReadMovementInfo's case list): MSEHasMovementFlags,
# MSEHasMovementFlags2, MSEHasTimestamp, MSEHasOrientation, MSEHasPitch,
# MSEHasSplineElevation, MSEHasCounter are INVERTED (`has = !ReadBit()`, so a
# 0 bit means "present"); MSEHasTransportData, MSEHasFallData,
# MSEHasFallDirection are NOT inverted. This encoder only ever sends grounded,
# non-transport, non-falling movement (mount/flight speed still uses plain
# heartbeats; no MSETransport*/MSEFall*/MSEPitch/MSESplineElevation payload is
# produced), which is everything the walk/goto/face/stop verbs and T4/T5 need;
# on-transport relative movement (T6/T7) is out of scope here (see report).
MSE_JUMP = (
    "PositionY", "PositionX", "PositionZ", "HasGuidByte1", "HasGuidByte7", "HasMovementFlags2",
    "HasGuidByte5", "HasSplineElevation", "HasOrientation", "HasGuidByte6", "HasGuidByte4",
    "ZeroBit", "HasTransportData", "ZeroBit", "ForcesCount", "HasPitch", "HasMovementFlags",
    "HasTimestamp", "HasCounter", "HasGuidByte3", "ZeroBit", "HasFallData", "HasGuidByte2",
    "HasGuidByte0", "HasTransportGuidByte2", "HasTransportGuidByte3", "HasTransportGuidByte1",
    "HasTransportGuidByte4", "HasTransportTime2", "HasTransportGuidByte5", "HasTransportGuidByte6",
    "HasTransportGuidByte0", "HasTransportGuidByte7", "HasTransportTime3", "MovementFlags",
    "MovementFlags2", "HasFallDirection", "GuidByte7", "GuidByte1", "GuidByte0", "Forces",
    "GuidByte2", "GuidByte6", "GuidByte3", "GuidByte4", "GuidByte5", "FallVerticalSpeed",
    "FallSinAngle", "FallCosAngle", "FallHorizontalSpeed", "FallTime", "TransportGuidByte5",
    "TransportGuidByte7", "TransportSeat", "TransportGuidByte4", "TransportGuidByte0",
    "TransportPositionZ", "TransportGuidByte6", "TransportGuidByte2", "TransportPositionY",
    "TransportTime", "TransportPositionX", "TransportTime2", "TransportGuidByte1",
    "TransportGuidByte3", "TransportTime3", "TransportOrientation", "SplineElevation",
    "Orientation", "Pitch", "Counter", "Timestamp",
)

MSE_HEARTBEAT = [
    "PositionZ", "PositionX", "PositionY", "ForcesCount", "HasMovementFlags",
    "ZeroBit", "HasCounter", "HasGuidByte3", "HasGuidByte6", "HasPitch",
    "ZeroBit", "ZeroBit", "HasGuidByte7", "HasGuidByte2", "HasGuidByte4",
    "HasMovementFlags2", "HasOrientation", "HasTimestamp", "HasTransportData",
    "HasFallData", "HasGuidByte5", "HasSplineElevation", "HasGuidByte1",
    "HasGuidByte0", "HasTransportGuidByte5", "HasTransportGuidByte3",
    "HasTransportGuidByte6", "HasTransportGuidByte0", "HasTransportGuidByte7",
    "HasTransportTime3", "HasTransportGuidByte1", "HasTransportGuidByte2",
    "HasTransportGuidByte4", "HasTransportTime2", "MovementFlags",
    "HasFallDirection", "MovementFlags2", "GuidByte2", "GuidByte3",
    "GuidByte6", "GuidByte1", "GuidByte4", "GuidByte7", "Forces", "GuidByte5",
    "GuidByte0", "FallSinAngle", "FallCosAngle", "FallHorizontalSpeed",
    "FallVerticalSpeed", "FallTime", "TransportGuidByte1",
    "TransportGuidByte3", "TransportGuidByte2", "TransportGuidByte0",
    "TransportTime3", "TransportSeat", "TransportGuidByte7",
    "TransportPositionX", "TransportGuidByte4", "TransportTime2",
    "TransportPositionY", "TransportGuidByte6", "TransportGuidByte5",
    "TransportPositionZ", "TransportTime", "TransportOrientation", "Counter",
    "Orientation", "Pitch", "Timestamp", "SplineElevation",
]

MSE_SET_FACING = [
    "PositionY", "PositionX", "PositionZ", "HasGuidByte5", "HasMovementFlags2",
    "HasGuidByte3", "HasGuidByte2", "ForcesCount", "ZeroBit", "HasPitch",
    "HasGuidByte0", "HasOrientation", "HasTimestamp", "ZeroBit", "HasCounter",
    "HasGuidByte4", "ZeroBit", "HasGuidByte1", "HasGuidByte6", "HasFallData",
    "HasMovementFlags", "HasSplineElevation", "HasTransportData",
    "HasGuidByte7", "HasTransportGuidByte7", "HasTransportGuidByte0",
    "HasTransportTime2", "HasTransportGuidByte3", "HasTransportGuidByte6",
    "HasTransportTime3", "HasTransportGuidByte2", "HasTransportGuidByte5",
    "HasTransportGuidByte1", "HasTransportGuidByte4", "HasFallDirection",
    "MovementFlags2", "MovementFlags", "Forces", "GuidByte0", "GuidByte6",
    "GuidByte3", "GuidByte1", "GuidByte2", "GuidByte7", "GuidByte4",
    "GuidByte5", "TransportGuidByte0", "TransportGuidByte2",
    "TransportOrientation", "TransportGuidByte7", "TransportTime3",
    "TransportGuidByte5", "TransportTime", "TransportPositionX",
    "TransportTime2", "TransportPositionZ", "TransportSeat",
    "TransportPositionY", "TransportGuidByte4", "TransportGuidByte3",
    "TransportGuidByte6", "TransportGuidByte1", "FallTime",
    "FallVerticalSpeed", "FallHorizontalSpeed", "FallSinAngle", "FallCosAngle",
    "Counter", "Timestamp", "SplineElevation", "Orientation", "Pitch",
]

MSE_START_FORWARD = [
    "PositionZ", "PositionX", "PositionY", "HasMovementFlags2", "ZeroBit",
    "HasCounter", "ZeroBit", "HasGuidByte0", "HasOrientation", "HasFallData",
    "ForcesCount", "HasGuidByte4", "HasGuidByte1", "HasTimestamp",
    "HasGuidByte7", "HasPitch", "HasTransportData", "HasGuidByte5",
    "HasMovementFlags", "HasGuidByte3", "HasSplineElevation", "HasGuidByte2",
    "HasGuidByte6", "ZeroBit", "HasTransportGuidByte1", "HasTransportTime3",
    "HasTransportGuidByte3", "HasTransportGuidByte4", "HasTransportGuidByte2",
    "HasTransportGuidByte5", "HasTransportGuidByte0", "HasTransportGuidByte7",
    "HasTransportGuidByte6", "HasTransportTime2", "HasFallDirection",
    "MovementFlags2", "MovementFlags", "GuidByte1", "GuidByte6", "GuidByte7",
    "Forces", "GuidByte5", "GuidByte0", "GuidByte3", "GuidByte2", "GuidByte4",
    "TransportGuidByte3", "TransportGuidByte1", "TransportGuidByte6",
    "TransportPositionZ", "TransportGuidByte4", "TransportTime3",
    "TransportSeat", "TransportGuidByte7", "TransportOrientation",
    "TransportTime2", "TransportGuidByte5", "TransportGuidByte2",
    "TransportPositionX", "TransportGuidByte0", "TransportPositionY",
    "TransportTime", "FallCosAngle", "FallSinAngle", "FallHorizontalSpeed",
    "FallTime", "FallVerticalSpeed", "Timestamp", "Pitch", "SplineElevation",
    "Orientation", "Counter",
]

MSE_STOP = [
    "PositionX", "PositionY", "PositionZ", "HasGuidByte5", "HasGuidByte2",
    "HasFallData", "HasGuidByte0", "ZeroBit", "ZeroBit", "HasCounter",
    "HasGuidByte1", "ForcesCount", "HasPitch", "HasGuidByte3", "HasGuidByte4",
    "HasTransportData", "ZeroBit", "HasGuidByte6", "HasMovementFlags",
    "HasTimestamp", "HasMovementFlags2", "HasOrientation",
    "HasSplineElevation", "HasGuidByte7", "HasTransportTime2",
    "HasTransportGuidByte7", "HasTransportGuidByte4", "HasTransportGuidByte1",
    "HasTransportGuidByte0", "HasTransportGuidByte5", "HasTransportGuidByte2",
    "HasTransportGuidByte3", "HasTransportTime3", "HasTransportGuidByte6",
    "HasFallDirection", "MovementFlags2", "MovementFlags", "GuidByte0",
    "GuidByte3", "Forces", "GuidByte6", "GuidByte1", "GuidByte4", "GuidByte2",
    "GuidByte5", "GuidByte7", "Orientation", "FallVerticalSpeed",
    "FallHorizontalSpeed", "FallSinAngle", "FallCosAngle", "FallTime",
    "SplineElevation", "TransportPositionX", "TransportTime",
    "TransportGuidByte3", "TransportOrientation", "TransportPositionY",
    "TransportGuidByte2", "TransportGuidByte6", "TransportGuidByte7",
    "TransportGuidByte1", "TransportGuidByte4", "TransportTime3",
    "TransportGuidByte0", "TransportSeat", "TransportPositionZ",
    "TransportGuidByte5", "TransportTime2", "Counter", "Pitch", "Timestamp",
]

MOVEMENTFLAG_NONE = 0x00000000
MOVEMENTFLAG_FORWARD = 0x00000001

# Known area-trigger centers for the legacy walk/goto check and the
# `areatrigger` verb (issue #191). id 2230 is shared with the AC sibling
# client (confirmed: world.areatrigger_teleport id=2230 -> target_map=389,
# "OrgrimmarInstance Entrance Target 001", i.e. Ragefire Chasm - the same
# trigger id AC's own AreaTrigger.dbc row uses). The x/y/z anchor is AC's
# documented entrance point (issue #191 task); MoP's Cataclysm-revamped
# Azeroth terrain was not independently re-surveyed here, and radius is an
# estimated entrance-trigger radius (AreaTrigger.dbc rows for instance mouths
# are typically a few yards) - calibrate against a running server if this
# silently fails to fire (see the issue #191 report for the caveat).
KNOWN_AREATRIGGERS = {
    2230: {"map": 1, "pos": (1818.4, -4427.26, -10.45), "radius": 4.0, "name": "Ragefire Chasm entrance"},
    # Wandering Isle (map 860): AreaTrigger.dbc rows (Pos / Radius), trigger scripts in zone_wandering_island_north.cpp
    7835: {"map": 860, "pos": (964.26, 3603.69, 196.52), "radius": 15.15, "name": "Temple of Five Dawns entrance (29423)"},
    # Deepwind Gorge depots, AreaTrigger.dbc build 18414.
    9012: {"map": 1105, "pos": (-241.97569, 208.64931, 133.74634), "radius": 5.0},
    9013: {"map": 1105, "pos": (-91.55729, 791.44098, 133.74710), "radius": 5.0},
}


# MovementStructures.cpp::MoveSplineDone for build 18414.
MSE_SPLINE_DONE = (
    "Counter", "PositionZ", "PositionY", "PositionX", "HasGuidByte7",
    "HasMovementFlags2", "HasSplineElevation", "HasMovementFlags", "HasGuidByte3", "ZeroBit",
    "HasGuidByte0", "HasPitch", "ZeroBit", "HasGuidByte1", "ZeroBit",
    "HasGuidByte2", "HasCounter", "HasGuidByte4", "HasTransportData", "HasGuidByte6",
    "HasGuidByte5", "ForcesCount", "HasOrientation", "HasTimestamp", "HasFallData",
    "HasTransportGuidByte2", "HasTransportTime3", "HasTransportTime2", "HasTransportGuidByte1", "HasTransportGuidByte4",
    "HasTransportGuidByte3", "HasTransportGuidByte7", "HasTransportGuidByte5", "HasTransportGuidByte0", "HasTransportGuidByte6",
    "MovementFlags2", "MovementFlags", "HasFallDirection", "GuidByte6", "Forces",
    "GuidByte1", "GuidByte5", "GuidByte0", "GuidByte7", "GuidByte4",
    "GuidByte2", "GuidByte3", "SplineElevation", "TransportGuidByte3", "TransportOrientation",
    "TransportGuidByte2", "TransportGuidByte5", "TransportGuidByte1", "TransportPositionX", "TransportGuidByte6",
    "TransportSeat", "TransportTime3", "TransportGuidByte4", "TransportGuidByte7", "TransportGuidByte0",
    "TransportPositionY", "TransportTime2", "TransportPositionZ", "TransportTime", "FallSinAngle",
    "FallCosAngle", "FallHorizontalSpeed", "FallVerticalSpeed", "FallTime", "Counter",
    "Orientation", "Timestamp", "Pitch",
)


def build_movement_body(table, guid, x, y, z, o, movement_flags=MOVEMENTFLAG_NONE,
                         movement_flags2=0, timestamp_ms=0, transport=None, *, count=None, extra_float=None, pitch=None, fall=None):
    """Encode one client MSG_MOVE_* body for `table` (write side of
    ReadMovementInfo, see the module comment above). hasMovementFlags/
    hasMovementFlags2/hasTimestamp/hasOrientation are always sent;
    Pitch and fall data are optional. A fall uses (time, vertical speed, sin, cos, horizontal speed).
    Spline elevation and counter are absent.

    `transport`: optional (tguid, tx, ty, tz, to, ttime, tseat) tuple (issue
    #191). When given, hasTransportData is sent true and every Transport*
    table element is populated; HasTransportTime2/HasTransportTime3 are
    always sent false (no spline/interpolated-transport support needed for
    the docked-boat test cases this is for). Confirmed against
    MovementPackets.cpp:24-272 (WorldPackets::Movement::ReadMovementInfo):
    MSEHasTransportData -> hasTransportData = ReadBit() (direct, not
    inverted); MSEHasTransportGuidByteN -> only consumed `if
    (hasTransportData)`, then `tguid[N] = ReadBit()` (direct, same convention
    as the ordinary guid-mask bits); MSETransportGuidByteN -> ReadByteSeq,
    only `if (hasTransportData)`; MSETransportPositionX/Y/Z/Orientation/Seat/
    Time -> plain float/int8/uint32 reads, all unconditional once
    hasTransportData is true (no further per-field has-bit)."""
    gb = guid.to_bytes(8, "little")
    tgb = transport[0].to_bytes(8, "little") if transport else None

    def transport_field(name):
        _, tx, ty, tz, to, ttime, tseat = transport
        return {"TransportPositionX": tx, "TransportPositionY": ty,
                "TransportPositionZ": tz, "TransportOrientation": to,
                "TransportSeat": tseat, "TransportTime": ttime}[name]

    out = bytearray()
    bw = BitWriter()

    def flush():
        nonlocal bw
        b = bw.flush()
        if b:
            out.extend(b)
        bw = BitWriter()

    for el in table:
        if el.startswith("HasTransportGuidByte"):
            if transport:
                idx = int(el[len("HasTransportGuidByte"):])
                bw.bit(tgb[idx] != 0)
            # else: hasTransportData is false, no bit consumed (read side guard)
        elif el.startswith("HasGuidByte"):
            idx = int(el[len("HasGuidByte"):])
            bw.bit(gb[idx] != 0)
        elif el.startswith("TransportGuidByte"):
            if transport:
                idx = int(el[len("TransportGuidByte"):])
                if tgb[idx]:
                    flush()
                    out.append(tgb[idx] ^ 1)
        elif el in ("TransportPositionX", "TransportPositionY", "TransportPositionZ", "TransportSeat", "TransportTime"):
            if transport:
                flush()
                v = transport_field(el)
                out += struct.pack("<b", v) if el == "TransportSeat" else                        struct.pack("<I", int(v) & 0xFFFFFFFF) if el == "TransportTime" else                        struct.pack("<f", v)
        elif el == "TransportOrientation":
            if transport:
                flush(); out += struct.pack("<f", transport_field(el))
        elif el.startswith("GuidByte"):
            idx = int(el[len("GuidByte"):])
            if gb[idx] != 0:
                flush()
                out.append(gb[idx] ^ 1)
        elif el == "HasMovementFlags":
            bw.bit(0)     # inverted has-bit: 0 = present, we always send flags
        elif el == "HasMovementFlags2":
            bw.bit(0)
        elif el == "HasTimestamp":
            bw.bit(0)
        elif el == "HasOrientation":
            bw.bit(0)
        elif el == "HasTransportData":
            bw.bit(1 if transport else 0)
        elif el == "HasTransportTime2":
            if transport:
                bw.bit(0)     # never send time2 (no interpolation)
        elif el == "HasTransportTime3":
            if transport:
                bw.bit(0)
        elif el == "HasPitch":
            bw.bit(pitch is None)
        elif el == "HasFallData":
            bw.bit(fall is not None)
        elif el == "HasFallDirection":
            if fall is not None:
                bw.bit(1)
        elif el == "HasSplineElevation":
            bw.bit(1)     # inverted: 1 = absent
        elif el == "HasCounter":
            bw.bit(1)     # inverted: 1 = absent
        elif el == "ZeroBit":
            bw.bit(0)
        elif el == "ForcesCount":
            bw.bits(0, 22)
        elif el == "Forces":
            pass
        elif el == "MovementFlags":
            bw.bits(movement_flags & 0x3FFFFFFF, 30)
        elif el == "MovementFlags2":
            bw.bits(movement_flags2 & 0x1FFF, 13)
        elif el == "Count":
            flush()
            out += struct.pack("<I", count)
        elif el == "ExtraElement":
            flush()
            out += struct.pack("<f", extra_float)
        elif el == "Timestamp":
            flush(); out += struct.pack("<I", int(timestamp_ms) & 0xFFFFFFFF)
        elif el == "PositionX":
            flush(); out += struct.pack("<f", x)
        elif el == "PositionY":
            flush(); out += struct.pack("<f", y)
        elif el == "PositionZ":
            flush(); out += struct.pack("<f", z)
        elif el == "Orientation":
            flush(); out += struct.pack("<f", o)
        elif el in ("TransportTime2", "TransportTime3"):
            pass          # HasTransportTime2/3 were always sent false above
        elif el == "Pitch":
            if pitch is not None:
                flush()
                out += struct.pack("<f", pitch)
        elif el in ("FallTime", "FallVerticalSpeed", "FallCosAngle", "FallSinAngle", "FallHorizontalSpeed"):
            if fall is not None:
                elapsed, vertical, sine, cosine, horizontal = fall
                flush()
                if el == "FallTime":
                    out += struct.pack("<I", elapsed)
                else:
                    out += struct.pack("<f", {"FallVerticalSpeed": vertical, "FallCosAngle": cosine,
                                              "FallSinAngle": sine, "FallHorizontalSpeed": horizontal}[el])
        elif el in ("SplineElevation", "Counter"):
            pass
        else:
            raise ValueError("unhandled movement element %r" % el)
    flush()
    return bytes(out)


# ---------------------------------------------------------------------------
# auth server
# ---------------------------------------------------------------------------
def srp6_interleave(s_le):
    buf0 = s_le[0::2]
    buf1 = s_le[1::2]
    p = 0
    while p < 32 and s_le[p] == 0:
        p += 1
    if p & 1:
        p += 1
    p //= 2
    h0 = sha1(buf0[p:])
    h1 = sha1(buf1[p:])
    out = bytearray(40)
    for i in range(20):
        out[2 * i] = h0[i]
        out[2 * i + 1] = h1[i]
    return bytes(out)


def _wow_fail_name(code):
    """#8: authserver AuthResult (AuthCodes.h:20) so a rejected login names the cause."""
    return {
        0x00: "WOW_SUCCESS", 0x03: "WOW_FAIL_BANNED", 0x04: "WOW_FAIL_UNKNOWN_ACCOUNT",
        0x05: "WOW_FAIL_INCORRECT_PASSWORD", 0x06: "WOW_FAIL_ALREADY_ONLINE",
        0x07: "WOW_FAIL_NO_TIME", 0x08: "WOW_FAIL_DB_BUSY", 0x09: "WOW_FAIL_VERSION_INVALID",
        0x0A: "WOW_FAIL_VERSION_UPDATE", 0x0B: "WOW_FAIL_INVALID_SERVER",
        0x0C: "WOW_FAIL_SUSPENDED", 0x0D: "WOW_FAIL_FAIL_NOACCESS",
        0x10: "WOW_FAIL_LOCKED_ENFORCED",
    }.get(code, "unknown")


def _world_auth_fail_name(code):
    """#8: SMSG_AUTH_RESPONSE error byte (SharedDefines.h ResponseCodes) as the world server sends it."""
    return {
        13: "AUTH_FAILED", 14: "AUTH_REJECT", 16: "AUTH_UNAVAILABLE", 17: "AUTH_SYSTEM_ERROR",
        20: "AUTH_VERSION_MISMATCH", 21: "AUTH_UNKNOWN_ACCOUNT", 22: "AUTH_INCORRECT_PASSWORD",
        23: "AUTH_SESSION_EXPIRED", 24: "AUTH_SERVER_SHUTTING_DOWN", 25: "AUTH_ALREADY_LOGGING_IN",
        27: "AUTH_WAIT_QUEUE", 28: "AUTH_BANNED", 29: "AUTH_ALREADY_ONLINE", 32: "AUTH_SUSPENDED",
    }.get(code, "unknown")


def auth_login(host, port, account, password, timeout=15.0):
    with socket.create_connection((host, port), timeout=timeout) as s:
        return _auth_exchange(s, account, password)


def _auth_exchange(s, account, password):
    ident = account.upper().encode()
    req = (bytes([0x00, 0x00]) + struct.pack("<H", 30 + len(ident)) + b"WoW\x00" +
           bytes([5, 4, 8]) + struct.pack("<H", CLIENT_BUILD) + b"x86\x00" +
           b"niW\x00" + b"SUne" + struct.pack("<I", 0) + struct.pack("<I", 0) +
           bytes([len(ident)]) + ident)
    s.sendall(req)

    def recv(n):
        out = b""
        while len(out) < n:
            chunk = s.recv(n - len(out))
            if not chunk:
                raise ConnectionError("auth connection closed")
            out += chunk
        return out

    # #8: a rejected challenge is only cmd, 0x00, result (3 bytes, AuthSession.cpp LogonChallengeCallback),
    # so reading 119 at once blocked for the full socket timeout and then reported a generic failure.
    head = recv(3)
    if head[1] != 0x00 or head[2] != 0x00:
        raise RuntimeError("AUTH_LOGON_CHALLENGE rejected: result 0x%02X (%s) for account %r"
                           % (head[2], _wow_fail_name(head[2]), account))
    data = head + recv(116)

    # This authserver appends cmd, error, result (0x00) before the SRP6 block, so B starts at 3
    # (stock 5.4.8 starts it at 2). Detect from the N constant instead of assuming.
    B_le = salt = None
    flags = None
    for base in (3, 2):
        if len(data) < base + 36:
            continue
        cand_b = data[base:base + 32]
        glen = data[base + 32]
        g = data[base + 33:base + 33 + glen]
        nlen = data[base + 33 + glen]
        cand_n = data[base + 34 + glen:base + 34 + glen + nlen]
        off = base + 34 + glen + nlen
        if g == bytes([7]) and cand_n == N_BYTES_LE and len(data) >= off + 49:
            B_le, salt, flags = cand_b, data[off:off + 32], data[off + 48]
            break
    if B_le is None:
        raise RuntimeError("cannot locate SRP6 block in the %d-byte challenge" % len(data))
    if flags != 0:
        raise RuntimeError("auth server requests 2FA/PIN (securityFlags=%d)" % flags)

    a = random.getrandbits(152)
    A_int = pow(G_INT, a, N_INT)
    A_le = A_int.to_bytes(32, "little")
    B_int = int.from_bytes(B_le, "little")

    x = int.from_bytes(sha1(salt + sha1(("%s:%s" % (account.upper(), password.upper())).encode())), "little")
    u = int.from_bytes(sha1(A_le + B_le), "little")
    S_int = pow((B_int - K_MULT * pow(G_INT, x, N_INT)) % N_INT, a + u * x, N_INT)
    K = srp6_interleave(S_int.to_bytes(32, "little"))

    ng = bytes(p ^ q for p, q in zip(sha1(N_BYTES_LE), sha1(bytes([7]))))
    M1 = sha1(ng + sha1(account.upper().encode()) + salt + A_le + B_le + K)

    s.sendall(bytes([0x01]) + A_le + M1 + bytes(20) + bytes([0, 0]))
    resp = recv(2)
    if resp[1] != 0x00:
        raise RuntimeError("AUTH_LOGON_PROOF rejected: result 0x%02X (%s) for account %r"
                           % (resp[1], _wow_fail_name(resp[1]), account))
    rest = recv(30)
    M2 = rest[:20]
    expect = sha1(A_le + M1 + K)
    if M2 != expect:
        raise RuntimeError("M2 mismatch: server=%s expected=%s resp=%s" % (M2.hex(), expect.hex(), (resp + rest).hex()))
    log("auth OK account=%s" % account)
    return K


# ---------------------------------------------------------------------------
# world connection
# ---------------------------------------------------------------------------
SMSG_SPELLNONMELEEDAMAGELOG = 0x1450                 # Opcodes.h


def decode_spellnonmeleedamagelog(body):
    """SMSG_SPELLNONMELEEDAMAGELOG, mirroring Unit::SendSpellNonMeleeDamageLog (Unit.cpp): 20 mask bits, then
    blocked, overkill, resist, absorb, damage, school, hit info and the spell id between the guid byte-seq bytes.
    Returns a dict with attacker, victim, spell, dmg. A spell hit (Gorerot's Smash 71774) is otherwise invisible."""
    r = ByteReader(body)
    a, t = [0] * 8, [0] * 8
    for kind, i in (("t", 2), ("a", 7), ("a", 6), ("a", 1), ("a", 5), ("x", 0), ("a", 0), ("t", 0), ("t", 7), ("a", 3),
                    ("t", 6), ("x", 0), ("p", 0), ("t", 1), ("f", 0), ("t", 5), ("a", 2), ("a", 4), ("t", 3), ("t", 4)):
        v = r.read_bit()
        if kind == "a":
            a[i] = v
        elif kind == "t":
            t[i] = v
        elif kind in ("p", "f") and v:
            raise ValueError("power/float data not supported")
    out = {}
    out["blocked"] = r.read_u32()
    a[1] = r.read_byte_seq(a[1])
    out["overkill"] = r.read_u32()
    t[3] = r.read_byte_seq(t[3])
    a[0] = r.read_byte_seq(a[0])
    t[6] = r.read_byte_seq(t[6])
    t[4] = r.read_byte_seq(t[4])
    a[7] = r.read_byte_seq(a[7])
    out["resist"] = r.read_u32()
    out["absorb"] = r.read_u32()
    a[5] = r.read_byte_seq(a[5])
    t[5] = r.read_byte_seq(t[5])
    a[3] = r.read_byte_seq(a[3])
    a[2] = r.read_byte_seq(a[2])
    t[2] = r.read_byte_seq(t[2])
    a[6] = r.read_byte_seq(a[6])
    t[0] = r.read_byte_seq(t[0])
    a[4] = r.read_byte_seq(a[4])
    out["dmg"] = r.read_u32()
    out["school"] = r.read_u8()
    t[7] = r.read_byte_seq(t[7])
    out["hit"] = r.read_u32()
    t[1] = r.read_byte_seq(t[1])
    out["spell"] = r.read_u32()
    out["attacker"] = int.from_bytes(bytes(a), "little")
    out["victim"] = int.from_bytes(bytes(t), "little")
    return out


def decode_attackerstateupdate(body):
    """SMSG_ATTACKERSTATEUPDATE, mirroring Unit::SendAttackStateUpdate: a flag bit, a size
    placeholder, hit info, both packed guids, damage, overkill, the sub-damage list, absorb and
    resist per sub-damage by hit info, victim state and the blocked amount.  Returns a dict."""
    if not body:
        raise ValueError("empty")
    if body[0] & 0x80:
        raise ValueError("unk-flags block present")
    pos = 5                                    # flag byte + u32 size placeholder

    def pguid(pos):
        mask = body[pos]
        pos += 1
        val = 0
        for i in range(8):
            if mask & (1 << i):
                val |= body[pos] << (8 * i)
                pos += 1
        return val, pos

    hit = struct.unpack_from("<I", body, pos)[0]
    pos += 4
    attacker, pos = pguid(pos)
    victim, pos = pguid(pos)
    dmg, over = struct.unpack_from("<II", body, pos)
    pos += 8
    count = body[pos]
    pos += 1
    subs = []
    for _ in range(count):
        school, fdmg, idmg = struct.unpack_from("<IfI", body, pos)
        pos += 12
        subs.append((school, fdmg, idmg))
    absorb = resist = blocked = 0
    if hit & 0x60:                             # FULL_ABSORB | PARTIAL_ABSORB
        for _ in range(count):
            absorb += struct.unpack_from("<I", body, pos)[0]
            pos += 4
    if hit & 0x180:                            # FULL_RESIST | PARTIAL_RESIST
        for _ in range(count):
            resist += struct.unpack_from("<I", body, pos)[0]
            pos += 4
    state = body[pos]
    pos += 1 + 4 + 4                           # victim state, unknown attacker state, melee spell id
    if hit & 0x2000:                           # HITINFO_BLOCK
        blocked = struct.unpack_from("<I", body, pos)[0]
    entry = 0
    hi = (attacker >> 48) & 0xFFFF
    if (hi >> 4) in (0xF13, 0xF15, 0xF11):     # Unit / Vehicle / GameObject carry the entry
        entry = (attacker >> 32) & 0xFFFFF
    return dict(hit=hit, attacker=attacker, victim=victim, entry=entry, dmg=dmg, over=over,
                subs=subs, absorb=absorb, resist=resist, blocked=blocked, state=state)


class WorldClient:
    _wait_event = None

    def __init__(self, host, port, session_key, account, timeout=20.0):
        self.s = socket.create_connection((host, port), timeout=timeout)
        self.s.settimeout(timeout)
        self._action_deadline = None
        self.crypt = WorldCrypt(session_key)
        # The real client normalizes the account name to uppercase for both the CMSG_AUTH_SESSION packet and its digest; the server signs the name it receives, so keep them identical.
        self.account = account.upper()
        self.login_time = time.time()
        self.last_activity = time.time()
        self.decompressor = zlib.decompressobj(-15)
        self.event_log = None
        self.instance_journal = None
        self.plugins = None
        self.client_catalog = ClientCatalog()
        self.bf_accept = False
        self.characters = []
        self.char_create_result = None
        self.notices = realm_notices.RealmNotices()
        self.reset_character_state()

    def reset_character_state(self):
        if hasattr(self, "instance_progress"):
            self.instance_progress.flush_history(self)
        self.map_id = None
        self.zone_id = None
        self.phase_shift = None
        self.environment = environment.Environment()
        self.vignettes = {}
        self.pos = None
        self.orientation = 0.0
        self.in_bg_map = False
        self.char_guid = None
        self.unit_focus_guid = None
        self.char_name = None
        self.char_race = None
        self.language = LANG_COMMON
        self.bg_slot = None
        self.bg_queues = battleground_queue.Queues()
        self.duels = duels.Duel(UF_PLAYER_DUEL_ARBITER, UF_PLAYER_DUEL_TEAM)
        self.events = []          # notable observation events for the runner
        self.world_states = {}    # field id -> latest value (battleground objectives)
        self.ws_log = []          # (seconds since login, name, value) on every change
        # S1a: group state kept up to date from SMSG_GROUP_LIST/PARTY_MEMBER_STATS
        self.party = party.Party()
        self.group_members = {}   # name (lower) -> raw guid
        self.group_guid = None
        self.leader_guid = None
        self.loot_method = None
        self.raid_difficulty = None
        self.dungeon_difficulty = None   # #373: last SMSG_SET_DUNGEON_DIFFICULTY value (sent at login and on every change)
        # S1b (issue #172): harness-supplied guids (from `.botscenario` SOAP
        # replies, see run_verb's `botscenario` verb), loot/roll/trade/death state.
        self.harness_guid = {}        # "npc"/"corpse"/etc -> raw guid
        self.move_guid = None         # `mover` verb: guid that move_stop/face/goto/walk stamp into MSG_MOVE_* (a driven vehicle); None = the character
        self.loot_state = loot.LootSession()
        self.fishing = fishing.Fishing(UF_GO_CREATED_BY, UF_GO_BYTES_1)
        self.loot_rolls = loot_rolls.LootRolls()
        self.bonus_rolls = bonus_rolls.BonusRolls()
        self.pandaren_faction = pandaren.FactionSelection()
        self.resurrect_request_guid = None
        self.summons = summoning.Summons()
        # S2 (issue #191): area-trigger enter/leave edge tracking and
        # on-transport movement state.
        self._at_inside = set()
        self._walk_trigger_tracker = None
        self.on_transport = False
        self.transport_guid = None
        self.transport_seat = -1
        self.transport_anchor = None
        # S9 owner requirement (#206): fixed local offset for the "natural walk-on" boarding
        # path (board_natural(), below) - see its docstring. None means "use the anchor/self.pos
        # arithmetic instead" (the older board_transport() path).
        self.transport_local = None
        self.gossip = None                # Active native menu, shared with quest actions.
        self.conversation = gossip.Conversation()
        self.realm_hotfixes = hotfixes.HotfixIndex()
        self.item_templates = item_templates.ItemTemplates()
        self.reading = reading.Reading()
        self.item_sockets = item_sockets.ItemSockets(self.item_templates)
        self.enchantments = enchantments.Enchantments()
        self.reforging = reforging.Reforging()
        self.item_upgrades = item_upgrades.ItemUpgrades()
        self.void_storage = void_storage.VoidStorage()
        self.char_class = None
        self.battle_pet_journal_body = None
        self.battle_pet_journal_lock = "unknown"
        self.companion_names = pet_companion.Names()
        self.pet_changes = pet_changes.Changes()
        self.chat_lines = []
        self.npc_say_lines = []
        self.npc_speech = npc_speech.SpeechHistory()
        self.melee_log = []
        self.last_attack_guid = None
        self.attackstop_t = 0.0
        self.pet_attack_stop = None
        self._cast_fail_last = None
        self.wild_battle = pet_battle.WildBattle()
        self.hunter_pets = hunter_pets.HunterPets()
        self.hunter_care = hunter_care.HunterPetCare()
        self.casts = casting.CastConfirmation()
        self.interrupts = interrupts.Interrupts()
        self.dispels = dispels.Dispels()
        self.emperor_observations = emperor.Observations()
        self.unsok_observations = unsok.Observations()
        self.played_time_reply = None
        self.server_time_reply = None
        self.login_clock = {}
        self.last_inebriation = None
        self.experience = experience.ExperienceLog()
        self.player_actions = spellbook.ActionBar()
        self.gear_sets = gear_sets.EquipmentSets()
        self.spell_charges = spell_charges.SpellCharges(self.client_catalog)
        self.quest_discovery = quests.QuestDiscovery(self.client_catalog)
        self.quest_progress = quest_progress.QuestProgress(self.client_catalog)
        self.escort = None
        self.quest_sharing = quest_sharing.QuestSharing()
        self.profession_inspection = profession_inspection.ProfessionInspection()
        self.quest_choice = quest_choice.QuestChoice()
        self.reputation = reputation.Reputation()
        self.currency_wallet = currencies.CurrencyWallet()
        self.archaeology = archaeology.Archaeology()
        self.challenge_mode = challenge_mode.ChallengeMode()
        self.instance_lockouts = instance_lockouts.InstanceLockouts()
        self.instance_encounters = instance_activity.InstanceEncounters()
        self.instance_progress = instance_progress.InstanceProgress()
        self.culling = culling.CrateProgress()
        self.violet_hold = violet_hold.Progress()
        self.halion = halion.Corporeality()
        self.tortos_observations = tortos.Observations()
        self.chess_progress = chess.Progress()
        self.joust_duel = joust_duel.Duel(UF_UNIT_FACTION)
        self.scenes = scenes.Scenes()
        self.scenario = scenario.Scenario()
        self.proving_grounds = proving_grounds.ProvingGrounds()
        self.pvp_match = pvp.PvpMatch()
        self.pvp_record = pvp_record.PvpRecord()
        self.pvp_inspection = pvp_inspection.PvpInspection()
        self.honor = pvp_honor.HonorLog()
        self.lfg_eligibility = lfg_eligibility.LfgEligibility()
        self.lfg_queue = lfg_queue.LfgQueue()
        self.achievements = achievements.Achievements()
        self.titles = titles.Titles()
        self.social = social.Contacts()
        self.speech = speech.Speech()
        self.whispers = whispers.Whispers()
        self.channels = channels.ChatChannels()
        self.guild = guild.Guild()
        self.guild_admin = guild_admin.GuildAdmin()
        self.guild_charter = guild_charter.GuildCharter()
        self.guild_finder = guild_finder.GuildFinder()
        self.calendar = calendar.Calendar()
        self.guild_members = guild_members.GuildMembers()
        self.guild_bank = guild_bank.GuildBank()
        self.emotes = emotes.Emotes()
        self.emote_animations = emote_animations.Animations()
        self.barber = barber.BarberShop()
        self.inspection = inspection.Inspection()
        self.who = who.WhoQuery()
        self.npc_services = services.NpcServices()
        self.auction_notices = auction_notices.Notices()
        self.black_market = black_market.BlackMarket()
        self.trade_session = trade.TradeSession(level_field=UF_UNIT_LEVEL)
        self.inventory_failure = None
        self.play = PlayState(self)       # client-side world model + real-player verbs (no GM help)
        self.combat_log = combat_log.CombatLog()

    # --- S1a: common EVT output (kept identical to headless335.py) --------
    def emit(self, kind, **fields):
        if self._wait_event is not None:
            self._wait_event(kind, fields)
        ms = int((time.time() - self.login_time) * 1000)
        parts = ["EVT", str(ms), kind]
        for k, v in fields.items():
            parts.append("%s=%s" % (k, v))
        print(" ".join(parts), flush=True)
        if self.event_log is not None:
            self.event_log.write(kind, fields)
        if self.plugins is not None:
            self.plugins.receive(self, kind, fields)

    def query_player_name(self, guid):
        self.send_packet(MV_CMSG_NAME_QUERY, mv_name_query_body(guid))

    def resolve_target(self, arg):
        """Verb argument -> raw guid: a known group member name, or an integer
        (either a raw guid or a DB character-guid counter, whichever is larger
        than a plausible counter is treated as already-raw)."""
        if arg is None:
            return None
        low = str(arg).lower()
        if low in self.group_members:
            return self.group_members[low]
        try:
            val = int(arg)
        except ValueError:
            return None
        return val if val > 0xFFFFFFFF else player_guid(val)

    # --- raw io -----------------------------------------------------------
    def recv_exact(self, n):
        out = b""
        while len(out) < n:
            chunk = self.s.recv(n - len(out))
            if not chunk:
                raise ConnectionError("world connection closed")
            out += chunk
        return out

    def send_packet(self, opcode, body=b""):
        if not self.crypt.enabled:
            self.s.sendall(struct.pack("<HI", len(body) + 4, opcode) + body)
        else:
            value = (len(body) << 13) | (opcode & 0x1FFF)
            hdr = self.crypt.send.crypt(struct.pack("<I", value))
            self.s.sendall(hdr + body)
        self.last_activity = time.time()

    def read_packet(self):
        hdr = self.recv_exact(4)
        if self.crypt.enabled:
            hdr = self.crypt.recv.crypt(hdr)
            value = struct.unpack("<I", hdr)[0]
            opcode = value & 0x1FFF
            size = value >> 13
        else:
            # pre-auth server header: uint16 size = payload + 2, uint16 opcode
            raw_size, opcode = struct.unpack("<HH", hdr)
            size = raw_size - 2
        if size > 0x7FFFF:   # the header's 19-bit size field; the 10236 limit is for client->server only
            raise RuntimeError("bad packet size %d opcode 0x%X (raw %s)" % (size, opcode, hdr.hex()))
        body = self.recv_exact(size) if size else b""
        if opcode == SMSG_COMPRESSED_PACKET:
            if len(body) < 12:
                raise RuntimeError("short SMSG_COMPRESSED_PACKET (%d bytes)" % len(body))
            raw = self.decompressor.decompress(body[12:])
            if len(raw) < 4:
                raise RuntimeError("empty decompressed payload")
            opcode = struct.unpack_from("<I", raw, 0)[0]
            body = raw[4:]
        self.last_activity = time.time()
        if TRACE:
            log("S->C 0x%04X size=%d%s" % (opcode, size,
                (" head=" + body[:16].hex()) if size > 0x400 else ""))
        return opcode, body

    # --- handshake --------------------------------------------------------
    def handshake(self, session_key, client_seed=None, realm_id=1):
        hdr = self.recv_exact(4)
        size, opc = struct.unpack("<HH", hdr)
        payload = self.recv_exact(size - 2)
        if opc != MSG_VERIFY_CONNECTIVITY:
            raise RuntimeError("expected connectivity, got 0x%X" % opc)
        # Core's WorldSocket::InitializeHandler waits for exactly 2 + 47 + 1 = 50 bytes
        # (ClientConnectionInitialize is 47 chars) and compares bytes[2..49] with the full
        # string; the client must also send a trailing byte (the buffer must fill completely).
        init_payload = b"WORLD OF WARCRAFT CONNECTION - CLIENT TO SERVER"
        self.s.sendall(struct.pack("<H", len(init_payload)) + init_payload + b"\x00")

        op, body = self.read_packet()
        if op != SMSG_AUTH_CHALLENGE:
            raise RuntimeError("expected SMSG_AUTH_CHALLENGE, got 0x%X" % op)
        if len(body) != 39:
            raise RuntimeError("unexpected auth challenge size %d" % len(body))
        server_seed = body[35:39]

        client_seed = client_seed or os.urandom(4)
        digest = sha1(self.account.upper().encode() + bytes(4) + client_seed + server_seed + session_key)

        pkt = bytearray()
        pkt += struct.pack("<II", 0, 0)
        pkt += bytes([digest[18], digest[14], digest[3], digest[4], digest[0]])
        pkt += struct.pack("<I", realm_id)
        pkt += bytes([digest[11]])
        pkt += client_seed
        pkt += bytes([digest[19], 0, 0, digest[2], digest[9], digest[12]])
        pkt += struct.pack("<QI", 0, 0)
        pkt += bytes([digest[16], digest[5], digest[6], digest[8]])
        pkt += struct.pack("<H", CLIENT_BUILD)
        pkt += bytes([digest[17], digest[7], digest[13], digest[15], digest[1], digest[10]])
        # Addon blob: the core calls addonsData.contents() which throws on empty
        # storage, so send a 4-byte "size = 0" blob; WorldSession::ReadAddonsInfo
        # returns early when that size is 0.
        pkt += struct.pack("<I", 4) + b"\x00\x00\x00\x00"
        bw = BitWriter()
        bw.bit(0)
        bw.bits(len(self.account), 11)
        pkt += bw.flush()
        pkt += self.account.encode()

        self.s.sendall(struct.pack("<HI", len(pkt) + 4, CMSG_AUTH_SESSION) + bytes(pkt))
        self.crypt.enabled = True
        log("sent CMSG_AUTH_SESSION (%d bytes) seed=%s pkt=%s" %
            (len(pkt), client_seed.hex(), bytes(pkt[:24]).hex()))

        # w14: under a login burst (6 wave chains starting at once) the auth response can take > 20 s; give the
        # handshake 60 s, then restore the normal socket timeout.
        _old_to = self.s.gettimeout(); self.s.settimeout(max(_old_to or 0, 60.0))
        for _ in range(10):
            op, body = self.read_packet()
            if op == SMSG_AUTH_RESPONSE:
                self.s.settimeout(_old_to)
                break
            # Warden's module-use packet is sent before the auth response; ignore it.
            log("pre-auth packet 0x%X (%d bytes) - ignored" % (op, len(body)))
        else:
            raise RuntimeError("no SMSG_AUTH_RESPONSE after auth session")
        if not body or not (body[0] & 0x80):
            # #8: error form is flags byte 0x00 then the ResponseCodes byte (WorldSocket::SendAuthResponseError)
            code = body[1] if len(body) > 1 else 0xFF
            raise RuntimeError("AUTH_RESPONSE not OK (first byte 0x%02X, code %d %s) for account %r"
                               % (body[0] if body else 0xFF, code, _world_auth_fail_name(code), account))
        self.character_availability = character_options.parse_auth(body)
        log("world auth OK (AUTH_OK bit set)")

    def character_reply(self, opcode, timeout):
        """Wait at character selection, still processing unrelated world packets."""
        deadline = time.monotonic() + timeout
        previous = self.s.gettimeout()
        try:
            while time.monotonic() < deadline:
                self.s.settimeout(max(0.001, deadline - time.monotonic()))
                op, body = self.read_packet()
                if op == opcode:
                    return body
                self.auto(op, body)
        except socket.timeout:
            pass
        finally:
            self.s.settimeout(previous)
        return None

    def char_enum(self, timeout=60.0):
        # On a busy realm the roster can take longer than the normal socket timeout.
        self.send_packet(CMSG_ENUM_CHARACTERS)
        body = self.character_reply(SMSG_ENUM_CHARACTERS_RESULT, timeout)
        if body is None:
            raise TimeoutError("the realm did not send the character list")
        self.characters = self.parse_chars(body)
        return self.characters

    def parse_chars(self, body):
        """SMSG_ENUM_CHARACTERS_RESULT parse (5.4.8, bit-packed).

        Replays Player::BuildEnumData/WorldSession::HandleCharEnum exactly
        (src/server/game/Entities/Player/Player.cpp:1602-1809 and
        Handlers/CharacterHandler.cpp:278-338): a header of 21+16 bits, then
        packed character and guild GUID masks, flags, a 6-bit name length,
        and a trailing success bit. FlushBits is followed by the
        byte-aligned per-character data (23*9 bytes of equipment visuals we
        don't need, so they are skipped rather than decoded).
        """
        result = []
        try:
            r = ByteReader(body)
            r.read_bits(21)                       # factionChangeRestrictions
            count = r.read_bits(16)
            entries = []
            for _ in range(count):
                guild_mask = [0] * 8
                guid_mask = [0] * 8
                guild_mask[4] = r.read_bit()
                guid_mask[0] = r.read_bit()
                guild_mask[3] = r.read_bit()
                guid_mask[3] = r.read_bit()
                guid_mask[7] = r.read_bit()
                r.read_bit()                       # boosted
                r.read_bit()                       # AT_LOGIN_FIRST
                guid_mask[6] = r.read_bit()
                guild_mask[6] = r.read_bit()
                name_len = r.read_bits(6)
                guid_mask[1] = r.read_bit()
                guild_mask[1] = r.read_bit()
                guild_mask[0] = r.read_bit()
                guid_mask[4] = r.read_bit()
                guild_mask[7] = r.read_bit()
                guid_mask[2] = r.read_bit()
                guid_mask[5] = r.read_bit()
                guild_mask[2] = r.read_bit()
                guild_mask[5] = r.read_bit()
                entries.append((guid_mask, guild_mask, name_len))
            if not r.read_bit():
                raise ValueError("the realm rejected character enumeration")
            r.skip(0)                              # force the FlushBits realignment

            for guid_mask, guild_mask, name_len in entries:
                guid = [0] * 8
                guild = [0] * 8
                r.read_u32()                       # UNK02
                guid[1] = r.read_byte_seq(guid_mask[1])
                slot = r.read_u8()
                hair_style = r.read_u8()
                guild[2] = r.read_byte_seq(guild_mask[2])
                guild[0] = r.read_byte_seq(guild_mask[0])
                guild[6] = r.read_byte_seq(guild_mask[6])
                name = r.read_string(name_len).decode("utf-8", "replace")
                guild[3] = r.read_byte_seq(guild_mask[3])
                x = r.read_f32()
                r.read_u32()                       # UNK00 / boost
                face = r.read_u8()
                klass = r.read_u8()
                guild[5] = r.read_byte_seq(guild_mask[5])
                r.skip(23 * 9)                     # visible equipment (unused)
                customization_flags = r.read_u32()
                guid[3] = r.read_byte_seq(guid_mask[3])
                guid[5] = r.read_byte_seq(guid_mask[5])
                r.read_u32()                       # pet family
                guild[4] = r.read_byte_seq(guild_mask[4])
                map_id = r.read_u32()
                race = r.read_u8()
                skin = r.read_u8()
                guild[1] = r.read_byte_seq(guild_mask[1])
                level = r.read_u8()
                guid[0] = r.read_byte_seq(guid_mask[0])
                guid[2] = r.read_byte_seq(guid_mask[2])
                hair_color = r.read_u8()
                gender = r.read_u8()
                facial_hair = r.read_u8()
                r.read_u32()                       # pet level
                guid[4] = r.read_byte_seq(guid_mask[4])
                guid[7] = r.read_byte_seq(guid_mask[7])
                y = r.read_f32()
                r.read_u32()                       # pet display id
                r.read_u32()                       # UNK03
                guid[6] = r.read_byte_seq(guid_mask[6])
                flags = r.read_u32()
                zone = r.read_u32()
                guild[7] = r.read_byte_seq(guild_mask[7])
                z = r.read_f32()

                full_guid = int.from_bytes(bytes(guid), "little")
                result.append({"guid": full_guid, "name": name, "level": level,
                                "race": race, "class": klass, "gender": gender, "map": map_id,
                                "zone": zone, "pos": (x, y, z), "slot": slot,
                                "appearance": dict(skin=skin, face=face, hair_style=hair_style,
                                                   hair_color=hair_color, facial_hair=facial_hair),
                                "flags": flags, "customization_flags": customization_flags})
        except (IndexError, struct.error) as exc:
            raise ValueError("truncated character list") from exc
        return result

    def bind_character(self, row):
        self.char_name = row["name"]
        self.char_race = row["race"]
        self.char_class = row["class"]
        self.play.char_class = self.char_class
        self.language = RACE_LANGUAGE.get(self.char_race, LANG_COMMON)

    def player_login(self, guid, timeout=60.0):
        # This core stores player guids as counter | (HighGuid::Player(0x070) << 52)
        # (ObjectGuid::ObjectGuid(HighGuid, counter)) - send the FULL raw value, not just the counter.
        raw_guid = (0x070 << 52) | (int(guid) & 0xFFFFFFFFFFFF)
        self.char_guid = raw_guid
        body = struct.pack("<I", 0) + packed_guid(raw_guid, (1, 4, 7, 3, 2, 6, 5, 0),
                                                  (5, 1, 0, 6, 2, 4, 7, 3))
        self.send_packet(CMSG_PLAYER_LOGIN, body)
        deadline = time.time() + timeout
        # #412 w14: under wave load (6 chains) the server sent nothing for > 20 s after CMSG_PLAYER_LOGIN and the 20 s
        # socket timeout raised TimeoutError out of main() (a MoP fishing master never logged in). Same remedy as
        # the auth handshake above: wait up to `timeout` (60 s) for SMSG_LOGIN_VERIFY_WORLD, then restore the timeout.
        _old_to = self.s.gettimeout(); self.s.settimeout(max(_old_to or 0, timeout))
        try:
            return self._player_login_wait(deadline)
        except socket.timeout:
            log("player_login: no SMSG_LOGIN_VERIFY_WORLD within %.0fs" % timeout)
            return False
        finally:
            self.s.settimeout(_old_to)

    def _player_login_wait(self, deadline):
        while time.time() < deadline:
            op, body = self.read_packet()
            if op == SMSG_LOGIN_VERIFY_WORLD:
                # bug fix (issue #165): CharacterHandler.cpp:918-923 writes x, o
                # (orientation), y, mapId, z - in that order - so z was never
                # read before; `o` is the facing, not part of the xyz tuple.
                x, o, y = struct.unpack("<fff", body[:12])
                self.map_id = struct.unpack("<I", body[12:16])[0]
                z = struct.unpack("<f", body[16:20])[0]
                self.pos = (x, y, z)
                self.orientation = o
                log("in world: map=%d pos=(%.1f, %.1f, %.1f) o=%.2f" %
                    (self.map_id, x, y, z, o))
                return True
            self.auto(op, body)
        return False

    # --- housekeeping -----------------------------------------------------
    def auto(self, op, body):
        if op == SMSG_LOGOUT_COMPLETE:
            previous = {"guid": str(self.char_guid), "name": self.char_name} if self.char_guid else None
            self.reset_character_state()
            if previous is not None:
                session.emit_data(self, "character_left", previous)
            return
        if op in realm_notices.MESSAGES:
            try:
                self.notices.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("realm notice decode failed for 0x%04X: %s" % (op, exc))
            return
        self.play.on_packet(op, body)
        if op in (SMSG_UPDATE_OBJECT, SMSG_COMPRESSED_UPDATE_OBJECT):
            self.loot_rolls.check_receipts(self)
            self.bonus_rolls.check_receipt(self)
            self.pvp_match.observe_arena_objects(self, UF_GO_BYTES_1)
        if self.play.pending_speeds:
            self.play.apply_speeds()
        if self.play.movement_effects.pending:
            self.play.movement_effects.acknowledge(self)
        if self.play.flight.pending:
            self.play.flight.acknowledge(self)
        if op == combat_state.AURA_UPDATE:
            self.play.roll.observe_aura()
            self.bonus_rolls.observe_auras(self)
        if op == pandaren.PROMPT:
            self.pandaren_faction.receive(self, body)
        if op == gossip.COMPLETE:
            self.conversation.receive_close(self)
        elif op == gossip.RESPEC_QUOTE:
            try:
                self.conversation.receive_reset_quote(self, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("trainer reset quote decode failed: %s" % exc)
        if op in quest_progress.REPLIES:
            try:
                cleared = self.quest_progress.receive(op, ByteReader(body))
                if cleared:
                    self.quest_progress.clear_rewards(self, cleared)
            except (ValueError, IndexError, struct.error) as exc:
                log("quest progress decode failed for 0x%04X: %s" % (op, exc))
        elif op == profession_inspection.RESPONSE:
            try:
                self.profession_inspection.receive(ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("profession inspection decode failed: %s" % exc)
        elif op == quest_choice.DISPLAY:
            try:
                self.quest_choice.receive(self, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("quest choice decode failed: %s" % exc)
        elif op in (quest_sharing.PUSH_RESULT, quest_sharing.PARTY_INVITE):
            try:
                if op == quest_sharing.PARTY_INVITE:
                    self.quest_sharing.receive_party(self, ByteReader(body))
                else:
                    self.quest_sharing.receive_result(self, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("quest share decode failed for 0x%04X: %s" % (op, exc))
        elif op in (titles.EARNED, titles.LOST) and len(body) == 4:
            self.titles.receive(self, op, struct.unpack("<I", body)[0])
        elif op in achievements.REPLIES:
            try:
                self.achievements.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("achievement decode failed for 0x%04X: %s" % (op, exc))
        elif op in archaeology.REPLIES:
            try:
                self.archaeology.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("archaeology decode failed for 0x%04X: %s" % (op, exc))
        elif op in currencies.REPLIES:
            try:
                self.currency_wallet.receive(self, op, ByteReader(body))
                self.bonus_rolls.check_receipt(self)
            except (ValueError, IndexError, struct.error) as exc:
                log("currency decode failed for 0x%04X: %s" % (op, exc))
        elif op == bonus_rolls.TOAST:
            try:
                self.bonus_rolls.receive(self, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("bonus-roll reward decode failed: %s" % exc)
        elif op in lfg_eligibility.REPLIES:
            try:
                self.lfg_eligibility.receive(op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("LFG eligibility decode failed for 0x%04X: %s" % (op, exc))
        elif op == start_timer.OPCODE:
            try:
                start_timer.receive(self, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("Start timer decode failed: %s" % exc)
        elif op in challenge_mode.REPLIES:
            try:
                self.challenge_mode.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("challenge mode decode failed for 0x%04X: %s" % (op, exc))
        elif op in (scenes.PLAY, scenes.CANCEL):
            try:
                self.scenes.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("scene decode failed for 0x%04X: %s" % (op, exc))
        elif op in scenario.REPLIES:
            try:
                self.scenario.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("scenario decode failed for 0x%04X: %s" % (op, exc))
        elif op == instance_activity.UPDATE:
            try:
                self.instance_encounters.receive(self, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("instance encounter decode failed: %s" % exc)
        elif op in instance_lockouts.REPLIES:
            try:
                self.instance_lockouts.handle_packet(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("instance lockout decode failed for 0x%04X: %s" % (op, exc))
        elif op in reputation.REPLIES:
            try:
                self.reputation.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("reputation decode failed for 0x%04X: %s" % (op, exc))
        elif op in barber.REPLIES:
            try:
                self.barber.receive(op, body)
            except (ValueError, struct.error) as exc:
                log("barbershop decode failed: %s" % exc)
        elif op == mounts.SPECIAL_BROADCAST:
            try:
                mounts.receive_special(self, ByteReader(body), UF_UNIT_MOUNT_DISPLAY)
            except (ValueError, IndexError, struct.error) as exc:
                log("mount special animation decode failed: %s" % exc)
        elif op == emote_animations.BROADCAST:
            try:
                self.emote_animations.receive(self, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("emote animation decode failed: %s" % exc)
        elif op == emotes.BROADCAST:
            try:
                self.emotes.receive(self, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("text emote decode failed: %s" % exc)
        elif op == MV_SMSG_NAME_QUERY_RESPONSE:
            try:
                guid, name = mv_read_name_response(body)
                self.social.names[guid] = name
            except (ValueError, IndexError, struct.error, MvParseError) as exc:
                log("player name decode failed: %s" % exc)
        elif op == inspection.REPLY:
            try:
                self.inspection.receive(ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("inspect decode failed: %s" % exc)
        elif op == who.REPLY:
            try:
                self.who.players = who.decode_reply(ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("who decode failed: %s" % exc)
        elif op in social.REPLIES:
            try:
                self.social.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("contact decode failed for 0x%04X: %s" % (op, exc))
        elif op in reading.REPLIES:
            try:
                self.reading.receive(op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("reading decode failed for 0x%04X: %s" % (op, exc))
        elif op in gear_sets.REPLIES:
            try:
                self.gear_sets.receive(op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("equipment sets decode failed for 0x%04X: %s" % (op, exc))
        elif op in experience.DECODERS:
            try:
                self.experience.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("experience decode failed for 0x%04X: %s" % (op, exc))
        elif op in character_stats.CLOCK_MESSAGES:
            try:
                self.login_clock.update(character_stats.decode_clock(op, ByteReader(body)))
            except (ValueError, IndexError, struct.error) as exc:
                log("login clock decode failed: %s" % exc)
        elif op == character_stats.SERVER_TIME_REPLY:
            try:
                self.server_time_reply = character_stats.decode_server_time(body)
            except ValueError as exc:
                log("server time decode failed: %s" % exc)
        elif op == character_stats.PLAYED_TIME_REPLY:
            try:
                self.played_time_reply = character_stats.decode_played_time(body)
            except ValueError as exc:
                log("played time decode failed: %s" % exc)
        elif op == spellbook.ACTION_BUTTONS:
            try:
                self.player_actions.receive(self, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("action bar decode failed: %s" % exc)
        elif op in quests.DECODERS:
            try:
                self.quest_discovery.receive(op, ByteReader(body))
                if op == quests.QUEST_LIST:
                    self.conversation.receive_quest(op, self.quest_discovery.menu)
            except (ValueError, IndexError, struct.error) as exc:
                log("quest data decode failed for 0x%04X: %s" % (op, exc))
        elif op in services.DECODERS:
            try:
                self.npc_services.receive(op, ByteReader(body))
                if op in gossip.WINDOWS:
                    self.conversation.receive_window(op, self.npc_services.replies[op])
                elif op == mail.ARRIVAL:
                    session.emit_data(self, "mail_arrived", self.npc_services.replies[op])
            except (ValueError, IndexError, struct.error) as exc:
                log("NPC service decode failed for 0x%04X: %s" % (op, exc))
        elif op in hunter_pets.REPLIES:
            try:
                self.hunter_pets.receive(op, ByteReader(body))
                if op == hunter_pets.STABLE_LIST:
                    self.conversation.receive_window(op, self.hunter_pets.list_reply)
            except (ValueError, IndexError, struct.error) as exc:
                log("hunter pet decode failed for 0x%04X: %s" % (op, exc))
        elif op in hunter_care.REPLIES:
            try:
                self.hunter_care.receive(op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("hunter care decode failed for 0x%04X: %s" % (op, exc))
        elif op == pet_companion.RESPONSE:
            try:
                self.companion_names.receive(ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("companion name decode failed: %s" % exc)
        elif op in pet_changes.MESSAGES:
            try:
                notice = self.pet_changes.receive(self, op, ByteReader(body))
                self.wild_battle.observe_journal(notice)
            except (ValueError, IndexError, struct.error) as exc:
                log("battle pet change decode failed for 0x%04X: %s" % (op, exc))
        elif op in battle_pet.LOCK_STATES:
            self.battle_pet_journal_lock = battle_pet.LOCK_STATES[op]
            self.emit("pet_journal_lock", status=self.battle_pet_journal_lock)
        elif op == battle_pet.SMSG_BATTLE_PET_JOURNAL:
            self.battle_pet_journal_body = body
        elif op in pet_battle.REPLIES:
            self.wild_battle.receive(self, ByteReader, op, body)
        elif op == SMSG_TIME_SYNC_REQUEST:
            counter = struct.unpack("<I", body[:4])[0] if len(body) >= 4 else 0
            # w32: a sync request before login_time is set made ticks = epoch ms (1.8e12) and struct.pack('<I') raised, killing the
            # session (t6xx-ssb-w32-1818). The client's tick counter is a wrapping uint32, so mask it.
            ticks = int((time.time() - (self.login_time or time.time())) * 1000) & 0xFFFFFFFF
            self.send_packet(CMSG_TIME_SYNC_RESPONSE, struct.pack("<II", counter, ticks))
        elif op == pvp_honor.CREDIT:
            try:
                self.honor.receive(self, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("PvP credit decode failed: %s" % exc)
        elif op in pvp_inspection.REPLIES:
            try:
                self.pvp_inspection.receive(op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("PvP inspection decode failed for 0x%04X: %s" % (op, exc))
        elif op in pvp_record.REPLIES:
            try:
                self.pvp_record.receive(op, body)
            except (ValueError, struct.error) as exc:
                log("PvP record decode failed for 0x%04X: %s" % (op, exc))
        elif op in battleground_queue.REPLIES:
            try:
                self.bg_queues.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("battleground status decode failed for 0x%04X: %s" % (op, exc))
        elif op in (SMSG_BATTLEFIELD_MGR_ENTRY_INVITE, SMSG_BATTLEFIELD_MGR_QUEUE_INVITE):
            self._on_bf_invite(op, body)
        elif op in (SMSG_BATTLEFIELD_MGR_ENTERED, SMSG_BATTLEFIELD_MGR_EJECTED, SMSG_BATTLEFIELD_MGR_QUEUE_REQUEST_RESPONSE):
            log("%s (battlefield manager)" % OPCODE_NAMES.get(op, hex(op)))
            self.events.append(("bf_" + OPCODE_NAMES[op].split("MGR_")[1].lower(), body[:16].hex()))
        elif op == instance_difficulty.RAID_DIFFICULTY:
            if len(body) == 4:
                self.raid_difficulty = struct.unpack("<I", body)[0]
                self.emit("raid_difficulty", mode=self.raid_difficulty)
        elif op == SMSG_SET_DUNGEON_DIFFICULTY:
            # #373: Player::SendDungeonDifficulty (Player.cpp:22163): one uint32 (sent at login, Player.cpp:25336, and to every
            # group member when the leader changes it).
            if len(body) >= 4:
                self.dungeon_difficulty = struct.unpack("<I", body[:4])[0]
                log("SMSG_SET_DUNGEON_DIFFICULTY mode=%d" % self.dungeon_difficulty)
                self.events.append(("dungeon_difficulty", self.dungeon_difficulty))
                self.emit("dungeon_difficulty", mode=self.dungeon_difficulty)
        elif op == pvp.INIT_STATES:
            try:
                initial = world_states.decode_initial(ByteReader(body), self.map_id)
                if initial is not None:
                    self.zone_id = initial[0] or None
                    trackers = {culling.MAP_ID: self.culling, violet_hold.MAP_ID: self.violet_hold,
                                halion.MAP: self.halion}
                    if self.map_id in trackers:
                        trackers[self.map_id].observe(self, initial[1])
                    else:
                        self.pvp_match.apply_initial(self, initial)
            except (ValueError, IndexError, struct.error) as exc:
                log("Initial world states decode failed: %s" % exc)
        elif op in pvp.ROSTER_REPLIES:
            try:
                self.pvp_match.receive_roster(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("PvP roster decode failed: %s" % exc)
        elif op == pvp_scoreboard.REPLY:
            try:
                self.pvp_match.receive_scoreboard(self, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("PvP scoreboard decode failed: %s" % exc)
        elif op == pvp.CARRIER_POSITIONS:
            try:
                self.pvp_match.receive_carrier_positions(self, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("PvP carrier positions decode failed: %s" % exc)
        elif op == pvp.PLAY_SOUND:
            if self.map_id == chess.MAP_ID:
                self.chess_progress.receive_sound(self, ByteReader(body))
            else:
                self.pvp_match.receive_sound(self, ByteReader(body))
        elif op == SMSG_UPDATE_WORLD_STATE:
            # Player::SendUpdateWorldState: one bit (0), then uint32 value, uint32 field.
            # The leading bit is flushed to a whole byte, so the payload is 1 + 4 + 4.
            if len(body) >= 9:
                value, field = struct.unpack("<II", body[1:9])
                signed_value = value if value < 0x80000000 else value - 0x100000000
                self.pvp_match.observe_world_state(self, field, signed_value)
                if self.map_id == culling.MAP_ID and field in culling.CRATE_FIELDS:
                    self.culling.observe(self, {field: signed_value})
                elif self.map_id == violet_hold.MAP_ID and field in violet_hold.FIELDS:
                    self.violet_hold.observe(self, {field: signed_value})
                elif self.map_id == halion.MAP and field in halion.FIELDS:
                    self.halion.observe(self, {field: signed_value})
                if field in WORLD_STATES:
                    name = WORLD_STATES[field]
                    if self.world_states.get(field) != value:
                        self.world_states[field] = value
                        self.ws_log.append((round(time.time() - self.login_time, 1), name, value))
                        log("worldstate %s = %d" % (name, value))
        elif op in lfg_queue.REPLIES:
            try:
                self.lfg_queue.receive(self, op, ByteReader(body))
                if op == PLAYER_REWARD:
                    completion = self.lfg_queue.match.last_completion
                    self.scenario.observe_completion(self, completion)
                    self.instance_progress.observe_settlement(self, completion)
            except (ValueError, IndexError, struct.error) as exc:
                log("LFG queue decode failed for 0x%04X: %s" % (op, exc))
        elif op in duels.PACKETS:
            try:
                self.duels.receive(self, op, ByteReader(body))
            except (IndexError, ValueError, struct.error) as exc:
                log("duel decode failed for 0x%04X: %s" % (op, exc))
        elif op == vehicles.PET_CAST_FAILED:
            self.casts.receive_failure(body, pet=True)
        elif op == SMSG_CAST_FAILED:
            self.casts.receive_failure(body)
            try:
                spell_id, result = struct.unpack("<II", body[0:8])
                self.duels.cast_failed(spell_id, result)
                # The server repeats an Auto Shot failure on every world tick (Unit::_UpdateAutoRepeatSpell),
                # thousands per second: log a repeat of the same spell/result at most once a second.
                now_cf = time.time()
                last_cf = getattr(self, "_cast_fail_last", None)
                if last_cf and last_cf[0] == (spell_id, result) and now_cf - last_cf[1] < 1.0:
                    self._cast_fail_last = (last_cf[0], last_cf[1], last_cf[2] + 1)
                else:
                    rep_n = last_cf[2] if last_cf and last_cf[0] == (spell_id, result) else 0
                    log("SMSG_CAST_FAILED spell=%d result=%d (%s)%s" % (
                        spell_id, result, SPELL_FAILED_NAMES.get(result, "UNKNOWN"),
                        (" (+%d repeats)" % rep_n) if rep_n else ""))
                    self.events.append(("cast_failed", "%d:%d" % (spell_id, result)))
                    self._cast_fail_last = ((spell_id, result), now_cf, 0)
            except struct.error as exc:
                log("SMSG_CAST_FAILED parse failed: %s" % exc)
        elif op in (dispel_packets.LOG, dispel_packets.FAILED):
            try:
                dispel = dispel_packets.decode(op, ByteReader(body))
                self.dispels.observe(dispel)
                session.emit_data(self, "spell_dispel", dispel)
            except (IndexError, struct.error, ValueError) as exc:
                log("spell dispel decode failed: %s" % exc)
        elif op == casting.SPELL_INTERRUPT_LOG:
            try:
                interrupt = casting.decode_interrupt_log(ByteReader(body))
                self.interrupts.observe(interrupt)
                self.instance_encounters.attempts.observe_interrupt(interrupt)
                self.tortos_observations.observe_interrupt(self, interrupt)
                session.emit_data(self, "spell_interrupt", interrupt)
            except (IndexError, struct.error, ValueError) as exc:
                log("spell interrupt decode failed: %s" % exc)
        elif op == SMSG_SPELL_GO:
            watches_cast = self.spell_charges.watching or self.casts.pending is not None or self.play.cast_control.is_casting()
            watches_credit = self.instance_progress.watches_spells(self)
            defense_cast = self.violet_hold.defense_cast
            watches_tortos = self.tortos_observations.watches_spell(self, body)
            watches_emperor = self.emperor_observations.watches_spell(self, body)
            watches_unsok = self.unsok_observations.watches_spell(self, body)
            try:
                reply = casting.decode_spell_go(ByteReader(body))
            except (IndexError, struct.error, ValueError) as exc:
                reply = None
                if self.casts.pending is not None:
                    log("spell result decode failed: %s" % exc)
            else:
                self.combat_log.observe_cast_outcomes(self, reply)
                self.play.auto_repeat.release(self, reply)
                self.play.death_gate.observe(self.char_guid, reply)
                self.play.capacitor_totem.observe_spell(reply)
                self.play.seed_of_corruption.observe_cast(self, reply)
                if reply["spell_id"] in mirror_image.ATTACK_SPELLS:
                    self.play.mirror_image_casts.observe(self, reply, (UF_UNIT_SUMMONED_BY, UF_UNIT_CREATED_BY))
                if self.play.windwalk_spell_observer is not None:
                    self.play.windwalk_spell_observer(reply)
                self.play.combat.observe_spell_cast(self.char_guid, reply, self.client_catalog,
                                                     talent_layout=self.play.talent_layout)
                if self.play.vehicle and self.play.vehicle_guid:
                    self.play.combat.observe_spell_cast(self.play.vehicle_guid, reply, self.client_catalog)
                if "runes" in reply:
                    self.play.runes.observe_cast(self, reply)
                if self.play.cast_control.observe_success(self.char_guid, reply):
                    finish_cast(self.play, reply["spell_id"], time.time())
                if watches_cast:
                    reply["combat_log_sequence"] = self.combat_log.sequence
                    self.casts.match_success(self.char_guid, reply)
                    category = self.spell_charges.observe_cast(self.char_guid, reply)
                    if category is not None:
                        session.emit_data(self, "spell_charges_changed", self.spell_charges.snapshot(category))
                if watches_credit:
                    self.instance_progress.observe_spell_credit(self, reply)
                if watches_tortos:
                    self.tortos_observations.observe_spell(self, reply)
                if watches_emperor:
                    self.emperor_observations.observe_spell(self, reply)
                if watches_unsok:
                    self.unsok_observations.observe_success(reply)
                if defense_cast is not None:
                    defense_cast.observe(reply)
            spell = casting.record_spell_go(self, reply, len(body))
            log("SMSG_SPELL_GO (%d bytes) spell=%s" % (len(body), spell))
            if os.environ.get("HEADLESS_DUMP_SPELLGO") == "1":
                log("SMSG_SPELL_GO-FULL %s" % body.hex())
        elif op in auction_notices.REPLIES:
            try:
                self.auction_notices.receive(self, op, ByteReader(body))
            except (IndexError, ValueError, struct.error) as exc:
                log("auction notification decode failed for 0x%04X: %s" % (op, exc))
        elif op in black_market.REPLIES:
            try:
                self.black_market.receive(self, op, ByteReader(body))
            except (IndexError, ValueError, struct.error) as exc:
                log("black market decode failed for 0x%04X: %s" % (op, exc))
        elif op == void_storage.CONTENTS:
            try:
                self.void_storage.receive(ByteReader(body))
            except (IndexError, ValueError, struct.error) as exc:
                log("SMSG_VOID_STORAGE_CONTENTS decode failed: %s" % exc)
        elif op in (void_storage_packets.TRANSFER_CHANGES, void_storage_packets.TRANSFER_RESULT,
                    void_storage_packets.SWAP_RESULT):
            try:
                if op == void_storage_packets.TRANSFER_CHANGES:
                    self.void_storage.receive_changes(self, ByteReader(body))
                elif op == void_storage_packets.TRANSFER_RESULT:
                    self.void_storage.receive_transfer(ByteReader(body))
                else:
                    self.void_storage.receive_swap(ByteReader(body))
            except (IndexError, ValueError, struct.error) as exc:
                log("void storage result decode failed for 0x%04X: %s" % (op, exc))
        elif op in (enchantments.ENCHANTMENT_LOG, enchantments.TIME_UPDATE):
            try:
                if op == enchantments.ENCHANTMENT_LOG:
                    self.enchantments.observe_enchantment(self, ByteReader(body))
                else:
                    self.enchantments.receive(self, ByteReader(body))
            except (IndexError, ValueError, struct.error) as exc:
                log("item enchantment decode failed for 0x%04X: %s" % (op, exc))
        elif op == item_upgrades.RESULT:
            try:
                self.item_upgrades.receive(ByteReader(body))
            except (IndexError, ValueError, struct.error) as exc:
                log("SMSG_ITEM_UPGRADE_RESULT decode failed: %s" % exc)
        elif op == reforging.RESULT:
            try:
                self.reforging.receive(ByteReader(body))
            except (IndexError, ValueError, struct.error) as exc:
                log("SMSG_REFORGE_RESULT decode failed: %s" % exc)
        elif op == item_sockets.SOCKET_GEMS_RESULT:
            try:
                self.item_sockets.receive_result(ByteReader(body))
            except (IndexError, ValueError, struct.error) as exc:
                log("SMSG_SOCKET_GEMS_RESULT decode failed: %s" % exc)
        elif op == SMSG_INVENTORY_CHANGE_FAILURE:
            log("SMSG_INVENTORY_CHANGE_FAILURE (%d bytes) %s" % (len(body), body[:24].hex()))
            try:
                self.inventory_failure = inventory.decode_failure(ByteReader(body))
            except (IndexError, struct.error):
                self.inventory_failure = None
            failure = self.inventory_failure
            details = inventory.failure_details(failure[0]) if failure and failure[0] else {}
            self.emit("inventory_change_failure", size=len(body), **details)
        elif op == SMSG_TRANSFER_PENDING:
            log("transfer pending (teleport), map=%s" %
                (struct.unpack("<I", body[1:5])[0] if len(body) >= 5 else "?"))
        elif op == SMSG_NEW_WORLD:
            self.unit_focus_guid = None
            self.play.reset_area_triggers()
            self.play.seed_of_corruption.reset()
            self.instance_encounters.attempts.leave_map(self)
            self.instance_encounters.reset()
            self.instance_progress.flush_history(self)
            self.instance_progress.reset()
            self.culling.reset()
            self.violet_hold.reset()
            self.halion.reset()
            self.chess_progress.reset()
            self.joust_duel.reset()
            self.duels = duels.Duel(UF_PLAYER_DUEL_ARBITER, UF_PLAYER_DUEL_TEAM)
            self.loot_rolls.leave_map()
            self.loot_state.leave_map()
            self.archaeology.leave_map()
            self.bonus_rolls.leave_map()
            self.instance_lockouts.leave_map()
            self.challenge_mode.reset()
            self.scenario.reset()
            self.proving_grounds.reset()
            self.pvp_match.reset()
            self.combat_log.summons.clear()
            self.play.battleground_revive.reset()
            self.quest_choice.offer = None
            self.zone_id = None
            self.phase_shift = None
            self.environment.leave_map()
            self.vignettes.clear()
            self.map_id = struct.unpack("<I", body[4:8])[0]
            log("SMSG_NEW_WORLD map=%d -> ack worldport" % self.map_id)
            self.send_packet(MSG_MOVE_WORLDPORT_ACK)
            self.emit("worldport", map=self.map_id)
        elif op == SMSG_LOGIN_VERIFY_WORLD:
            x, o, y = struct.unpack("<fff", body[:12])
            self.map_id = struct.unpack("<I", body[12:16])[0]
            self.pos = (x, y, struct.unpack("<f", body[16:20])[0])
            log("SMSG_LOGIN_VERIFY_WORLD map=%d" % self.map_id)
        elif op == SMSG_MOVE_TELEPORT:
            # S1a near-teleport ack (issue #165): the server sends this to
            # itself/us to trigger CMSG_MOVE_TELEPORT_ACK and finish moving the
            # player server-side (Unit.cpp:18621 SendTeleportPacket). Without
            # an ack every subsequent movement packet from a same-map .go/.tele
            # is dropped (MovementHandler.cpp:321 IsBeingTeleportedNear gate).
            self.teleport_ack()
            log("SMSG_MOVE_TELEPORT -> sent CMSG_MOVE_TELEPORT_ACK")
            self.emit("teleport_near", pos="%.1f,%.1f,%.1f" % self.pos if self.pos else "?")
        elif op == SMSG_MESSAGECHAT:
            msg = self._parse_messagechat(body)
            if msg:
                # kept for `react` (a player answering a whispered/emoted prompt, e.g. the Kezan vault tools)
                if not hasattr(self, "chat_lines"):
                    self.chat_lines = []
                self.chat_lines.append((time.time(), msg["type_name"], str(msg.get("message", ""))))
                del self.chat_lines[:-200]
                if msg["type"] == 12:  # CHAT_MSG_MONSTER_SAY
                    self.npc_say_lines.append((time.monotonic(), msg["sender_guid"], msg["message"]))
                    del self.npc_say_lines[:-32]
                self.emit("chat", type=msg["type_name"], lang=msg["lang"],
                           frm=msg.get("sender_name") or msg.get("sender_guid"),
                           msg=json.dumps(msg["message"]))
                self.npc_speech.receive(self, msg)
                self.speech.receive_message(msg)
                self.whispers.receive_message(self, msg)
                self.channels.receive_message(self, msg)
        elif op in whispers.NOTICES:
            try:
                self.whispers.receive_notice(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("whisper notice decode failed for 0x%04X: %s" % (op, exc))
        elif op in guild.REPLIES:
            try:
                self.guild.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("guild decode failed for 0x%04X: %s" % (op, exc))
        elif op in calendar_packets.REPLIES:
            try:
                self.calendar.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("calendar decode failed for 0x%04X: %s" % (op, exc))
        elif op in guild_finder_packets.REPLIES:
            try:
                self.guild_finder.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("guild finder decode failed for 0x%04X: %s" % (op, exc))
        elif op in guild_charter_packets.REPLIES:
            try:
                self.guild_charter.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("guild charter decode failed for 0x%04X: %s" % (op, exc))
        elif op in guild_admin.REPLIES:
            try:
                self.guild_admin.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("guild administration decode failed for 0x%04X: %s" % (op, exc))
        elif op in guild_bank_packets.REPLIES:
            try:
                self.guild_bank.receive(op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("guild bank decode failed for 0x%04X: %s" % (op, exc))
        elif op in guild_members.REPLIES:
            try:
                self.guild_members.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("guild member decode failed for 0x%04X: %s" % (op, exc))
        elif op in (channels.NOTICE, channels.MEMBERS):
            try:
                if op == channels.NOTICE:
                    notice = self.channels.receive_notice(self, ByteReader(body))
                    log("[CHANNEL] notify type=%d channel=%s" % (notice["code"], notice["channel"]))
                    self.emit("channel_notify", ntype=notice["code"], channel=notice["channel"])
                else:
                    self.channels.receive_members(ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("channel decode failed for 0x%04X: %s" % (op, exc))
        elif op in party.REPLIES:
            try:
                self.party.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("group decode failed for 0x%04X: %s" % (op, exc))
        elif op == characters.SMSG_CHAR_CREATE:
            characters.receive_creation(self, body)
        elif op in fishing.REPLIES:
            try:
                self.fishing.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("fishing decode failed for 0x%04X: %s" % (op, exc))
        elif op in loot.REPLIES:
            try:
                self.loot_state.receive(self, op, ByteReader, body)
            except (ValueError, IndexError, struct.error) as exc:
                log("loot decode failed for 0x%04X: %s" % (op, exc))
                if op == loot.packets.RESPONSE:
                    self.emit("loot_response", ok=0)
        elif op in loot_roll_packets.DECODERS:
            try:
                self.loot_rolls.receive(self, op, ByteReader(body))
            except (ValueError, IndexError, struct.error) as exc:
                log("loot roll decode failed for 0x%04X: %s" % (op, exc))
        elif op in (trade.STATUS, trade.OFFER):
            try:
                reader = ByteReader(body)
                if op == trade.STATUS:
                    self.trade_session.receive_status(self, *trade.decode_status(reader))
                else:
                    self.trade_session.receive_offer(self, *trade.decode_offer(reader))
            except (ValueError, IndexError, struct.error) as exc:
                log("trade decode failed for 0x%04X: %s" % (op, exc))
        elif op == resurrection_packets.EXECUTE_LOG and self.play is not None:
            try:
                self.play.party_resurrection.observe_execute(body)
            except (ValueError, IndexError, struct.error) as exc:
                log("resurrection log decode failed: %s" % exc)
        elif op == SMSG_RESURRECT_REQUEST:
            self._parse_resurrect_request(body)
        elif op == summoning.REQUEST:
            try:
                self.summons.receive(self, body)
            except (ValueError, IndexError, struct.error) as exc:
                log("summon request decode failed: %s" % exc)
        elif op == SMSG_SPELLNONMELEEDAMAGELOG:
            # a spell hit on (or by) this character - logged, and counted as a hit in melee_log so attackers() /
            # hit_by() see a caster whose target field never showed this character (four Smashes, no pull-back)
            try:
                m = decode_spellnonmeleedamagelog(body)
                me_g = self.char_guid or 0
                if me_g and me_g in (m["attacker"], m["victim"]):
                    log("[SPELLDMG] attacker=0x%016X spell=%d dmg=%d overkill=%d absorb=%d resist=%d blocked=%d victim=0x%016X"
                        % (m["attacker"], m["spell"], m["dmg"], m["overkill"], m["absorb"], m["resist"], m["blocked"],
                           m["victim"]))
                if not hasattr(self, "melee_log"):
                    self.melee_log = []
                self.melee_log.append((time.time(), m["attacker"], m["victim"], m["dmg"]))
                del self.melee_log[:-300]
                self.combat_log.damage(self, m, "spell")
            except (IndexError, struct.error, ValueError) as exc:
                log("SMSG_SPELLNONMELEEDAMAGELOG parse failed: %s (body=%s)" % (exc, body[:48].hex()))
        elif op == 0x06AA:
            try:
                m = decode_attackerstateupdate(body)
                log("[MELEE] attacker=0x%016X entry=%d hit=0x%x dmg=%d absorb=%d resist=%d blocked=%d state=%d victim=0x%016X"
                    % (m["attacker"], m["entry"], m["hit"], m["dmg"], m["absorb"], m["resist"],
                       m["blocked"], m["state"], m.get("victim") or 0))
                if not hasattr(self, "melee_log"):
                    self.melee_log = []
                self.melee_log.append((time.time(), m["attacker"], m.get("victim") or 0, m["dmg"]))
                del self.melee_log[:-300]
                self.combat_log.damage(self, m, "melee")
            except (IndexError, struct.error, ValueError) as exc:
                log("SMSG_ATTACKERSTATEUPDATE parse failed: %s (body=%s)" % (exc, body[:48].hex()))
            self.emit("observed", op="SMSG_ATTACKERSTATEUPDATE", size=len(body))
        elif op in combat_log.DECODERS or op == combat_log.SPELL_EXECUTE:
            try:
                record = self.combat_log.receive(self, op, ByteReader(body))
                if record is not None:
                    self.play.evocation.observe_effect(self, record)
                if record is not None and record["type"] == "heal":
                    self.play.channel_healing.observe_heal(self, record)
                    for tracker in self.play.healing_auras.values():
                        tracker.observe_heal(self.char_guid, record)
                if op == combat_log.PARTY_KILL:
                    self.instance_progress.observe_kill(self, record)
            except (IndexError, ValueError, struct.error) as exc:
                log("combat log decode failed for 0x%04X: %s" % (op, exc))
        elif op in OBSERVED_470:
            log("%s (%d bytes) %s" % (OBSERVED_470[op], len(body), body[:16].hex()))
            self.emit("observed", op=OBSERVED_470[op], size=len(body))
        elif op == SMSG_GOSSIP_MESSAGE:
            try:
                self._parse_gossip_message(body)
            except (IndexError, ValueError, struct.error) as exc:
                log("SMSG_GOSSIP_MESSAGE parse failed: %s" % exc)
        elif op == gossip.POINT_OF_INTEREST:
            try:
                self.conversation.receive_point(self, gossip.decode_point(ByteReader(body), self.map_id))
            except (IndexError, ValueError, struct.error) as exc:
                log("SMSG_GOSSIP_POI parse failed: %s" % exc)
        elif op == hotfixes.HOTFIX_INFO:
            try:
                self.realm_hotfixes.receive(ByteReader(body))
            except (IndexError, ValueError, struct.error) as exc:
                log("SMSG_HOTFIX_INFO parse failed: %s" % exc)
        elif op in (dialogue_text.NPC_TEXT_UPDATE, dialogue_text.DB_REPLY):
            try:
                self.conversation.text.receive(op, ByteReader(body))
                if op == dialogue_text.DB_REPLY:
                    self.loot_state.receive_item_flags(ByteReader(body))
                    self.item_templates.receive(ByteReader(body))
            except (IndexError, ValueError, struct.error) as exc:
                log("client data reply decode failed for 0x%04X: %s" % (op, exc))

    def logout(self, timeout=30.0):
        """#8 (wave27): end the session like a real client. A bare socket close leaves the character IN the
        world for the server's 60 s disconnect linger (World.cpp offline sessions), during which Player::Update
        keeps sending SMSG_TIME_SYNC_REQ to a dead socket: exactly 6 requests, and 'Not received
        CMSG_TIME_SYNC_RESP ... possible cheater' on the 4th, 5th and 6th = 3 lines per client exit. A GM
        account logs out instantly (MiscHandler.cpp:551 HandleLogoutRequestOpcode -> SMSG_LOGOUT_COMPLETE at
        once); others sit for the 20 s timer, pumped."""
        self.logout_refusal = None
        if self.char_guid is None:
            return True
        try:
            # A newly selected character can still be watching its introduction.
            # The logout wait reads packets directly and does not tick playback.
            self.play.cutscenes.finish_before_logout(self)
            self.send_packet(CMSG_LOGOUT_REQUEST)
            deadline = time.time() + timeout
            while time.time() < deadline:
                ready, _, _ = select.select([self.s], [], [], max(0.0, min(1.0, deadline - time.time())))
                if not ready:
                    continue
                op, body = self.read_packet()
                self.auto(op, body)
                if op == SMSG_LOGOUT_RESPONSE and len(body) >= 4:
                    reason = struct.unpack_from("<I", body)[0]
                    if reason:
                        self.logout_refusal = reason
                        log("logout refused (result %d)" % reason)
                        return False
                if op == SMSG_LOGOUT_COMPLETE:
                    log("logout complete")
                    return True
        except (OSError, RuntimeError, struct.error) as exc:
            log("logout: session ended (%s)" % exc)
            return False
        log("logout: no SMSG_LOGOUT_COMPLETE within %.0fs" % timeout)
        return False

    @contextmanager
    def action_budget(self, timeout):
        if not math.isfinite(timeout) or timeout < 0:
            raise ValueError("action timeout must be finite and nonnegative")
        previous = self._action_deadline
        deadline = time.monotonic() + timeout
        self._action_deadline = deadline if previous is None else min(deadline, previous)
        try:
            with navigation.limit_deadline(self._action_deadline):
                yield
        finally:
            self._action_deadline = previous

    def check_action_budget(self):
        if self._action_deadline is not None and time.monotonic() >= self._action_deadline:
            raise _ActionDeadlineExceeded

    def pump(self, seconds, stop_on=(), stop_map=None):
        _stall_watchdog_touch()
        self.check_action_budget()
        deadline = time.monotonic() + seconds
        if self._action_deadline is not None:
            deadline = min(deadline, self._action_deadline)
        events = []
        while time.monotonic() < deadline:
            next_move = self.play.tick_forced_movement()
            # #209 w14: never block past the deadline waiting for the NEXT packet. read_packet() runs on
            # the 20 s socket timeout, so on a quiet map (the Deeprun Tram) pump(1) between two steps took
            # 11 s and the master stepped off the car 24 s after it left the Stormwind dock. Wait for the
            # first byte with select() bounded by the deadline (no byte consumed, so the crypt stream stays
            # aligned), then read the whole packet as before. Same bound headless335.py's pump() has.
            try:
                wait = deadline - time.monotonic()
                if next_move is not None:
                    wait = min(wait, next_move - time.monotonic())
                ready, _, _ = select.select([self.s], [], [], max(0.0, wait))
            except (OSError, ValueError):
                ready = [self.s]
            if not ready:
                if next_move is not None:
                    continue
                break
            try:
                op, body = self.read_packet()
            except socket.timeout:
                break
            self.auto(op, body)
            if op in QUEST_TRACKING_UPDATES:
                self.quest_progress.observe_tracking(self)
            if self.escort and op in ESCORT_TRACKING_UPDATES:
                self.escort.observe(self)
            if op in stop_on:
                events.append(op)
                if len(events) >= len(stop_on):
                    break
            if stop_map is not None and self.map_id == stop_map and op == SMSG_LOGIN_VERIFY_WORLD:
                events.append(op)
                break
        self.check_action_budget()
        self.play.tick_forced_movement()
        self.play.tick()
        return events

    def queue_bg(self, bg_type=SOTA_BG_TYPE):
        body = struct.pack("<II", 0, 0)
        bw = BitWriter()
        g = bg_type.to_bytes(8, "little")
        bw.bit(g[1])
        bw.bit(g[7])
        bw.bit(g[0])
        bw.bit(g[3])
        bw.bit(0)      # asGroup
        bw.bit(g[4])
        bw.bit(1)      # 1 = no role mask byte follows
        bw.bit(g[6])
        bw.bit(g[2])
        bw.bit(g[5])
        body += bw.flush()
        for off in (7, 2, 4, 5, 0, 6, 3, 1):
            if g[off]:
                body += bytes([g[off] ^ 1])
        self.send_packet(CMSG_BATTLEMASTER_JOIN, body)
        log("queued for bg type %d (packet %d bytes)" % (bg_type, len(body)))

    # Server read order for HandleBattleFieldPortOpcode (BattleGroundHandler.cpp:322-338).
    _BG_PORT_MASK = (6, 4, 2, 5, 0, 1, 7, 3)
    _BG_PORT_BYTES = (2, 5, 3, 0, 7, 4, 6, 1)

    def accept_bg(self, slot=None, time_ms=0):
        """CMSG_BATTLEFIELD_PORT, action=1 (enter).

        Layout verified against src/server/game/Handlers/BattleGroundHandler.cpp
        HandleBattleFieldPortOpcode: u8 action, u32 queueSlot, u32 id, u32 time,
        then a bit-packed 8-bit guid mask + 8 ReadByteSeq bytes.
        `slot` is the queue slot from the status packet; use `self.bg_slot`.
        """
        if slot is None:
            slot = self.bg_slot if self.bg_slot is not None else 0
        body = struct.pack("<BIII", 1, slot, 0, time_ms)
        body += packed_guid(self.char_guid or 0, self._BG_PORT_MASK, self._BG_PORT_BYTES)
        self.send_packet(CMSG_BATTLEFIELD_PORT, body)
        log("sent CMSG_BATTLEFIELD_PORT accept (slot %d, %d bytes)" % (slot, len(body)))

    # --- #900/#898 battlefield manager invites (Wintergrasp / Tol Barad) ------------------------------------------------
    @staticmethod
    def _bf_response(guid, bit_seq, byte_seq, accepted):
        # bit_seq: guid byte indices in the order the handler ReadBit()s them, with "A" = the accepted flag
        bw = BitWriter()
        b = guid.to_bytes(8, "little")
        for it in bit_seq:
            bw.bit(accepted if it == "A" else (b[it] != 0))
        out = bytearray(bw.flush())
        for gi in byte_seq:
            if b[gi]:
                out.append(b[gi] ^ 1)
        return bytes(out)

    @staticmethod
    def _bf_parse_guid(body, mask_pos, byte_seq, byte_start):
        # mask_pos: guid byte index -> bit position of its presence flag; byte_seq: guid byte index (None = skip 1 byte)
        g = bytearray(8)
        pos = byte_start
        for gi in byte_seq:
            if gi is None:
                pos += 1
                continue
            bp = mask_pos[gi]
            if (body[bp // 8] >> (7 - bp % 8)) & 1:
                g[gi] = body[pos] ^ 1
                pos += 1
        return int.from_bytes(bytes(g), "little")

    def _on_bf_invite(self, op, body):
        # SMSG_BATTLEFIELD_MGR_ENTRY_INVITE (BattlefieldHandler.cpp:35-60 SendBfInvitePlayerToWar): 8 guid mask bits in order
        #   g0 g2 g7 g6 g1 g4 g5 g3, byte seq g4 g2 g0 g1 g7 g3 g6 g5, then u32 zoneId, u32 expiry.
        # SMSG_BATTLEFIELD_MGR_QUEUE_INVITE (:63-96 SendBfInvitePlayerToQueue): 15 bits: 0 1 g3 g6 g5 g4 g2 1 g0 g7 1 0 1 g1 1,
        #   byte seq g5 g4 g7 g3 u8 g6 g2 g0 g1 (the u8 sits between g3 and g6).
        try:
            if op == SMSG_BATTLEFIELD_MGR_ENTRY_INVITE:
                mask = {0: 0, 2: 1, 7: 2, 6: 3, 1: 4, 4: 5, 5: 6, 3: 7}
                guid = self._bf_parse_guid(body, mask, [4, 2, 0, 1, 7, 3, 6, 5], 1)
                zone, expiry = struct.unpack("<II", body[-8:])
                kind = "war"
                # CMSG_BATTLEFIELD_MGR_ENTRY_INVITE_RESPONSE (HandleBfEntryInviteResponse, :251-): bits g0 g7 A g4 g3 g1 g6 g2 g5,
                #   bytes g1 g6 g2 g5 g3 g4 g7 g0
                reply = (CMSG_BATTLEFIELD_MGR_ENTRY_INVITE_RESPONSE,
                         self._bf_response(guid, [0, 7, "A", 4, 3, 1, 6, 2, 5], [1, 6, 2, 5, 3, 4, 7, 0], 1))
            else:
                mask = {3: 2, 6: 3, 5: 4, 4: 5, 2: 6, 0: 8, 7: 9, 1: 13}
                guid = self._bf_parse_guid(body, mask, [5, 4, 7, 3, None, 6, 2, 0, 1], 2)
                zone = expiry = 0
                kind = "queue"
                # CMSG_BATTLEFIELD_MGR_QUEUE_INVITE_RESPONSE (HandleBfQueueInviteResponse, :213-): bits g3 g6 g0 g2 A g1 g5 g7 g4,
                #   bytes g4 g1 g2 g6 g0 g7 g5 g3
                reply = (CMSG_BATTLEFIELD_MGR_QUEUE_INVITE_RESPONSE,
                         self._bf_response(guid, [3, 6, 0, 2, "A", 1, 5, 7, 4], [4, 1, 2, 6, 0, 7, 5, 3], 1))
        except (IndexError, struct.error) as e:
            log("BF-MGR invite parse failed (%s) op=0x%04X body=%s" % (e, op, body.hex()))
            return
        log("BF-MGR %s invite received: bf guid=0x%X zone=%d expiry=%d accept=%s" % (kind, guid, zone, expiry, self.bf_accept))
        self.events.append(("bf_%s_invite" % kind, guid, zone))
        self.emit("bf_invite", bf=kind, zone=zone)  # #898: not kind= (emit's own first parameter is `kind`: TypeError killed the session)
        if self.bf_accept:
            self.send_packet(reply[0], reply[1])
            log("BF-MGR accepted %s invite (sent 0x%04X, %d bytes)" % (kind, reply[0], len(reply[1])))

    def leave_bg(self, slot=None):
        if slot is None:
            slot = self.bg_slot if self.bg_slot is not None else 0
        body = struct.pack("<BIII", 0, slot, 0, 0)
        body += packed_guid(self.char_guid or 0, self._BG_PORT_MASK, self._BG_PORT_BYTES)
        self.send_packet(CMSG_BATTLEFIELD_PORT, body)
        log("sent CMSG_BATTLEFIELD_PORT leave (slot %d)" % slot)

    def duel(self, target_counter):
        """CMSG_DUEL_PROPOSED: bit-packed 8-bit guid mask + byte seqs.

        `target_counter` is the DB character guid; the full raw player guid
        (type bits included) is required or ObjectAccessor::FindPlayer misses.
        """
        guid = player_guid(target_counter)
        body = packed_guid(guid, [1, 5, 4, 6, 3, 2, 7, 0], [4, 2, 5, 7, 1, 3, 6, 0])
        self.send_packet(CMSG_DUEL_PROPOSED, body)
        self.duels.proposed = guid
        log("sent CMSG_DUEL_PROPOSED -> counter %d (raw %d)" % (target_counter, guid))
        self.emit("duel_sent", target=target_counter)

    def duel_response(self, opponent_counter, accepted):
        """CMSG_DUEL_RESPONSE: guid bits with the accepted flag interleaved before bit 5."""
        b = player_guid(opponent_counter).to_bytes(8, "little")
        bw = BitWriter()
        for off in (7, 1, 3, 4, 0, 2, 6):
            bw.bit(b[off] != 0)
        bw.bit(1 if accepted else 0)
        bw.bit(b[5] != 0)
        body = bytearray(bw.flush())
        for off in (6, 4, 5, 0, 1, 2, 7, 3):
            if b[off]:
                body.append(b[off] ^ 1)
        self.send_packet(CMSG_DUEL_RESPONSE, bytes(body))
        log("sent CMSG_DUEL_RESPONSE accepted=%d -> counter %d" % (1 if accepted else 0, opponent_counter))

    def use_item_on(self, bag, slot, item_guid, target_bag, target_slot, target_item_guid, cast_count=1):
        """CMSG_USE_ITEM (Handlers/SpellHandler.cpp:40-498), 5.4.8 bit-packed.
        Mirrors HandleUseItemOpcode's exact read order: plain `slot` then
        `bagIndex` (reversed from the intuitive order, SpellHandler.cpp:87)
        BEFORE the bit region; then a scrambled run of has-bits interleaved
        with itemGuid's 8 mask bits (hasElevation/hasTargetString/
        hasCastFlags/hasDestLocation/hasTargetMask/hasMissileSpeed/
        hasMovement/hasCastCount/hasSpellId/hasGlyphIndex/hasSrcLocation + 2
        reserved bits + a 2-bit researchDataCount); then targetGuid's 8 mask
        bits and itemTargetGuid's 8 mask bits, BOTH read unconditionally
        regardless of targetMask (SpellHandler.cpp:192-208); then
        castFlags(5 bits, only if hasCastFlags) and targetMask(20 bits, only
        if hasTargetMask). Byte-phase: itemGuid byte-seq (7 bytes, then the
        empty researchDataCount=0 skip loop, then its 8th byte), itemTargetGuid
        byte-seq (8 bytes), targetGuid byte-seq (all zero here - no unit/GO
        target, so WriteByteSeq emits nothing), then the optional
        elevation/glyphIndex/missileSpeed/castCount tail (only castCount is
        sent here, last).

        This only sends TARGET_FLAG_ITEM (0x10) - use an item on another item,
        e.g. an enchant scroll or a tinker. `item_guid`/`target_item_guid`
        must be the items' real ObjectGuids: bag/slot alone can't be resolved
        to a guid without parsing SMSG_UPDATE_OBJECT (neither client does;
        out of scope, see the issue #191 report). `target_bag`/`target_slot`
        are accepted to match the task's verb signature but are not part of
        the wire packet - only the target's guid is."""
        item_guid = int(item_guid)
        target_item_guid = int(target_item_guid)
        igb = item_guid.to_bytes(8, "little")
        tgb = target_item_guid.to_bytes(8, "little")

        bw = BitWriter()
        bw.bit(1)                   # hasElevation=false (inverted)
        bw.bit(igb[6] != 0)          # itemGuid[6] mask
        bw.bit(1)                   # hasTargetString=false (inverted)
        bw.bit(igb[1] != 0)          # itemGuid[1] mask
        bw.bit(1)                   # hasCastFlags=false (inverted)
        bw.bit(0)                   # hasDestLocation=false (direct)
        bw.bit(igb[2] != 0)          # itemGuid[2] mask
        bw.bit(igb[7] != 0)          # itemGuid[7] mask
        bw.bit(igb[0] != 0)          # itemGuid[0] mask
        bw.bit(0)                   # hasTargetMask=true (inverted)
        bw.bit(1)                   # hasMissileSpeed=false (inverted)
        bw.bit(0)                   # hasMovement=false (direct)
        bw.bit(0)                   # hasCastCount=true (inverted)
        bw.bit(1)                   # hasSpellId=false (inverted)
        bw.bit(0)                   # reserved/unused bit
        bw.bit(1)                   # hasGlyphIndex=false (inverted)
        bw.bit(0)                   # reserved/unused bit
        bw.bit(igb[4] != 0)          # itemGuid[4] mask
        bw.bit(0)                   # hasSrcLocation=false (direct)
        bw.bit(igb[3] != 0)          # itemGuid[3] mask
        bw.bit(igb[5] != 0)          # itemGuid[5] mask
        bw.bits(0, 2)                # researchDataCount = 0
        for _ in range(8):
            bw.bit(0)                # targetGuid mask: all-zero (no unit/GO target)
        for idx in (4, 5, 0, 1, 3, 7, 6, 2):
            bw.bit(tgb[idx] != 0)    # itemTargetGuid mask
        bw.bits(TARGET_FLAG_ITEM, 20)  # targetMask (hasTargetMask=true)

        tail = bytearray()
        for idx in (0, 5, 6, 3, 4, 2, 1):
            if igb[idx]:
                tail.append(igb[idx] ^ 1)
        # researchDataCount == 0: the read_skip<uint32> loop consumes no bytes.
        if igb[7]:
            tail.append(igb[7] ^ 1)
        for idx in (6, 7, 2, 0, 3, 4, 1, 5):
            if tgb[idx]:
                tail.append(tgb[idx] ^ 1)
        # targetGuid byte-seq: all zero, WriteByteSeq emits nothing.
        tail += struct.pack("<B", int(cast_count) & 0xFF)   # hasCastCount=true

        body = struct.pack("<BB", int(slot), int(bag)) + bw.flush() + bytes(tail)
        self.send_packet(CMSG_USE_ITEM, body)
        log("sent CMSG_USE_ITEM bag=%d slot=%d item=%d -> target item %d (bag=%d slot=%d)"
            % (bag, slot, item_guid, target_item_guid, target_bag, target_slot))
        self.emit("use_item_on", bag=bag, slot=slot, target_bag=target_bag, target_slot=target_slot)

    def use_item(self, bag, slot, item_guid=0, dest=None, *, sequence=1):
        """CMSG_USE_ITEM for a PLAIN (untargeted) item use - e.g. the quest item 46856 "Keys to
        the Hot Rod", whose on-use spell 66393 summons and boards the vehicle (issue #207).

        Same opcode and same read order as use_item_on() above, with two differences that a plain
        use makes: itemTargetGuid is left at zero (so its mask bits and its byte-seq are both
        empty), and no second item guid is needed. targetMask is still written explicitly as
        TARGET_FLAG_ITEM, matching a real client's plain use.

        The server verifies the item GUID against the item in the supplied bag and slot.
        The use-item command resolves it from observed inventory or equipment unless supplied.

        `use-item-at`: dest=(x,y,z) makes it a ground-targeted use (TARGET_FLAG_DEST_LOCATION 0x40
        instead of TARGET_FLAG_ITEM 0x10). Extra layout per HandleUseItemOpcode (SpellHandler.cpp):
          bits: hasDestLocation=1 (bit 6 of the has-bit run, :94); then, after researchDataCount
                (:110) and the (absent) movement/srcLocation bits (:115-175), the 8 destTransportGuid
                mask bits (:177-187, all zero = world coords), BEFORE the targetGuid mask (:192).
          bytes: after itemGuid[7] (:230) and the (absent) movement block (:232-305), the dest block
                (:307-324): [dT7] x [dT0,6,1,3] y [dT5] z [dT4,2]; the transport-guid bytes are all
                zero so only x, y, z floats are emitted. castCount stays last (:395).
        """
        igb = int(item_guid).to_bytes(8, "little")
        bw = BitWriter()
        bw.bit(1)                   # hasElevation=false (inverted)
        bw.bit(igb[6] != 0)          # itemGuid[6] mask
        bw.bit(1)                   # hasTargetString=false (inverted)
        bw.bit(igb[1] != 0)          # itemGuid[1] mask
        bw.bit(1)                   # hasCastFlags=false (inverted)
        bw.bit(1 if dest is not None else 0)  # hasDestLocation (direct)
        bw.bit(igb[2] != 0)          # itemGuid[2] mask
        bw.bit(igb[7] != 0)          # itemGuid[7] mask
        bw.bit(igb[0] != 0)          # itemGuid[0] mask
        bw.bit(0)                   # hasTargetMask=true (inverted)
        bw.bit(1)                   # hasMissileSpeed=false (inverted)
        bw.bit(0)                   # hasMovement=false (direct)
        bw.bit(0)                   # hasCastCount=true (inverted)
        bw.bit(1)                   # hasSpellId=false (inverted)
        bw.bit(0)                   # reserved/unused bit
        bw.bit(1)                   # hasGlyphIndex=false (inverted)
        bw.bit(0)                   # reserved/unused bit
        bw.bit(igb[4] != 0)          # itemGuid[4] mask
        bw.bit(0)                   # hasSrcLocation=false (direct)
        bw.bit(igb[3] != 0)          # itemGuid[3] mask
        bw.bit(igb[5] != 0)          # itemGuid[5] mask
        bw.bits(0, 2)                # researchDataCount = 0
        if dest is not None:
            for _ in range(8):
                bw.bit(0)            # destTransportGuid mask: all-zero (world coords), SpellHandler.cpp:177-187
        for _ in range(8):
            bw.bit(0)                # targetGuid mask: all-zero (no unit/GO target)
        for _ in range(8):
            bw.bit(0)                # itemTargetGuid mask: all-zero
        bw.bits(TARGET_FLAG_DEST_LOCATION if dest is not None else TARGET_FLAG_ITEM, 20)  # targetMask (hasTargetMask=true)
        tail = bytearray()
        for idx in (0, 5, 6, 3, 4, 2, 1):
            if igb[idx]:
                tail.append(igb[idx] ^ 1)
        # researchDataCount == 0: the read_skip<uint32> loop consumes no bytes.
        if igb[7]:
            tail.append(igb[7] ^ 1)
        # no movement block (hasMovement=0).
        if dest is not None:
            # dest block (SpellHandler.cpp:307-324): x, y, z; zero transport guid adds no bytes.
            tail += struct.pack("<fff", float(dest[0]), float(dest[1]), float(dest[2]))
        # itemTargetGuid + targetGuid byte-seqs: all zero, WriteByteSeq emits nothing.
        tail += struct.pack("<B", sequence)  # hasCastCount=true
        body = struct.pack("<BB", int(slot), int(bag)) + bw.flush() + bytes(tail)
        self.send_packet(CMSG_USE_ITEM, body)
        if dest is not None:
            log("sent CMSG_USE_ITEM bag=%d slot=%d guid=%d dest=(%.2f,%.2f,%.2f) mask=0x%02X (%d bytes)"
                % (bag, slot, int(item_guid), dest[0], dest[1], dest[2], TARGET_FLAG_DEST_LOCATION, len(body)))
            self.emit("use_item_at", bag=bag, slot=slot, guid=int(item_guid), dest="%g,%g,%g" % tuple(dest))
        else:
            log("sent CMSG_USE_ITEM bag=%d slot=%d guid=%d (plain use, no target)"
                % (bag, slot, int(item_guid)))
            self.emit("use_item", bag=bag, slot=slot, guid=int(item_guid))

    # --- #470: gossip / faction / gameobject / attack / spellclick -----------
    def obj_guid(self, arg, kind="unit"):
        """Verb argument -> raw object guid. Accepts: 'npc' (guid cached by the `npcguid` harness
        verb), a raw guid (> 0xFFFFFFFF), or '<entry>:<spawnId>' which builds the static
        GameObject guid exactly as ObjectGuid(HighGuid::GameObject, entry, counter) does
        (ObjectGuid.h:165; GameObject::LoadFromDB keeps the DB spawn id as the counter on
        non-instance maps, GameObject.cpp:909-913)."""
        if arg is None:
            return 0
        a = str(arg)
        if a.lower() == "npc":
            return int(self.harness_guid.get("npc", 0))
        if a.lower() in ("go", "corpse"):   # #553: guids cached by `goguid` / `nearcorpse` (harness_guid keys)
            return int(self.harness_guid.get(a.lower(), 0))
        if ":" in a:
            entry, spawn = a.split(":", 1)
            return (int(spawn) | (int(entry) << 32) | (HIGHGUID_GAMEOBJECT << 52)) & 0xFFFFFFFFFFFFFFFF
        return int(a)

    def gossip_hello(self, guid):
        """CMSG_GOSSIP_HELLO (NPCHandler.cpp:447): bits [2,4,0,3,6,7,5,1], byteseq [4,7,1,0,5,3,6,2]."""
        guid = int(guid)
        gb = guid.to_bytes(8, "little")
        bw = BitWriter()
        for idx in (2, 4, 0, 3, 6, 7, 5, 1):
            bw.bit(gb[idx] != 0)
        body = bw.flush() + guid_byte_seq(guid, (4, 7, 1, 0, 5, 3, 6, 2))
        self.gossip = None
        self.npc_services.clear_vendor()
        self.send_packet(CMSG_GOSSIP_HELLO, body)
        log("sent CMSG_GOSSIP_HELLO guid=%d" % guid)
        self.emit("gossip_hello", guid=guid)

    def gossip_select(self, option, guid=None, menu_id=None, code=""):
        """CMSG_GOSSIP_SELECT_OPTION (MiscHandler.cpp:101-134): u32 gossipListId, u32 menuId, then
        bits [g3,g0,g1,g4,g7,g5,g6, boxTextLength(8), g2], byteseq [7,3,4,6,0,5], the coded-option
        string (only if the option IsCoded), byteseq [2,1]. gossipListId/menuId/guid default to the
        last SMSG_GOSSIP_MESSAGE this client saw; `option` is the listed option id (NOT its index)."""
        g = getattr(self, "gossip", None)
        if guid is None:
            guid = g["guid"] if g else 0
        if menu_id is None:
            menu_id = g["menu"] if g else 0
        guid = int(guid)
        gb = guid.to_bytes(8, "little")
        code_b = code.encode("utf-8") if code else b""
        bw = BitWriter()
        for idx in (3, 0, 1, 4, 7, 5, 6):
            bw.bit(gb[idx] != 0)
        bw.bits(len(code_b), 8)
        bw.bit(gb[2] != 0)
        body = (struct.pack("<II", int(option), int(menu_id)) + bw.flush()
                + guid_byte_seq(guid, (7, 3, 4, 6, 0, 5)) + code_b
                + guid_byte_seq(guid, (2, 1)))
        self.npc_services.clear_vendor()
        self.send_packet(CMSG_GOSSIP_SELECT_OPTION, body)
        log("sent CMSG_GOSSIP_SELECT_OPTION option=%d menu=%d guid=%d" % (int(option), int(menu_id), guid))
        self.emit("gossip_select", option=int(option), menu=int(menu_id), guid=guid)

    def _parse_gossip_message(self, body):
        menu = gossip.decode_menu(ByteReader(body))
        self.conversation.receive_menu(self, menu)
        guid, menu_id, text_id = menu["guid"], menu["menu"], menu["text"]
        options, quests = menu["options"], menu["quests"]
        log("SMSG_GOSSIP_MESSAGE guid=%d menu=%d text=%d options=%d quests=%d"
            % (guid, menu_id, text_id, len(options), len(quests)))
        for option in options:
            log("  gossip option id=%d icon=%d coded=%d text=%r"
                % (option["id"], option["icon"], option["coded"], option["text"]))
        for quest in quests:
            log("  gossip quest id=%d level=%d icon=%d title=%r"
                % (quest["id"], quest["level"], quest["icon"], quest["title"]))
        self.emit("gossip", guid=guid, menu=menu_id, options=len(options), quests=len(quests),
                  ids=",".join(str(option["id"]) for option in options))

    def select_faction(self, choice):
        """CMSG_SELECT_FACTION (MiscHandler.cpp:2709): a single u32; 0 = JOIN_THE_HORDE,
        1 = JOIN_THE_ALLIANCE. Only acts for race 24 (neutral pandaren)."""
        self.send_packet(CMSG_SELECT_FACTION, struct.pack("<I", int(choice)))
        log("sent CMSG_SELECT_FACTION choice=%d" % int(choice))
        self.emit("select_faction", choice=int(choice))

    def gameobject_use(self, guid, report=False):
        """CMSG_GAMEOBJ_USE (SpellHandler.cpp:596): bits [6,1,3,4,0,5,7,2], byteseq [0,1,6,2,3,4,5,7].
        report=True sends CMSG_GAMEOBJ_REPORT_USE (SpellHandler.cpp:633): bits [4,7,5,3,6,1,2,0],
        byteseq [7,1,6,5,0,3,2,4]."""
        guid = int(guid)
        gb = guid.to_bytes(8, "little")
        bw = BitWriter()
        if report:
            mo, bo, op = (4, 7, 5, 3, 6, 1, 2, 0), (7, 1, 6, 5, 0, 3, 2, 4), CMSG_GAMEOBJ_REPORT_USE
        else:
            mo, bo, op = (6, 1, 3, 4, 0, 5, 7, 2), (0, 1, 6, 2, 3, 4, 5, 7), CMSG_GAMEOBJ_USE
        for idx in mo:
            bw.bit(gb[idx] != 0)
        self.send_packet(op, bw.flush() + guid_byte_seq(guid, bo))
        log("sent %s guid=%d" % ("CMSG_GAMEOBJ_REPORT_USE" if report else "CMSG_GAMEOBJ_USE", guid))
        self.emit("gameobject_report_use" if report else "gameobject_use", guid=guid)

    def attack(self, guid):
        """CMSG_ATTACKSWING (CombatHandler.cpp:30): bits [6,5,7,0,3,1,4,2], byteseq [6,7,1,3,2,0,4,5]."""
        guid = int(guid)
        gb = guid.to_bytes(8, "little")
        bw = BitWriter()
        for idx in (6, 5, 7, 0, 3, 1, 4, 2):
            bw.bit(gb[idx] != 0)
        self.send_packet(CMSG_ATTACKSWING, bw.flush() + guid_byte_seq(guid, (6, 7, 1, 3, 2, 0, 4, 5)))
        self.last_attack_guid = guid      # the unit last swung at - a kill/hold step finishes it before a fresh one
        log("sent CMSG_ATTACKSWING guid=%d" % guid)
        self.emit("attack", guid=guid)

    def cancel_auto_repeat(self):
        """CMSG_CANCEL_AUTO_REPEAT_SPELL (SpellHandler.cpp HandleCancelAutoRepeatSpellOpcode): empty body."""
        self.send_packet(CMSG_CANCEL_AUTO_REPEAT_SPELL, b"")
        self.play.auto_repeat.requested(self.char_guid)
        log("sent CMSG_CANCEL_AUTO_REPEAT_SPELL")

    def attack_stop(self):
        """CMSG_ATTACKSTOP (CombatHandler.cpp:90): empty body."""
        self.send_packet(CMSG_ATTACKSTOP, b"")
        log("sent CMSG_ATTACKSTOP")
        self.emit("attack_stop")

    def spellclick(self, guid):
        """CMSG_SPELLCLICK (SpellHandler.cpp:1429): bits [7,4,0,3,6,5, unk(1), 1,2],
        byteseq [6,1,5,4,7,2,3,0]."""
        guid = int(guid)
        gb = guid.to_bytes(8, "little")
        bw = BitWriter()
        for idx in (7, 4, 0, 3, 6, 5):
            bw.bit(gb[idx] != 0)
        bw.bit(0)
        for idx in (1, 2):
            bw.bit(gb[idx] != 0)
        self.send_packet(CMSG_SPELLCLICK, bw.flush() + guid_byte_seq(guid, (6, 1, 5, 4, 7, 2, 3, 0)))
        log("sent CMSG_SPELLCLICK guid=%d" % guid)
        self.emit("spellclick", guid=guid)

    def invite_to_group(self, name):
        """CMSG_GROUP_INVITE by character name.

        Layout verified against src/server/game/Handlers/GroupHandler.cpp
        HandleGroupInviteOpcode: u32 crossRealm, u8 unk, u32 always0, then bits
        [guid7, realmLen(9), guid3, nameLen(9), guid2, guid5, guid4, guid0,
        guid1, guid6], then ByteSeq 7,6,0,4, realmName, ByteSeq 1,2,3,
        memberName, ByteSeq 5.

        crossRealmGuid is unused by the handler, so it is sent as all-zero:
        every mask bit is 0 and WriteByteSeq therefore emits no bytes at all,
        which leaves realmName (empty) immediately followed by memberName.
        """
        nb = name.encode("utf-8")
        body = struct.pack("<IBI", 0, 0, 0)
        bw = BitWriter()
        bw.bit(0)              # crossRealmGuid[7]
        bw.bits(0, 9)          # realmLen - no cross-realm name
        bw.bit(0)              # crossRealmGuid[3]
        bw.bits(len(nb), 9)    # nameLen
        for _ in range(6):     # crossRealmGuid[2], [5], [4], [0], [1], [6]
            bw.bit(0)
        body += bw.flush()
        body += nb             # realmName is empty, so memberName lands here
        self.send_packet(CMSG_GROUP_INVITE, body)
        log("sent CMSG_GROUP_INVITE -> %r (%d bytes)" % (name, len(body)))
        self.emit("invite", target=name)

    # --- S1a: near-teleport ack --------------------------------------------
    def teleport_ack(self, move_time=0, flags=0):
        """CMSG_MOVE_TELEPORT_ACK (Server/Packets/MovementPackets.cpp:279-299
        MoveTeleportAck::Read): int32 MoveTime, uint32 Flags, then bits
        [guid0,7,3,5,4,6,1,2], ByteSeq 4,1,6,7,0,2,5,3. Only MoverGUID is
        checked server-side (== the teleporting player); MoveTime/Flags are
        just logged, so 0/0 is fine."""
        guid = self.char_guid or 0
        body = struct.pack("<iI", move_time, flags)
        body += guid_mask_bits(guid, (0, 7, 3, 5, 4, 6, 1, 2))
        body += guid_byte_seq(guid, (4, 1, 6, 7, 0, 2, 5, 3))
        self.send_packet(CMSG_MOVE_TELEPORT_ACK, body)

    # --- S1a: chat send/parse -----------------------------------------------
    _CHAT_SEND_OPCODES = {
        "say": CMSG_MESSAGECHAT_SAY, "party": CMSG_MESSAGECHAT_PARTY,
        "me": CMSG_MESSAGECHAT_EMOTE, "yell": CMSG_MESSAGECHAT_YELL,
        "raid": CMSG_MESSAGECHAT_RAID, "whisper": CMSG_MESSAGECHAT_WHISPER,
        "guild": CMSG_MESSAGECHAT_GUILD,   # same layout as say (ChatHandler.cpp: textLen bits(8) + msg)
    }

    def send_chat(self, chat_type, message, target=None, language=None):
        """CMSG_MESSAGECHAT_* (ChatHandler.cpp). Custom emotes omit the
        language field. Otherwise u32 lang, then bits(8) textLen [+ bits(9) receiverLen for whisper],
        then the raw string(s) - msg first, then the whisper target name.
        LANG_UNIVERSAL is rejected for real messages, so default to the
        caller's racial language."""
        op = self._CHAT_SEND_OPCODES[chat_type]
        lang = language if language is not None else self.language
        msg_b = message.encode("utf-8")
        body = b"" if chat_type == "me" else struct.pack("<I", lang)
        bw = BitWriter()
        bw.bits(len(msg_b), 8)
        to_b = b""
        if chat_type == "whisper":
            to_b = (target or "").encode("utf-8")
            bw.bits(len(to_b), 9)
        body += bw.flush()
        body += msg_b
        body += to_b
        self.send_packet(op, body)
        log("sent chat %s%s: %r" % (chat_type, (" -> %s" % target) if target else "", message))
        self.emit("chat_sent", type=chat_type, msg=json.dumps(message))

    def send_channel_chat(self, channel, message, language=None):
        """CMSG_MESSAGECHAT_CHANNEL (ChatHandler.cpp, case CHAT_MSG_CHANNEL): u32 lang, bits(9) channelLen,
        bits(8) textLen, then the TEXT first, then the channel name (the handler's variables are named
        confusingly: textLength -> channel, receiverLength -> msg, msg read first)."""
        lang = language if language is not None else self.language
        msg_b = message.encode("utf-8")
        ch_b = channel.encode("utf-8")
        body = struct.pack("<I", lang)
        bw = BitWriter()
        bw.bits(len(ch_b), 9)
        bw.bits(len(msg_b), 8)
        body += bw.flush() + msg_b + ch_b
        self.send_packet(CMSG_MESSAGECHAT_CHANNEL, body)
        log("sent chat channel %s: %r" % (channel, message))
        self.emit("chat_sent", type="channel", msg=json.dumps(message))

    def join_channel(self, name, channel_id=0, password=""):
        """CMSG_JOIN_CHANNEL (ChannelHandler.cpp HandleJoinChannel): u32 channelId, bit unk, bits(7) nameLen,
        bits(7) passLen, bit unk, then password, then name. channel_id 0 = custom channel by name; a DBC id
        (e.g. the LookingForGroup constant channel) joins the zone/global channel and ignores the name
        except for the city/zone pattern checks."""
        nb = name.encode("utf-8")
        pb = password.encode("utf-8")
        body = struct.pack("<I", channel_id)
        bw = BitWriter()
        bw.bit(0)
        bw.bits(len(nb), 7)
        bw.bits(len(pb), 7)
        bw.bit(0)
        body += bw.flush() + pb + nb
        self.send_packet(CMSG_JOIN_CHANNEL, body)
        log("sent CMSG_JOIN_CHANNEL id=%d name=%r" % (channel_id, name))
        self.emit("join_channel", name=name, id=channel_id)

    # ChatMsg values (SharedDefines.h:3826-3876) - verified against this repo,
    # NOT assumed: SYSTEM=0 shifts every other type up by one versus a naive
    # guess starting SAY at 0.
    _CHAT_TYPE_NAMES = {
        0: "SYSTEM", 1: "SAY", 2: "PARTY", 3: "RAID", 4: "GUILD", 5: "OFFICER",
        6: "YELL", 7: "WHISPER", 8: "WHISPER_FOREIGN", 9: "WHISPER_INFORM",
        10: "EMOTE", 11: "TEXT_EMOTE", 17: "CHANNEL", 39: "RAID_LEADER", 40: "RAID_WARNING",
        49: "PARTY_LEADER",
    }

    def _parse_messagechat(self, body):
        """SMSG_MESSAGECHAT parse (Chat.cpp:351-571 BuildChatPacket). Bit-packed;
        the field order below is the exact write order, since ByteBuffer bits
        are read back in the order they were written."""
        try:
            r = ByteReader(body)
            no_sender_name = r.read_bit()
            r.read_bit()                       # hideInChatLog
            sender_name_len = r.read_bits(11) if not no_sender_name else 0
            r.read_bit()                       # fake bit
            no_channel_name = r.read_bit()
            r.read_bit()                       # unk
            r.read_bit()                       # sendFakeTime
            no_chat_tag = r.read_bit()
            r.read_bit()                       # !realmId1
            group_mask = [0] * 8
            for idx in (0, 1, 5, 4, 3, 2, 6, 7):
                group_mask[idx] = r.read_bit()
            chat_tag = r.read_bits(9) if not no_chat_tag else 0
            r.read_bit()                       # fake bit
            recv_mask = [0] * 8
            for idx in (7, 6, 1, 4, 0, 2, 3, 5):
                recv_mask[idx] = r.read_bit()
            r.read_bit()                       # fake bit
            no_language = r.read_bit()
            no_prefix = r.read_bit()
            sender_mask = [0] * 8
            for idx in (0, 3, 7, 2, 1, 5, 4, 6):
                sender_mask[idx] = r.read_bit()
            no_achievement = r.read_bit()
            no_message = r.read_bit()
            channel_name_len = r.read_bits(7) if not no_channel_name else 0
            message_len = r.read_bits(12) if not no_message else 0
            no_receiver_name = r.read_bit()
            prefix_len = r.read_bits(5) if not no_prefix else 0
            r.read_bit()                       # realmId2 (always 1)
            receiver_name_len = r.read_bits(11) if not no_receiver_name else 0
            r.read_bit()                       # fake bit
            guild_mask = [0] * 8
            for idx in (2, 5, 7, 4, 0, 1, 3, 6):
                guild_mask[idx] = r.read_bit()

            guild = [0] * 8
            for idx in (4, 5, 7, 3, 2, 6, 0, 1):
                guild[idx] = r.read_byte_seq(guild_mask[idx])
            channel_name = r.read_string(channel_name_len) if not no_channel_name else b""
            r.read_string(prefix_len) if not no_prefix else b""
            sender = [0] * 8
            for idx in (4, 7, 1, 5, 0, 6, 2, 3):
                sender[idx] = r.read_byte_seq(sender_mask[idx])
            chat_type = r.read_u8()
            achievement_id = r.read_u32() if not no_achievement else 0
            group = [0] * 8
            for idx in (1, 3, 4, 6, 0, 2, 5, 7):
                group[idx] = r.read_byte_seq(group_mask[idx])
            recv = [0] * 8
            for idx in (2, 5, 3, 6, 7, 4, 1, 0):
                recv[idx] = r.read_byte_seq(recv_mask[idx])
            language = r.read_u8() if not no_language else 0
            message = r.read_string(message_len).decode("utf-8", "replace") if not no_message else ""
            receiver_name = (r.read_string(receiver_name_len).decode("utf-8", "replace")
                              if not no_receiver_name else "")
            sender_name = (r.read_string(sender_name_len).decode("utf-8", "replace")
                            if not no_sender_name else "")

            return {
                "type": chat_type, "type_name": self._CHAT_TYPE_NAMES.get(chat_type, chat_type),
                "lang": language, "message": message,
                "sender_guid": int.from_bytes(bytes(sender), "little"),
                "receiver_guid": int.from_bytes(bytes(recv), "little"),
                "group_guid": int.from_bytes(bytes(group), "little"),
                "guild_guid": int.from_bytes(bytes(guild), "little"),
                "channel_name": channel_name.decode("utf-8", "replace") if channel_name else "",
                "sender_name": sender_name, "receiver_name": receiver_name,
                "achievement_id": achievement_id, "chat_tag": chat_tag,
            }
        except (IndexError, struct.error) as exc:
            log("SMSG_MESSAGECHAT parse failed: %s" % exc)
            return None

    # --- S1a: group verbs -----------------------------------------------
    def group_accept(self):
        """CMSG_GROUP_INVITE_RESPONSE, accept=1 (GroupHandler.cpp:298-304): u8
        skip, bits [unknown=0, accept]."""
        bw = BitWriter()
        bw.bit(0)
        bw.bit(1)
        self.send_packet(CMSG_GROUP_INVITE_RESPONSE, bytes([0]) + bw.flush())
        log("sent CMSG_GROUP_INVITE_RESPONSE accept")

    def group_decline(self):
        bw = BitWriter()
        bw.bit(0)
        bw.bit(0)
        self.send_packet(CMSG_GROUP_INVITE_RESPONSE, bytes([0]) + bw.flush())
        log("sent CMSG_GROUP_INVITE_RESPONSE decline")

    def group_disband(self):
        """CMSG_GROUP_DISBAND (GroupHandler.cpp:567-590): u8 unk. Used for both
        the `leave` and `disband` verbs - RemoveFromGroup() on a non-leader is
        a normal leave."""
        self.send_packet(CMSG_GROUP_DISBAND, bytes([0]))
        log("sent CMSG_GROUP_DISBAND")

    def set_dungeon_difficulty(self, mode, timeout=15.0):
        """Keep the script log and Boolean return alongside the structured result."""
        status = instance_difficulty.select_dungeon(self, mode, timeout)
        if mode is None:
            return status == "observed"
        ok = status in {"changed", "already_set"}
        log("DUNGEON-DIFFICULTY %s mode=%d (%s)" % ("OK" if ok else "FAIL", mode, status))
        return ok

    def group_uninvite(self, target_guid, reason=""):
        """CMSG_GROUP_UNINVITE_GUID (GroupHandler.cpp:375-401): u8 skip, bits
        [guid mask 6,4,3,2,0,1,7,5][reasonLen(8)], reason, ByteSeq 5,6,1,4,3,2,7,0."""
        reason_b = reason.encode("utf-8")
        if len(reason_b) > 255 or b"\x00" in reason_b:
            raise ValueError("group removal reason must fit in 255 UTF-8 bytes without NUL")
        body = bytes([0])
        body += guid_mask_bits(target_guid, (6, 4, 3, 2, 0, 1, 7, 5),
                                extra_bits=[(len(reason_b), 8)])
        body += reason_b
        body += guid_byte_seq(target_guid, (5, 6, 1, 4, 3, 2, 7, 0))
        self.send_packet(CMSG_GROUP_UNINVITE_GUID, body)
        log("sent CMSG_GROUP_UNINVITE_GUID -> %s" % target_guid)

    def group_member_stats(self, slot, guid):
        body = bytes([slot]) + packed_guid(guid, (7, 4, 0, 1, 3, 6, 2, 5), (3, 6, 5, 2, 1, 4, 0, 7))
        self.send_packet(CMSG_REQUEST_PARTY_MEMBER_STATS, body)

    def group_set_role(self, slot, role, target_guid=None):
        guid = packed_guid(self.char_guid if target_guid is None else target_guid,
                           (2, 0, 7, 4, 1, 3, 6, 5), (1, 5, 2, 6, 7, 0, 4, 3))
        self.send_packet(CMSG_GROUP_SET_ROLES, struct.pack("<BI", slot, role) + guid)

    def group_set_leader(self, target_guid):
        """CMSG_GROUP_SET_LEADER (GroupHandler.cpp:444-483): bits
        [1,7,0,2,5,3,4,6], ByteSeq 1,5,7,6,0,2,4,3. The handler starts with read_skip<uint8>
        (GroupHandler.cpp:451), so a leading 0 byte is required (without it the guid is
        misread and the leader never changes)."""
        body = bytes([0]) + guid_mask_bits(target_guid, (1, 7, 0, 2, 5, 3, 4, 6))
        body += guid_byte_seq(target_guid, (1, 5, 7, 6, 0, 2, 4, 3))
        self.send_packet(CMSG_GROUP_SET_LEADER, body)
        log("sent CMSG_GROUP_SET_LEADER -> %s" % target_guid)

    def group_loot_method(self, method, master_guid=0, threshold=2):
        """CMSG_LOOT_METHOD (GroupHandler.cpp:592-636): u8 groupIndex skip, u8
        method, u32 threshold, bits [7,1,2,0,4,5,6,3], ByteSeq 7,1,3,4,6,5,0,2."""
        body = struct.pack("<BBI", 0, method, threshold)
        body += guid_mask_bits(master_guid, (7, 1, 2, 0, 4, 5, 6, 3))
        body += guid_byte_seq(master_guid, (7, 1, 3, 4, 6, 5, 0, 2))
        self.send_packet(CMSG_LOOT_METHOD, body)
        log("sent CMSG_LOOT_METHOD method=%d master=%s threshold=%d" %
            (method, master_guid, threshold))

    def group_raid_convert(self, to_raid=True):
        """CMSG_GROUP_RAID_CONVERT (GroupHandler.cpp:821-849): a single bit."""
        bw = BitWriter()
        bw.bit(1 if to_raid else 0)
        self.send_packet(CMSG_GROUP_RAID_CONVERT, bw.flush())
        log("sent CMSG_GROUP_RAID_CONVERT to_raid=%s" % to_raid)

    def group_raid_icon(self, symbol, target_guid=0, slot=0):
        """MSG_RAID_TARGET_UPDATE (GroupHandler.cpp:775-819): u8 partyIndex, u8
        symbol (0xFF requests the current icon list; otherwise a guid follows),
        bits [3,2,1,5,0,6,7,4], ByteSeq 2,3,0,7,5,1,6,4."""
        body = struct.pack("<BB", slot, symbol)
        if symbol != 0xFF:
            body += guid_mask_bits(target_guid, (3, 2, 1, 5, 0, 6, 7, 4))
            body += guid_byte_seq(target_guid, (2, 3, 0, 7, 5, 1, 6, 4))
        self.send_packet(CMSG_RAID_TARGET_UPDATE, body)
        log("sent MSG_RAID_TARGET_UPDATE symbol=%s target=%s" % (symbol, target_guid))

    def ready_check(self):
        """CMSG_RAID_READY_CHECK (GroupHandler.cpp:998-1069): u8 partyIndex."""
        self.send_packet(CMSG_RAID_READY_CHECK, bytes([0]))
        log("sent CMSG_RAID_READY_CHECK")

    def ready_check_confirm(self, accepted):
        """CMSG_RAID_READY_CHECK_CONFIRM (GroupHandler.cpp:1071-1104): u8 skip,
        bits [guid2,1,0,3,6,status,7,4,5] (status is interleaved with the guid
        mask, not appended after it), ByteSeq 1,0,3,2,4,5,7,6. The guid is
        unused server-side, so this sends our own."""
        guid = self.char_guid or 0
        b = guid.to_bytes(8, "little")
        bw = BitWriter()
        for idx in (2, 1, 0, 3, 6):
            bw.bit(b[idx] != 0)
        bw.bit(1 if accepted else 0)
        for idx in (7, 4, 5):
            bw.bit(b[idx] != 0)
        body = bytes([0]) + bw.flush() + guid_byte_seq(guid, (1, 0, 3, 2, 4, 5, 7, 6))
        self.send_packet(CMSG_RAID_READY_CHECK_CONFIRM, body)
        log("sent CMSG_RAID_READY_CHECK_CONFIRM accepted=%s" % accepted)

    # --- S1a: character creation --------------------------------------------
    def char_create(self, name, race, klass, gender=0, skin=0, face=0,
                     hair_style=0, hair_color=0, facial_hair=0, outfit=0):
        """CMSG_CHAR_CREATE (CharacterHandler.cpp:365-378): u8 outfitId,
        hairStyle, class, skin, face, race, facialHair, gender, hairColor,
        bits [nameLen(6), unk(1)], name."""
        if self.char_guid is not None:
            raise ValueError("character creation requires the character selection screen")
        name_b = name.encode("utf-8")
        body = struct.pack("<BBBBBBBBB", outfit, hair_style, klass, skin, face,
                            race, facial_hair, gender, hair_color)
        bw = BitWriter()
        bw.bits(len(name_b), 6)
        bw.bit(0)
        body += bw.flush() + name_b
        self.send_packet(characters.CMSG_CHAR_CREATE, body)
        log("sent CMSG_CHAR_CREATE name=%r race=%d class=%d" % (name, race, klass))

    def ping(self):
        self.send_packet(CMSG_PING, struct.pack("<II", int(time.time() * 1000) & 0xFFFFFFFF, 0))

    # --- S1b (issue #172): movement -----------------------------------------
    def _move_ts(self):
        return int((time.time() - self.login_time) * 1000) & 0xFFFFFFFF

    def _mguid(self):
        """Guid stamped into the movement packets of move_stop/face/goto/walk: the character, or - after the
        `mover <npc|rawguid>` verb - the vehicle it is driving (HandleMovementOpcode drops a packet whose guid
        is not _player->m_mover, MovementHandler.cpp:355; a seated driver's m_mover is the vehicle)."""
        return self.move_guid or self.char_guid

    def _transport_tuple(self):
        """Local-offset transport block for the current on_transport state, or
        None (issue #191). move_stop/face/goto/walk all call this so a
        script's ordinary movement verbs keep sending transport data once
        board_transport() has been used, exactly as a real client would (see
        board_transport's docstring).

        S9 owner requirement (#206, "walk-on platforms"): if transport_local is set
        (board_natural() below), it is used directly instead of the anchor/self.pos
        subtraction - the local offset is constant while standing still on a deck, so there is
        nothing to derive from self.pos (which is what made board_transport()'s anchor wrong in
        the first place - see its docstring)."""
        if not self.on_transport or not self.transport_guid:
            return None
        if self.transport_local is not None:
            lx, ly, lz, lo = self.transport_local
            return (self.transport_guid, lx, ly, lz, lo, 0, self.transport_seat)
        ax, ay, az, ao = self.transport_anchor
        x, y, z = self.pos
        return (self.transport_guid, x - ax, y - ay, z - az, ao, 0, self.transport_seat)

    def board_natural(self, transport_guid, lx, ly, lz, seat=-1):
        """S9 owner requirement (#206): the "natural" walk-on acceptance path. The harness never
        touches this character - board_natural() is called only after this client has already
        walked here (move_walk/move_goto, real movement packets) to the transport's CURRENT
        world position for local offset (lx,ly,lz), while genuinely docked. That world position
        comes from watching a SEPARATE scout character's `.botscenario <scout> transport ...`
        `[TRANSPORT] placed` line (BotScenario.cpp, unmodified - it already reports the live
        world x,y,z for a known local offset the moment the module itself confirms the transport
        is docked with a safe margin) - never from calling `board`/`teleport` on the master or
        the bot(s) under test.

        Sends one MSG_MOVE_STOP with hasTransportData so the server's MovementHandler attaches
        this character as a real transport passenger (Transport::AddPassenger) - the same
        server-side effect a real client's own collision detection would trigger by starting to
        send ONTRANSPORT movement on its own. No further packets are needed while stationary on
        the deck (a real client only heartbeats while actually moving); ordinary move_stop/
        move_walk/move_goto keep including transport data via _transport_tuple() above for as
        long as on_transport stays True.
        """
        self.transport_guid = int(transport_guid)
        self.transport_seat = seat
        self.transport_local = (float(lx), float(ly), float(lz), 0.0)
        self.on_transport = True
        x, y, z = self.pos
        body = build_movement_body(MSE_STOP, self.char_guid, x, y, z, self.orientation,
                                    movement_flags=self.play.extra_move_flags & swimming.SWIMMING,
                                    transport=(self.transport_guid, float(lx), float(ly), float(lz), 0.0, 0, seat))
        self.send_packet(MSG_MOVE_STOP, body)
        log("sent MSG_MOVE_STOP with transport data (natural board, guid %d local=(%.2f,%.2f,%.2f))"
            % (self.transport_guid, lx, ly, lz))
        self.emit("board_natural", transport=self.transport_guid)

    def leave_transport_natural(self):
        """S9 owner requirement (#206): disembark the natural way - clear on_transport and send
        one plain (non-transport) MSG_MOVE_STOP from the current position. The caller is
        responsible for having already walked off the deck (move_walk/move_goto) to solid ground
        before calling this; this method itself does not move anything."""
        self.on_transport = False
        self.transport_guid = None
        self.transport_local = None
        x, y, z = self.pos
        body = build_movement_body(MSE_STOP, self.char_guid, x, y, z, self.orientation,
                                    movement_flags=self.play.extra_move_flags & swimming.SWIMMING)
        self.send_packet(MSG_MOVE_STOP, body)
        log("sent MSG_MOVE_STOP without transport data (natural leave)")
        self.emit("leave_transport_natural")

    def board_transport(self, transport_guid, seat=-1):
        """Start sending transport-relative movement after the harness's
        `board <entry>` SOAP verb has already placed us on `transport_guid`
        server-side (BotScenario.cpp's `board` case: TeleportTo(transport's
        own position) + SetTransport + AddPassenger). That SOAP call does NOT
        make the *client* send hasTransportData, so the very next plain
        movement packet would hit MovementHandler.cpp's `else if (plrMover &&
        plrMover->GetTransport())` branch and knock us right back off - this
        was issue #191's T7 failure mode. Since `board` teleports us to the
        transport's own x,y,z,o, our current self.pos/self.orientation ARE the
        transport anchor at local offset (0,0,0,0); later movement calls
        derive their local offset from the delta off that anchor (see
        _transport_tuple). This is an approximation: it assumes the
        transport's own orientation stays close to constant for the rest of
        the test (true for a short docked-boat scenario, not for mid-voyage
        rotation - see the issue #191 report).

        S9 (#206) T7 correction: the assumption above is false. SMSG_MOVE_TELEPORT's
        handler (this file, near "SMSG_MOVE_TELEPORT -> sent CMSG_MOVE_TELEPORT_ACK")
        never parses the packet body, so self.pos/self.orientation still hold the
        PRE-teleport values at this point - the just-issued `board` SOAP call teleports
        the character server-side, but nothing has updated the client's local tracking
        yet. Sending a MSG_MOVE_STOP built from that stale world position (even with
        the correct transport guid/local-offset bits) let this fork's movement handler
        relocate the character back to the stale spot while still flagged as a
        passenger - the exact failure this test observed twice live (master ended up
        back near its pre-board teleport point instead of on the transport). Since BotScenario.cpp's `board` case
        (TeleportTo + SetTransport + AddPassenger, all server-authoritative) already
        places and attaches the character correctly, and the transport's own per-tick
        UpdatePassengerPositions carries every passenger regardless of client packets
        (no bot/AI motion generator is fighting it for a real player sitting idle), the
        safe fix is to send NOTHING here and just track the passenger state locally for
        any later move_* call. A correct transport-relative anchor would need the
        transport's live world position, which this client cannot learn without parsing
        SMSG_UPDATE_OBJECT (not implemented - see the transport-stage-design.md note on
        approximate offsets); do not re-enable this send without that.
        """
        self.transport_guid = int(transport_guid)
        self.transport_seat = seat
        x, y, z = self.pos
        self.transport_anchor = (x, y, z, self.orientation)
        self.on_transport = True
        log("board_transport: NOT sending a client movement packet (stale self.pos "
            "would corrupt the server-authoritative `board` placement - see docstring); "
            "relying on the transport's own per-tick passenger relocation instead")
        self.emit("board", transport=self.transport_guid)

    def flight_packet(self, opcode, fields, *, flags, count=None, speed=None,
                      mover=None, position=None, orientation=None):
        guid = self.char_guid if mover is None else mover
        pos = self.pos if position is None else position
        heading = self.orientation if orientation is None else orientation
        body = build_movement_body(fields, guid, *pos, heading, movement_flags=flags,
                                   timestamp_ms=self._move_ts(), transport=self._transport_tuple(),
                                   count=count, extra_float=speed)
        self.send_packet(opcode, body)

    def flight_heartbeat(self, position, flags):
        self.pos = position
        self.flight_packet(MSG_MOVE_HEARTBEAT, MSE_HEARTBEAT, flags=self.play.flight.flags | flags)

    def _movement_mode_flags(self):
        if self.move_guid is not None:
            return self.play.vehicle_flight.flags(self)
        return self.play.flight.flags | self.play.movement_effects.flags

    def move_forward(self, position, orientation, *, start=False, pitch=None):
        self.move_direction("forward", position, orientation, start=start, pitch=pitch)

    def move_direction(self, direction, position, orientation, *, start=False, pitch=None):
        if direction == "forward":
            opcode, fields, flag = MSG_MOVE_START_FORWARD, MSE_START_FORWARD, MOVEMENTFLAG_FORWARD
        else:
            opcode, fields, flag = step_packets.STARTS[direction]
        if start:
            self.play.posture.stand_for_movement(self)
            if self.play.extra_move_flags & movement_speed.WALKING:
                movement_speed.set_walk_mode(self, build_movement_body, True)
        self.pos, self.orientation = position, orientation
        if not start:
            opcode, fields = MSG_MOVE_HEARTBEAT, MSE_HEARTBEAT
        self.send_packet(opcode, build_movement_body(
            fields, self._mguid(), *position, orientation,
            movement_flags=flag | self.play.extra_move_flags | self._movement_mode_flags(),
            timestamp_ms=self._move_ts(), transport=self._transport_tuple(), pitch=pitch))

    def move_fall(self, position, orientation, elapsed_ms, speed, *,
                  landed=False, jump=False, slow=False, vertical_speed=0.0, forced_direction=None):
        self.pos, self.orientation = position, orientation
        if jump:
            opcode, fields = MSG_MOVE_JUMP, MSE_JUMP
        elif landed:
            opcode, fields = flying_mount.FALL_LAND, flying_mount.packets.FALL_LAND_FIELDS
        else:
            opcode, fields = MSG_MOVE_HEARTBEAT, MSE_HEARTBEAT
        flags = MOVEMENTFLAG_FORWARD if speed and forced_direction is None else 0
        flags |= self.play.extra_move_flags & death_recovery.WATER_WALKING
        if self.move_guid is None:
            flags |= self.play.movement_effects.flags
        if not landed:
            flags |= 0x800  # MOVEMENTFLAG_FALLING
            if slow:
                flags |= 0x08000000  # MOVEMENTFLAG_FALLING_SLOW
        direction = forced_direction or (math.sin(orientation), math.cos(orientation))
        fall = (elapsed_ms, vertical_speed, *direction, speed)
        self.send_packet(opcode, build_movement_body(
            fields, self._mguid(), *position, orientation, movement_flags=flags,
            timestamp_ms=self._move_ts(), transport=self._transport_tuple(), fall=fall,
        ))
        self._observe_walk_area_triggers()

    def move_stop(self, *, strafe=False):
        x, y, z = self.pos
        persistent = swimming.SWIMMING | death_recovery.WATER_WALKING | movement_speed.WALKING
        flags = self._movement_mode_flags() | (self.play.extra_move_flags & persistent)
        opcode, fields = MSG_MOVE_STOP, MSE_STOP
        if strafe:
            opcode, fields = step_packets.STOP_STRAFE, step_packets.STOP_STRAFE_FIELDS
        body = build_movement_body(fields, self._mguid(), x, y, z, self.orientation,
                                   movement_flags=flags, timestamp_ms=self._move_ts(),
                                   transport=self._transport_tuple())
        self.send_packet(opcode, body)
        if flags & movement_speed.WALKING:
            movement_speed.set_walk_mode(self, build_movement_body, False)

    def move_face(self, orientation):
        """MSG_MOVE_SET_FACING: turn in place, no position change."""
        self.orientation = orientation % (2 * math.pi)
        x, y, z = self.pos
        body = build_movement_body(MSE_SET_FACING, self._mguid(), x, y, z, self.orientation,
                                    movement_flags=self._movement_mode_flags(), timestamp_ms=self._move_ts(),
                                    transport=self._transport_tuple())
        self.send_packet(MSG_MOVE_SET_FACING, body)
        log("sent MSG_MOVE_SET_FACING o=%.2f" % self.orientation)

    def move_goto(self, x, y, z):
        """Single-shot position set (no GM teleport involved): `.go xyz` is
        Console::No on both cores so SOAP cannot issue it, and the spec notes
        anticheat here is report-only, so a lone Stop packet at the target
        position is how a script places the player without walking there."""
        self.pos = (x, y, z)
        body = build_movement_body(MSE_STOP, self._mguid(), x, y, z, self.orientation,
                                    timestamp_ms=self._move_ts(), transport=self._transport_tuple())
        self.send_packet(MSG_MOVE_STOP, body)
        log("goto (x=%.1f, y=%.1f, z=%.1f)" % (x, y, z))
        self.emit("pos", x="%.1f" % x, y="%.1f" % y, z="%.1f" % z)
        self._check_area_triggers()

    def move_walk(self, waypoints, speed=7.0, heartbeat_ms=500):
        """Walk a straight-line path through `waypoints` (list of (x,y,z)) at
        `speed` yd/s, sending a real MSG_MOVE_HEARTBEAT every `heartbeat_ms` on
        the time-sync clock (matches the spec's 500 ms / <=7 y/s cadence).
        StartForward is sent once at the beginning, Stop once at the end.
        Keeps sending transport data (via _transport_tuple) while
        on_transport is set, so a script can walk around the deck after
        board_transport() (issue #191)."""
        if self.pos is None or not waypoints:
            return
        map_id = self.map_id
        cx, cy, cz = self.pos
        tx, ty, tz = waypoints[0]
        o = math.atan2(ty - cy, tx - cx) % (2 * math.pi)
        self.orientation = o
        self.play.posture.stand_for_movement(self)
        body = build_movement_body(MSE_START_FORWARD, self._mguid(), cx, cy, cz, o,
                                    movement_flags=MOVEMENTFLAG_FORWARD,
                                    timestamp_ms=self._move_ts(), transport=self._transport_tuple())
        self.send_packet(MSG_MOVE_START_FORWARD, body)
        dt = heartbeat_ms / 1000.0
        step = max(speed * dt, 0.01)
        for tx, ty, tz in waypoints:
            for _ in range(20000):    # safety cap: ~ a full heartbeat-run per waypoint
                dx, dy = tx - cx, ty - cy
                dist = math.hypot(dx, dy)
                if dist <= step:
                    cx, cy, cz = tx, ty, tz
                    break
                o = math.atan2(dy, dx) % (2 * math.pi)
                self.orientation = o
                cx += dx / dist * step
                cy += dy / dist * step
                cz = tz
                self.pos = (cx, cy, cz)
                body = build_movement_body(MSE_HEARTBEAT, self._mguid(), cx, cy, cz, o,
                                            movement_flags=MOVEMENTFLAG_FORWARD,
                                            timestamp_ms=self._move_ts(), transport=self._transport_tuple())
                self.send_packet(MSG_MOVE_HEARTBEAT, body)
                self.emit("pos", x="%.1f" % cx, y="%.1f" % cy, z="%.1f" % cz)
                self._observe_walk_area_triggers()
                teleports = self.pump(dt, stop_on=(SMSG_MOVE_TELEPORT, SMSG_NEW_WORLD))
                if teleports or self.map_id != map_id:
                    return
            self.pos = (cx, cy, cz)
        body = build_movement_body(MSE_STOP, self._mguid(), cx, cy, cz, self.orientation,
                                    timestamp_ms=self._move_ts(), transport=self._transport_tuple())
        self.send_packet(MSG_MOVE_STOP, body)
        self.emit("pos", x="%.1f" % cx, y="%.1f" % cy, z="%.1f" % cz)
        log("walk complete at (%.1f, %.1f, %.1f)" % (cx, cy, cz))
        self._observe_walk_area_triggers()

    def _observe_walk_area_triggers(self, *, defer_enter=None, ghost_entrance=None):
        if self.pos is None or self.map_id is None or self.move_guid not in (None, self.char_guid):
            return
        if self.on_transport or self.play.on_taxi():
            return
        if ghost_entrance is not None:
            if not self.play.is_ghost():
                return
        elif self.play.is_dead():
            return
        if self._walk_trigger_tracker is None:
            try:
                triggers = self.client_catalog.area_triggers()
            except (OSError, ValueError, struct.error) as exc:
                log("AreaTrigger.dbc unavailable: %s" % exc)
                triggers = [
                    AreaTrigger(trigger_id, info["map"], info["pos"], 0, info["radius"], (0, 0, 0), 0)
                    for trigger_id, info in KNOWN_AREATRIGGERS.items()
                ]
            self._walk_trigger_tracker = AreaTriggerTracker(triggers)
        events = self._walk_trigger_tracker.observe(self.map_id, self.pos, defer_enter=defer_enter, only=ghost_entrance)
        for trigger_id, entered in events:
            self.areatrigger(trigger_id, entered=entered)
        return bool(events)

    # --- S2 (issue #191): area triggers --------------------------------------
    def _check_area_triggers(self):
        """Auto-fire CMSG_AREATRIGGER the way a real client does when
        walk/goto ends inside a known trigger box (KNOWN_AREATRIGGERS). Tracks
        enter/leave edges per trigger id so a script sitting still doesn't
        resend `entered` every call. See areatrigger() for the packet and
        MiscHandler.cpp:1133-1220 (HandleAreaTriggerOpcode) /
        Player::IsInAreaTrigger for the server's own geometry check (sphere/
        box/cylinder by AreaTrigger.dbc ShapeType) that this approximates."""
        if self.pos is None or self.map_id is None:
            return
        x, y, z = self.pos
        for tid, info in KNOWN_AREATRIGGERS.items():
            if info["map"] != self.map_id:
                continue
            tx, ty, tz = info["pos"]
            dist = math.sqrt((x - tx) ** 2 + (y - ty) ** 2 + (z - tz) ** 2)
            inside = dist <= info["radius"]
            was_inside = tid in self._at_inside
            if inside and not was_inside:
                self._at_inside.add(tid)
                log("walk/goto ended inside area trigger %d (%s), dist=%.1f" % (tid, info.get("name", ""), dist))
                self.areatrigger(tid, entered=1)
            elif not inside and was_inside:
                self._at_inside.discard(tid)
                self.areatrigger(tid, entered=0)

    def areatrigger(self, trigger_id, entered=1, from_client=1):
        """CMSG_AREATRIGGER (MiscHandler.cpp:1133-1141): plain uint32
        areaTriggerId, THEN two bits (fromClient, entered) - the u32 read
        resets the bit cursor, so the two ReadBit() calls start a fresh byte
        (ByteBuffer.h:198-208's self-refilling read, same convention already
        used throughout this file's movement/duel/use-item packets)."""
        bw = BitWriter()
        bw.bit(1 if from_client else 0)
        bw.bit(1 if entered else 0)
        body = struct.pack("<I", int(trigger_id)) + bw.flush()
        self.send_packet(CMSG_AREATRIGGER, body)
        log("sent CMSG_AREATRIGGER id=%d entered=%d" % (int(trigger_id), int(entered)))
        self.emit("areatrigger", id=trigger_id, entered=int(entered))

    # --- S1b: mount / taxi ---------------------------------------------------
    def cast(self, spell_id, target_guid=None, dest=None, elevation=None, speed=None, item_guid=None, *,
             sequence=1, trade_item=False, research=(), glyph_index=None):
        """CMSG_CAST_SPELL with a real TARGET, for the player-facing "use this spell on that
        NPC" mechanic (issue #207: the Hot Rod's 61178 Grab Passenger on Ace/Izzy/Gobber).

        A self-cast leaves hasTargetMask=false and writes an all-zero targetGuid mask,
        so the server falls back to the implicit self target. A targeted cast needs (SpellHandler.cpp
        HandleCastSpellOpcode, 685-1033, read order verified against this build's source):

          bits, in read order:
            hasTargetString(730) .. hasCastFlags(748)
            targetGuid mask, 8 bits, order [5,4,2,7,1,6,3,0]   (SpellHandler.cpp:750-757)
            (destTransportGuid mask 759-768 - skipped: hasDestLocation=false)
            itemTargetGuid mask, 8 bits, all zero      (SpellHandler.cpp:822-829)
            hasTargetMask ? 20-bit targetMask : 0     (SpellHandler.cpp:843-844)
            hasCastFlags ? 5-bit castFlags : 0        (SpellHandler.cpp:846-847)
          then the byte seqs, in read order:
            itemTargetGuid[4,2,1,5,7,3,6,0]  (939-946) - all zero here, so nothing is emitted
            targetGuid[3,4,7,6,2,0,1,5]      (973-980)
            castCount(u8) then spellId(u32)  (1019-1020)

        target_guid is the full HighGuid-typed value as returned by the `npcguid` harness verb's
        SOAP reply ("guid=<N>"), passed straight through exactly like taxi() and quest_accept()
        below do. Omitting it casts at the implicit target.

        #513 `cast-at`: dest=(x,y,z) adds a ground target (TARGET_FLAG_DEST_LOCATION 0x40,
        hasDestLocation=1). Extra layout per HandleCastSpellOpcode:
          bits: hasDestLocation=1 (734); destTransportGuid mask 8 bits, order [1,3,5,0,2,6,7,4]
                (759-768) written all-zero (world coords, no transport; SpellCastTargets ctor
                Spell.cpp:142-146 then uses destPos as a world position)
          bytes: after itemTargetGuid seq (939-946) and BEFORE targetGuid seq (973-980):
                x,y,z floats in the order [destT2] x [destT4,1,0,3] y [destT7] z [destT5,6]
                (950-962) - transport guid bytes all zero so only x, y, z are emitted.
          optional: missileSpeed float (1007, hasMissileSpeed bit inverted) then elevation float
                (1010, hasElevation bit inverted) follow the target string, before castCount.
        Vehicle seats: the server picks the vehicle as caster when it HasSpell(spellId)
        (SpellHandler.cpp:1049-1060); nothing extra is sent.
        """
        bw = BitWriter()
        bw.bit(0)   # fake bit
        bw.bit(1)   # hasTargetString=false (inverted)
        bw.bit(0)   # fake bit
        bw.bit(0)   # hasCastCount=true (inverted)
        bw.bit(0)   # hasSrcLocation=false (direct)
        bw.bit(1 if dest is not None else 0)  # hasDestLocation (direct)
        bw.bit(0)   # hasSpellId=true (inverted)
        bw.bits(len(research), 2)  # type, amount and ID for each research material
        # item_guid: an item target (TARGET_FLAG_ITEM), e.g. a runeforge rune engraved on the equipped weapon.
        # itemTargetGuid mask bits [1,0,7,4,6,5,3,2] (SpellHandler.cpp:822-829), byte seq [4,2,1,5,7,3,6,0] (939-946).
        if trade_item:
            if item_guid is not None or target_guid is not None or dest is not None:
                raise ValueError("the trade slot must be the only cast target")
            item_guid = trade.NONTRADED_SLOT
        item_flag = TARGET_FLAG_TRADE_ITEM if trade_item else TARGET_FLAG_ITEM
        ib = int(item_guid).to_bytes(8, "little") if item_guid else bytes(8)
        # EffectRemoveTalent takes a talent ID in the same field as a glyph
        # slot, but its spell has no explicit glyph target.
        glyph_target = glyph_index is not None and spell_id not in talents.UNLEARN_SPELLS
        if glyph_index is not None:
            if target_guid is not None or dest is not None or item_guid is not None or research:
                raise ValueError("a glyph slot or talent must be the only cast target")
            if glyph_target and not 0 <= glyph_index < talents.GLYPH_SLOTS:
                raise ValueError("invalid glyph slot")
            if not glyph_target and not 0 < glyph_index <= 0xFFFF:
                raise ValueError("invalid talent ID")
        has_mask = target_guid is not None or dest is not None or bool(item_guid) or glyph_target
        bw.bit(0 if has_mask else 1)  # hasTargetMask (inverted)
        bw.bit(0 if speed is not None else 1)  # hasMissileSpeed (inverted)
        for material, _, _ in research:
            bw.bits(material, 2)
        bw.bit(glyph_index is None)  # hasGlyphIndex (inverted)
        bw.bit(0)   # hasMovement=false (direct)
        bw.bit(0 if elevation is not None else 1)  # hasElevation (inverted)
        bw.bit(not research)   # hasCastFlags (inverted)
        guid = int(target_guid) if target_guid is not None else 0
        gb = guid.to_bytes(8, "little")
        for idx in (5, 4, 2, 7, 1, 6, 3, 0):
            bw.bit(gb[idx] != 0)          # targetGuid mask
        if dest is not None:
            for _ in range(8):
                bw.bit(0)                 # destTransportGuid mask: all-zero (world coords)
        for idx in (1, 0, 7, 4, 6, 5, 3, 2):
            bw.bit(ib[idx] != 0)          # itemTargetGuid mask (all-zero without an item target)
        if has_mask:
            # a GameObject guid (HighGuid::GameObject 0xF11 in the top 12 bits) must carry TARGET_FLAG_GAMEOBJECT:
            # SpellCastTargets::Update resolves the object by mask, and the quest-chest lock cast
            # (OPEN_LOCK, GetGOTarget, SpellHandler.cpp:1078) needs the GO target, not a unit one.
            if guid >> 48 == 0xF101:  # HighGuid::Corpse
                tflag = TARGET_FLAG_CORPSE_ALLY
            else:
                tflag = TARGET_FLAG_GAMEOBJECT if (guid >> 52) == 0xF11 else TARGET_FLAG_UNIT
            mask = ((tflag if target_guid is not None else 0)
                    | (TARGET_FLAG_DEST_LOCATION if dest is not None else 0)
                    | (item_flag if item_guid else 0)
                    | (TARGET_FLAG_GLYPH_SLOT if glyph_target else 0))
            bw.bits(mask, 20)             # hasTargetMask=true
        if research:
            bw.bits(0x8, 5)  # Archaeology cast flag.
        tail = bytearray()
        for _, amount, material_id in research:
            tail.extend(struct.pack("<II", amount, material_id))
        for idx in (4, 2, 1, 5, 7, 3, 6, 0):
            if ib[idx]:
                tail.append(ib[idx] ^ 1)  # itemTargetGuid byte-seq (nothing without an item target)
        if dest is not None:
            tail += struct.pack("<fff", float(dest[0]), float(dest[1]), float(dest[2]))
        if target_guid is not None:
            for idx in (3, 4, 7, 6, 2, 0, 1, 5):
                if gb[idx]:
                    tail.append(gb[idx] ^ 1)
        if speed is not None:
            tail += struct.pack("<f", float(speed))
        if elevation is not None:
            tail += struct.pack("<f", float(elevation))
        body = bw.flush() + bytes(tail) + struct.pack("<BI", sequence, int(spell_id))
        if glyph_index is not None:
            body += struct.pack("<I", glyph_index)
        self.send_packet(CMSG_CAST_SPELL, body)
        if dest is not None:
            log("sent CMSG_CAST_SPELL spell=%d dest=(%.2f,%.2f,%.2f) target=%s elev=%s speed=%s (%d bytes)"
                % (spell_id, dest[0], dest[1], dest[2], target_guid, elevation, speed, len(body)))
            self.emit("cast", spell=spell_id, dest="%g,%g,%g" % tuple(dest))
        elif trade_item:
            log("sent CMSG_CAST_SPELL spell=%d trade_slot=%d (%d bytes)" % (spell_id, trade.NONTRADED_SLOT, len(body)))
            self.emit("cast", spell=spell_id, trade_slot=trade.NONTRADED_SLOT)
        elif item_guid:
            log("sent CMSG_CAST_SPELL spell=%d item=%d (%d bytes)" % (spell_id, int(item_guid), len(body)))
            self.emit("cast", spell=spell_id, item=int(item_guid))
        elif target_guid is not None:
            log("sent CMSG_CAST_SPELL spell=%d target=%d (%d bytes)"
                % (spell_id, guid, len(body)))
            self.emit("cast", spell=spell_id, target=guid)
        else:
            log("sent CMSG_CAST_SPELL (self-cast) spell=%d (%d bytes)" % (spell_id, len(body)))
            self.emit("cast", spell=spell_id)

    def taxi(self, src_node, dst_node, npc_guid=None):
        """CMSG_ACTIVATE_TAXI (TaxiHandler.cpp:429-466): u32 dst, u32 src (dst
        and src are REVERSED on the wire vs. their natural order), then the
        flightmaster npc's guid. The npc guid must come from the harness
        `npcguid` verb - it can't be derived client-side."""
        guid = npc_guid if npc_guid is not None else self.harness_guid.get("npc")
        if guid is None:
            log("taxi: no npc guid cached - run `npcguid <entry>` first")
            return
        guid = int(guid)
        body = struct.pack("<II", int(dst_node), int(src_node))
        body += guid_mask_bits(guid, (4, 0, 1, 2, 5, 6, 7, 3))
        body += guid_byte_seq(guid, (1, 0, 6, 5, 2, 4, 3, 7))
        self.send_packet(CMSG_ACTIVATE_TAXI, body)
        log("sent CMSG_ACTIVATE_TAXI %s -> %s (npc guid %d)" % (src_node, dst_node, guid))
        self.emit("taxi", src=src_node, dst=dst_node)

    def taxi_express(self, route, npc_guid):
        self.send_packet(flight_routes.ACTIVATE_EXPRESS, flight_routes.encode_express(BitWriter, npc_guid, route))
        self.emit("taxi", src=route[0], dst=route[-1])

    # --- S1b: quests -----------------------------------------------------
    def quest_accept(self, quest_id, npc_guid=None):
        """CMSG_QUESTGIVER_ACCEPT_QUEST (QuestHandler.cpp:149-172): u32
        questId, bits [guid6,guid0,startCheat,guid2,guid7,guid5,guid4,guid3,
        guid1], byteseq [5,4,0,1,6,2,3,7]."""
        guid = int(npc_guid if npc_guid is not None else self.harness_guid.get("npc", 0))
        g = guid.to_bytes(8, "little")
        bw = BitWriter()
        bw.bit(g[6] != 0); bw.bit(g[0] != 0); bw.bit(0); bw.bit(g[2] != 0)
        bw.bit(g[7] != 0); bw.bit(g[5] != 0); bw.bit(g[4] != 0); bw.bit(g[3] != 0)
        bw.bit(g[1] != 0)
        body = struct.pack("<I", int(quest_id)) + bw.flush() + guid_byte_seq(guid, (5, 4, 0, 1, 6, 2, 3, 7))
        self.send_packet(CMSG_QUESTGIVER_ACCEPT_QUEST, body)
        log("sent CMSG_QUESTGIVER_ACCEPT_QUEST quest=%d npc=%d" % (quest_id, guid))
        self.emit("quest_accept", quest=quest_id)

    def quest_share(self, quest_id):
        """CMSG_PUSHQUESTTOPARTY (QuestHandler.cpp:758-765): u32 questId, no guid."""
        self.send_packet(CMSG_PUSHQUESTTOPARTY, struct.pack("<I", int(quest_id)))
        log("sent CMSG_PUSHQUESTTOPARTY quest=%d" % quest_id)
        self.emit("quest_share", quest=quest_id)

    def quest_complete(self, quest_id, npc_guid=None, auto_complete=False):
        """CMSG_QUESTGIVER_COMPLETE_QUEST (QuestHandler.cpp:669-696): u32
        questId, bits [guid4,guid2,guid1,guid5,guid6,guid7,guid3,
        autoCompleteMode,guid0], byteseq [0,2,1,4,3,6,7,5]."""
        guid = int(npc_guid if npc_guid is not None else self.harness_guid.get("npc", 0))
        g = guid.to_bytes(8, "little")
        bw = BitWriter()
        bw.bit(g[4] != 0); bw.bit(g[2] != 0); bw.bit(g[1] != 0); bw.bit(g[5] != 0)
        bw.bit(g[6] != 0); bw.bit(g[7] != 0); bw.bit(g[3] != 0)
        bw.bit(1 if auto_complete else 0)
        bw.bit(g[0] != 0)
        body = struct.pack("<I", int(quest_id)) + bw.flush() + guid_byte_seq(guid, (0, 2, 1, 4, 3, 6, 7, 5))
        self.send_packet(CMSG_QUESTGIVER_COMPLETE_QUEST, body)
        log("sent CMSG_QUESTGIVER_COMPLETE_QUEST quest=%d npc=%d" % (quest_id, guid))
        self.emit("quest_complete", quest=quest_id)

    def quest_reward(self, quest_id, item_id, npc_guid=None):
        """CMSG_QUESTGIVER_CHOOSE_REWARD (QuestHandler.cpp:454-480): u32
        reward (an ITEM ID on 5.4.8, not a choice index), u32 questId, bits
        [guid2,guid6,guid0,guid5,guid1,guid3,guid7,guid4], byteseq
        [1,2,5,7,0,3,6,4]."""
        guid = int(npc_guid if npc_guid is not None else self.harness_guid.get("npc", 0))
        g = guid.to_bytes(8, "little")
        bw = BitWriter()
        for idx in (2, 6, 0, 5, 1, 3, 7, 4):
            bw.bit(g[idx] != 0)
        body = struct.pack("<II", int(item_id), int(quest_id)) + bw.flush() + guid_byte_seq(guid, (1, 2, 5, 7, 0, 3, 6, 4))
        self.send_packet(CMSG_QUESTGIVER_CHOOSE_REWARD, body)
        log("sent CMSG_QUESTGIVER_CHOOSE_REWARD quest=%d item=%d npc=%d" % (quest_id, item_id, guid))
        self.emit("quest_reward", quest=quest_id, item=item_id)

    # --- S1b: loot -------------------------------------------------------
    def loot_open(self, guid=None):
        """CMSG_LOOT (LootHandler.cpp:335-357): bits [4,5,2,7,0,1,3,6],
        byteseq [3,5,0,6,4,1,7,2]."""
        g = int(guid if guid is not None else
                (self.harness_guid.get("corpse") or self.harness_guid.get("npc") or 0))
        gb = g.to_bytes(8, "little")
        bw = BitWriter()
        for idx in (4, 5, 2, 7, 0, 1, 3, 6):
            bw.bit(gb[idx] != 0)
        body = bw.flush() + guid_byte_seq(g, (3, 5, 0, 6, 4, 1, 7, 2))
        self.loot_state.request(g)
        self.send_packet(loot.packets.OPEN, body)
        log("sent CMSG_LOOT guid=%d" % g)
        self.emit("loot", guid=g)

    def loot_release(self, guid=None):
        """CMSG_LOOT_RELEASE (LootHandler.cpp:382-406): bits [7,4,2,3,0,5,6,1],
        byteseq [0,6,4,2,5,3,7,1]."""
        g = int(guid if guid is not None else (self.loot_state.source_guid or 0))
        gb = g.to_bytes(8, "little")
        bw = BitWriter()
        for idx in (7, 4, 2, 3, 0, 5, 6, 1):
            bw.bit(gb[idx] != 0)
        body = bw.flush() + guid_byte_seq(g, (0, 6, 4, 2, 5, 3, 7, 1))
        self.send_packet(loot.packets.RELEASE, body)
        log("sent CMSG_LOOT_RELEASE guid=%d" % g)
        self.emit("release", guid=g)

    def loot_all(self, wait=3.0, *, collection=None):
        return loot.take_all(self, BitWriter, wait, UF_PLAYER_COINAGE, collection=collection)

    # --- S1b: LFG / BG group queue -------------------------------------------
    def lfg_join(self, dungeon_id, roles=0, comment=""):
        """CMSG_LFG_JOIN (LFGHandler.cpp:26-101): u8 unk0, 3x u32 skip, u32
        roles, bits [numDungeons(22)=1, commentLen(8), unk1(1)], u32 dungeon
        (masked to 24 bits server-side), comment bytes."""
        body = struct.pack("<B", 0) + struct.pack("<III", 0, 0, 0) + struct.pack("<I", int(roles))
        cb = comment.encode("utf-8")
        bw = BitWriter()
        bw.bits(1, 22)
        bw.bits(len(cb), 8)
        bw.bit(0)
        body += bw.flush()
        body += struct.pack("<I", int(dungeon_id) & 0xFFFFFF)
        body += cb
        self.send_packet(CMSG_LFG_JOIN, body)
        log("sent CMSG_LFG_JOIN dungeon=%s roles=0x%X" % (dungeon_id, roles))
        self.emit("lfg", action="join", dungeon=dungeon_id, roles=roles)

    def lfg_set_roles(self, roles):
        """CMSG_LFG_SET_ROLES (LFGHandler.cpp:201-217): u32 roles, u8 skip."""
        self.send_packet(CMSG_LFG_SET_ROLES, struct.pack("<I", int(roles)) + b"\x00")
        log("sent CMSG_LFG_SET_ROLES roles=0x%X" % roles)
        self.emit("lfg", action="roles", roles=roles)

    def lfg_proposal_result(self, proposal, accept):
        self.send_packet(PROPOSAL_REPLY, encode_proposal_reply(BitWriter(), proposal, accept))
        self.emit("lfg", action="proposal_result", proposal=proposal["id"], accept=int(accept))

    # --- #210/#215 S10 P6: LFG queue-state parsers/verbs, ready-check confirm parse, and
    # bg-leave/bg-queue-leave. Self-contained block; leave_bg()/accept_bg() above are untouched.
    def lfg_leave(self, queue_id=None):
        """Send one Dungeon Finder leave request for this player's client queue ID."""
        qid = queue_id if queue_id is not None else (self.lfg_queue.current_id or 0)
        self.send_packet(CMSG_LFG_LEAVE, encode_leave(self.char_guid, qid))
        log("sent CMSG_LFG_LEAVE queueId=%s" % qid)
        self.emit("lfg", action="leave", queue_id=qid)

    def bg_leave(self):
        """CMSG_BATTLEFIELD_LEAVE (BattleGroundHandler.cpp:493-504): empty body - leaves the
        current match from inside (blocked only in combat before the match ends). Distinct from
        the existing leave_bg()/CMSG_BATTLEFIELD_PORT action=0, which drops a QUEUE slot - see
        bg_queue_leave() below."""
        self.send_packet(CMSG_BATTLEFIELD_LEAVE, b"")
        log("sent CMSG_BATTLEFIELD_LEAVE")
        self.emit("bg", action="leave")

    def bg_queue_leave(self, slot=None):
        """Cancel one queue slot or decline its invitation, leaving any active match alone."""
        self.leave_bg(slot=slot)

    def queue_bg_group(self, bg_type, join_as_group=False):
        body = struct.pack("<II", 0, 0)
        bw = BitWriter()
        g = bg_type.to_bytes(8, "little")
        bw.bit(g[1]); bw.bit(g[7]); bw.bit(g[0]); bw.bit(g[3])
        bw.bit(1 if join_as_group else 0)
        bw.bit(g[4]); bw.bit(1); bw.bit(g[6]); bw.bit(g[2]); bw.bit(g[5])
        body += bw.flush()
        for off in (7, 2, 4, 5, 0, 6, 3, 1):
            if g[off]:
                body += bytes([g[off] ^ 1])
        self.send_packet(CMSG_BATTLEMASTER_JOIN, body)
        log("bg-join type %d group=%s (%d bytes)" % (bg_type, join_as_group, len(body)))
        self.emit("bg", action="join", bg_type=bg_type, group=int(join_as_group))

    def queue_arena(self, slot):
        """#570: CMSG_BATTLEMASTER_JOIN_ARENA - the 5.4.8 rated arena join from the PvP UI.

        Body is a single uint8 slot (0 = 2v2, 1 = 3v3, 2 = 5v5; WorldSession::HandleBattlemasterJoinArena,
        BattleGroundHandler.cpp:571-669). Only the party leader may send it; the core checks faction,
        bracket and exact party size (Group::CanJoinBattlegroundQueue) and answers a refusal with
        SMSG_BATTLEFIELD_STATUS_FAILED (e.g. ERR_ARENA_TEAM_PARTY_SIZE for a wrong-size party)."""
        body = struct.pack("<B", slot)
        self.send_packet(CMSG_BATTLEMASTER_JOIN_ARENA, body)
        log("arena-join slot %d (%d bytes)" % (slot, len(body)))
        self.emit("bg", action="arena-join", slot=slot)

    # --- S1b: death / resurrect / summon --------------------------------------
    def set_selection(self, guid):
        """CMSG_SET_SELECTION (MiscHandler.cpp:721-744): bits [7..0] in
        descending order, byteseq [0,7,3,5,1,4,6,2]."""
        g = int(guid)
        gb = g.to_bytes(8, "little")
        bw = BitWriter()
        for idx in (7, 6, 5, 4, 3, 2, 1, 0):
            bw.bit(gb[idx] != 0)
        body = bw.flush() + guid_byte_seq(g, (0, 7, 3, 5, 1, 4, 6, 2))
        self.send_packet(CMSG_SET_SELECTION, body)
        self.play.selection.requested(g)
        log("sent CMSG_SET_SELECTION guid=%d" % g)

    def release_spirit(self):
        """CMSG_REPOP_REQUEST (MiscHandler.cpp:69-99): u8 skip."""
        self.send_packet(CMSG_REPOP_REQUEST, b"\x00")
        self.play.death.requested_at = time.monotonic()
        log("sent CMSG_REPOP_REQUEST")
        self.emit("release")

    def reclaim_corpse(self, guid=None):
        """CMSG_RECLAIM_CORPSE (MiscHandler.cpp:1035-1058): bits
        [1,5,7,2,6,3,0,4], byteseq [2,5,4,6,1,0,7,3]. The server selects
        the corpse by ownership and accepts the player GUID for the ordinary recovery flow."""
        g = int(guid if guid is not None else (self.harness_guid.get("corpse") or 0))
        if not g:
            log("reclaim: no corpse guid cached - run `nearcorpse` first")
            return
        gb = g.to_bytes(8, "little")
        bw = BitWriter()
        for idx in (1, 5, 7, 2, 6, 3, 0, 4):
            bw.bit(gb[idx] != 0)
        body = bw.flush() + guid_byte_seq(g, (2, 5, 4, 6, 1, 0, 7, 3))
        self.send_packet(CMSG_RECLAIM_CORPSE, body)
        log("sent CMSG_RECLAIM_CORPSE guid=%d" % g)
        self.emit("reclaim", guid=g)

    def res_accept(self, accept=True):
        """CMSG_RESURRECT_RESPONSE (MiscHandler.cpp:1091-...): u32 status
        (0 = accept, 1 = reject on MoP), bits [3,0,6,4,5,2,1,7], byteseq
        [7,0,1,3,4,6,2,5]. Needs a prior SMSG_RESURRECT_REQUEST."""
        if self.resurrect_request_guid is None:
            log("res-accept: no pending SMSG_RESURRECT_REQUEST")
            return
        g = self.resurrect_request_guid
        gb = g.to_bytes(8, "little")
        status = 0 if accept else 1
        bw = BitWriter()
        for idx in (3, 0, 6, 4, 5, 2, 1, 7):
            bw.bit(gb[idx] != 0)
        body = struct.pack("<I", status) + bw.flush() + guid_byte_seq(g, (7, 0, 1, 3, 4, 6, 2, 5))
        self.send_packet(CMSG_RESURRECT_RESPONSE, body)
        log("sent CMSG_RESURRECT_RESPONSE accept=%s (status=%d) guid=%d" % (accept, status, g))
        self.emit("res_response", accept=int(accept))
        self.resurrect_request_guid = None

    def _parse_resurrect_request(self, body):
        """SMSG_RESURRECT_REQUEST (Spell.cpp:5774-5814)."""
        try:
            r = ByteReader(body)
            r.read_u32()                          # sentName.size()+1
            spell_id = r.read_u32()
            r.read_u32()                           # unk 0
            gm = [0] * 8
            gm[3] = r.read_bit()
            r.read_bit()                            # isCreature
            r.read_bit()                            # false, unused
            gm[1] = r.read_bit(); gm[5] = r.read_bit(); gm[2] = r.read_bit(); gm[6] = r.read_bit()
            gm[0] = r.read_bit(); gm[4] = r.read_bit(); gm[7] = r.read_bit()
            name_len = r.read_bits(6)
            g = [0] * 8
            g[7] = r.read_byte_seq(gm[7]); g[3] = r.read_byte_seq(gm[3]); g[5] = r.read_byte_seq(gm[5])
            r.read_string(name_len)
            g[2] = r.read_byte_seq(gm[2]); g[4] = r.read_byte_seq(gm[4]); g[1] = r.read_byte_seq(gm[1])
            g[6] = r.read_byte_seq(gm[6]); g[0] = r.read_byte_seq(gm[0])
            guid = int.from_bytes(bytes(g), "little")
            self.resurrect_request_guid = guid
            self.emit("res_request", frm=guid, spell=spell_id)
            if self.play is not None:
                self.play.party_resurrection.receive_offer(self, guid, spell_id)
        except (IndexError, struct.error) as exc:
            log("SMSG_RESURRECT_REQUEST parse failed: %s" % exc)


# ---------------------------------------------------------------------------
# S1a: in-process SOAP helper (worldserver console over HTTP). MoP's TCSoap
# (src/server/worldserver/TCSoap/TCSoap.cpp:150-155) uses the "urn:TC"
# namespace and authenticates soap->userid/passwd against a SEC_ADMINISTRATOR
# game account, same envelope shape as AzerothCore's ACSoap.
def _xml_escape(text):
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                .replace('"', "&quot;"))


# #8 (wave27): every blocking SOAP call used to leave the world socket unread for its whole duration (up to
# `timeout` s per step, several steps back to back under load). The call now runs on a worker thread while the
# main thread keeps pumping the session (answering the time-sync request and everything else), so
# no step starves the time-sync queue. _PUMP_CLIENT is the live WorldClient (set once it is logged in).
_PUMP_CLIENT = None


def call_pumped(w, fn, *a, **kw):
    if w is None:
        return fn(*a, **kw)
    box = {}

    def run():
        try:
            box["r"] = fn(*a, **kw)
        except BaseException as exc:   # re-raised on the caller's thread below
            box["e"] = exc

    t = threading.Thread(target=run, daemon=True)
    t.start()
    while t.is_alive():
        w.pump(0.25)
    t.join()
    if "e" in box:
        raise box["e"]
    return box["r"]


def soap_command(host, port, user, password, command, timeout=15.0):
    return call_pumped(_PUMP_CLIENT, _soap_command_raw, host, port, user, password, command, timeout)


def _soap_command_raw(host, port, user, password, command, timeout=15.0):
    if not user or password is None:
        raise RuntimeError("SOAP credentials not set (--soap-user/--soap-pass or MOP_SOAP_USER/MOP_SOAP_PASSWORD)")
    body = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<SOAP-ENV:Envelope xmlns:SOAP-ENV="http://schemas.xmlsoap.org/soap/envelope/"'
        ' xmlns:ns1="urn:TC">'
        '<SOAP-ENV:Body><ns1:executeCommand><command>%s</command></ns1:executeCommand>'
        '</SOAP-ENV:Body></SOAP-ENV:Envelope>'
    ) % _xml_escape(command)
    auth = base64.b64encode(("%s:%s" % (user, password)).encode()).decode()
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("POST", "/", body, {
            "Content-Type": "text/xml; charset=utf-8",
            "SOAPAction": '"urn:TC#executeCommand"',
            "Authorization": "Basic " + auth,
        })
        resp = conn.getresponse()
        payload = resp.read().decode(errors="replace")
        return resp.status, payload
    finally:
        conn.close()


def run_soap(args, command):
    log("SOAP %s:%d -> %r" % (args.soap_host, args.soap_port, command))
    try:
        status, payload = soap_command(args.soap_host, args.soap_port,
                                        args.soap_user, args.soap_pass, command)
    except (OSError, RuntimeError) as exc:
        log("SOAP helper failed: %s (check SOAP.Enabled/IP/Port in worldserver.conf)" % exc)
        return False
    text = payload.strip()
    if len(text) > 500:
        text = text[:500] + "..."
    log("SOAP HTTP %d: %s" % (status, text))
    return status == 200


# #209 round-6 rule (review of S9 round 5): "the driver gates
# every step ... on the SERVER-side master position from the probe log, never on the client's
# self.pos", because both S9 round-5 "FAILs" (MoP elevator, AC boat) turned out to be cases where
# the server never actually accepted this client's movement at all - the client's own EVT/self.pos
# trail proved nothing. `.botscenario <name> masterprobe on` (BotScenario.cpp) makes the server log
# one `[PROBE] <name> ... map=.. x=.. y=.. z=.. ...` line per grouped-bot AI tick (piggy-backed,
# since a real player has no AI tick of its own - see BotScenario.cpp's OnUpdate); this reads the
# latest one for `name` straight out of Server.log, exactly as the bash drivers already do for a
# bot's own probe (`tail -c ... | grep '[PROBE] $BOT '`).
_PROBE_POS_RE = re.compile(r"map=(\d+).*?\bx=(-?[\d.]+)\s+y=(-?[\d.]+)\s+z=(-?[\d.]+)")


def read_last_probe_pos(log_path, name):
    """Returns (map_id, x, y, z) from the last "[PROBE] <name> ..." line in `log_path`, or None
    if the file is missing/unreadable or has no such line yet. Only tails the last 400000 bytes
    (these Server.logs run into the hundreds of MB and open in overwrite mode across restarts;
    400000B is the same window the bash drivers already use and comfortably covers several
    minutes of probe lines at the default ~1s interval)."""
    try:
        size = os.path.getsize(log_path)
        with open(log_path, "rb") as f:
            if size > 400000:
                f.seek(size - 400000)
            data = f.read().decode("utf-8", "replace")
    except OSError:
        return None

    prefix = "[PROBE] " + name + " "
    last_line = None
    for line in data.splitlines():
        idx = line.find(prefix)
        if idx != -1:
            last_line = line[idx:]
    if last_line is None:
        return None

    m = _PROBE_POS_RE.search(last_line)
    if not m:
        return None
    return int(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4))


def wait_for_server_pos(log_path, name, tx, ty, tz, tol, timeout, poll=1.0, w=None):
    """Polls `log_path` for `name`'s server-side [PROBE] position until it is within `tol` yards
    (3D) of (tx,ty,tz), or `timeout` seconds elapse. Returns (ok, last_map, lx, ly, lz, dist) -
    `ok` is False, with the best position seen (or all-None if none was ever read), on timeout.
    #8: with `w` the poll interval is spent in w.pump(), so SMSG_TIME_SYNC_REQUEST keeps being
    answered through the wait (a bare time.sleep left the session silent for up to `timeout`
    seconds and the server logged 'Not received CMSG_TIME_SYNC_RESP ... possible cheater')."""
    deadline = time.time() + timeout
    last = None
    while True:
        got = read_last_probe_pos(log_path, name)
        if got is not None:
            last = got
            _, lx, ly, lz = got
            dist = math.sqrt((lx - tx) ** 2 + (ly - ty) ** 2 + (lz - tz) ** 2)
            if dist <= tol:
                return True, last[0], lx, ly, lz, dist
        if time.time() >= deadline:
            if last is None:
                return False, None, None, None, None, None
            _, lx, ly, lz = last
            dist = math.sqrt((lx - tx) ** 2 + (ly - ty) ** 2 + (lz - tz) ** 2)
            return False, last[0], lx, ly, lz, dist
        if w is not None:
            w.pump(poll)
        else:
            time.sleep(poll)


# --- S1a: common --script/--step verb dispatcher (identical verb set and
# EVT output on both headless clients). Movement/quest/loot/trade/LFG/BG/
# death verbs are S1b (issue #165 scopes only the verbs below into S1a).
def run_verb(w, args_cli, line, *, strict=False):
    parts = line.strip().split()
    if not parts:
        return
    verb, rest = parts[0].lower(), parts[1:]
    if verb == "help":
        session.emit_data(w, "command_help", command_help.lookup(rest, w.plugins))
        return
    if verb in plugins.COMMANDS:
        plugins.execute(w, w.plugins, verb, rest, lambda action: run_verb(w, args_cli, action, strict=True))
        return
    if verb == "rotation-preview" and not rest:
        rest = ["@target"]
    if verb in unit_references.COMMANDS:
        rest = unit_references.expand(w, UF_UNIT_TARGET, UF_UNIT_SUMMON, verb, rest)
    if verb == "character-options":
        character_options.execute(w, rest)
        return
    if verb == "character-delete":
        character_delete.execute(w, rest)
        return
    if verb in characters.COMMANDS:
        characters.execute(w, verb, rest)
        return
    if verb == "wait":
        if len(rest) != 1:
            raise ValueError("usage: wait SECONDS")
        duration = float(rest[0])
        if not math.isfinite(duration) or duration < 0:
            raise ValueError("wait duration must be finite and non-negative")
        w.pump(duration)
        return
    if verb == "drop":
        ledge_drop.execute(w, nav_module(), rest, *_kv_split(rest))
        return
    if verb == "step":
        session.emit_data(w, "step_result", directional_step.execute(w, rest, nav_module()))
        return
    if verb == "jump":
        session.emit_data(w, "jump_result", jumping.execute(w, rest, nav_module()))
        return
    if verb == "movement-effects":
        w.play.movement_effects.execute(w, rest)
        return
    if verb == "movement-force":
        session.emit_data(w, "movement_force", w.play.movement_force.query(w, rest))
        return
    if verb == "state":
        if rest:
            raise SystemExit("state does not take arguments")
        w.play.sync_driver_spline(time.time())
        me = w.play.me()
        if me is None:
            raise SystemExit("player state has not arrived yet")
        session.emit_data(w, "player_state", {
            "character": w.char_name, "guid": str(w.char_guid), "map": w.map_id,
            **location.position_view(w), **transports.passenger_fields(w),
            "level": me.u32(UF_UNIT_LEVEL), "health": me.health, "max_health": me.max_health,
            "experience": {"current": me.u32(UF_PLAYER_XP), "next_level_at": me.u32(UF_PLAYER_NEXT_XP)},
            "money_copper": w.play.money_copper(),
            **posture.describe(w.play.posture.current(w)),
            "rooted": w.play.rooted, "in_combat": w.play.in_combat(),
            "movement_effects": w.play.movement_effects.snapshot(),
            "movement_force": w.play.movement_force.active, "orientation": w.orientation,
            "walk_speed_yards_per_second": round(w.play.walk_speed(), 4),
            "run_speed_yards_per_second": round(w.play.run_speed(), 4),
            "runback_speed_yards_per_second": round(w.play.run_back_speed(), 4),
            "swim_speed_yards_per_second": round(w.play.swim_speed(), 4),
            "power_slots": [me.fields.get(UF_UNIT_POWER + index) for index in range(5)],
            "max_power_slots": [me.fields.get(UF_UNIT_MAX_POWER + index) for index in range(5)],
            "dead": w.play.is_dead(), "ghost": w.play.is_ghost(), "on_taxi": w.play.on_taxi(),
            "known_spells": sorted(w.play.known_spells),
            "quests": [{"id": qid, "status": w.play.quest_status(qid)} for qid in w.play.quest_log()],
        })
        return
    if verb in exploration.COMMANDS:
        exploration.execute(w, UF_PLAYER_EXPLORED_ZONES, verb, rest)
        return
    if verb == "environment":
        session.emit_data(w, "environment", w.environment.query(rest))
        return
    if verb == "vignettes":
        session.emit_data(w, "vignettes", vignettes.query(w, rest))
        return
    if verb in location.COMMANDS:
        location.execute(w, verb, rest)
        return
    if verb == "experience":
        fields = (UF_PLAYER_FLAGS, UF_PLAYER_XP, UF_PLAYER_NEXT_XP, UF_PLAYER_REST_XP, UF_PLAYER_MAX_LEVEL)
        session.emit_data(w, "experience", w.experience.query(w, fields, rest))
        return
    if verb == "server-notices":
        session.emit_data(w, "server_notices", w.notices.query(rest))
        return
    if verb == "realm-hotfixes":
        session.emit_data(w, "realm_hotfixes", w.realm_hotfixes.query(rest))
        return
    if verb == "server-time":
        if rest:
            raise ValueError("usage: server-time")
        session.emit_data(w, "server_time", character_stats.server_time(w))
        return
    if verb == "played-time":
        if rest:
            raise ValueError("usage: played-time")
        session.emit_data(w, "played_time", character_stats.played_time(w, display=True))
        return
    if verb == "character-stats":
        if rest:
            raise ValueError("usage: character-stats")
        session.emit_data(w, "character_stats", character_stats.snapshot(w, UF_OBJECT_END, UF_UNIT_END, UF_UNIT_LEVEL))
        return
    if verb == "face-target":
        if len(rest) != 1:
            raise ValueError("usage: face-target GUID")
        guid = w.resolve_target(rest[0])
        obj = w.play.objs.get(guid)
        position = obj.position() if obj is not None else None
        if position is None:
            raise ValueError("target is outside the client's current view")
        w.play.face(position)
        session.emit_data(w, "target_facing", {"guid": str(guid), "orientation": w.orientation})
        return
    if verb in posture.COMMANDS:
        w.play.posture.execute(w, verb, rest)
        return
    if verb in flying_mount.COMMANDS:
        def observe_mount():
            return mounts.state(w, UF_UNIT_FLAGS, UF_UNIT_MOUNT_DISPLAY)

        terrain = None if verb == "fly-state" else nav_module()
        collision = flight_route.model_data(terrain) if terrain is not None else None
        w.play.flight.command(w, verb, rest, observe_mount, terrain, collision)
        return
    if verb in vehicle_flight.COMMANDS:
        terrain = nav_module() if verb == "vehicle-fly" else None
        collision = flight_route.model_data(terrain) if terrain is not None else None
        w.play.vehicle_flight.command(w, verb, rest, terrain, collision)
        return
    if verb in mounts.COMMANDS:
        mounts.execute(w, verb, rest, UF_UNIT_FLAGS, UF_UNIT_MOUNT_DISPLAY)
        return
    if verb == "nearby":
        positional, options = _kv_split(rest)
        unit = world_view.UnitFields(UF_UNIT_LEVEL, UF_UNIT_FACTION, UF_UNIT_NPC_FLAGS, REACTION_FIELDS)
        world_view.execute(w, unit, positional, options)
        return
    if verb == "inspect":
        w.inspection.execute(w, packed_guid, UF_UNIT_BYTES_0, rest)
        return
    if verb == "who":
        w.who.execute(w, BitWriter, line)
        return
    if verb in social.COMMANDS:
        w.social.execute(w, verb, line)
        return
    if verb in npc_speech.COMMANDS:
        w.npc_speech.execute(w, verb, line)
        return
    if verb in speech.CHAT_TYPES:
        w.speech.execute(w, verb, line)
        return
    if verb in whispers.COMMANDS:
        w.whispers.execute(w, verb, line)
        return
    if verb in emote_animations.COMMANDS:
        w.emote_animations.execute(w, UF_UNIT_EMOTE_STATE, verb, rest)
        return
    if verb in emotes.COMMANDS:
        w.emotes.execute(w, packed_guid, verb, rest)
        return
    if verb in ("titles", "title-set"):
        fields = (UF_PLAYER_TITLE, UF_PLAYER_KNOWN_TITLES, UF_UNIT_BYTES_0)
        w.titles.execute(w, fields, verb, rest)
        return
    if verb in achievements.COMMANDS:
        w.achievements.execute(w, verb, rest)
        return
    if verb in lfg_eligibility.COMMANDS:
        w.lfg_eligibility.execute(w, verb, rest)
        return
    if verb in lfg_queue.COMMANDS:
        w.lfg_queue.execute(w, verb, rest)
        return
    if verb == "pvp-honor":
        fields = (UF_PLAYER_DAILY_HONORABLE_KILLS, UF_PLAYER_LIFETIME_HONORABLE_KILLS)
        session.emit_data(w, "pvp_honor", w.honor.query(w, fields, rest))
        return
    if verb == "pvp-inspect":
        session.emit_data(w, "pvp_inspect", w.pvp_inspection.query(w, args_cli.realm, rest))
        return
    if verb == "pvp-record":
        w.pvp_record.execute(w, rest)
        return
    if verb == "battlefield-leave":
        w.pvp_match.leave_battlefield(w, rest)
        return
    if verb == "pvp-status":
        w.pvp_match.execute(w, rest)
        return
    if verb == "pvp-halaa":
        pvp_halaa_actions.execute(w, rest)
        return
    if verb == "pvp-capture":
        pvp_capture.execute(w, rest)
        return
    if verb == "pvp-supplies":
        pvp_alterac_supplies.execute(w, rest, UF_PLAYER_COINAGE)
        return
    if verb == "pvp-cart" and rest and rest[0] in pvp_ctf.ACTIONS:
        pvp_ctf.execute(w, rest, cart=True)
        return
    if verb in pvp_mine_actions.COMMANDS:
        pvp_mine_actions.execute(w, verb, rest, UF_GO_BYTES_1)
        return
    if verb == "pvp-sight":
        pvp_sight.execute(w, rest)
        return
    if verb == "pvp-ctf":
        pvp_ctf.execute(w, rest)
        return
    if verb == "pvp-orb":
        pvp_orb.execute(w, rest)
        return
    if verb == "pvp-relic":
        pvp_strand_relic.execute(w, rest, nav_module())
        return
    if verb == "pvp-gunship":
        terrain = nav_module() if rest[:1] in (["cannon"], ["jump"]) else None
        pvp_gunship.execute(w, rest, terrain, UF_UNIT_NPC_FLAGS)
        return
    if verb == "pvp-siege":
        pvp_strand_siege.execute(w, rest)
        return
    if verb == "pvp-seaforium":
        if w.map_id == pvp_conquest.MAP_ID:
            pvp_conquest_siege.execute(w, rest)
        else:
            pvp_seaforium.execute(w, rest)
        return
    if verb == "pvp-flag":
        pvp_flag.execute(w, UF_PLAYER_FLAGS, UF_UNIT_BYTES_2, rest)
        return
    if verb in pandaren.COMMANDS:
        w.pandaren_faction.execute(w, rest)
        return
    if verb == "water-walk":
        session.emit_data(w, "water_walk_result", water_walk.execute(w, rest, nav_module()))
        return
    if verb == "swim-to":
        swimming.execute(w, rest, nav_module())
        return
    if verb == "swim-surface":
        swimming.surface(w, rest, nav_module())
        return
    if verb == "swim-ashore":
        session.emit_data(w, "swim_ashore_result", swim_shore.execute(w, rest, nav_module()))
        return
    if verb in travel.COMMANDS:
        travel.execute(w, verb, rest)
        return
    if verb == "transports":
        transports.execute(w, rest)
        return
    if verb == "transport-take":
        transport_ride.execute(w, rest)
        return
    if verb == "quest-ride":
        quest_ride.execute(w, rest)
        return
    if verb == "high-seas":
        high_seas.execute(w, rest)
        return
    if verb == "zanvess":
        zanvess.execute(w, rest)
        return
    if verb == "scene":
        w.scenes.execute(w, rest)
        return
    if verb == "cutscene":
        w.play.cutscenes.execute(w, rest)
        return
    if verb == "scenario-state":
        w.scenario.execute(w, rest)
        return
    if verb == "scenario-pois":
        w.scenario.execute_pois(w, BitWriter, rest)
        return
    if verb in challenge_mode.COMMANDS:
        w.challenge_mode.execute(w, verb, rest)
        return
    if verb == "encounter-journal":
        encounter_journal.execute(w, shlex.split(line)[1:])
        return
    if verb == "instance-encounters":
        w.instance_encounters.execute(w, rest)
        return
    if verb in {"difficulty", "dungeon-difficulty"}:
        w.set_dungeon_difficulty(*instance_difficulty.dungeon_args(rest))
        return
    if verb == "raid-difficulty":
        instance_difficulty.execute_raid_difficulty(w, rest)
        return
    if verb == "joust":
        joust.execute(w, rest, UF_PLAYER_INV_SLOTS)
        return
    if verb == "chess":
        chess.execute(w, rest, BitWriter, guid_byte_seq, UF_GO_FLAGS)
        return
    if verb == "violet-hold":
        violet_hold.execute(w, rest, UF_GO_BYTES_1, UF_GO_FLAGS)
        return
    if verb == "tayak":
        tayak.execute(w, rest, UF_UNIT_TARGET)
        return
    if verb == "shekzeer":
        shekzeer.execute(w, rest, UF_UNIT_TARGET)
        return
    if verb == "unsok":
        unsok.execute(w, rest, UF_UNIT_TARGET)
        return
    if verb == "meljarak":
        meljarak.execute(w, rest, UF_GO_FLAGS, UF_UNIT_CREATED_BY)
        return
    if verb == "garalon":
        garalon.execute(w, rest)
        return
    if verb == "emperor":
        emperor.execute(w, rest, UF_GO_FLAGS)
        return
    if verb == "elegon":
        elegon.execute(w, rest, UF_GO_BYTES_1, UF_GO_FLAGS, UF_UNIT_TARGET)
        return
    if verb == "spirit-kings":
        spirit_kings.execute(w, rest, UF_GO_BYTES_1)
        return
    if verb == "halion":
        halion.execute(w, rest)
        return
    if verb == "kalecgos":
        kalecgos.execute(w, rest)
        return
    if verb == "garajal":
        garajal.execute(w, rest)
        return
    if verb == "feng":
        feng.execute(w, rest, UF_GO_FLAGS)
        return
    if verb == "immerseus":
        immerseus.execute(w, rest, UF_UNIT_POWER)
        return
    if verb == "murozond":
        murozond.execute(w, rest, UF_GO_FLAGS)
        return
    if verb == "vojak":
        vojak.execute(w, rest)
        return
    if verb == "baine":
        baine.execute(w, rest)
        return
    if verb == "pavalak":
        pavalak.execute(w, rest)
        return
    if verb == "tortos":
        tortos.execute(w, rest)
        return
    if verb == "jikun-wings":
        jikun_wings.execute(w, rest, UF_GO_FLAGS)
        return
    if verb == "raigonn":
        raigonn.execute(w, rest)
        return
    if verb == "gate-signal":
        gate_signal.execute(w, rest, UF_GO_FLAGS)
        return
    if verb == "culling-crates":
        w.culling.execute(w, rest)
        return
    if verb == instance_attempts.COMMAND:
        w.instance_encounters.attempts.execute(w, rest)
        return
    if verb == instance_regroup.COMMAND:
        instance_regroup.execute(w, UNIT_FLAG_IN_COMBAT, rest)
        return
    if verb == instance_preflight.COMMAND:
        fields = (UF_PLAYER_INV_SLOTS, (UF_ITEM_DURABILITY, UF_ITEM_MAX_DURABILITY),
                  UF_PLAYER_SKILLS, UF_ITEM_SPELL_CHARGES)
        instance_preflight.execute(w, BitWriter, fields, rest)
        return
    if verb == "instance-progress":
        w.instance_progress.execute(w, rest)
        return
    if verb in instance_history.COMMANDS:
        instance_history.execute(w, verb, rest)
        return
    if verb in instance_lockouts.COMMANDS:
        w.instance_lockouts.command(w, verb, rest)
        return
    if verb in bonus_rolls.COMMANDS:
        w.bonus_rolls.execute(w, verb, rest)
        return
    if verb == "currency-flag":
        session.emit_data(w, "currency_flag", w.currency_wallet.change_flag(w, rest))
        return
    if verb == "currencies":
        session.emit_data(w, "currencies", w.currency_wallet.query(w, rest))
        return
    if verb == "reputation-reactions":
        session.emit_data(w, "reputation_reactions", w.reputation.query_reactions(w, rest))
        return
    if verb == "reputation-flag":
        session.emit_data(w, "reputation_flag", w.reputation.change_flag(w, rest))
        return
    if verb == "lfg-bonus":
        session.emit_data(w, "lfg_bonus", w.reputation.lfg_bonus(w, UF_PLAYER_LFG_BONUS_FACTION_ID, rest))
        return
    if verb == "reputation-watch":
        session.emit_data(w, "reputation_watch", w.reputation.watch(w, UF_PLAYER_WATCHED_FACTION_INDEX, rest))
        return
    if verb == "reputation":
        session.emit_data(w, "reputation", w.reputation.query(w, rest))
        return
    if verb in spellbook.COMMANDS:
        spellbook.execute(w, verb, rest)
        return
    if verb in archaeology.COMMANDS:
        w.archaeology.execute(w, BitWriter, UF_OBJECT_END, UF_PLAYER_RESEARCHING, UF_PLAYER_COINAGE, verb, rest)
        return
    if verb in profession_inspection.COMMANDS:
        w.profession_inspection.execute(w, rest)
        return
    if verb == "bandage":
        positional, options = _kv_split(rest)
        first_aid.execute(w, BitWriter, (UF_PLAYER_SKILLS, UF_ITEM_SPELL_CHARGES), rest, positional, options)
        return
    if verb in consumables.COMMANDS:
        positional, options = _kv_split(rest)
        consumables.execute(w, BitWriter, (UF_PLAYER_SKILLS, UF_ITEM_SPELL_CHARGES, UF_UNIT_POWER),
                            verb, rest, positional, options)
        return
    if verb in material_processing.COMMANDS:
        positional, options = _kv_split(rest)
        material_processing.execute(w, BitWriter, UF_PLAYER_SKILLS, verb, rest, positional, options)
        return
    if verb in professions.COMMANDS:
        professions.execute(w, UF_PLAYER_SKILLS, verb, rest)
        return
    if verb in specializations.COMMANDS:
        specializations.execute(w, UF_UNIT_LEVEL, UF_PLAYER_LOOT_SPEC_ID, verb, rest)
        return
    if verb in glyphs.COMMANDS:
        glyphs.execute(w, verb, rest, UF_UNIT_LEVEL, UF_PLAYER_GLYPH_SLOTS, UF_PLAYER_GLYPH_SLOTS_ENABLED)
        return
    if verb in talents.COMMANDS:
        talents.execute(w, BitWriter, UF_PLAYER_MAX_TALENT_TIERS, UF_UNIT_LEVEL, verb, rest)
        return
    if verb == "repair-list":
        repair.report_damage(w, rest, UF_UNIT_NPC_FLAGS, UF_UNIT_FACTION, UF_PLAYER_INV_SLOTS,
                             (UF_ITEM_DURABILITY, UF_ITEM_MAX_DURABILITY), UF_PLAYER_COINAGE)
        return
    if verb == "inventory-state":
        if rest and rest != ["expiring"]:
            raise ValueError("usage: inventory-state [expiring]")
        durability = (UF_ITEM_DURABILITY, UF_ITEM_MAX_DURABILITY)
        result = inventory.snapshot(w, UF_PLAYER_INV_SLOTS, durability, UF_ITEM_EXPIRATION, expiring=bool(rest))
        session.emit_data(w, "inventory_state", result)
        return
    if verb == "bag-space":
        bag_space.execute(w, BitWriter, UF_PLAYER_INV_SLOTS, rest)
        return
    if verb == "item-stack":
        bags.consolidate(w, BitWriter, (UF_ITEM_DYNAMIC_FLAGS, UF_ITEM_EXPIRATION), rest)
        return
    if verb in bags.COMMANDS:
        bags.execute(w, verb, rest)
        return
    if verb in void_storage.COMMANDS:
        fields = (UF_PLAYER_FLAGS, UF_UNIT_NPC_FLAGS, UF_ITEM_ENCHANTMENT, UF_ITEM_DYNAMIC_FLAGS, UF_ITEM_EXPIRATION)
        w.void_storage.execute(w, BitWriter, packed_guid, fields, verb, rest)
        return
    if verb in barber.COMMANDS:
        positional, options = _kv_split(rest)
        fields = (UF_PLAYER_LOOK, UF_PLAYER_BYTES_2, UF_UNIT_BYTES_0, UF_UNIT_LEVEL)
        w.barber.execute(w, fields, verb, rest, positional, options)
        return
    if verb == "appearance":
        appearance.execute(w, UF_PLAYER_FLAGS, UF_UNIT_BYTES_2, rest)
        return
    if verb in transmog.COMMANDS or verb == transmog_profiles.COMMAND:
        fields = (UF_PLAYER_INV_SLOTS, UF_PLAYER_VISIBLE_ITEMS, UF_UNIT_NPC_FLAGS, UF_PLAYER_FLAGS)
        if verb == transmog_profiles.COMMAND:
            transmog_profiles.execute(w, BitWriter, packed_guid, fields, args_cli, rest)
        else:
            transmog.execute(w, BitWriter, packed_guid, fields, verb, rest)
        return
    if verb in item_upgrades.COMMANDS:
        w.item_upgrades.execute(w, BitWriter, UF_PLAYER_INV_SLOTS, UF_UNIT_NPC_FLAGS, verb, rest)
        return
    if verb in reforging.COMMANDS:
        fields = (UF_PLAYER_INV_SLOTS, UF_UNIT_NPC_FLAGS, UF_PLAYER_COINAGE, UF_ITEM_ENCHANTMENT,
                  UF_ITEM_PROPERTY_SEED, UF_ITEM_RANDOM_PROPERTIES)
        w.reforging.execute(w, BitWriter, packed_guid, fields, verb, rest)
        return
    if verb in enchantments.COMMANDS:
        w.enchantments.execute(w, BitWriter, (UF_PLAYER_INV_SLOTS, UF_ITEM_ENCHANTMENT, UF_UNIT_LEVEL,
                                             UF_ITEM_SPELL_CHARGES), verb, rest)
        return
    if verb in item_sockets.COMMANDS:
        w.item_sockets.execute(w, BitWriter, UF_PLAYER_INV_SLOTS, UF_ITEM_ENCHANTMENT, verb, rest, level_field=UF_UNIT_LEVEL)
        return
    if verb == "object-read":
        story_journal.emit_story(w, "object_read", w.reading.read_object(w, packed_guid, rest))
        return
    if verb == "item-read":
        w.reading.execute(w, BitWriter, packed_guid, rest)
        return
    if verb == "set-bonuses":
        item_sets.execute(w, BitWriter, UF_PLAYER_INV_SLOTS, UF_PLAYER_SKILLS, rest)
        return
    if verb == "item-info":
        item_info.execute(w, BitWriter, UF_PLAYER_INV_SLOTS, UF_ITEM_DYNAMIC_FLAGS, UF_PLAYER_SKILLS, rest)
        return
    if verb in gear_sets.COMMANDS:
        w.gear_sets.execute(w, BitWriter, packed_guid, UF_PLAYER_INV_SLOTS, verb, line,
                            skills_field=UF_PLAYER_SKILLS)
        return
    if verb in equipment.COMMANDS:
        positional, options = _kv_split(rest)
        equipment.execute(w, BitWriter, UF_PLAYER_INV_SLOTS, verb, positional, options)
        return
    if verb in interrupts.COMMANDS:
        w.interrupts.execute(w, verb, rest, UF_UNIT_CHANNEL_SPELL)
        return
    if verb == "nearby-casts" or (verb == "cast-state" and rest):
        unit_casts.execute(w, verb, rest, UF_UNIT_CHANNEL_OBJECT, UF_UNIT_CHANNEL_SPELL)
        return
    if verb in ("cast-state", "cast-stop"):
        w.play.cast_control.execute(w, verb, rest)
        return
    if verb == "cast-move":
        cast_move.execute(w, nav_module(), rest, *_kv_split(rest))
        return
    if verb == "cast-confirm":
        w.casts.execute(w, rest)
        return
    if verb in conjured_food.COMMANDS:
        conjured_food.execute(w, verb, rest, *_kv_split(rest), UF_UNIT_LEVEL, UF_GO_CREATED_BY)
        return
    if verb in refreshments.COMMANDS:
        positional, options = _kv_split(rest)
        refreshments.execute(w, UF_UNIT_LEVEL, verb, positional, options)
        return
    if verb == "death-gate":
        w.play.death_gate.execute(w, rest, UF_GO_CREATED_BY)
        return
    if verb == "transcendence":
        transcendence.execute(w, rest, *_kv_split(rest), UF_UNIT_CREATED_BY)
        return
    if verb == "health-funnel":
        health_funnel.execute(w, rest, *_kv_split(rest), UF_UNIT_SUMMON)
        return
    if verb == "warlock-dismiss":
        warlock_summon.execute(w, rest, *_kv_split(rest), UF_UNIT_SUMMON)
        return
    if verb in creature_charm.SPELLS:
        creature_charm.execute(w, verb, rest, *_kv_split(rest), UF_UNIT_CHARM, UF_UNIT_CHARMED_BY,
                               UF_UNIT_SUMMON, UF_UNIT_LEVEL)
        return
    if verb == "masters-call":
        masters_call.execute(w, rest, *_kv_split(rest), UF_UNIT_SUMMON)
        return
    if verb == "disengage":
        disengage.execute(w, rest, *_kv_split(rest), nav_module())
        return
    if verb == "blink":
        blink.execute(w, rest, *_kv_split(rest))
        return
    if verb == "demonic-circle":
        demonic_circle.execute(w, rest, *_kv_split(rest), UF_GO_CREATED_BY)
        return
    if verb == "demonic-gateway":
        fields = demonic_gateway.Fields(UF_UNIT_SUMMONED_BY, UF_UNIT_CREATED_BY, UF_UNIT_NPC_FLAGS)
        demonic_gateway.execute(w, rest, *_kv_split(rest), fields)
        return
    if verb in ally_defense.SPELLS:
        ally_defense.execute(w, verb, rest, *_kv_split(rest))
        return
    if verb == "storm-earth-fire":
        fields = storm_earth_fire.Fields(UF_UNIT_TARGET, UF_UNIT_SUMMONED_BY, UF_UNIT_CREATED_BY)
        storm_earth_fire.execute(w, rest, *_kv_split(rest), fields, REACTION_FIELDS)
        return
    if verb == "zen-meditation":
        zen_meditation.execute(w, rest, *_kv_split(rest))
        return
    if verb == "void-ray":
        void_ray.execute(w, rest, *_kv_split(rest), UF_OBJECT_END, REACTION_FIELDS)
        return
    if verb == "burning-rush":
        burning_rush.execute(w, rest, *_kv_split(rest), BitWriter)
        return
    if verb == "hellfire":
        hellfire.execute(w, rest, *_kv_split(rest), BitWriter, (UF_UNIT_POWER, UF_UNIT_MAX_POWER), UF_OBJECT_END, REACTION_FIELDS)
        return
    if verb == "immolate":
        immolate.execute(w, rest, *_kv_split(rest), UF_OBJECT_END, REACTION_FIELDS)
        return
    if verb == "rain-of-fire":
        rain_of_fire.execute(w, rest, *_kv_split(rest), UF_OBJECT_END, REACTION_FIELDS)
        return
    if verb in ember_builders.SPELLS:
        terrain = nav_module() if any(arg.startswith("move=") for arg in rest) else None
        ember_builders.execute(w, verb, rest, *_kv_split(rest), UF_OBJECT_END, REACTION_FIELDS, terrain)
        return
    if verb == "chaos-bolt":
        chaos_bolt.execute(w, rest, *_kv_split(rest), UF_OBJECT_END, REACTION_FIELDS)
        return
    if verb == "imp-swarm":
        imp_swarm.execute(w, rest, *_kv_split(rest), (UF_UNIT_SUMMONED_BY, UF_UNIT_CREATED_BY), REACTION_FIELDS)
        return
    if verb == "doom":
        doom.execute(w, rest, *_kv_split(rest), UF_OBJECT_END, REACTION_FIELDS,
                     (UF_UNIT_SUMMONED_BY, UF_UNIT_CREATED_BY))
        return
    if verb == "mortal-coil":
        mortal_coil.execute(w, rest, *_kv_split(rest), REACTION_FIELDS)
        return
    if verb == "shadowfury":
        shadowfury.execute(w, rest, *_kv_split(rest), REACTION_FIELDS)
        return
    if verb == "shadow-bolt":
        shadow_bolt.execute(w, rest, *_kv_split(rest), UF_OBJECT_END,
                            (UF_UNIT_SUMMONED_BY, UF_UNIT_CREATED_BY), REACTION_FIELDS)
        return
    if verb == "soul-fire":
        soul_fire.execute(w, rest, *_kv_split(rest), UF_OBJECT_END, REACTION_FIELDS)
        return
    if verb == "hand-of-guldan":
        hand_of_guldan.execute(w, rest, *_kv_split(rest), UF_UNIT_POWER, REACTION_FIELDS)
        return
    if verb == "metamorphosis":
        metamorphosis.execute(w, rest, *_kv_split(rest), BitWriter,
                              (UF_UNIT_POWER, UF_UNIT_MAX_POWER), REACTION_FIELDS)
        return
    if verb == "dark-soul":
        dark_soul.execute(w, rest, *_kv_split(rest))
        return
    if verb == "haunt":
        haunt.execute(w, rest, *_kv_split(rest), UF_UNIT_POWER, REACTION_FIELDS)
        return
    if verb == "shadowburn":
        shadowburn.execute(w, rest, *_kv_split(rest), (UF_UNIT_POWER, UF_UNIT_MAX_POWER), REACTION_FIELDS)
        return
    if verb == "havoc":
        havoc.execute(w, rest, *_kv_split(rest), REACTION_FIELDS)
        return
    if verb == "affliction-dots":
        affliction_dots.execute(w, rest, *_kv_split(rest), UF_OBJECT_END, REACTION_FIELDS)
        return
    if verb == "seed-of-corruption":
        w.play.seed_of_corruption.execute(w, rest, *_kv_split(rest), UF_OBJECT_END, REACTION_FIELDS)
        return
    if verb == "soul-swap":
        w.play.soul_swap.execute(w, rest, *_kv_split(rest), UF_UNIT_POWER, REACTION_FIELDS)
        return
    if verb == "fire-and-brimstone":
        brimstone.execute(w, rest, *_kv_split(rest), BitWriter, (UF_UNIT_POWER, UF_UNIT_MAX_POWER), REACTION_FIELDS)
        return
    if verb == "ember-tap":
        ember_tap.execute(w, rest, *_kv_split(rest), (UF_UNIT_POWER, UF_UNIT_MAX_POWER))
        return
    if verb == "life-tap":
        life_tap.execute(w, rest, *_kv_split(rest), (UF_UNIT_POWER, UF_UNIT_MAX_POWER))
        return
    if verb in affliction_channels.SPELLS:
        affliction_channels.execute(w, verb, rest, *_kv_split(rest), (UF_UNIT_POWER, UF_UNIT_MAX_POWER), REACTION_FIELDS)
        return
    if verb == "drain-life":
        drain_life.execute(w, rest, *_kv_split(rest), REACTION_FIELDS)
        return
    if verb == "touch-of-karma":
        touch_of_karma.execute(w, rest, *_kv_split(rest), REACTION_FIELDS)
        return
    if verb == "paladin-hand":
        paladin_hand.execute(w, rest, *_kv_split(rest), UF_UNIT_TARGET)
        return
    if verb == "distract":
        distract.execute(w, rest, *_kv_split(rest), REACTION_FIELDS, UNIT_FLAG_IN_COMBAT)
        return
    if verb in area_knockback.SPELLS:
        area_knockback.execute(w, verb, rest, *_kv_split(rest), REACTION_FIELDS)
        return
    if verb in grip.COMMANDS:
        grip.execute(w, verb, rest, *_kv_split(rest))
        return
    if verb == "taunt":
        taunt.execute(w, rest, *_kv_split(rest), UF_UNIT_TARGET)
        return
    if verb == "war-banner":
        fields = war_banners.Fields(UF_UNIT_SUMMONED_BY, UF_UNIT_CREATED_BY, UF_UNIT_TARGET)
        war_banners.execute(w, rest, *_kv_split(rest), fields)
        return
    if verb in concealment.SPELLS:
        concealment.execute(w, verb, rest, *_kv_split(rest), UNIT_FLAG_IN_COMBAT)
        return
    if verb == "combat-escape":
        combat_escape.execute(w, rest, *_kv_split(rest))
        return
    if verb == "raid-debuff":
        raid_debuffs.execute(w, rest, *_kv_split(rest), UF_UNIT_TARGET)
        return
    if verb == "symbiosis":
        symbiosis.execute(w, rest, *_kv_split(rest))
        return
    if verb == "raid-buff":
        raid_buffs.execute(w, rest, *_kv_split(rest))
        return
    if verb == "raid-defense":
        raid_defense.execute(w, rest, *_kv_split(rest))
        return
    if verb == "wild-mushroom":
        wild_mushroom.execute(w, rest, *_kv_split(rest), (UF_UNIT_SUMMONED_BY, UF_UNIT_CREATED_BY))
        return
    if verb in ground_protection.SPELLS:
        ground_protection.execute(w, verb, rest, *_kv_split(rest), UF_UNIT_FACTION)
        return
    if verb == "rune-of-power":
        w.play.rune_of_power.execute(w, rest, *_kv_split(rest))
        return
    if verb == "lightwell":
        lightwell.execute(w, rest, *_kv_split(rest), (UF_UNIT_SUMMONED_BY, UF_UNIT_CREATED_BY))
        return
    if verb == "lights-hammer":
        lights_hammer.execute(w, rest, *_kv_split(rest), (UF_UNIT_SUMMONED_BY, UF_UNIT_CREATED_BY), UF_UNIT_FACTION)
        return
    if verb == "holy-prism":
        holy_prism.execute(w, rest, *_kv_split(rest), UF_UNIT_FACTION)
        return
    if verb == "solar-beam":
        solar_beam.execute(w, rest, *_kv_split(rest), UF_UNIT_CHANNEL_SPELL, UF_UNIT_FACTION)
        return
    if verb == "ring-of-frost":
        ring_of_frost.execute(w, rest, *_kv_split(rest), (UF_UNIT_SUMMONED_BY, UF_UNIT_CREATED_BY), UF_UNIT_FACTION)
        return
    if verb == "smoke-bomb":
        smoke_bomb.execute(w, rest, *_kv_split(rest))
        return
    if verb == "hunter-traps":
        hunter_traps.execute(w, BitWriter, UF_GO_CREATED_BY, (UF_UNIT_SUMMONED_BY, UF_UNIT_CREATED_BY),
                             rest, *_kv_split(rest))
        return
    if verb == "rogue-poisons":
        rogue_poisons.execute(w, rest, *_kv_split(rest))
        return
    if verb == "dark-bargain":
        dark_bargain.execute(w, rest, *_kv_split(rest))
        return
    if verb == "sacrificial-pact":
        sacrificial_pact.execute(w, rest, *_kv_split(rest), UF_UNIT_SUMMON)
        return
    if verb == "twilight-ward":
        twilight_ward.execute(w, rest, *_kv_split(rest), UF_OBJECT_END)
        return
    if verb == "unending-resolve":
        unending_resolve.execute(w, rest, *_kv_split(rest))
        return
    if verb == "deterrence":
        deterrence.execute(w, rest, *_kv_split(rest))
        return
    if verb == "spell-reflect":
        spell_reflection.execute(w, rest, *_kv_split(rest))
        return
    if verb == "raid-haste":
        raid_haste.execute(w, rest, *_kv_split(rest))
        return
    if verb == "intervene":
        intervene.execute(w, rest, *_kv_split(rest))
        return
    if verb == "leap-of-faith":
        leap_of_faith.execute(w, rest, *_kv_split(rest))
        return
    if verb == "healthstone":
        healthstone.execute(w, rest, *_kv_split(rest), UF_GO_CREATED_BY, UF_ITEM_SPELL_CHARGES)
        return
    if verb == "mage-travel":
        mage_travel.execute(w, rest, *_kv_split(rest), UF_GO_CREATED_BY)
        return
    if verb == "zen-pilgrimage":
        w.play.zen_pilgrimage.execute(w, rest, *_kv_split(rest))
        return
    if verb == "unstuck":
        _, options = _kv_split(rest)
        unstuck.execute(w, rest, options)
        return
    if verb == "hearthstone":
        positional, options = _kv_split(rest)
        hearthstone.execute(w, positional, options)
        return
    if verb == "use-item-confirm":
        positional, options = _kv_split(rest)
        item_use.execute(w, UF_PLAYER_INV_SLOTS, positional, options)
        return
    if verb == "bg-resurrect":
        w.play.battleground_revive.execute(w, BitWriter, packed_guid, rest)
        return
    if verb in death_recovery.COMMANDS:
        positional, options = _kv_split(rest)
        w.play.death.execute(w, verb, positional, options)
        return
    if verb in auto_repeat.COMMANDS:
        w.play.auto_repeat.execute(w, verb, rest)
        return
    if verb in melee.COMMANDS:
        w.play.melee.execute(w, verb, rest)
        return
    if verb == "threat":
        w.play.threat.execute(w, rest, UF_UNIT_TARGET)
        return
    if verb == "combat-log":
        positional, options = _kv_split(rest)
        w.combat_log.execute(w, positional, options)
        return
    if verb == "rotation-preview":
        session.emit_data(w, "rotation_preview", rotation.preview(w, rest, UF_OBJECT_END))
        return
    if verb == "spell-focus":
        from wowcli.gameplay import spell_focus
        spell_focus.execute(w, rest)
        return
    if verb == "spell-info":
        spell_info.execute(w, rest, UF_OBJECT_END)
        return
    if verb == "spell-cost":
        w.play.combat.spell_costs.execute(w, rest, UF_OBJECT_END)
        return
    if verb == "spell-charges":
        positional, options = _kv_split(rest)
        w.spell_charges.execute(w, positional, options)
        return
    if verb == "cooldown-modifiers":
        session.emit_data(w, "cooldown_modifiers", w.play.combat.query_modifiers(w, rest))
        return
    if verb == "cooldowns":
        positional, options = _kv_split(rest)
        if positional or len(options) > 1 or options.keys() - {"item", "spell"}:
            raise ValueError("usage: cooldowns [item=ID|spell=ID]")
        ids = {key + "_id": int(value) for key, value in options.items()}
        if any(value <= 0 for value in ids.values()):
            raise ValueError("cooldown filter IDs must be positive")
        snapshot = w.play.combat.cooldown_snapshot(w.char_guid, catalog=w.client_catalog, **ids)
        session.emit_data(w, "cooldowns", snapshot)
        return
    if verb == "tremor-totem":
        tremor_totem.execute(w, rest, *_kv_split(rest))
        return
    if verb == "windwalk-totem":
        windwalk_totem.execute(w, rest, *_kv_split(rest))
        return
    if verb == "capacitor-totem":
        w.play.capacitor_totem.execute(w, rest, *_kv_split(rest))
        return
    if verb == "earth-totem":
        earth_totem.execute(w, rest, *_kv_split(rest))
        return
    if verb in totems.COMMANDS:
        w.play.totems.execute(w, packed_guid, verb, rest)
        return
    if verb in healing_auras.SPELLS:
        w.play.healing_auras[verb].execute(w, rest, *_kv_split(rest))
        return
    if verb == "uplift":
        uplift.execute(w, rest, *_kv_split(rest), UF_UNIT_POWER, UF_OBJECT_END)
        return
    if verb == "void-shift":
        void_shift.execute(w, rest, *_kv_split(rest))
        return
    if verb == "cold-snap":
        cold_snap.execute(w, rest, *_kv_split(rest))
        return
    if verb == "atonement":
        atonement.execute(w, rest, *_kv_split(rest), UF_UNIT_FACTION)
        return
    if verb == "group-heal":
        group_healing.execute(w, rest, *_kv_split(rest))
        return
    if verb == "ground-heal":
        ground_healing.execute(w, rest, *_kv_split(rest))
        return
    if verb == "channel-heal":
        w.play.channel_healing.execute(w, rest, *_kv_split(rest))
        return
    if verb == "frozen-orb":
        frozen_orb.execute(w, rest, *_kv_split(rest), (UF_UNIT_SUMMONED_BY, UF_UNIT_CREATED_BY))
        return
    if verb == "mirror-image":
        mirror_image.execute(w, rest, *_kv_split(rest), (UF_UNIT_SUMMONED_BY, UF_UNIT_CREATED_BY))
        return
    if verb == "alter-time":
        w.play.alter_time.execute(w, rest, *_kv_split(rest))
        return
    if verb == "evocation":
        w.play.evocation.execute(w, rest, *_kv_split(rest))
        return
    if verb in damage_shields.COMMANDS:
        damage_shields.execute(w, verb, rest, *_kv_split(rest))
        return
    if verb in ("heal", "heals"):
        healing.execute(w, verb, rest, *_kv_split(rest))
        return
    if verb in ("crowd-control", "crowd-control-state"):
        crowd_control.execute(w, verb, rest, *_kv_split(rest), UNIT_FLAG_IN_COMBAT)
        return
    if verb == "mass-dispel":
        mass_dispel.execute(w, rest, *_kv_split(rest), UF_UNIT_TARGET)
        return
    if verb in ("dispel", "dispels", "cleanse"):
        w.dispels.execute(w, verb, rest)
        return
    if verb == "runes":
        w.play.runes.execute(w, rest)
        return
    if verb == "combo-points":
        w.play.combo_points.execute(w, rest)
        return
    if verb == "control-state":
        w.play.control.execute(w, rest)
        return
    if verb == "auras":
        auras.execute(w, rest)
        return
    if verb == "aura-cancel":
        aura_cancel.execute(w, BitWriter, rest)
        return
    if verb == "combat-state":
        if len(rest) > 1:
            raise ValueError("usage: combat-state [GUID]")
        guid = int(rest[0], 0) if rest else w.char_guid
        if guid != w.char_guid and guid not in w.play.objs:
            raise ValueError("target GUID is outside the client's current view")
        result = w.play.combat.snapshot(guid)
        if guid == w.char_guid:
            result["last_cast_failure"] = w.play.combat.last_cast_failure
            result["combo_points"] = w.play.combo_points.snapshot(w)
            if w.play.char_class == runes.DEATH_KNIGHT:
                result["runes"] = w.play.runes.snapshot(w)
        session.emit_data(w, "combat_state", result)
        return
    if verb == "quest-choice":
        w.quest_choice.execute(w, rest)
        return
    if verb == "quest-journal":
        w.quest_progress.journal(w, rest)
        return
    if verb == "quest-history":
        _, options = _kv_split(rest)
        w.quest_progress.history(w, rest, options)
        return
    if verb == "quest-track":
        w.quest_progress.track(w, rest)
        return
    if verb in escort.COMMANDS:
        positional, options = _kv_split(rest)
        escort.execute(w, verb, positional, options)
        return
    if verb == "vehicle-state":
        if rest:
            raise ValueError("vehicle-state does not take arguments")
        session.emit_data(w, "vehicle_state", vehicles.state(w, UF_OBJECT_END))
        return
    if verb == "vehicle-cooldowns":
        session.emit_data(w, "vehicle_cooldowns", vehicles.cooldowns(w, rest))
        return
    if verb == "vehicle-seats":
        vehicles.seat_layout(w, rest)
        return
    if verb == "vehicle-board":
        vehicles.board_player(w, packed_guid, UNIT_FLAG_IN_COMBAT, rest)
        return
    if verb == "vehicle-eject":
        vehicles.eject_passenger(w, packed_guid, *_kv_split(rest))
        return
    if verb == "vehicle-seat":
        vehicles.switch_seat(w, packed_guid, rest)
        return
    if verb == "quest-starters":
        _, options = _kv_split(rest)
        quest_items.starters(w, BitWriter, rest, options)
        return
    if verb == "quest-from-item":
        quest_items.from_item(w, BitWriter, *_kv_split(rest))
        return
    if verb in quest_items.COMMANDS:
        positional, options = _kv_split(rest)
        quest_items.execute(w, verb, positional, options, rest)
        return
    if verb in quest_sharing.COMMANDS:
        w.quest_sharing.execute(w, verb, rest)
        return
    if verb == "quest-dialog":
        quest_dialog.execute(w, rest)
        return
    if verb == "quest-reward-compare":
        quest_rewards.compare_offer(w, BitWriter, rest, UF_PLAYER_INV_SLOTS, UF_PLAYER_SKILLS)
        return
    if verb in quest_rewards.COMMANDS:
        quest_rewards.execute(w, verb, rest, UF_PLAYER_COINAGE)
        return
    if verb == story_journal.COMMAND:
        story_journal.execute(w, line)
        return
    if verb == quest_focus.COMMAND:
        quest_focus.execute(w, BitWriter, args_cli, rest)
        return
    if verb == places.COMMAND:
        places.execute(w, args_cli, line, lambda command: run_verb(w, args_cli, command, strict=strict))
        return
    if verb == quest_region.COMMAND:
        quest_region.execute(w, BitWriter, UF_PLAYER_EXPLORED_ZONES, rest)
        return
    if verb in quests.COMMANDS:
        try:
            w.quest_discovery.execute(w, BitWriter, verb, rest, nav_module() if verb in {"quest-go", "quest-route"} else None)
        except (ValueError, IndexError, struct.error, RuntimeError) as exc:
            w.emit("quest_command_error", command=verb, reason=json.dumps(str(exc)))
            raise SystemExit(str(exc)) from None
        return
    if verb in gossip.COMMANDS:
        w.conversation.execute(w, BitWriter, packed_guid, verb, line)
        return
    if verb in services.COMMANDS:
        w.npc_services.execute(w, packed_guid, UF_UNIT_NPC_FLAGS, verb, rest)
        return
    if verb in black_market.COMMANDS:
        w.black_market.execute(w, packed_guid, UF_UNIT_NPC_FLAGS, verb, rest)
        return
    if verb == "auction-notices":
        w.auction_notices.execute(w, rest)
        return
    if verb == auction_scan.COMMAND:
        auction_scan.execute(w, packed_guid, UF_UNIT_NPC_FLAGS, *_kv_split(rest))
        return
    if verb == auction.COMMAND:
        positional, options = _kv_split(rest)
        auction.execute(w, packed_guid, BitWriter, UF_UNIT_NPC_FLAGS, positional, options)
        return
    if verb in auction_buyer.COMMANDS:
        positional, options = _kv_split(rest)
        auction_buyer.execute(w, packed_guid, BitWriter, UF_UNIT_NPC_FLAGS, verb, positional, options)
        return
    if verb in auction_sales.COMMANDS:
        positional, options = _kv_split(rest)
        auction_sales.execute(w, packed_guid, BitWriter, UF_UNIT_NPC_FLAGS, verb, positional, options)
        return
    if verb == "vendor-exchange":
        vendor_exchange.execute(w, UF_UNIT_NPC_FLAGS, rest)
        return
    if verb in vendor_refunds.COMMANDS:
        vendor_refunds.execute(w, packed_guid, UF_ITEM_DYNAMIC_FLAGS, rest)
        return
    if verb in merchant.COMMANDS:
        merchant.execute(w, packed_guid, BitWriter, UF_UNIT_NPC_FLAGS, UF_PLAYER_COINAGE,
                         UF_PLAYER_BUYBACK_PRICE, verb, rest)
        return
    if verb == "minimap-tracking":
        minimap_tracking.execute(w, BitWriter, UF_MINIMAP_TRACKING, rest)
        return
    if verb in gathering.COMMANDS:
        fields = gathering.Fields(UF_GO_BYTES_1, UF_GO_FLAGS, UF_PLAYER_COINAGE, UF_PLAYER_SKILLS, UF_UNIT_LEVEL)
        gathering.execute(w, BitWriter, fields, verb, rest, *_kv_split(rest))
        return
    if verb == "fish-tackle":
        fields = fish_tackle.Fields(UF_PLAYER_INV_SLOTS, UF_ITEM_ENCHANTMENT, UF_UNIT_LEVEL, UF_ITEM_SPELL_CHARGES,
                                  UF_PLAYER_SKILLS, UF_ITEM_DURABILITY, UF_ITEM_MAX_DURABILITY)
        fish_tackle.execute(w, BitWriter, fields, rest, *_kv_split(rest))
        return
    if verb in fishing.COMMANDS:
        w.fishing.execute(w, BitWriter, UF_PLAYER_COINAGE, verb, rest)
        return
    if verb == "wrap-gift":
        positional, options = _kv_split(rest)
        gifts.execute(w, BitWriter, UF_ITEM_DYNAMIC_FLAGS, UF_ITEM_GIFT_CREATOR, rest, positional, options)
        return
    if verb == "pickpocket":
        positional, options = _kv_split(rest)
        pickpocket.execute(w, BitWriter, UF_PLAYER_COINAGE, rest, positional, options)
        return
    if verb in {"lockpick", "locked-chests"}:
        positional, options = _kv_split(rest)
        lockpicking.execute(w, BitWriter, UF_ITEM_DYNAMIC_FLAGS, verb, rest, positional, options)
        return
    if verb == "open-item":
        positional, options = _kv_split(rest)
        loot.open_item(w, BitWriter, UF_ITEM_DYNAMIC_FLAGS, positional, options)
        return
    if verb in loot.COMMANDS:
        loot.execute(w, BitWriter, verb, rest, UF_PLAYER_COINAGE)
        return
    if verb in trade.COMMANDS:
        trade.execute(w, packed_guid, verb, rest, UF_PLAYER_COINAGE, enchant_field=UF_ITEM_ENCHANTMENT,
                      item_fields=(UF_ITEM_DYNAMIC_FLAGS, UF_ITEM_CREATE_PLAYED_TIME))
        return
    if verb == "mail-send":
        mail_send.execute(w, BitWriter, line, UF_PLAYER_COINAGE)
        return
    if verb in mail.COMMANDS:
        positional, options = _kv_split(rest)
        mail.execute(w, packed_guid, verb, positional, options, UF_PLAYER_COINAGE)
        return
    if verb in bank_moves.COMMANDS:
        fields = (UF_PLAYER_BYTES_2, UF_PLAYER_INV_SLOTS, UF_CONTAINER_NUM_SLOTS, UF_ITEM_DYNAMIC_FLAGS)
        bank_moves.execute(w, packed_guid, BitWriter, UF_UNIT_NPC_FLAGS, fields, rest)
        return
    if verb in bank.COMMANDS:
        fields = (UF_PLAYER_BYTES_2, UF_PLAYER_INV_SLOTS, UF_CONTAINER_NUM_SLOTS)
        bank.execute(w, packed_guid, UF_UNIT_NPC_FLAGS, verb, rest, fields)
        return
    if verb == "pet-battle-log":
        session.emit_data(w, "pet_battle_log", w.wild_battle.log.recent(w.wild_battle, rest))
        return
    if verb == "pet-battle-state":
        if rest:
            raise ValueError("usage: pet-battle-state")
        session.emit_data(w, "pet_battle_snapshot", pet_battle_view.snapshot(w))
        return
    if verb == "pet-battle-preview":
        result = wild_pets.preview(w, ByteReader, UF_UNIT_WILD_BATTLE_PET_LEVEL, rest)
        session.emit_data(w, "pet_battle_preview", result)
        return
    if verb == "pet-battle-find":
        result = wild_pets.find(w, UF_UNIT_WILD_BATTLE_PET_LEVEL, *_kv_split(rest))
        session.emit_data(w, "pet_battle_find", result)
        return
    if verb in pet_battle.COMMANDS:
        try:
            if verb == "pet-battle-start":
                guid, position = wild_pets.approach(w, rest)
                w.wild_battle.start(w, ByteReader, BitWriter, guid, position)
            else:
                w.wild_battle.move(w, ByteReader, BitWriter, verb, rest)
        except (ValueError, struct.error, IndexError) as exc:
            w.emit("pet_battle_error", command=verb, reason=json.dumps(str(exc)))
            raise SystemExit(str(exc)) from None
        return

    if verb == "pet-attack-confirm":
        result = pet_orders.attack(w, rest, UF_UNIT_TARGET)
        session.emit_data(w, "pet_attack_result", result)
        return
    if verb == "pet-cast-confirm":
        session.emit_data(w, "pet_cast_result", pet_casting.execute(w, rest, UF_UNIT_SUMMON))
        return
    if verb == "pet-stop":
        session.emit_data(w, "pet_stop", pet_actions.stop_attack(w, packed_guid, UF_UNIT_TARGET, rest))
        return
    if verb in hunter_pets.COMMANDS or verb in hunter_care.COMMANDS or verb in pet_actions.COMMANDS or verb == "pet-move":
        fields = (UF_UNIT_SUMMON, UF_UNIT_PET_NUMBER, UF_UNIT_LEVEL, UF_UNIT_NPC_FLAGS)
        if verb == "pet-move":
            session.emit_data(w, "pet_move_result", pet_orders.move(w, fields, rest))
        elif verb in pet_actions.COMMANDS:
            pet_actions.execute(w, fields, packed_guid, verb, rest)
        elif verb in hunter_care.COMMANDS:
            w.hunter_care.execute(w, packed_guid, BitWriter, fields, UF_UNIT_BYTES_2, verb, line)
        else:
            w.hunter_pets.execute(w, packed_guid, fields, verb, rest, UF_OBJECT_END, UF_UNIT_TARGET)
        return

    if verb in pet_care.COMMANDS:
        pet_care.execute(w, ByteReader, packed_guid, UF_PLAYER_FLAGS, UF_UNIT_NPC_FLAGS, verb, rest)
        return

    if verb == "pet-inspect":
        fields = (UF_UNIT_SUMMONED_BY, UF_UNIT_CREATED_BY, UF_UNIT_BATTLE_PET_COMPANION_GUID)
        session.emit_data(w, "pet_inspect", w.companion_names.inspect(w, fields, rest))
        return
    if verb in pet_collection.COMMANDS:
        fields = (UF_UNIT_CRITTER, UF_UNIT_BATTLE_PET_COMPANION_GUID)
        pet_collection.execute(w, ByteReader, packed_guid, BitWriter, fields, verb, line)
        return

    if verb in pet_learning.COMMANDS:
        pet_learning.execute(w, ByteReader, packed_guid, UF_ITEM_STACK, UF_UNIT_LEVEL, verb, rest)
        return

    if verb == "pet-changes":
        session.emit_data(w, "pet_changes", w.pet_changes.query(rest))
        return

    if verb == pet_collection_gaps.COMMAND:
        pet_collection_gaps.execute(w, ByteReader, rest)
        return
    if verb == pet_presets.COMMAND:
        pet_presets.execute(w, ByteReader, packed_guid, BitWriter, args_cli, rest)
        return
    if verb in battle_pet.COMMANDS:
        battle_pet.execute(w, ByteReader, packed_guid, verb, rest)
        return

    if verb in PLAY_VERBS:
        play_args = shlex.split(line)[1:] if verb == "talk" else rest
        if run_play_verb(w, args_cli, verb, play_args):
            return
    if verb in raid_roster.COMMANDS:
        raid_roster.execute(w, BitWriter, verb, rest)
        return
    if verb == "follow-member":
        follow_member.execute(w, rest, *_kv_split(rest))
        return
    if verb in targeting.COMMANDS:
        reaction_view = reactions.Reactions(w, REACTION_FIELDS) if verb == "target-state" else None
        targeting.execute(w, UF_UNIT_TARGET, verb, rest, reaction_view=reaction_view)
        return
    if verb in group_combat.COMMANDS:
        group_combat.execute(w, rest, UF_UNIT_TARGET, UNIT_FLAG_IN_COMBAT)
        return
    if verb in summoning.COMMANDS:
        summoning.execute(w, verb, rest, *_kv_split(rest), UF_GO_CREATED_BY, UF_UNIT_TARGET)
        return
    if verb in playerbots.COMMANDS:
        playerbots.execute(w, verb, rest)
        return
    if verb in party.COMMANDS:
        party.execute(w, verb, rest)
        return

    def resolve(arg):
        g = w.resolve_target(arg)
        if g is None:
            log("verb %r: cannot resolve target %r" % (verb, arg))
        return g

    if verb == "expect-event":
        waiting.expect(w, rest, lambda command: run_verb(w, args_cli, command, strict=True))
    elif verb == "wait-for":
        result = waiting.execute(w, rest, *_kv_split(rest))
        if result["status"] == "timeout":
            log("wait-for %s timed out after %gs" % (result["expected"], result["timeout"]))
    elif verb == "wait-for-server-pos":
        # #209 round-6 rule: wait-for-server-pos <name> <x>,<y>,<z> [tol=10] [timeout=60]
        # Gates on the SERVER's own [PROBE] position for `name` (see wait_for_server_pos's
        # docstring above) instead of this client's self.pos. Fails fast (raises SystemExit,
        # ending the whole run) rather than silently proceeding to board/ride/walk-off steps
        # whose result would be meaningless if the server never actually saw `name` move there -
        # exactly what made S9 round 5's MoP-elevator and AC-boat "FAILs" master-position
        # artefacts instead of real bot-behaviour evidence.
        name = rest[0]
        tx, ty, tz = (float(v) for v in rest[1].split(","))
        tol = 10.0
        timeout = 60.0
        for tok in rest[2:]:
            if "=" in tok:
                k, v = tok.split("=", 1)
                if k == "tol":
                    tol = float(v)
                elif k == "timeout":
                    timeout = float(v)
        ok, smap, sx, sy, sz, dist = wait_for_server_pos(
            args_cli.server_log, name, tx, ty, tz, tol, timeout, w=w)
        if not ok:
            if sx is None:
                log("FAIL wait-for-server-pos: no [PROBE] %s line ever seen in %s within %.0fs "
                    "(is masterprobe on? is a grouped bot's AI actually ticking to piggy-back it?)"
                    % (name, args_cli.server_log, timeout))
            else:
                log("FAIL wait-for-server-pos: %s server-side pos (map=%s %.1f,%.1f,%.1f) never "
                    "within %.1fyd of target (%.1f,%.1f,%.1f) in %.0fs (last dist=%.1f) - the "
                    "server never accepted this client's movement; do not judge bot behaviour "
                    "from the rest of this run"
                    % (name, smap, sx, sy, sz, tol, tx, ty, tz, timeout, dist))
            raise SystemExit(3)
        log("wait-for-server-pos OK: %s server-side pos (map=%s %.1f,%.1f,%.1f) is within %.1fyd "
            "of target (%.1f,%.1f,%.1f)" % (name, smap, sx, sy, sz, tol, tx, ty, tz))
    elif verb == "wait-file":
        # wait-file <path> [timeout=S] (#206/#209 Phase 1): pump the session until a driver-side flag
        # file exists. Lets a driver sync a step to server state it polls itself (an elevator at its
        # landing, a zeppelin docked at the far stop) without the client logging out between phases.
        path = rest[0]
        timeout = 120.0
        for tok in rest[1:]:
            if tok.startswith("timeout="):
                timeout = float(tok.split("=", 1)[1])
        deadline = time.time() + timeout
        while time.time() < deadline and not os.path.exists(path):
            w.pump(0.2)
        log("wait-file %s %s" % (path, "seen" if os.path.exists(path) else "TIMED OUT after %.0fs" % timeout))
    elif verb == "soap":
        run_soap(args_cli, " ".join(rest))
    elif verb == "select":
        pass  # character selection happens before the script runs
    elif verb == "loot-method":
        loot_method.execute(w, rest)
    elif verb in ("say", "party", "raid-chat"):
        chat_type = "raid" if verb == "raid-chat" else verb
        w.send_chat(chat_type, " ".join(rest))
    elif verb == "guild-chat":
        w.send_chat("guild", " ".join(rest))
    elif verb in channels.COMMANDS:
        w.channels.execute(w, verb, line.strip())
    elif verb in guild.COMMANDS:
        w.guild.execute(w, BitWriter, (UF_OBJECT_DATA, UF_PLAYER_GUILD_RANK_ID, UF_PLAYER_GUILD_LEVEL), verb, rest)
    elif verb in calendar.COMMANDS:
        fields = (UF_OBJECT_DATA, UF_PLAYER_GUILD_RANK_ID, UF_PLAYER_GUILD_LEVEL)
        w.calendar.execute(w, BitWriter, fields, verb, line)
    elif verb in guild_finder.COMMANDS:
        fields = (UF_OBJECT_DATA, UF_PLAYER_GUILD_RANK_ID, UF_PLAYER_GUILD_LEVEL)
        w.guild_finder.execute(w, BitWriter, fields, UF_UNIT_LEVEL, verb, line)
    elif verb in guild_charter.COMMANDS:
        fields = (UF_OBJECT_DATA, UF_PLAYER_GUILD_RANK_ID, UF_PLAYER_GUILD_LEVEL)
        w.guild_charter.execute(w, BitWriter, packed_guid, fields, UF_UNIT_NPC_FLAGS, verb, line)
    elif verb in guild_admin.COMMANDS:
        fields = (UF_OBJECT_DATA, UF_PLAYER_GUILD_RANK_ID, UF_PLAYER_GUILD_LEVEL)
        w.guild_admin.execute(w, BitWriter, packed_guid, fields, verb, line)
    elif verb in guild_bank.COMMANDS:
        fields = (UF_OBJECT_DATA, UF_PLAYER_GUILD_RANK_ID, UF_PLAYER_GUILD_LEVEL)
        w.guild_bank.execute(w, BitWriter, packed_guid, fields, UF_PLAYER_COINAGE, verb, line)
    elif verb in guild_members.COMMANDS:
        fields = (UF_OBJECT_DATA, UF_PLAYER_GUILD_RANK_ID, UF_PLAYER_GUILD_LEVEL)
        w.guild_members.execute(w, BitWriter, packed_guid, fields, verb, line)
    # --- S1b (issue #172) ---------------------------------------------------
    elif verb == "setpos":
        # S9 (#206) elevator tooling gap: neither SMSG_MOVE_TELEPORT (near teleport, the
        # board_transport()/on_transport docstrings already flagged this) nor SMSG_NEW_WORLD
        # (cross-map worldport - checked freshly this round: the handler only reads map_id out
        # of the packet, body[4:8], and never touches self.pos at all) update this client's own
        # tracked position after a SOAP `.botscenario <name> teleport <map> x y z` - so a `walk`
        # right after one computes its heading from a stale pre-teleport self.pos and can head
        # off in the wrong direction entirely (confirmed live: a same-map .botscenario teleport
        # sent the client walking ~4000yd across the continent instead of the intended ~short
        # hop). `setpos <x>,<y>,<z>` sets self.pos directly from values the driver already knows
        # authoritatively (it just issued that exact SOAP teleport) - the same "trust the SOAP
        # reply, not client-side tracking" pattern `board`'s reply text already uses for the
        # masterprobe gap. No packet is sent; this only corrects local bookkeeping.
        x, y, z = (float(v) for v in rest[0].split(","))
        w.pos = (x, y, z)
        log("setpos -> local pos set to (%.2f, %.2f, %.2f)" % (x, y, z))
    elif verb == "goto":
        x, y, z = (float(v) for v in rest[0].split(","))
        w.move_goto(x, y, z)
    elif verb == "walk":
        # walk [speed=<yd/s>] x,y,z [x,y,z ...]  (speed= is optional, default 7.0; a driven vehicle can be faster)
        kvw = dict(t.split("=", 1) for t in rest if "=" in t)
        waypoints = [tuple(float(v) for v in tok.split(",")) for tok in rest if "=" not in tok]
        if any(len(point) != 3 or not all(map(math.isfinite, point)) for point in waypoints):
            raise ValueError("walk requires finite x,y,z waypoints")
        w.move_walk(waypoints, speed=float(kvw.get("speed", 7.0)))
    elif verb == "mover":
        # mover <npc|rawguid|off>: from now on move_stop/face/goto/walk send their MSG_MOVE_* for that guid instead
        # of the character - what a real client does while it drives a vehicle (the seated driver's m_mover is the
        # vehicle). `npc` = the guid cached by the last `npcguid <entry>` (the Hot Rod 34840 is a fresh spawn per use).
        if not rest or rest[0].lower() in ("off", "0", "none"):
            w.move_guid = None
            log("mover: off (movement packets carry the character guid)")
        else:
            g = w.obj_guid(rest[0])
            if not g:
                log("mover: need <npc|rawguid|off> (run `npcguid <entry>` first)")
                return
            w.move_guid = g
            log("mover: movement packets now carry guid %d" % g)
    elif verb == "face":
        # face <orientation> | face (no argument: toward the `npcguid` creature, if this client can see it)
        if rest:
            w.move_face(float(rest[0]))
        else:
            o = w.play.objs.get(int(w.harness_guid.get("npc", 0)))
            if o is not None and o.position():
                w.play.face(o.position())
            else:
                log("face: no orientation given and no visible `npcguid` creature")
    elif verb == "stop":
        w.move_stop()
    elif verb == "taxi":
        w.taxi(rest[0], rest[1], int(rest[2]) if len(rest) > 2 else None)
    elif verb == "quest-accept":
        w.quest_accept(int(rest[0]), int(rest[1]) if len(rest) > 1 else None)
    elif verb == "quest-complete":
        w.quest_complete(int(rest[0]), int(rest[1]) if len(rest) > 1 else None)
    elif verb == "quest-reward":
        w.quest_reward(int(rest[0]), int(rest[1]), int(rest[2]) if len(rest) > 2 else None)
    elif verb == "loot":
        w.loot_open(resolve(rest[0]) if rest else None)
    elif verb == "loot-all":
        if len(rest) > 1:
            raise ValueError("usage: loot-all [SECONDS]")
        loot.collect_all(w, BitWriter, float(rest[0]) if rest else 3.0, UF_PLAYER_COINAGE, keep_incomplete=True)
    elif verb == "release":
        # loot release when a guid is given or a loot window is open; spirit
        # release (CMSG_REPOP_REQUEST) otherwise - the spec reuses one verb
        # name for both (see the Loot and Death rows of section 5.3).
        if rest:
            w.loot_release(resolve(rest[0]))
        elif w.loot_state.source_guid:
            w.loot_release()
        else:
            w.release_spirit()
    elif verb in loot_rolls.COMMANDS:
        w.loot_rolls.execute(w, BitWriter, verb, rest)
    elif verb == "bg-join":
        w.bg_queues.join(w, rest, SOTA_BG_TYPE)
    elif verb == "arena-join":
        # arena-join <slot 0|1|2> [rated] [bmguid]: #570. MoP takes the slot only (every 5.4.8 arena queue is
        # rated, no battlemaster); the extra args are accepted and ignored so one driver line runs on both cores.
        w.queue_arena(int(rest[0]) if rest else 1)
    elif verb in battleground_queue.COMMANDS:
        w.bg_queues.execute(w, verb, rest)
    elif verb == "bg-leave":
        w.bg_leave()
    elif verb == "die":
        run_soap(args_cli, ".botscenario %s kill" % (w.char_name or ""))
    elif verb == "reclaim":
        w.reclaim_corpse()
    elif verb == "resurrect":
        w.play.party_resurrection.execute(w, rest, *_kv_split(rest), UF_CORPSE_OWNER, UF_CORPSE_FLAGS)
    elif verb == "soulstone":
        w.play.party_resurrection.soulstone(w, rest, *_kv_split(rest), UF_CORPSE_OWNER, UF_CORPSE_FLAGS)
    elif verb == "mass-resurrect":
        w.play.party_resurrection.mass(w, rest, *_kv_split(rest), UF_CORPSE_OWNER, UF_CORPSE_FLAGS)
    elif verb == "res-accept":
        w.play.party_resurrection.answer(w, rest, *_kv_split(rest))
    # --- S2 (issue #191) -----------------------------------------------------
    elif verb == "areatrigger":
        w.areatrigger(int(rest[0]), entered=int(rest[1]) if len(rest) > 1 else 1)
    elif verb == "board-walk":
        # board-walk <transportEntry> [seat]: harness-boards the player onto
        # the docked transport (SOAP `board`, same as the plain `board` verb),
        # then switches this client's own movement packets to
        # transport-relative so the server doesn't immediately knock it back
        # off (see WorldClient.board_transport's docstring for why).
        entry = int(rest[0])
        seat = int(rest[1]) if len(rest) > 1 else -1
        cmd = ".botscenario %s board %s" % (w.char_name or "", entry)
        log("SOAP %s:%d -> %r" % (args_cli.soap_host, args_cli.soap_port, cmd))
        try:
            status, payload = soap_command(args_cli.soap_host, args_cli.soap_port,
                                            args_cli.soap_user, args_cli.soap_pass, cmd)
        except OSError as exc:
            log("SOAP helper failed: %s" % exc)
            return
        log("SOAP HTTP %d: %s" % (status, payload.strip()[:300]))
        m = re.search(r"guid=(\d+)", payload)
        if not m:
            log("board-walk: no transport guid in the SOAP reply, aborting")
            return
        w.board_transport(int(m.group(1)), seat=seat)
    elif verb == "board-natural":
        # S9 owner requirement (#206): board-natural <guid> <lx> <ly> <lz> [seat] - the "walk-on"
        # acceptance path. Caller must already be standing (via a real move_walk/move_goto) at
        # the transport's live world position for this exact local offset; see
        # board_natural()'s docstring for where that guid/offset/position come from (a separate
        # scout character's `.botscenario <scout> transport ...` [TRANSPORT] placed line - never
        # `board`/`teleport` on this character).
        guid = int(rest[0])
        lx, ly, lz = (float(v) for v in rest[1:4])
        seat = int(rest[4]) if len(rest) > 4 else -1
        w.board_natural(guid, lx, ly, lz, seat=seat)
    elif verb == "leave-transport":
        w.leave_transport_natural()
    elif verb in ("duel", "duel-accept", "duel-cancel", "duel-forfeit", "duel-state"):
        w.duels.execute(w, verb, rest)
    elif verb == "use-item-on":
        # use-item-on <bag> <slot> <targetBag> <targetSlot> guid=<N> targetguid=<N>
        # the two real ObjectGuids can't be derived from bag/slot alone - see
        # use_item_on()'s docstring - so they're passed explicitly here.
        pos_args = [t for t in rest if "=" not in t]
        kv = dict(t.split("=", 1) for t in rest if "=" in t)
        bag, slot, tbag, tslot = (int(v) for v in pos_args[:4])
        item_guid = int(kv.get("guid", 0))
        target_guid = int(kv.get("targetguid", 0))
        if not item_guid or not target_guid:
            log("use-item-on: need guid=<item guid> and targetguid=<target item guid> "
                "(bag/slot alone can't be resolved to a guid client-side)")
            return
        w.use_item_on(bag, slot, item_guid, tbag, tslot, target_guid)
    elif verb == "cast":
        # cast <spellId> [targetGuid] - a real targeted CMSG_CAST_SPELL. With no target this is
        # the self-cast form used for mounting. The target is normally the raw guid text
        # out of the `npcguid` harness verb's SOAP reply ("guid=<N>"), already a full HighGuid-typed
        # value, so resolve_target() passes it through unchanged (> 0xFFFFFFFF).
        kvc = dict(t.split("=", 1) for t in rest if "=" in t)      # autoloot=1: loot-all after the cast
        rest = [t for t in rest if "=" not in t]
        if not 1 <= len(rest) <= 2:
            raise ValueError("usage: cast SPELL_ID [GUID] [item=mainhand|offhand|ENTRY]")
        if "item" in kvc:
            # cast SPELL item=mainhand|offhand|ENTRY: an item-targeted cast (runeforging a rune onto the weapon)
            me_ = w.play.me()
            ig = 0
            if me_ is not None:
                slot_ = {"main-hand": 15, "off-hand": 16}.get(equipment.slot_name(kvc["item"]))
                if slot_ is not None:
                    ig = me_.u64(UF_PLAYER_INV_SLOTS + 2 * slot_)
                else:
                    ig = next((g_ for _b, _s, g_, e_, _c in w.play.inventory() if e_ == int(kvc["item"])), 0)
            if not ig:
                log("cast %s: no item %s" % (rest[0], kvc["item"]))
                return
            w.cast(int(rest[0]), None, item_guid=ig)
            return
        if len(rest) > 1:
            key = rest[1].lower()
            if key == "pet":
                # the character's own summoned pet (UNIT_FIELD_SUMMON), e.g. `cast 2641 pet` (Dismiss Pet)
                me_ = w.play.me()
                g = me_.u64(UF_UNIT_SUMMON) if me_ else 0
                if not g:
                    log("cast %s: no pet out" % rest[0])
                    return
            elif key in ("npc", "corpse", "go"):
                # the guid cached by the `npcguid` / `nearcorpse` harness verb - the Hot Rod's
                # guid is generated fresh per spawn, so it cannot be hardcoded in a --step list
                # (same idiom taxi() uses, see its docstring).
                g = w.harness_guid.get(key)   # "go" = cached by `goguid <entry>` (#708)
                if not g:
                    log("cast %s: no cached %s guid - run `%s <entry>` first" % (rest[0], key, key))
                    return
            else:
                g = resolve(rest[1])
                if g is None:
                    raise ValueError("could not resolve the requested cast target")
        else:
            g = None
        w.cast(int(rest[0]), g)
        if kvc.get("autoloot", "0") not in ("0", ""):
            w.loot_all(float(kvc.get("lootwait", 3)))

    elif verb == "cast-at":
        # cast-at <spellId> <x> <y> <z> [elev=<f>] [speed=<f>] - ground-targeted CMSG_CAST_SPELL
        # (TARGET_FLAG_DEST_LOCATION), #513. Also accepts x,y,z as one comma-separated token.
        kv = dict(t.split("=", 1) for t in rest if "=" in t)
        pos = [t for t in rest[1:] if "=" not in t]
        if len(pos) == 1 and "," in pos[0]:
            pos = pos[0].split(",")
        if len(pos) != 3:
            log("cast-at: need <spellId> <x> <y> <z>")
            return
        w.cast(int(rest[0]), None, dest=tuple(float(v) for v in pos),
               elevation=float(kv["elev"]) if "elev" in kv else None,
               speed=float(kv["speed"]) if "speed" in kv else None)

    elif verb in ("cast-at-near", "tele-near"):
        # t438 (w76 vehicle legs). Both ask the server (`.botscenario <name> npcpos <entry>`, nearest live creature of that
        # entry to the CHARACTER - a seated player is at his vehicle's position) where something is *now*:
        #   cast-at-near <spellId> <entry> [dz=<f>]   ground-targeted CMSG_CAST_SPELL (cast-at) at that creature's position.
        #       L11: the Cyclone flies a 105-yd loop, so fixed sailor coordinates are out of the 100-yd Lightning Strike range
        #       for ~40 % of the lap; the nearest sailor always is in range.
        #   tele-near <map> <entry> [off=<f>]   teleport the character (SOAP) next to that creature (off yd east of it, same z)
        #       and setpos: a wandering target behind terrain (L23 shaman: Charge result 50 = LINE_OF_SIGHT) is reached without
        #       a Charge spline / walk.
        kvn = dict(t.split("=", 1) for t in rest if "=" in t)
        pos_args = [t for t in rest if "=" not in t]
        want_entry = pos_args[1] if verb == "cast-at-near" and len(pos_args) > 1 else (pos_args[1] if len(pos_args) > 1 else "")
        if not want_entry:
            log("%s: need entry (cast-at-near <spell> <entry> | tele-near <map> <entry>)" % verb)
            return
        cmd = ".botscenario %s npcpos %s" % (w.char_name or "", want_entry)
        try:
            status, payload = soap_command(args_cli.soap_host, args_cli.soap_port,
                                           args_cli.soap_user, args_cli.soap_pass, cmd)
        except OSError as exc:
            log("%s: SOAP helper failed: %s" % (verb, exc))
            return
        mm = re.search(r"x=(-?[0-9.]+) y=(-?[0-9.]+) z=(-?[0-9.]+)", payload)
        if not mm:
            log("%s: npcpos %s found nothing: %s" % (verb, want_entry, payload.strip()[:160]))
            w.emit("harness", verb=verb, found=0)
            return
        nx, ny, nz = float(mm.group(1)), float(mm.group(2)), float(mm.group(3))
        if verb == "cast-at-near":
            nz += float(kvn.get("dz", 0))
            log("cast-at-near: nearest %s at (%.1f, %.1f, %.1f)" % (want_entry, nx, ny, nz))
            w.cast(int(pos_args[0]), None, dest=(nx, ny, nz))
        else:
            tx = nx + float(kvn.get("off", 3))
            log("tele-near: nearest %s at (%.1f, %.1f, %.1f) -> teleport to (%.1f, %.1f, %.1f)" % (want_entry, nx, ny, nz, tx, ny, nz + 0.5))
            run_soap(args_cli, ".botscenario %s teleport %s %.2f %.2f %.2f" % (w.char_name or "", pos_args[0], tx, ny, nz + 0.5))
            w.pos = (tx, ny, nz + 0.5)
    elif verb in ("use-item", "use-item-at"):
        positional, options = _kv_split(rest)
        if verb == "use-item-at":
            if len(positional) == 3:
                positional = positional[:2] + positional[2].split(",")
            valid_count = 5
            usage = "usage: use-item-at BAG SLOT X Y Z [guid=ITEM_GUID]"
        else:
            valid_count = 2
            usage = "usage: use-item BAG SLOT [guid=ITEM_GUID]"
        if len(positional) != valid_count or options.keys() - {"guid"}:
            raise ValueError(usage)
        bag, slot = map(int, positional[:2])
        if not 0 <= bag <= 255 or not 0 <= slot <= 255:
            raise ValueError("bag and slot must fit in one byte")
        if "guid" in options:
            guid = int(options["guid"])
        elif bag == inventory.BACKPACK and slot in range(len(inventory.SLOT_NAMES)):
            guid = inventory.equipment_slots(w.play, UF_PLAYER_INV_SLOTS).get(slot, 0)
        else:
            guid = next((item_guid for item_bag, item_slot, item_guid, _, _ in w.play.inventory()
                         if (item_bag, item_slot) == (bag, slot)), 0)
        if not 0 < guid <= 0xFFFFFFFFFFFFFFFF:
            raise ValueError("no valid item GUID for this bag and slot")
        if verb == "use-item-at":
            w.use_item(bag, slot, guid, dest=tuple(map(float, positional[2:])))
        else:
            w.use_item(bag, slot, guid)
    elif verb == "pump":
        # pump <seconds> - just keep the session alive and process gameplay updates such as gossip and chat.
        w.pump(float(rest[0]) if rest else 5.0)
    elif verb == "gossip-hello":
        # gossip-hello <npc|rawguid>  (CMSG_GOSSIP_HELLO; logs the SMSG_GOSSIP_MESSAGE options)
        g = w.obj_guid(rest[0] if rest else "npc")
        if not g:
            log("gossip-hello: need <npc|rawguid> (run `npcguid <entry>` first)")
            return
        w.gossip_hello(g)
        w.pump(20, stop_on=(SMSG_GOSSIP_MESSAGE,))   # server can be slow under bot load
    elif verb == "gossip-select":
        # gossip-select <optionId|text=<substring>> [code=<text>] [guid=<npc|rawguid>] [menu=<id>]
        # optionId is the id printed in the "gossip option id=" log line (not the index).
        kv = dict(t.split("=", 1) for t in rest if "=" in t)
        pos = [t for t in rest if "=" not in t]
        gm = getattr(w, "gossip", None)
        opt = None
        if "text" in kv:
            want = kv["text"].lower()
            for o in (gm["options"] if gm else []):
                if want in o["text"].lower():
                    opt = o["id"]
                    break
            if opt is None:
                log("gossip-select: no listed option matches text=%r" % kv["text"])
                return
        elif pos:
            opt = int(pos[0])
        else:
            log("gossip-select: need <optionId> or text=<substring>")
            return
        guid = w.obj_guid(kv["guid"]) if "guid" in kv else None
        w.gossip_select(opt, guid, int(kv["menu"]) if "menu" in kv else None, kv.get("code", ""))
    elif verb in ("gameobject-use", "gameobject-report-use"):
        # gameobject-use <rawguid|entry:spawnId>  (CMSG_GAMEOBJ_USE / CMSG_GAMEOBJ_REPORT_USE)
        g = w.obj_guid(rest[0]) if rest else 0
        if not g:
            log("%s: need <rawguid|entry:spawnId>" % verb)
            return
        w.gameobject_use(g, report=(verb == "gameobject-report-use"))
    elif verb == "attack":
        g = w.obj_guid(rest[0] if rest else "npc")
        if not g:
            log("attack: need <npc|rawguid>")
            return
        w.attack(g)
    elif verb == "spellclick":
        g = w.obj_guid(rest[0] if rest else "npc")
        if not g:
            log("spellclick: need <npc|rawguid>")
            return
        w.spellclick(g)
    elif verb in ("npcguid", "goguid", "nearcorpse", "kill", "board", "equip", "learn", "masterprobe", "castself", "cansee"):  # cansee: #519
        # Harness verbs (.botscenario <player> <verb> [args], BotScenario.cpp;
        # issue #172): run over SOAP as the console, which returns the
        # handler's SendSysMessage() output directly in the HTTP response body
        # - no chat round-trip needed. npcguid/nearcorpse replies are parsed
        # for "guid=<n>" and cached in w.harness_guid for later verbs (taxi,
        # loot, reclaim) to use.
        cmd_verb = "masterprobe on" if verb == "masterprobe" else " ".join([verb] + rest)
        cmd = ".botscenario %s %s" % (w.char_name or "", cmd_verb)
        log("SOAP %s:%d -> %r" % (args_cli.soap_host, args_cli.soap_port, cmd))
        try:
            status, payload = soap_command(args_cli.soap_host, args_cli.soap_port,
                                            args_cli.soap_user, args_cli.soap_pass, cmd)
        except (OSError, RuntimeError) as exc:       # RuntimeError: no SOAP credentials configured
            log("SOAP helper failed: %s" % exc)
            return
        log("SOAP HTTP %d: %s" % (status, payload.strip()[:300]))
        m = re.search(r"guid=(\d+)", payload)
        if m and verb in ("npcguid", "goguid", "nearcorpse"):
            key = {"npcguid": "npc", "goguid": "go", "nearcorpse": "corpse"}[verb]   # goguid = #708 GameObject twin
            # #207: a 0 here means the harness found NO such creature nearby. Caching it
            # used to poison the single cache slot, so a later `cast <spell> npc` would
            # silently resolve to nothing (or, worse, to a stale guid from an earlier
            # lookup). Keep any previously cached guid and say the lookup failed.
            if int(m.group(1)):
                w.harness_guid[key] = int(m.group(1))
            elif not w.harness_guid.get(key):
                log("%s: no such creature nearby; %s cache left empty" % (verb, key))
            else:
                log("%s: no such creature nearby; keeping previous %s guid %s"
                    % (verb, key, w.harness_guid[key]))
            w.emit("harness", verb=verb, guid=m.group(1))
    else:
        if strict:
            raise ValueError(f"unknown command: {verb}. Enter help for common commands.")
        log("verb %r not implemented (see issue #172)" % verb)


def _session_budget(args_cli, steps, catalog=None):
    """#875: wall-clock budget for a --step/--script session = --hold + every step's own timeout + ~4 s of
    per-step overhead (SOAP round trip + the 1 s pump after each step) + 60 s. --max-session N overrides it."""
    if getattr(args_cli, "max_session", 0):
        return float(args_cli.max_session)
    total = float(args_cli.hold) + 60.0
    # #875: a step without timeout= still blocks for its verb's DEFAULT wait (wait-for 30 s, wait-for-server-pos
    # 60 s, wait-file 120 s, walk = path length / speed), so count that and not a flat 10 s - otherwise a legitimate
    # chain step list would be killed by the budget it is supposed to merely backstop.
    verb_default = {"wait-for": 30.0, "wait-for-server-pos": 60.0, "wait-file": 120.0,
                    "character-switch": 162.0,  # Logout, roster, login, and initial player state.
                    "character-delete": character_delete.BATCH_TIMEOUT, "quest-chain": quests.CHAIN_TIMEOUT,
                    "ready-check": party.READY_WAIT_TIMEOUT,
                    "death-gate": death_gate.DEFAULT_TIMEOUT, "zen-pilgrimage": zen_pilgrimage.DEFAULT_TIMEOUT,
                    "transcendence": transcendence.DEFAULT_TIMEOUT,
                    "demonic-circle": demonic_circle.DEFAULT_TIMEOUT, "demonic-gateway": demonic_gateway.DEFAULT_TIMEOUT,
                    "mage-travel": mage_travel.DEFAULT_TIMEOUT, "healthstone": healthstone.DEFAULT_TIMEOUT,
                    **dict.fromkeys(conjured_food.COMMANDS, conjured_food.DEFAULT_TIMEOUT),
                    "intervene": intervene.DEFAULT_TIMEOUT, "leap-of-faith": leap_of_faith.DEFAULT_TIMEOUT,
                    **dict.fromkeys(concealment.SPELLS, concealment.DEFAULT_TIMEOUT),
                    "combat-escape": combat_escape.DEFAULT_TIMEOUT, "raid-debuff": raid_debuffs.DEFAULT_TIMEOUT,
                    "raid-buff": raid_buffs.DEFAULT_TIMEOUT, "raid-defense": raid_defense.DEFAULT_TIMEOUT,
                    "ring-of-frost": ring_of_frost.DEFAULT_TIMEOUT, "smoke-bomb": smoke_bomb.DEFAULT_TIMEOUT,
                    "solar-beam": solar_beam.DEFAULT_TIMEOUT, "holy-prism": holy_prism.DEFAULT_TIMEOUT,
                    "lights-hammer": lights_hammer.DEFAULT_TIMEOUT,
                    "lightwell": lightwell.DEFAULT_TIMEOUT,
                    **dict.fromkeys(ground_protection.SPELLS, ground_protection.DEFAULT_TIMEOUT),
                    "rune-of-power": rune_of_power.DEFAULT_TIMEOUT,
                    "symbiosis": symbiosis.DEFAULT_TIMEOUT,
                    "raid-haste": raid_haste.DEFAULT_TIMEOUT, "taunt": taunt.DEFAULT_TIMEOUT,
                    "deterrence": deterrence.DEFAULT_TIMEOUT,
                    "unending-resolve": unending_resolve.DEFAULT_TIMEOUT,
                    "twilight-ward": twilight_ward.DEFAULT_TIMEOUT,
                    "sacrificial-pact": sacrificial_pact.DEFAULT_TIMEOUT,
                    "dark-bargain": dark_bargain.DEFAULT_TIMEOUT,
                    "touch-of-karma": touch_of_karma.DEFAULT_TIMEOUT, "zen-meditation": zen_meditation.DEFAULT_TIMEOUT,
                    "storm-earth-fire": storm_earth_fire.DEFAULT_TIMEOUT,
                    "disengage": disengage.DEFAULT_TIMEOUT, "distract": distract.DEFAULT_TIMEOUT,
                    "masters-call": masters_call.DEFAULT_TIMEOUT, "warlock-dismiss": warlock_summon.DEFAULT_TIMEOUT,
                    "health-funnel": health_funnel.DEFAULT_TIMEOUT, "hunter-mend": mend_pet.DEFAULT_TIMEOUT,
                    "drain-life": drain_life.DEFAULT_TIMEOUT,
                    **dict.fromkeys(affliction_channels.SPELLS, affliction_channels.DEFAULT_TIMEOUT),
                    "affliction-dots": affliction_dots.DEFAULT_TIMEOUT,
                    "life-tap": life_tap.DEFAULT_TIMEOUT,
                    **dict.fromkeys(ember_builders.SPELLS, ember_builders.DEFAULT_TIMEOUT),
                    "void-ray": void_ray.DEFAULT_TIMEOUT, "hellfire": hellfire.DEFAULT_TIMEOUT, "burning-rush": burning_rush.DEFAULT_TIMEOUT, "immolate": immolate.DEFAULT_TIMEOUT, "rain-of-fire": rain_of_fire.DEFAULT_TIMEOUT,
                    "chaos-bolt": chaos_bolt.DEFAULT_TIMEOUT, "imp-swarm": imp_swarm.DEFAULT_TIMEOUT, "doom": doom.DEFAULT_TIMEOUT, "shadow-bolt": shadow_bolt.DEFAULT_TIMEOUT, "shadowfury": shadowfury.DEFAULT_TIMEOUT, "mortal-coil": mortal_coil.DEFAULT_TIMEOUT, "soul-fire": soul_fire.DEFAULT_TIMEOUT, "hand-of-guldan": hand_of_guldan.DEFAULT_TIMEOUT, "metamorphosis": metamorphosis.DEFAULT_TIMEOUT, "dark-soul": dark_soul.DEFAULT_TIMEOUT, "haunt": haunt.DEFAULT_TIMEOUT, "havoc": havoc.DEFAULT_TIMEOUT, "shadowburn": shadowburn.DEFAULT_TIMEOUT,
                    "ember-tap": ember_tap.DEFAULT_TIMEOUT, "fire-and-brimstone": brimstone.DEFAULT_TIMEOUT,
                    "soul-swap": soul_swap.DEFAULT_TIMEOUT, "seed-of-corruption": seed_of_corruption.DEFAULT_TIMEOUT,
                    **dict.fromkeys(creature_charm.SPELLS, creature_charm.DEFAULT_TIMEOUT),
                    **dict.fromkeys(area_knockback.SPELLS, area_knockback.DEFAULT_TIMEOUT),
                    **dict.fromkeys(grip.COMMANDS, grip.DEFAULT_TIMEOUT),
                    "war-banner": war_banners.DEFAULT_TIMEOUT, "totem-place": totems.DEFAULT_TIMEOUT,
                    "earth-totem": totems.DEFAULT_TIMEOUT, "capacitor-totem": totems.DEFAULT_TIMEOUT,
                    "windwalk-totem": totems.DEFAULT_TIMEOUT, "tremor-totem": totems.DEFAULT_TIMEOUT,
                    "wild-mushroom": wild_mushroom.DEFAULT_TIMEOUT,
                    "paladin-hand": paladin_hand.DEFAULT_TIMEOUT, "mass-dispel": mass_dispel.DEFAULT_TIMEOUT,
                    **dict.fromkeys(ally_defense.SPELLS, ally_defense.DEFAULT_TIMEOUT),
                    "crowd-control": crowd_control.DEFAULT_TIMEOUT, "heal": healing.DEFAULT_TIMEOUT,
                    "group-heal": group_healing.DEFAULT_TIMEOUT, "ground-heal": ground_healing.DEFAULT_TIMEOUT,
                    "atonement": atonement.DEFAULT_TIMEOUT,
                    "void-shift": void_shift.DEFAULT_TIMEOUT,
                    "cold-snap": cold_snap.DEFAULT_TIMEOUT, "evocation": evocation.DEFAULT_TIMEOUT,
                    **dict.fromkeys(healing_auras.SPELLS, healing_auras.DEFAULT_TIMEOUT),
                    "uplift": uplift.DEFAULT_TIMEOUT,
                    "channel-heal": channel_healing.DEFAULT_TIMEOUT, "shield": damage_shields.DEFAULT_TIMEOUT,
                    "interrupt": interrupts.CAST_TIMEOUT + interrupts.LOG_TIMEOUT,
                    "resurrect": party_resurrection.DEFAULT_TIMEOUT, "soulstone": party_resurrection.DEFAULT_TIMEOUT,
                    "mass-resurrect": party_resurrection.DEFAULT_TIMEOUT,
                    "hearthstone": hearthstone.DEFAULT_TIMEOUT, "transport-take": transport_ride.DEFAULT_TIMEOUT,
                    "high-seas": high_seas.DEFAULT_TIMEOUT,
                    "quest-ride": quest_ride.DEFAULT_TIMEOUT, "pvp-capture": pvp_capture.DEFAULT_TIMEOUT,
                    "pvp-supplies": pvp_alterac_supplies.DEFAULT_TIMEOUT,
                    "bg-resurrect": battleground_revive.DEFAULT_TIMEOUT,
                    "pvp-orb": pvp_orb.DEFAULT_TIMEOUT, "pvp-ctf": pvp_ctf.DEFAULT_TIMEOUT,
                    "pvp-relic": pvp_strand_relic.DEFAULT_TIMEOUT,
                    "pvp-siege": pvp_strand_siege.DEFAULT_TIMEOUT,
                    "pvp-seaforium": pvp_seaforium.DEFAULT_TIMEOUT, "pvp-gunship": pvp_gunship.DEFAULT_TIMEOUT,
                    "pvp-halaa": pvp_halaa_actions.DEFAULT_TIMEOUT,
                    "violet-hold": violet_hold.DEFAULT_TIMEOUT, "chess": chess.DEFAULT_TIMEOUT,
                    "joust": joust.DEFAULT_TIMEOUT,
                    **pvp_mine_actions.DEFAULT_TIMEOUTS,
                    "travel-to": travel.DEFAULT_TIMEOUT, "taxi-wait": services.TAXI_WAIT_TIMEOUT,
                    "swim-to": swimming.DEFAULT_TIMEOUT,
                    "swim-surface": swimming.DEFAULT_TIMEOUT,
                    "swim-ashore": swim_shore.DEFAULT_TIMEOUT,
                    "unstuck": unstuck.DEFAULT_TIMEOUT,
                    **dict.fromkeys(flying_mount.COMMANDS - {"fly-state"}, flying_mount.DEFAULT_TIMEOUT),
                    "vehicle-fly": flying_mount.DEFAULT_TIMEOUT,
                    # real-player verbs: their default timeout= (a STUCK line ends the run earlier)
                    "goto-path": 300.0, "goto-npc": 300.0, "goto-go": 300.0, "kill": 900.0, "collect": 1200.0,
                    "accept": 300.0, "accept-go": 300.0, "turnin": 300.0, "turnin-go": 300.0, "talk": 300.0,
                    "use-go": 300.0, "use-item": 300.0, "spellclick": 300.0, "wait-quest": 60.0,
                    "quest-go": quest_navigation.DEFAULT_TIMEOUT, "quest-route": 20.0, "map-go": location.GO_TIMEOUT,
                    "gather": gathering.DEFAULT_BUDGET, "fish-tackle": fish_tackle.DEFAULT_BUDGET,
                    "vehicle-wait": 60.0, "wait-map": 120.0, "wait-level": 60.0, "hold": 300.0, "follow": 1800.0,
                    "repeat": 3600.0, "retry": 600.0}
    transport_legs = None
    for line in steps:
        parts = line.split()
        receipt_wait = 0.0
        while parts and parts[0].lower() == "expect-event":
            try:
                _, _, timeout, line = waiting.expect_arguments(parts[1:])
            except ValueError:
                break
            receipt_wait += timeout
            parts = line.split()
        verb = parts[0] if parts else ""
        t = max(10.0, verb_default.get(verb, 10.0))
        if verb == "quest-use":
            _, opts = _kv_split(parts[1:])
            if "timeout" not in opts and item_use.approaches_object(opts):
                t = quest_items.APPROACH_TIMEOUT
        if verb == "bot-order" and any(arg.startswith("wait=") for arg in parts[1:]):
            t = max(t, 3.0 + playerbots.ORDER_MAX_REPLY_WAIT)
        if verb == "halion" and len(parts) > 1 and parts[1] in halion.PORTALS:
            t = halion.TIMEOUT
        if verb == "kalecgos" and parts[1:2] == ["enter"]:
            t = kalecgos.TIMEOUT
        if verb == "high-seas" and parts[1:2] == ["zip"]:
            t = high_seas.ZIP_TIMEOUT
        if verb == "zanvess" and len(parts) > 1:
            t = {"board": zanvess.BOARD_TIMEOUT, "wait": zanvess.WAIT_TIMEOUT,
                 "land": zanvess.WAIT_TIMEOUT}.get(parts[1], t)
        if verb == "pvp-sight" and len(parts) > 1:
            t = {"wait": pvp_sight.WAIT_TIMEOUT, "take": pvp_sight.TAKE_TIMEOUT}.get(parts[1], t)
        if verb == "pvp-cart" and len(parts) > 1 and parts[1] in pvp_ctf.ACTIONS:
            t = pvp_ctf.CART_TIMEOUT
        if verb == "pvp-capture" and len(parts) >= 2 and not any(p.startswith("timeout=") for p in parts[2:]):
            t = pvp_capture.default_timeout(parts[1], "approach=1" in parts[2:])
        if verb in {"travel-to", "fly-travel", "transport-take", "quest-ride"}:
            explicit = next((arg.partition("=")[2] for arg in parts[1:] if arg.startswith("timeout=")), None)
            if explicit is not None:
                try:
                    seconds = float(explicit)
                except ValueError:
                    seconds = 0
                if math.isfinite(seconds):
                    t = max(t, seconds)
            elif catalog is not None and verb != "quest-ride":
                if verb == "transport-take" and len(parts) == 3:
                    t = max(t, transport_ride.script_budget(catalog, parts[1], parts[2]))
                elif verb != "transport-take":
                    if transport_legs is None:
                        transport_legs = tuple(transport_ride.ride_legs(transport_ride.available_routes(catalog)))
                    allowance = travel.GROUND_ALLOWANCE if verb == "travel-to" else flying_mount.DEFAULT_TIMEOUT
                    scheduled = {leg.key: leg.schedule_budget for leg in transport_legs
                                 if verb == "travel-to" or leg.source_map != leg.target_map}
                    t = max(t, allowance + sum(scheduled.values()))
        for m in re.finditer(r"(?:timeout|lootwait)=(\d+(?:\.\d+)?)", line):
            t = max(t, float(m.group(1)))
        if verb == "channel-heal" and parts[1:2] == ["wait"]:
            t = max(t, channel_healing.WAIT_TIMEOUT)
        if verb in {"resurrect", "soulstone", "mass-resurrect", "res-accept", "crowd-control-state", "heal", "ground-heal", "shield", "shields", "interrupt", "totem-place", "earth-totem", "capacitor-totem", "windwalk-totem", "tremor-totem", "lights-hammer", "lightwell", "gossip-choose", "paladin-hand", "atonement", "evocation", "rune-of-power", "alter-time", "mirror-image", "frozen-orb", "touch-of-karma", "zen-meditation", "health-funnel", "hunter-mend", "drain-life", "doom", "imp-swarm", "immolate", "rain-of-fire", "seed-of-corruption", "affliction-dots", "hellfire", "burning-rush", "unending-resolve", "twilight-ward", "sacrificial-pact", "dark-bargain"} or verb in affliction_channels.SPELLS or verb in ally_defense.SPELLS or verb in ground_protection.SPELLS or verb in healing_auras.SPELLS:
            _, options = _kv_split(parts[1:])
            try:
                default_wait = ground_healing.DEFAULT_WAIT if verb == "ground-heal" else 0
                if parts[1:2] == ["place"]:
                    default_wait = {"earth-totem": earth_totem.DEFAULT_WAIT,
                                    "capacitor-totem": capacitor_totem.DEFAULT_WAIT,
                                    "windwalk-totem": windwalk_totem.DEFAULT_WAIT,
                                    "tremor-totem": tremor_totem.DEFAULT_WAIT,
                                    "lights-hammer": lights_hammer.DEFAULT_WAIT,
                                    **dict.fromkeys(ground_protection.SPELLS, ground_protection.DEFAULT_WAIT),
                                    "rune-of-power": rune_of_power.DEFAULT_WAIT,
                                    }.get(verb, default_wait)
                if verb == "shield" and parts[1:2] in (["20925"], ["148039"]):
                    default_wait = damage_shields.SACRED_WAIT
                if verb == "hunter-mend":
                    default_wait = mend_pet.DEFAULT_OBSERVATION
                if verb == "rain-of-fire" and parts[1:2] != ["status"]:
                    default_wait = rain_of_fire.DEFAULT_WAIT
                if verb == "seed-of-corruption" and parts[1:2] == ["watch"]:
                    default_wait = seed_of_corruption.DEFAULT_WATCH
                if verb == "doom" and parts[1:2] == ["watch"]:
                    default_wait = doom.DEFAULT_WATCH
                if verb == "imp-swarm" and parts[1:2] != ["status"]:
                    default_wait = imp_swarm.DEFAULT_WATCH
                if verb == "lightwell" and parts[1:2] in (["place"], ["click"]):
                    default_wait = lightwell.DEFAULT_WAIT
                if verb == "atonement" and len(parts) >= 3 and parts[1].isdecimal():
                    profile = atonement.SPELLS.get(int(parts[1]))
                    if profile:
                        default_wait = profile[3]
                if verb == "interrupt" and "next-spell" in options:
                    default_wait = interrupts.DEFAULT_WAIT
                wait_key = "wait-tick" if verb == "heal" else "wait"
                if verb == "mirror-image" and "wait-gone" in options:
                    wait_key = "wait-gone"
                wait = float(options.get(wait_key, default_wait))
            except ValueError:
                wait = 0
            if math.isfinite(wait) and wait > 0:
                t += wait
        if verb == "walk":
            spd = 7.0
            pts = []
            for tok in parts[1:]:
                if tok.startswith("speed="):
                    try:
                        spd = max(0.5, float(tok.split("=", 1)[1]))
                    except ValueError:
                        pass
                elif "=" not in tok:
                    try:
                        pts.append(tuple(float(v) for v in tok.split(",")))
                    except ValueError:
                        pass
            if all(len(point) == 3 and all(map(math.isfinite, point)) for point in pts):
                dist = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
                t = max(t, dist / spd + 60.0)
        total += t + receipt_wait + 4.0
    return total


def _session_timeout(w, n, line, budget):
    verb = line.split(None, 1)[0] if line.split() else "?"
    log("SESSION-TIMEOUT step=%d %s (budget %.0fs exceeded)" % (n, verb, budget))
    try:
        w.logout(timeout=10.0)
    except Exception as exc:
        log("SESSION-TIMEOUT logout failed: %r" % (exc,))
    sys.stdout.flush()
    os._exit(3)


def run_steps(w, args_cli, steps):
    budget = _session_budget(args_cli, steps, w.client_catalog)
    t0 = time.time()
    state = {"n": 0, "line": ""}

    def _watchdog():
        # Backstop for a step that blocks inside a socket/SOAP call past its own timeout.
        log("SESSION-TIMEOUT step=%d %s (watchdog, budget %.0fs + 30s exceeded)"
            % (state["n"], (state["line"].split() or ["?"])[0], budget))
        sys.stdout.flush()
        os._exit(3)
    wd = threading.Timer(budget + 30.0, _watchdog)
    wd.daemon = True
    wd.start()
    try:
        state["t0"], state["budget"] = t0, budget
        exec_steps(w, args_cli, expand_inline_blocks(steps), state)
    except (ValueError, SystemExit) as exc:
        if isinstance(exc, SystemExit) and not isinstance(exc.code, str):
            raise
        session.emit_data(w, "script_error", {"status": "error", "verb": _step_verb(state["line"]),
                                              "error": str(exc), "exit_code": 1})
        raise SystemExit(1) from None
    finally:
        wd.cancel()


# ---------------------------------------------------------------------------
# #747 --log-movement: what this real 5.4.8 client is TOLD about other units' movement. The owner saw Twin Peaks bots
# "fly around teleporting, extremely fast" in his client while the server [PROBE] positions were sane, so the evidence
# has to come from the packets. Decoded with this client's receive time (layouts from this tree):
#   SMSG_MONSTER_MOVE 0x1A07          MovementPacketBuilder.cpp WriteMonsterMove / WriteStopMovement, incl. the packed
#                                     intermediate points (ByteBuffer::appendPackXYZ: 11/11/10-bit signed quarter yards)
#   SMSG_PLAYER_MOVE 0x1A32           Unit::WriteMovementInfo + MovementStructures.cpp PlayerMove
#   SMSG_MOVE_UPDATE_RUN_SPEED 0x158E / _SWIM_SPEED 0x01E2 / _KNOCK_BACK 0x0251    (MovementUpdate* sequences)
#   SMSG_SPLINE_MOVE_SET_RUN_SPEED 0x02F1 / _SET_SWIM_SPEED 0x1D8E / _START_SWIM 0x0F29 / _STOP_SWIM 0x1798 /
#   _SET_FLYING 0x1046 / _UNSET_FLYING 0x0DE2                                      (SplineMove* sequences)
#   SMSG_MOVE_UPDATE_TELEPORT 0x15A9  Unit::BuildTeleportUpdateData
# Names: CMSG_NAME_QUERY 0x0328 once per player guid, SMSG_NAME_QUERY_RESPONSE 0x169B (QueryHandler.cpp:37-173).
# One grep-friendly line per packet ("MOVEPKT k=v ..."):
#   common        t=ms since login  wall=epoch s  op  guid=DB counter  hi=player|unit  name  map
#   MONSTER_MOVE  sid type s=x,y,z e=x,y,z npts dur(ms) sflags sfl dist(start->end) plen(client polyline length)
#                 spd=plen/dur  sspd=dist/dur  maxgap(longest client segment)  wrap(1 = maxgap > 100 yd on a packed
#                 path: packed-offset overflow)  snap=yd between where this client had the unit (previous spline, or a
#                 later status dead-reckoned along its facing) and the new start  snapS=same against the previous
#                 spline only  prevrem=ms the previous spline still had to run (>0 = re-path mid-spline)
#   status ops    p=x,y,z o mflags mfl midspline(1 = a spline was still running) rem(ms) dev=yd from the spline
#                 position at receipt  srvms=packet timestamp (server getMSTime)  spd=speed field (speed opcodes)
#   spline ops    midspline rem splspd=active spline speed  fastswim(1 = START_SWIM mid-spline on a spline faster
#                 than 1.6 x 4.72 yd/s: launched at run/mount speed into the water)  spd=speed field
#   TELEPORT      p=x,y,z snap
#   (2026-10-20) MONSTER_MOVE pts=x,y,z;... (every point of the polyline); status ops snap= (jump on this client when
#                 the status lands) drspd= (speed this client dead-reckons a FORWARD status at)
#   TRACK         every MV_TRACK_S per mover: p=x,y,z where this client draws it now, src=spline|status|hold, me=x,y,z
#                 (this client's own position: movers > ~533 yd away are out of view and not drawn at all)
#   OUT_OF_RANGE  the mover left this client's view (SMSG_UPDATE_OBJECT out-of-range block: range, stealth, phase)
#   VISIBLE       first=1: the mover is the first create block of an SMSG_UPDATE_OBJECT without an out-of-range block
#   CREATE        (#126) every create block of a wanted unit: spline=0|1 pos= [dest= passed= dur= npts= sid= sflags= type=] self=
#   TRANSPORT_CREATE / TRANSPORT_OUT  every create / out-of-range block of a moving transport (boat, zeppelin), whatever
#                 the wanted filter: guid= is its `transports`.guid. Shows which transports this client is sent (phases).
# MOVEPKT-SUMMARY at exit: packet counts and anomaly counts per bot.
# ---------------------------------------------------------------------------
MV_SMSG_MONSTER_MOVE = 0x1A07
MV_SMSG_UPDATE_OBJECT = 0x1792           # only its leading out-of-range block / first create block (MoveLog._update_object)


def mv_read_packed_guid(r):
    return read_raw_packed_guid(r.u8)
MV_SMSG_MOVE_UPDATE_TELEPORT = 0x15A9
MV_CMSG_NAME_QUERY = 0x0328
MV_SMSG_NAME_QUERY_RESPONSE = 0x169B
MV_HIGH_PLAYER = 0x070
MV_HIGH_MO_TRANSPORT = 0x1FC             # ObjectGuid HighGuid::Mo_Transport; the counter is the `transports` guid
MV_SWIM_SPEED_BASE = movement_speed.DEFAULT_SWIM_SPEED
MV_TRACK_S = 0.5           # TRACK line cadence (s): the client's drawn position of every mover

MV_SEQ_PLAYER_MOVE = [   # MovementStructures.cpp:22-97 (PlayerMove)
    "HasPitch", "HasGuidByte2", "ZeroBit", "ZeroBit", "HasGuidByte0", "HasOrientation", "HasFallData", "HasCounter",
    "HasGuidByte3", "HasFallDirection", "HasTransportData", "HasGuidByte4", "HasTransportGuidByte5",
    "HasTransportGuidByte4", "HasTransportGuidByte7", "HasTransportGuidByte2", "HasTransportGuidByte6",
    "HasTransportTime2", "HasTransportGuidByte3", "HasTransportGuidByte1", "HasTransportTime3",
    "HasTransportGuidByte0", "HasSplineElevation", "HasMovementFlags", "ZeroBit", "MovementFlags",
    "HasMovementFlags2", "HasGuidByte7", "HasGuidByte1", "HasTimestamp", "MovementFlags2", "HasGuidByte5",
    "ForcesCount", "HasGuidByte6", "PositionY", "TransportGuidByte7", "TransportTime2", "TransportPositionX",
    "TransportGuidByte5", "TransportSeat", "TransportGuidByte2", "TransportGuidByte0", "TransportGuidByte3",
    "TransportTime", "TransportGuidByte4", "TransportPositionZ", "TransportGuidByte1", "TransportPositionY",
    "TransportOrientation", "TransportGuidByte6", "TransportTime3", "GuidByte5", "GuidByte1", "PositionZ", "Forces",
    "Timestamp", "Orientation", "GuidByte3", "FallSinAngle", "FallHorizontalSpeed", "FallCosAngle",
    "FallVerticalSpeed", "FallTime", "GuidByte0", "Pitch", "GuidByte2", "GuidByte6", "SplineElevation", "Counter",
    "PositionX", "GuidByte4", "GuidByte7",
]
MV_SEQ_UPDATE_RUN_SPEED = [   # MovementStructures.cpp MovementUpdateRunSpeed
    "HasGuidByte0", "HasGuidByte3", "HasTimestamp", "HasGuidByte7", "HasGuidByte4", "ZeroBit", "HasGuidByte1",
    "HasPitch", "HasGuidByte2", "HasGuidByte5", "HasCounter", "HasGuidByte6", "HasMovementFlags", "ForcesCount",
    "MovementFlags", "HasMovementFlags2", "MovementFlags2", "HasTransportData", "HasTransportTime2",
    "HasTransportGuidByte5", "HasTransportGuidByte6", "HasTransportGuidByte1", "HasTransportGuidByte3",
    "HasTransportGuidByte2", "HasTransportTime3", "HasTransportGuidByte0", "HasTransportGuidByte7",
    "HasTransportGuidByte4", "HasSplineElevation", "HasOrientation", "HasFallData", "ZeroBit", "HasFallDirection",
    "ZeroBit", "FallVerticalSpeed", "FallSinAngle", "FallCosAngle", "FallHorizontalSpeed", "FallTime",
    "TransportGuidByte4", "TransportGuidByte2", "TransportSeat", "TransportPositionZ", "TransportGuidByte5",
    "TransportGuidByte7", "TransportGuidByte3", "TransportPositionY", "TransportTime2", "TransportGuidByte6",
    "TransportTime", "TransportOrientation", "TransportTime3", "TransportPositionX", "TransportGuidByte0",
    "TransportGuidByte1", "PositionX", "SplineElevation", "GuidByte1", "GuidByte2", "GuidByte6", "Counter",
    "GuidByte0", "Timestamp", "GuidByte3", "GuidByte5", "Forces", "Pitch", "GuidByte7", "Orientation", "PositionZ",
    "PositionY", "ExtraElement", "GuidByte4",
]
MV_SEQ_UPDATE_SWIM_SPEED = [   # MovementStructures.cpp MovementUpdateSwimSpeed
    "HasOrientation", "HasGuidByte0", "ZeroBit", "ZeroBit", "HasPitch", "HasGuidByte6", "ZeroBit", "HasCounter",
    "HasFallData", "HasTimestamp", "HasMovementFlags", "HasSplineElevation", "HasTransportData",
    "HasTransportGuidByte4", "HasTransportGuidByte7", "HasTransportGuidByte5", "HasTransportGuidByte3",
    "HasTransportGuidByte2", "HasTransportTime3", "HasTransportGuidByte6", "HasTransportGuidByte0",
    "HasTransportTime2", "HasTransportGuidByte1", "MovementFlags", "HasFallDirection", "HasGuidByte4",
    "HasGuidByte2", "HasMovementFlags2", "ForcesCount", "HasGuidByte3", "MovementFlags2", "HasGuidByte7",
    "HasGuidByte5", "HasGuidByte1", "FallSinAngle", "FallCosAngle", "FallHorizontalSpeed", "FallTime",
    "FallVerticalSpeed", "ExtraElement", "TransportPositionX", "TransportSeat", "TransportGuidByte3",
    "TransportPositionY", "TransportGuidByte6", "TransportGuidByte2", "TransportGuidByte0", "TransportGuidByte1",
    "TransportPositionZ", "TransportTime3", "TransportTime", "TransportGuidByte4", "TransportOrientation",
    "TransportGuidByte5", "TransportGuidByte7", "TransportTime2", "PositionX", "Counter", "GuidByte6", "GuidByte0",
    "SplineElevation", "GuidByte5", "Orientation", "Pitch", "Timestamp", "PositionY", "GuidByte1", "Forces",
    "GuidByte3", "PositionZ", "GuidByte4", "GuidByte7", "GuidByte2",
]
MV_SEQ_UPDATE_KNOCK_BACK = [   # MovementStructures.cpp MovementUpdateKnockBack
    "HasGuidByte5", "HasSplineElevation", "HasTimestamp", "ForcesCount", "HasMovementFlags2", "HasGuidByte2",
    "HasGuidByte4", "HasGuidByte6", "HasGuidByte1", "HasGuidByte0", "ZeroBit", "HasOrientation", "ZeroBit",
    "HasTransportData", "HasTransportGuidByte5", "HasTransportGuidByte2", "HasTransportGuidByte0",
    "HasTransportGuidByte7", "HasTransportGuidByte1", "HasTransportGuidByte6", "HasTransportGuidByte4",
    "HasTransportTime2", "HasTransportGuidByte3", "HasTransportTime3", "HasGuidByte3", "HasFallData", "HasCounter",
    "HasFallDirection", "HasGuidByte7", "ZeroBit", "HasPitch", "MovementFlags2", "HasMovementFlags", "MovementFlags",
    "GuidByte1", "TransportGuidByte5", "TransportTime3", "TransportGuidByte3", "TransportGuidByte1",
    "TransportGuidByte4", "TransportPositionZ", "TransportGuidByte7", "TransportGuidByte6", "TransportGuidByte2",
    "TransportPositionY", "TransportGuidByte0", "TransportSeat", "TransportOrientation", "TransportPositionX",
    "TransportTime2", "TransportTime", "GuidByte2", "SplineElevation", "FallSinAngle", "FallHorizontalSpeed",
    "FallCosAngle", "FallVerticalSpeed", "FallTime", "PositionY", "Orientation", "Forces", "GuidByte7", "GuidByte6",
    "GuidByte4", "PositionZ", "Counter", "GuidByte3", "GuidByte0", "PositionX", "Pitch", "GuidByte5", "Timestamp",
]


def _mv_guid_seq(mask_order, byte_order, extra_after=None):
    """A SplineMove* sequence: 8 mask bits, then the 8 guid bytes with the speed float inserted after byte index
    `extra_after` of byte_order (None = no speed field)."""
    seq = ["HasGuidByte%d" % i for i in mask_order]
    for k, i in enumerate(byte_order):
        seq.append("GuidByte%d" % i)
        if extra_after is not None and k == extra_after:
            seq.append("ExtraElement")
    return seq


# MovementStructures.cpp SplineMoveSetRunSpeed / SetSwimSpeed / StartSwim / StopSwim / SetFlying / UnsetFlying
MV_STATUS_OPS = {
    0x1A32: ("PLAYER_MOVE", MV_SEQ_PLAYER_MOVE, None),
    0x158E: ("MOVE_UPDATE_RUN_SPEED", MV_SEQ_UPDATE_RUN_SPEED, "run"),
    0x01E2: ("MOVE_UPDATE_SWIM_SPEED", MV_SEQ_UPDATE_SWIM_SPEED, "swim"),
    0x0251: ("MOVE_UPDATE_KNOCK_BACK", MV_SEQ_UPDATE_KNOCK_BACK, None),
}
MV_SPLINE_OPS = {
    0x02F1: ("SPLINE_SET_RUN_SPEED", _mv_guid_seq((3, 0, 1, 4, 7, 5, 6, 2), (4, 1, 5, 3, 7, 6, 2, 0), 0), "run"),
    0x1D8E: ("SPLINE_SET_SWIM_SPEED", _mv_guid_seq((5, 6, 7, 3, 4, 2, 1, 0), (4, 1, 6, 7, 3, 5, 0, 2), 4), "swim"),
    0x0F29: ("SPLINE_START_SWIM", _mv_guid_seq((7, 4, 2, 6, 5, 3, 1, 0), (4, 0, 6, 7, 1, 2, 3, 5)), None),
    0x1798: ("SPLINE_STOP_SWIM", _mv_guid_seq((3, 7, 4, 2, 1, 0, 5, 6), (0, 5, 1, 7, 3, 2, 6, 4)), None),
    0x1046: ("SPLINE_SET_FLYING", _mv_guid_seq((4, 1, 2, 0, 7, 5, 3, 6), (4, 7, 1, 0, 3, 5, 6, 2)), None),
    0x0DE2: ("SPLINE_UNSET_FLYING", _mv_guid_seq((1, 5, 7, 2, 6, 3, 0, 4), (2, 5, 4, 6, 1, 0, 7, 3)), None),
}
MV_MOVEMENT_FLAGS = [
    (0x1, "FORWARD"), (0x2, "BACKWARD"), (0x4, "STRAFE_L"), (0x8, "STRAFE_R"), (0x10, "LEFT"), (0x20, "RIGHT"),
    (0x40, "PITCH_UP"), (0x80, "PITCH_DOWN"), (0x100, "WALKING"), (0x200, "DISABLE_GRAVITY"), (0x400, "ROOT"),
    (0x800, "FALLING"), (0x1000, "FALLING_FAR"), (0x100000, "SWIMMING"), (0x200000, "ASCENDING"),
    (0x400000, "DESCENDING"), (0x800000, "CAN_FLY"), (0x1000000, "FLYING"), (0x2000000, "SPLINE_ELEVATION"),
    (0x4000000, "WATERWALKING"), (0x8000000, "FALLING_SLOW"), (0x10000000, "HOVER"),
]   # UnitDefines.h MovementFlags
MV_FLY_FLAGS = 0x200 | 0x800000 | 0x1000000          # DISABLE_GRAVITY | CAN_FLY | FLYING
MV_SPLINE_FLAGS = [
    (0x10, "FallingSlow"), (0x20, "Done"), (0x40, "Falling"), (0x80, "No_Spline"), (0x200, "Flying"),
    (0x400, "OrientationFixed"), (0x800, "Catmullrom"), (0x1000, "Cyclic"), (0x2000, "Enter_Cycle"),
    (0x8000, "TransportEnter"), (0x10000, "TransportExit"), (0x80000, "OrientationInversed"),
    (0x100000, "SmoothGroundPath"), (0x200000, "Walkmode"), (0x400000, "UncompressedPath"), (0x1000000, "Animation"),
    (0x2000000, "Parabolic"), (0x4000000, "Final_Point"), (0x8000000, "Final_Target"), (0x10000000, "Final_Angle"),
]   # MoveSplineFlag.h
MV_MOVE_TYPES = {0: "normal", 1: "stop", 2: "facepoint", 3: "facetarget", 4: "faceangle"}


class MvParseError(Exception):
    pass


class MvReader:
    """ByteBuffer read side: bits MSB first, a raw read drops pending bits (ResetBitPos)."""

    def __init__(self, data):
        self.d, self.p, self.bp, self.cur = data, 0, 8, 0

    def raw(self, n):
        self.bp = 8
        if self.p + n > len(self.d):
            raise MvParseError("short read %d at %d/%d" % (n, self.p, len(self.d)))
        v = self.d[self.p:self.p + n]
        self.p += n
        return v

    def u8(self):
        return self.raw(1)[0]

    def i8(self):
        return struct.unpack("<b", self.raw(1))[0]

    def u32(self):
        return struct.unpack("<I", self.raw(4))[0]

    def f32(self):
        return struct.unpack("<f", self.raw(4))[0]

    def bit(self):
        if self.bp >= 8:
            if self.p >= len(self.d):
                raise MvParseError("short bit read at %d" % self.p)
            self.cur = self.d[self.p]
            self.p += 1
            self.bp = 0
        b = (self.cur >> (7 - self.bp)) & 1
        self.bp += 1
        return b

    def bits(self, n):
        v = 0
        for _ in range(n):
            v = (v << 1) | self.bit()
        return v

    def flush(self):
        self.bp = 8


class MvGuid:
    """Bit-masked guid: mask bits, then WriteByteSeq bytes (wire byte = value ^ 1, only for non-zero bytes)."""

    def __init__(self):
        self.b = [0] * 8

    def mask(self, r, i):
        self.b[i] = r.bit()

    def masks(self, r, order):
        for i in order:
            self.b[i] = r.bit()

    def seq(self, r, i):
        if self.b[i]:
            self.b[i] = r.u8() ^ 1

    def seqs(self, r, order):
        for i in order:
            self.seq(r, i)

    def value(self):
        return int.from_bytes(bytes(x & 0xFF for x in self.b), "little")


def mv_unpack_xyz(p):
    """ByteBuffer::appendPackXYZ read back: x 11 bits, y 11 bits, z 10 bits, signed, 0.25 yd units."""
    x, y, z = p & 0x7FF, (p >> 11) & 0x7FF, (p >> 22) & 0x3FF
    x = x - 0x800 if x & 0x400 else x
    y = y - 0x800 if y & 0x400 else y
    z = z - 0x400 if z & 0x200 else z
    return x * 0.25, y * 0.25, z * 0.25


def mv_read_monster_move(body):
    """MovementPacketBuilder WriteMonsterMove / WriteStopMovement read back."""
    r = MvReader(body)
    z0 = r.f32(); x0 = r.f32(); sid = r.u32(); y0 = r.f32()
    r.f32(); r.f32(); r.f32()
    g, tg, fg = MvGuid(), MvGuid(), MvGuid()
    parab = not r.bit()
    g.mask(r, 0)
    mtype = r.bits(3)
    if mtype == 3:
        fg.masks(r, (6, 4, 3, 0, 5, 7, 1, 2))
    if not (r.bit() and r.bit()):
        raise MvParseError("monster move: constant bits (a)")
    has_seat = not r.bit()
    n_unc = r.bits(20)
    has_flags = not r.bit()
    g.mask(r, 3)
    if not (r.bit() and r.bit() and r.bit()):
        raise MvParseError("monster move: constant bits (b)")
    has_dur = not r.bit()
    g.masks(r, (7, 4))
    if not r.bit():
        raise MvParseError("monster move: constant bit (c)")
    g.mask(r, 5)
    n_cmp = r.bits(22)
    g.mask(r, 6)
    r.bit()
    tg.masks(r, (7, 1, 3, 0, 6, 4, 5, 2))
    r.bit(); r.bit()
    g.masks(r, (2, 1))
    r.flush()
    packed = [r.u32() for _ in range(n_cmp)]
    g.seq(r, 1)
    tg.seqs(r, (6, 4, 1, 7, 0, 3, 5, 2))
    unc = []
    for _ in range(n_unc):
        py = r.f32(); px = r.f32(); pz = r.f32()
        unc.append((px, py, pz))
    if mtype == 3:
        fg.seqs(r, (5, 7, 0, 4, 3, 2, 6, 1))
    g.seq(r, 5)
    if parab:
        r.f32()
    facing = r.f32() if mtype == 4 else None
    g.seq(r, 3)
    flags = r.u32() if has_flags else 0
    g.seq(r, 6)
    if mtype == 2:
        facing = (r.f32(), r.f32(), r.f32())
    g.seq(r, 0)
    seat = r.i8() if has_seat else None
    g.seqs(r, (7, 2, 4))
    dur = r.u32() if has_dur else 0
    start = (x0, y0, z0)
    if flags & 0x400000 or not unc:          # UncompressedPath (all points as floats), or a stop (no points)
        pts = [start] + unc
        offsets = []
    else:                                      # linear: destination + offsets from the middle of start and end
        dest = unc[-1]
        mid = ((x0 + dest[0]) / 2.0, (y0 + dest[1]) / 2.0, (z0 + dest[2]) / 2.0)
        offsets = [mv_unpack_xyz(p) for p in packed]
        pts = [start] + [(mid[0] - o[0], mid[1] - o[1], mid[2] - o[2]) for o in offsets] + [dest]
    return dict(guid=g.value(), transport=tg.value(), seat=seat, start=start, pts=pts, offsets=offsets,
                type=mtype, flags=flags, duration=dur, id=sid, facing=facing)


def mv_read_status(body, seq):
    """Unit::WriteMovementInfo read back element by element (a MovementStructures.cpp sequence)."""
    r = MvReader(body)
    g, tg = MvGuid(), MvGuid()
    st = dict(mf=False, mf2=False, ts=False, orient=False, trans=False, t2=False, t3=False, pitch=False,
              fall=False, fdir=False, selev=False, counter=False)
    out = dict(x=0.0, y=0.0, z=0.0, o=0.0, mflags=0, ts=None, extra=None, transport=0)
    offset = {}
    for el in seq:
        if el.startswith("HasGuidByte"):
            g.mask(r, int(el[-1]))
        elif el.startswith("HasTransportGuidByte"):
            if st["trans"]:
                tg.mask(r, int(el[-1]))
        elif el.startswith("GuidByte"):
            g.seq(r, int(el[-1]))
        elif el.startswith("TransportGuidByte"):
            if st["trans"]:
                tg.seq(r, int(el[-1]))
        elif el == "HasCounter":
            st["counter"] = not r.bit()
        elif el == "HasMovementFlags":
            st["mf"] = not r.bit()
        elif el == "HasMovementFlags2":
            st["mf2"] = not r.bit()
        elif el == "HasTimestamp":
            st["ts"] = not r.bit()
        elif el == "HasOrientation":
            st["orient"] = not r.bit()
        elif el == "HasTransportData":
            st["trans"] = bool(r.bit())
        elif el == "HasTransportTime2":
            if st["trans"]:
                st["t2"] = bool(r.bit())
        elif el == "HasTransportTime3":
            if st["trans"]:
                st["t3"] = bool(r.bit())
        elif el == "HasPitch":
            st["pitch"] = not r.bit()
        elif el == "HasFallData":
            st["fall"] = bool(r.bit())
        elif el == "HasFallDirection":
            if st["fall"]:
                st["fdir"] = bool(r.bit())
        elif el == "HasSplineElevation":
            st["selev"] = not r.bit()
        elif el == "MovementFlags":
            if st["mf"]:
                out["mflags"] = r.bits(30)
        elif el == "MovementFlags2":
            if st["mf2"]:
                r.bits(13)
        elif el == "ForcesCount":
            if r.bits(22):
                raise MvParseError("forces count != 0")
        elif el == "Forces":
            pass
        elif el == "ZeroBit":
            r.bit()
        elif el == "Timestamp":
            if st["ts"]:
                out["ts"] = r.u32()
        elif el in ("PositionX", "PositionY", "PositionZ"):
            out[el[-1].lower()] = r.f32()
        elif el == "Orientation":
            if st["orient"]:
                out["o"] = r.f32()
        elif el in ("TransportPositionX", "TransportPositionY", "TransportPositionZ", "TransportOrientation"):
            if st["trans"]:
                offset[el] = r.f32()
        elif el == "TransportSeat":
            if st["trans"]:
                out["transport_seat"] = r.i8()
        elif el == "TransportTime":
            if st["trans"]:
                r.u32()
        elif el == "TransportTime2":
            if st["trans"] and st["t2"]:
                r.u32()
        elif el == "TransportTime3":
            if st["trans"] and st["t3"]:
                r.u32()
        elif el == "Pitch":
            if st["pitch"]:
                r.f32()
        elif el == "FallTime":
            if st["fall"]:
                r.u32()
        elif el == "FallVerticalSpeed":
            if st["fall"]:
                r.f32()
        elif el in ("FallCosAngle", "FallSinAngle", "FallHorizontalSpeed"):
            if st["fall"] and st["fdir"]:
                r.f32()
        elif el == "SplineElevation":
            if st["selev"]:
                r.f32()
        elif el == "Counter":
            if st["counter"]:
                r.u32()
        elif el == "ExtraElement":
            out["extra"] = r.f32()
        else:
            raise MvParseError("element %s" % el)
    out["guid"] = g.value()
    if st["trans"]:
        out["transport"] = tg.value()
        if len(offset) == 4:
            out["transport_local"] = (offset["TransportPositionX"], offset["TransportPositionY"],
                                      offset["TransportPositionZ"], offset["TransportOrientation"])
    return out


def mv_read_move_update_teleport(body):
    """Unit::BuildTeleportUpdateData read back."""
    r = MvReader(body)
    g, tg = MvGuid(), MvGuid()
    trans = r.bit()
    ts = not r.bit()
    fall = r.bit()
    if r.bit():
        raise MvParseError("teleport unk189")
    u98 = not r.bit()
    t2 = t3 = 0
    if trans:
        tg.masks(r, (7, 3, 0, 2, 6))
        t3 = r.bit()
        tg.masks(r, (5, 4))
        t2 = r.bit()
        tg.mask(r, 1)
    g.mask(r, 0)
    swim = r.bit()
    u188 = r.bit()
    mf = not r.bit()
    g.mask(r, 1)
    u228 = r.bit()
    runback = r.bit()
    u52 = r.bit()
    c240 = r.bits(19)
    selev = not r.bit()
    g.mask(r, 6)
    orient = not r.bit()
    u28 = r.bit()
    fdir = r.bit() if fall else 0
    flight = r.bit()
    u260 = r.bit()
    g.masks(r, (3, 4))
    run = r.bit()
    ub8 = not r.bit()
    r.bit()
    g.mask(r, 5)
    for _ in range(c240):
        r.bits(2)
    u236 = r.bit()
    g.mask(r, 2)
    if r.bits(22):
        raise MvParseError("teleport forces")
    mf2 = not r.bit()
    mflags = r.bits(30) if mf else 0
    g.mask(r, 7)
    if mf2:
        r.bits(13)
    if u188:
        raise MvParseError("teleport unk188")
    if flight:
        r.f32()
    seat = offset = None
    if trans:
        tg.seqs(r, (3, 5))
        r.u32()
        tz, facing = r.f32(), r.f32()
        tg.seqs(r, (4, 1, 7))
        ty = r.f32()
        if t2:
            r.u32()
        tg.seqs(r, (0, 2))
        if t3:
            r.u32()
        seat = r.i8()
        offset = (r.f32(), ty, tz, facing)
        tg.seq(r, 6)
    g.seq(r, 3)
    if fall:
        if fdir:
            r.f32(); r.f32(); r.f32()
        r.u32(); r.f32()
    g.seq(r, 4)
    for _ in range(c240):
        r.u32(); r.u32(); r.f32(); r.f32(); r.f32(); r.f32()
    if u260:
        r.f32()
    y = r.f32()
    if ub8:
        r.f32()
    if u236:
        r.f32()
    if u98:
        r.f32()
    if runback:
        r.f32()
    g.seqs(r, (2, 7))
    if swim:
        r.f32()
    x = r.f32()
    if run:
        r.f32()
    if u28:
        r.f32()
    z = r.f32()
    if ts:
        r.u32()
    if selev:
        r.f32()
    g.seq(r, 6)
    if u52:
        r.f32()
    g.seqs(r, (5, 1))
    o = r.f32() if orient else 0.0
    g.seq(r, 0)
    if u228:
        r.f32()
    return dict(guid=g.value(), x=x, y=y, z=z, o=o, mflags=mflags,
                transport=tg.value() if trans else 0, transport_seat=seat, transport_local=offset)


def mv_name_query_body(guid):
    """CMSG_NAME_QUERY (QueryHandler.cpp:134-172): guid bits 4, bit14=0, 6, 0, 7, 1, bit1C=0, 5, 2, 3; bytes 7 5 1 2 6 3 0 4."""
    b = guid.to_bytes(8, "little")
    bw = BitWriter()
    for item in (4, None, 6, 0, 7, 1, None, 5, 2, 3):
        bw.bit(0 if item is None else (b[item] != 0))
    out = bytearray(bw.flush())
    for off in (7, 5, 1, 2, 6, 3, 0, 4):
        if b[off]:
            out.append(b[off] ^ 1)
    return bytes(out)


def mv_read_name_response(body):
    """SMSG_NAME_QUERY_RESPONSE (QueryHandler.cpp:37-131) -> (guid, name or None)."""
    r = MvReader(body)
    g = MvGuid()
    g.masks(r, (3, 6, 7, 2, 5, 4, 0, 1))
    g.seqs(r, (5, 4, 7, 6, 1, 2))
    missing = r.u8()
    if not missing:
        r.u32(); r.u32(); r.u8(); r.u8(); r.u8(); r.u8()
    g.seqs(r, (0, 3))
    if missing:
        return g.value(), None
    g2, g3 = MvGuid(), MvGuid()
    g2.mask(r, 2); g2.mask(r, 7); g3.mask(r, 7); g3.mask(r, 2); g3.mask(r, 0)
    r.bit()
    g2.mask(r, 4); g3.mask(r, 5); g2.mask(r, 1); g2.mask(r, 3); g2.mask(r, 0)
    for _ in range(5):                       # MAX_DECLINED_NAME_CASES
        r.bits(7)
    g3.mask(r, 6); g3.mask(r, 3); g2.mask(r, 5); g3.mask(r, 1); g3.mask(r, 4)
    nlen = r.bits(6)
    g2.mask(r, 6)
    r.flush()
    g3.seq(r, 6); g3.seq(r, 0)
    return g.value(), r.raw(nlen).decode("utf-8", "replace")


def _mv_flag_names(value, table):
    names = [n for bit, n in table if value & bit]
    return ",".join(names) if names else "-"


def _mv_dist(a, b):
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


class _MvSpline:
    """The client's view of one SMSG_MONSTER_MOVE: polyline walked at constant speed over `dur` ms."""

    def __init__(self, t0, pts, dur, flags=0, facing=None):
        self.t0, self.pts, self.dur = t0, pts, dur
        self.flags, self.facing = flags, facing
        self.cum = [0.0]
        for a, b in zip(pts, pts[1:]):
            self.cum.append(self.cum[-1] + _mv_dist(a, b))
        self.plen = self.cum[-1]

    def end_t(self):
        return self.t0 + self.dur / 1000.0

    def speed(self):
        return self.plen / (self.dur / 1000.0) if self.dur > 0 else 0.0

    def _segment_at(self, t):
        if self.dur <= 0 or self.plen <= 0.0 or len(self.pts) < 2:
            return None
        d = min(max((t - self.t0) * 1000.0 / self.dur, 0.0), 1.0) * self.plen
        for i in range(1, len(self.pts)):
            if self.cum[i] >= d:
                seg = self.cum[i] - self.cum[i - 1]
                f = (d - self.cum[i - 1]) / seg if seg > 0 else 1.0
                return self.pts[i - 1], self.pts[i], f
        return None

    def pos_at(self, t):
        segment = self._segment_at(t)
        if segment is None:
            return self.pts[-1]
        a, b, f = segment
        return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f)

    def heading_at(self, t, initial):
        if t >= self.end_t() and self.facing is not None:
            if isinstance(self.facing, tuple):
                x, y, _ = self.pts[-1]
                return math.atan2(self.facing[1] - y, self.facing[0] - x)
            return self.facing
        # Fixed orientation, falling, and Unknown0 follow the initial facing.
        segment = self._segment_at(t) if not self.flags & (0x400 | 0x40 | 0x8) else None
        if segment is not None:
            a, b, _ = segment
            dx, dy = b[0] - a[0], b[1] - a[1]
            if abs(dx) >= 0.01 or abs(dy) >= 0.01:
                initial = math.atan2(dy, dx)
        return -initial if self.flags & 0x80000 else initial


class _MvStatus:
    """A movement-status packet: position + facing + flags. With FORWARD (and no ROOT) a client keeps the unit
    running along its facing; dead-reckoned here at `spd` for at most 10 s."""

    def __init__(self, t0, pos, o, mflags, spd):
        self.t0, self.pos, self.o, self.mflags, self.spd = t0, pos, o, mflags, spd

    def pos_at(self, t):
        if not (self.mflags & 0x1) or (self.mflags & 0x400):
            return self.pos
        dt = min(max(t - self.t0, 0.0), 10.0)
        return (self.pos[0] + math.cos(self.o) * self.spd * dt, self.pos[1] + math.sin(self.o) * self.spd * dt,
                self.pos[2])


# --- #126 create-block decode: does the SMSG_UPDATE_OBJECT create block of a unit carry its move spline? -----------------
# Layout read back from Object::BuildMovementUpdate (Object.cpp:423-835), PacketBuilder::WriteCreateBits/WriteCreateData
# (MovementPacketBuilder.cpp:308-352) and BuildValuesUpdate/BuildDynamicValuesUpdate (Object.cpp:840-905).
# Output: MOVEPKT op=CREATE spline=0|1 pos=x,y,z [dest=x,y,z passed=ms dur=ms npts=n sid=id sflags=0x.. type=n] self=0|1.
def mv_pop(m):
    return bin(m).count("1")


def mv_skip_values(r):
    """BuildValuesUpdate: u8 block count, count x u32 mask, one u32 per set bit; then BuildDynamicValuesUpdate."""
    nb = r.u8()
    n = 0
    for _ in range(nb):
        n += mv_pop(r.u32())
    r.raw(4 * n)
    if r.u8():                       # dynamic block count (the server writes 1 or 0)
        tabmask = r.u32()
        for i in range(32):
            if tabmask & (1 << i):
                r.u8()
                r.raw(4 * mv_pop(r.u32()))


def mv_read_create_movement(r):
    """BuildMovementUpdate read back for the CREATE block of any object. Returns a dict (has_living, spline, pos, ...)."""
    out = {"living": 0, "spline": 0, "self": 0, "pos": None}
    r.bit()
    has_anim = r.bit()
    has_living = r.bit()
    r.bit(); r.bit()
    n_stop = r.bits(22)
    has_vehicle = r.bit()
    r.bit(); r.bit()
    has_transport = r.bit()
    has_rot = r.bit()
    r.bit()
    out["self"] = r.bit()
    has_target = r.bit()
    r.bit(); r.bit(); r.bit()
    has_at = r.bit()
    has_tpos = r.bit()
    r.bit()
    has_stat = r.bit()
    out["living"] = has_living
    ut = None
    sp = {"has": 0}
    if has_living:
        g = MvGuid()
        g.mask(r, 2)
        r.bit()
        has_pitch = not r.bit()
        has_ut = r.bit()
        r.bit()
        ut = None
        if has_ut:
            ut = MvGuid()
            ut.masks(r, (4, 2))
            t3 = r.bit()
            ut.masks(r, (0, 1, 3, 6, 7))
            t2 = r.bit()
            ut.mask(r, 5)
            ut_t2, ut_t3 = t2, t3
        no_time = r.bit()
        g.masks(r, (6, 4, 3))
        orient0 = r.bit()
        no_counter = r.bit()
        g.mask(r, 5)
        if r.bits(22):
            raise MvParseError("create block: forces")
        no_mflags = r.bit()
        if r.bits(19):
            raise MvParseError("create block: 19-bit block")
        has_fall = r.bit()
        mflags = 0 if no_mflags else r.bits(30)
        no_selev = r.bit()
        has_spline = r.bit()
        r.bit()
        g.masks(r, (0, 7, 1))
        if has_spline:
            sp["has"] = r.bit()                      # !Finalized
            if sp["has"]:
                sp["pa"] = r.bit()
                sp["parab"] = r.bit()
                r.bit()
                sp["n"] = r.bits(20)
                sp["mode"] = r.bits(2)
                sp["flags"] = r.bits(25)
        no_extra = r.bit()
        fall_dir = r.bit() if has_fall else 0
        if not no_extra:
            r.bits(13)
    tp = None
    if has_tpos:
        tp = MvGuid()
        tp.masks(r, (4, 1, 0))
        tp_t2 = r.bit()
        tp.masks(r, (6, 5, 3, 2, 7))
        tp_t3 = r.bit()
    at_spline = at_scale = 0
    if has_at:                                   # Object.cpp hasAreaTriggerData bits
        for _ in range(6):
            r.bit()
        at_scale = r.bit()
        r.bit()
        at_spline = r.bit()
        r.bit()
        at_n = r.bits(20) if at_spline else 0
        r.bit(); r.bit(); r.bit()
    if has_anim:
        kit_mv, kit_me, kit_ai = r.bit(), r.bit(), r.bit()
    victim = None
    if has_target:
        victim = MvGuid()
        victim.masks(r, (4, 6, 5, 2, 0, 1, 3, 7))
    r.flush()
    for _ in range(n_stop):
        r.u32()
    if has_living:
        if ut is not None:
            ut.seq(r, 7)
            tx = r.f32()
            if ut_t3:
                r.u32()
            to, ty = r.f32(), r.f32()
            ut.seqs(r, (4, 1, 3))
            tz = r.f32()
            ut.seq(r, 5)
            if ut_t2:
                r.u32()
            ut.seq(r, 0)
            out["transport_seat"] = r.i8()
            ut.seqs(r, (6, 2))
            out["transport_time"] = r.u32()
            out["transport_local"] = (tx, ty, tz, to)
        g.seq(r, 4)
        spd = {}
        if has_spline:
            if sp["has"]:
                out["passed"] = r.u32()
                r.f32(); r.f32()
                pts = []
                for _ in range(sp["n"]):
                    x = r.f32(); z = r.f32(); y = r.f32()
                    pts.append((x, y, z))
                if sp["pa"]:
                    r.u32()
                mtype = r.u8()
                if mtype == 4:
                    out["facing"] = r.f32()
                elif mtype == 2:
                    fx, fz, fy = r.f32(), r.f32(), r.f32()
                    out["facing"] = (fx, fy, fz)
                if sp["parab"]:
                    r.f32()
                out["dur"] = r.u32()
                out["pts"] = pts
                out["mtype"] = mtype
                out["sflags"] = sp["flags"]
            dx = r.f32(); dz = r.f32(); out["sid"] = r.u32(); dy = r.f32()
            out["dest"] = (dx, dy, dz)
            out["spline"] = 1 if sp["has"] else 0
        spd["flight"] = r.f32()
        if not no_counter:
            r.u32()
        g.seq(r, 2)
        if has_fall:
            if fall_dir:
                r.f32(); r.f32(); r.f32()
            r.u32(); r.f32()
        g.seq(r, 1)
        spd["turn"] = r.f32()
        if not no_time:
            r.u32()
        spd["runback"] = r.f32()
        if not no_selev:
            r.f32()
        g.seq(r, 7)
        spd["pitch"] = r.f32()
        px = r.f32()
        if has_pitch:
            r.f32()
        out["orient"] = 0.0 if orient0 else r.f32()
        spd["walk"] = r.f32()
        py = r.f32()
        spd["flightback"] = r.f32()
        g.seqs(r, (3, 5, 6, 0))
        spd["swimback"] = r.f32(); spd["run"] = r.f32(); spd["swim"] = r.f32()
        pz = r.f32()
        out["pos"] = (px, py, pz)
        out["mflags"] = mflags
        out["speeds"] = spd
        out["transport"] = ut.value() if ut is not None else 0
    if has_at:
        r.raw(12 * at_n)
        r.u32()
        if at_scale:
            r.f32(); r.f32()
    if has_tpos:
        if tp_t2:
            r.u32()
        # UPDATEFLAG_GO_TRANSPORT_POSITION carries deck offsets separately
        # from the object's initial world position in the stationary block.
        ty, seat, tx = r.f32(), r.i8(), r.f32()
        tp.seqs(r, (2, 4, 1))
        if tp_t3:
            r.u32()
        stamp, to, tz = r.u32(), r.f32(), r.f32()
        tp.seqs(r, (6, 0, 5, 3, 7))
        out.update(transport=tp.value(), transport_local=(tx, ty, tz, to),
                   transport_time=stamp, transport_seat=seat)
    if has_target:
        victim.seqs(r, (7, 1, 5, 2, 6, 3, 0, 4))
    if has_vehicle:
        out["vehicle_id"] = r.u32(); r.f32()
    if has_stat:
        sy, sz, so, sx = r.f32(), r.f32(), r.f32(), r.f32()
        out["stat"] = (sx, sy, sz, so)
    if has_anim:
        if not kit_ai:
            r.raw(2)
        if not kit_me:
            r.raw(2)
        if not kit_mv:
            r.raw(2)
    if has_transport:
        out["transport_progress"] = r.u32()
    if has_rot:
        r.raw(8)
    if has_living and out["spline"] and out.get("mtype") == 3:      # WriteFacingTargetPart
        fg = MvGuid()
        fg.masks(r, (4, 7, 0, 5, 1, 2, 3, 6))
        fg.seqs(r, (4, 2, 0, 5, 6, 3, 1, 7))
    return out


class MoveLog:
    """--log-movement: MOVEPKT lines for the movers selected by `spec` ('all' = every other player, 'units' = every
    unit, else a comma list of names and/or DB guid counters)."""

    def __init__(self, client, spec, out_path=""):
        self.w = client
        spec = (spec or "").strip()
        self.all_players = spec.lower() == "all"
        self.all_units = spec.lower() == "units"
        self.want_names, self.want_counters = set(), set()
        for tok in spec.split(","):
            tok = tok.strip()
            if not tok or tok.lower() in ("all", "units"):
                continue
            if tok.isdigit():
                self.want_counters.add(int(tok))
            else:
                self.want_names.add(tok.lower())
        self.fh = open(out_path, "a", buffering=1, encoding="utf-8") if out_path else None
        self.names = {}            # raw guid -> name
        self.queried = set()
        self.spl = {}              # raw guid -> _MvSpline (last SMSG_MONSTER_MOVE)
        self.stat = {}             # raw guid -> _MvStatus newer than the last spline, else absent
        self.speeds = {}           # raw guid -> {"run": f, "swim": f}
        self.counts = {}
        self.anom = {}             # name -> {kind: n}
        self.last_trk = 0.0        # wall time of the last TRACK sweep (MV_TRACK_S)

    # --- selection / output ------------------------------------------------
    @staticmethod
    def _is_player(guid):
        return ((guid >> 52) & 0xFFF) == MV_HIGH_PLAYER

    def _self_guid(self, guid):
        cg = self.w.char_guid
        return cg is not None and (guid == cg or (guid & 0xFFFFFFFF) == (cg & 0xFFFFFFFF) and self._is_player(guid))

    def wanted(self, guid):
        if self._self_guid(guid):
            return False
        if self.all_units:
            return True
        if not self._is_player(guid):
            return False
        if self.all_players:
            return True
        if (guid & 0xFFFFFFFF) in self.want_counters:
            return True
        name = self.names.get(guid)
        return bool(name) and name.lower() in self.want_names

    def _name(self, guid):
        if guid not in self.names and self._is_player(guid) and guid not in self.queried:
            self.queried.add(guid)
            try:
                self.w.query_player_name(guid)
            except (OSError, RuntimeError):
                pass
        return self.names.get(guid, "?")

    def emit_transport(self, t, op, guid):
        """TRANSPORT_CREATE / TRANSPORT_OUT for a moving transport (not subject to the wanted filter)."""
        line = "MOVEPKT t=%d wall=%.3f op=%s guid=%d hi=motransport map=%s" % (
            int((t - self.w.login_time) * 1000), t, op, guid & 0xFFFFFFFF, self.w.map_id)
        if self.fh:
            self.fh.write(line + "\n")
        else:
            print(line, flush=True)

    def emit(self, t, op, guid, fields):
        name = self._name(guid)
        if not self.wanted(guid):
            return
        parts = ["MOVEPKT", "t=%d" % int((t - self.w.login_time) * 1000), "wall=%.3f" % t, "op=%s" % op,
                 "guid=%d" % (guid & 0xFFFFFFFF), "hi=%s" % ("player" if self._is_player(guid) else "unit"),
                 "name=%s" % name, "map=%s" % self.w.map_id]
        parts.extend("%s=%s" % kv for kv in fields)
        line = " ".join(parts)
        if self.fh:
            self.fh.write(line + "\n")
        else:
            print(line, flush=True)

    def _count(self, op):
        self.counts[op] = self.counts.get(op, 0) + 1

    def _anomaly(self, guid, kind):
        if not self.wanted(guid):
            return
        per = self.anom.setdefault(self.names.get(guid, str(guid & 0xFFFFFFFF)), {})
        per[kind] = per.get(kind, 0) + 1

    # --- client model ------------------------------------------------------
    def _model_pos(self, guid, t, spline_only=False):
        st = self.stat.get(guid)
        if st is not None and not spline_only:
            return st.pos_at(t)
        sp = self.spl.get(guid)
        return sp.pos_at(t) if sp is not None else None

    def _dr_speed(self, guid, mflags):
        sp = self.speeds.get(guid, {})
        if mflags & 0x100000:
            return sp.get("swim", MV_SWIM_SPEED_BASE)
        if mflags & movement_speed.WALKING:
            return sp.get("walk", movement_speed.DEFAULT_WALK_SPEED)
        if "run" in sp:
            return sp["run"]
        s = self.spl.get(guid)
        return s.speed() if s is not None and s.dur > 0 else 7.0

    def _track(self, t):
        """#747: every MV_TRACK_S, one TRACK line per mover this client draws: where it draws it now (p), from what
        (src = spline: the last SMSG_MONSTER_MOVE / status: dead-reckoned movement status / hold), and where this
        client itself stands (me), so the evaluator can compare the drawn track with the server [PROBE] track and
        skip movers that are out of visibility range."""
        if t - self.last_trk < MV_TRACK_S:
            return
        self.last_trk = t
        me = self.w.pos
        mes = "%.1f,%.1f,%.1f" % tuple(me[:3]) if me else "-"
        for guid in list(set(self.spl) | set(self.stat)):
            if not self.wanted(guid):
                continue
            p = self._model_pos(guid, t)
            if p is None:
                continue
            st = self.stat.get(guid)
            if st is not None:
                src = "status" if (st.mflags & 0x1) and not (st.mflags & 0x400) else "hold"
            else:
                src = "spline" if t < self.spl[guid].end_t() else "hold"
            self.emit(t, "TRACK", guid, [("p", "%.1f,%.1f,%.1f" % p), ("src", src), ("me", mes)])

    # --- packets -----------------------------------------------------------
    def handle(self, op, body, t):
        self._track(t)
        if op == MV_SMSG_NAME_QUERY_RESPONSE:
            guid, name = mv_read_name_response(body)
            if name:
                self.names[guid] = name
            return
        if op == MV_SMSG_MONSTER_MOVE:
            self._monster_move(mv_read_monster_move(body), t)
        elif op in MV_STATUS_OPS:
            label, seq, speed_kind = MV_STATUS_OPS[op]
            self._status(label, mv_read_status(body, seq), speed_kind, t)
        elif op in MV_SPLINE_OPS:
            label, seq, speed_kind = MV_SPLINE_OPS[op]
            self._spline_op(label, mv_read_status(body, seq), speed_kind, t)
        elif op == MV_SMSG_MOVE_UPDATE_TELEPORT:
            self._teleport(mv_read_move_update_teleport(body), t)
        elif op == MV_SMSG_UPDATE_OBJECT:
            self._update_object(body, t)
            return
        else:
            return
        self._count(op)

    def _update_object(self, body, t):
        """#747 visibility, without a full SMSG_UPDATE_OBJECT parser: UpdateData::BuildPacket writes the out-of-range
        block FIRST (uint16 map, uint32 blocks, uint8 3, uint32 n, n packed guids), so every unit that leaves this
        client's view (range, stealth, phase) is seen - OUT_OF_RANGE, and this client stops drawing it. VISIBLE is logged
        for the first create block of a packet that has no out-of-range block.
        #126 (2026-10-21): the blocks after it are walked too (mv_read_create_movement + mv_skip_values), and every CREATE
        block of a wanted unit logs "op=CREATE spline=0|1 pos=x,y,z [dest= passed= dur= npts= sid= sflags= type=]" so a late
        observer's create block shows whether it carried the unit's move spline (Object.cpp:497-502). A create block that
        carries one also seeds the drawn track (TRACK lines advance along it). A decode error stops the walk only."""
        r = MvReader(body)
        r.raw(2)
        nblocks = r.u32()
        if nblocks == 0:
            return
        first = True
        for _ in range(nblocks):
            typ = r.u8()
            if typ == 3:
                for _ in range(r.u32()):
                    guid = mv_read_packed_guid(r)
                    if ((guid >> 52) & 0xFFF) == MV_HIGH_MO_TRANSPORT:
                        self.emit_transport(t, "TRANSPORT_OUT", guid)
                    if self.wanted(guid) and (guid in self.spl or guid in self.stat):
                        self.emit(t, "OUT_OF_RANGE", guid, [])
                    self.spl.pop(guid, None)
                    self.stat.pop(guid, None)
                self._count(MV_SMSG_UPDATE_OBJECT)
                first = False
            elif typ in (1, 2):
                guid = mv_read_packed_guid(r)
                r.u8()                                   # object type id
                if ((guid >> 52) & 0xFFF) == MV_HIGH_MO_TRANSPORT:
                    self.emit_transport(t, "TRANSPORT_CREATE", guid)
                if first and self._is_player(guid) and self.wanted(guid):
                    self.emit(t, "VISIBLE", guid, [("first", 1)])
                first = False
                mv = mv_read_create_movement(r)
                mv_skip_values(r)
                if mv["living"] and self.wanted(guid):
                    f = [("spline", mv["spline"]), ("self", mv["self"])]
                    if mv["pos"] is not None:
                        f.append(("pos", "%.1f,%.1f,%.1f" % mv["pos"]))
                    if mv["spline"]:
                        pts = mv.get("pts") or []
                        f.append(("dest", "%.1f,%.1f,%.1f" % mv["dest"]))
                        f.append(("passed", mv.get("passed", 0)))
                        f.append(("dur", mv.get("dur", 0)))
                        f.append(("npts", len(pts)))
                        f.append(("sid", mv.get("sid", 0)))
                        f.append(("sflags", "0x%08X" % mv.get("sflags", 0)))
                        f.append(("type", mv.get("mtype", 0)))
                    self.emit(t, "CREATE", guid, f)
                    self._count(MV_SMSG_UPDATE_OBJECT)
                if mv["living"] and mv["spline"] and mv.get("pts") and mv.get("dur", 0) > 0:
                    self.spl[guid] = _MvSpline(t - mv.get("passed", 0) / 1000.0, mv["pts"], mv["dur"])
                    self.stat.pop(guid, None)
            elif typ == 0:
                mv_read_packed_guid(r)
                mv_skip_values(r)
                first = False
            else:
                return

    def _monster_move(self, mm, t):
        guid = mm["guid"]
        pts, dur = mm["pts"], mm["duration"]
        start, end = pts[0], pts[-1]
        prev = self.spl.get(guid)
        snap = snap_s = None
        if guid in self.spl or guid in self.stat:
            m = self._model_pos(guid, t)
            snap = _mv_dist(m, start) if m is not None else None
            ms = self._model_pos(guid, t, spline_only=True)
            snap_s = _mv_dist(ms, start) if ms is not None else None
        prevrem = max(0, int((prev.end_t() - t) * 1000)) if prev is not None else 0
        sp = _MvSpline(t, pts, dur)
        gaps = [_mv_dist(a, b) for a, b in zip(pts, pts[1:])]
        maxgap = max(gaps) if gaps else 0.0
        wrap = 1 if mm["offsets"] and maxgap > 100.0 else 0
        dist = _mv_dist(start, end)
        far = max([max(abs(o[0]), abs(o[1])) for o in mm["offsets"]] or [0.0])
        fields = [("sid", mm["id"]), ("type", MV_MOVE_TYPES.get(mm["type"], mm["type"])),
                  ("s", "%.1f,%.1f,%.1f" % start), ("e", "%.1f,%.1f,%.1f" % end), ("npts", len(pts)),
                  ("dur", dur), ("sflags", "0x%08X" % mm["flags"]), ("sfl", _mv_flag_names(mm["flags"], MV_SPLINE_FLAGS)),
                  ("dist", "%.1f" % dist), ("plen", "%.1f" % sp.plen),
                  ("spd", "%.2f" % sp.speed()), ("sspd", "%.2f" % (dist / (dur / 1000.0) if dur > 0 else 0.0)),
                  ("maxgap", "%.1f" % maxgap), ("far", "%.1f" % far), ("wrap", wrap),
                  ("snap", "-" if snap is None else "%.1f" % snap), ("snapS", "-" if snap_s is None else "%.1f" % snap_s),
                  ("prevrem", prevrem), ("transport", "%d" % (mm["transport"] & 0xFFFFFFFF)),
                  # every point the client walks (start, decoded packed offsets, end): t747-movepkt-eval.py rebuilds the
                  # drawn track from these instead of a straight start->end line
                  ("pts", ";".join("%.1f,%.1f,%.1f" % p for p in pts))]
        self.emit(t, "MONSTER_MOVE", guid, fields)
        if wrap:
            self._anomaly(guid, "wrap")
        if snap is not None and snap > 20.0:
            self._anomaly(guid, "snap>20")
        if mm["flags"] & (0x200 | 0x800):
            self._anomaly(guid, "flyspline")
        self.spl[guid] = sp
        self.stat.pop(guid, None)

    def _status(self, label, mi, speed_kind, t):
        guid = mi["guid"]
        pos = (mi["x"], mi["y"], mi["z"])
        sp = self.spl.get(guid)
        mid = sp is not None and sp.dur > 0 and t < sp.end_t()
        rem = int((sp.end_t() - t) * 1000) if mid else 0
        dev = _mv_dist(pos, sp.pos_at(t)) if mid else None
        # snap: how far the unit jumps on this client when the status lands (model position just before -> packet)
        mpos = self._model_pos(guid, t) if (guid in self.spl or guid in self.stat) else None
        snap = _mv_dist(mpos, pos) if mpos is not None else None
        if speed_kind and mi["extra"] is not None:
            self.speeds.setdefault(guid, {})[speed_kind] = mi["extra"]
        fields = [("p", "%.1f,%.1f,%.1f" % pos), ("o", "%.2f" % mi["o"]), ("mflags", "0x%08X" % mi["mflags"]),
                  ("mfl", _mv_flag_names(mi["mflags"], MV_MOVEMENT_FLAGS)), ("midspline", 1 if mid else 0),
                  ("rem", rem), ("dev", "-" if dev is None else "%.1f" % dev),
                  ("srvms", "-" if mi["ts"] is None else mi["ts"]),
                  ("spd", "-" if mi["extra"] is None else "%.2f" % mi["extra"]),
                  ("snap", "-" if snap is None else "%.1f" % snap),
                  ("drspd", "%.2f" % self._dr_speed(guid, mi["mflags"]))]
        self.emit(t, label, guid, fields)
        if snap is not None and snap > 20.0:
            self._anomaly(guid, "snap>20")
        if mid and mi["mflags"] & 0x1:
            self._anomaly(guid, "status-mid-spline-forward")
        if mi["mflags"] & MV_FLY_FLAGS:
            self._anomaly(guid, "flyflag")
        self.stat[guid] = _MvStatus(t, pos, mi["o"], mi["mflags"], self._dr_speed(guid, mi["mflags"]))

    def _spline_op(self, label, mi, speed_kind, t):
        guid = mi["guid"]
        sp = self.spl.get(guid)
        mid = sp is not None and sp.dur > 0 and t < sp.end_t()
        rem = int((sp.end_t() - t) * 1000) if mid else 0
        splspd = sp.speed() if mid else 0.0
        if speed_kind and mi["extra"] is not None:
            self.speeds.setdefault(guid, {})[speed_kind] = mi["extra"]
        fast_swim = 1 if label == "SPLINE_START_SWIM" and mid and splspd > 1.6 * MV_SWIM_SPEED_BASE else 0
        fields = [("midspline", 1 if mid else 0), ("rem", rem), ("splspd", "%.2f" % splspd), ("fastswim", fast_swim),
                  ("spd", "-" if mi["extra"] is None else "%.2f" % mi["extra"])]
        self.emit(t, label, guid, fields)
        if fast_swim:
            self._anomaly(guid, "fastswim")
        if label == "SPLINE_SET_FLYING":
            self._anomaly(guid, "flyflag")

    def _teleport(self, mi, t):
        guid = mi["guid"]
        pos = (mi["x"], mi["y"], mi["z"])
        m = self._model_pos(guid, t)
        snap = _mv_dist(m, pos) if m is not None else None
        fields = [("p", "%.1f,%.1f,%.1f" % pos), ("o", "%.2f" % mi["o"]), ("mflags", "0x%08X" % mi["mflags"]),
                  ("mfl", _mv_flag_names(mi["mflags"], MV_MOVEMENT_FLAGS)),
                  ("snap", "-" if snap is None else "%.1f" % snap)]
        self.emit(t, "MOVE_UPDATE_TELEPORT", guid, fields)
        self.spl.pop(guid, None)
        self.stat[guid] = _MvStatus(t, pos, mi["o"], 0, 0.0)

    def summary(self):
        ops = " ".join("0x%04X=%d" % kv for kv in sorted(self.counts.items()))
        line = "MOVEPKT-SUMMARY packets: %s" % (ops or "none")
        bots = " ".join("%s:%s" % (n, ",".join("%s=%d" % kv for kv in sorted(k.items())))
                        for n, k in sorted(self.anom.items()))
        line2 = "MOVEPKT-SUMMARY anomalies: %s" % (bots or "none")
        for ln in (line, line2):
            if self.fh:
                self.fh.write(ln + "\n")
            print(ln, flush=True)


def attach_movement_log(w, spec, out_path=""):
    """Wrap WorldClient.auto: the client's own handling runs first, then the decode; a decode error never reaches
    the run (it is logged as MOVEPKT-ERR, at most 50 per opcode)."""
    mlog = MoveLog(w, spec, out_path)
    orig = w.auto
    errs = {}

    def auto(op, body):
        t = time.time()
        res = orig(op, body)
        try:
            mlog.handle(op, body, t)
        except Exception as exc:          # noqa: BLE001 - the capture must never kill the session
            errs[op] = errs.get(op, 0) + 1
            if errs[op] <= 50:
                log("MOVEPKT-ERR op=0x%04X size=%d %s: %s" % (op, len(body), type(exc).__name__, exc))
        return res

    w.auto = auto
    return mlog

# ===========================================================================
# Playing without GM help.
#
# Everything below works only from what a real 5.4.8 client receives and sends: objects from
# SMSG_UPDATE_OBJECT (Object::BuildCreateUpdateBlockForPlayer / BuildValuesUpdate, UpdateFields.h),
# the quest log from PLAYER_FIELD_QUEST_LOG, inventory from PLAYER_FIELD_INV_SLOTS + container slots,
# known spells from the initial spellbook and subsequent changes, and the quest/loot/cast replies. The
# real-player verbs (goto-path, goto-npc, kill, accept, turnin, ...) never call a GM/SOAP verb.
# Read-only lookups (spawn positions from the world DB, see db_spawns) are optional hints only.
# ===========================================================================


SMSG_DESTROY_OBJECT = 0x14C2
SMSG_MONSTER_MOVE = 0x1A07
SMSG_PLAYER_MOVE = 0x1A32
SMSG_MOVE_UPDATE_TELEPORT = 0x15A9
SMSG_INITIAL_SPELLS = 0x045A
SMSG_QUESTGIVER_QUEST_FAILED = 0x12DE
SMSG_QUESTGIVER_QUEST_INVALID = 0x027D
SMSG_QUESTGIVER_STATUS = 0x1275
SMSG_QUESTGIVER_STATUS_MULTIPLE = 0x06CE
SMSG_QUESTUPDATE_ADD_CREDIT = 0x1645
SMSG_QUESTUPDATE_ADD_CREDIT_SIMPLE = 0x07F5
SMSG_QUEST_UPDATE_COMPLETE = 0x0776
SMSG_QUESTUPDATE_FAILED = 0x07DD
SMSG_QUESTUPDATE_FAILEDTIMER = 0x06FF
SMSG_QUESTLOG_FULL = 0x07FD
SMSG_ON_CANCEL_EXPECTED_RIDE_VEHICLE_AURA = 0x1A2A
SMSG_CLIENT_CONTROL_UPDATE = control.CLIENT_CONTROL
CMSG_QUESTGIVER_HELLO = 0x02DB
CMSG_QUESTGIVER_QUERY_QUEST = 0x12F0
CMSG_QUESTGIVER_REQUEST_REWARD = 0x0378
CMSG_QUESTGIVER_STATUS_QUERY = 0x036A
CMSG_PET_ACTION = 0x025B
CMSG_SPIRIT_HEALER_ACTIVATE = 0x0340
SMSG_SPIRIT_HEALER_CONFIRM = 0x1EAA
SMSG_SPELL_START = 0x107A
CMSG_REQUEST_VEHICLE_EXIT = 0x1DC3
SMSG_PET_SPELLS_MESSAGE = 0x095A

# SharedDefines.h SpellCastResult (the ones a fight loop reacts to)
SPELL_FAILED_OUT_OF_RANGE = 100
SPELL_FAILED_LINE_OF_SIGHT = 50
SPELL_FAILED_UNIT_NOT_INFRONT = 138

# UpdateFields.h (5.4.8 build 18414)
UF_OBJECT_END = 0x008
UF_OBJECT_DATA = 0x002
UF_ENTRY = 0x005
UF_DYNAMIC_FLAGS = 0x006
UF_ITEM_OWNER = UF_OBJECT_END + 0x000
UF_ITEM_CONTAINED = UF_OBJECT_END + 0x002
UF_ITEM_GIFT_CREATOR = UF_OBJECT_END + 0x006
UF_ITEM_STACK = UF_OBJECT_END + 0x008
UF_ITEM_EXPIRATION = UF_OBJECT_END + 0x009
UF_ITEM_SPELL_CHARGES = UF_OBJECT_END + 0x00A
UF_ITEM_DYNAMIC_FLAGS = UF_OBJECT_END + 0x00F
UF_ITEM_ENCHANTMENT = UF_OBJECT_END + 0x010
UF_ITEM_PROPERTY_SEED = UF_OBJECT_END + 0x037
UF_ITEM_RANDOM_PROPERTIES = UF_OBJECT_END + 0x038
UF_ITEM_DURABILITY = UF_OBJECT_END + 0x039
UF_ITEM_MAX_DURABILITY = UF_OBJECT_END + 0x03A
UF_ITEM_CREATE_PLAYED_TIME = UF_OBJECT_END + 0x03B
UF_ITEM_MODIFIERS_MASK = UF_OBJECT_END + 0x03C
UF_ITEM_END = UF_OBJECT_END + 0x03D
UF_CONTAINER_SLOTS = UF_ITEM_END + 0x000            # 36 slot guids
UF_CONTAINER_NUM_SLOTS = UF_ITEM_END + 0x048
UF_UNIT_CHARM = UF_OBJECT_END + 0x000
UF_UNIT_SUMMON = UF_OBJECT_END + 0x002
UF_UNIT_CRITTER = UF_OBJECT_END + 0x004
UF_UNIT_CHARMED_BY = UF_OBJECT_END + 0x006
UF_UNIT_SUMMONED_BY = UF_OBJECT_END + 0x008
UF_UNIT_CREATED_BY = UF_OBJECT_END + 0x00A
UF_UNIT_TARGET = UF_OBJECT_END + 0x00E
UF_UNIT_BATTLE_PET_COMPANION_GUID = UF_OBJECT_END + 0x010
UF_UNIT_CHANNEL_OBJECT = cast_control.CHANNEL_OBJECT_FIELD
UF_UNIT_CHANNEL_SPELL = cast_control.CHANNEL_SPELL_FIELD
UF_UNIT_BYTES_0 = UF_OBJECT_END + 0x016
UF_UNIT_HEALTH = UF_OBJECT_END + 0x019
UF_UNIT_POWER = UF_OBJECT_END + 0x01A               # 5 power slots, slot 0 = the class's primary power
UF_UNIT_MAX_HEALTH = UF_OBJECT_END + 0x01F
UF_UNIT_MAX_POWER = UF_OBJECT_END + 0x020
UF_UNIT_LEVEL = UF_OBJECT_END + 0x02F
UF_UNIT_FACTION = UF_OBJECT_END + 0x031
UF_UNIT_FLAGS = UF_OBJECT_END + 0x035
UF_UNIT_FLAGS2 = UF_OBJECT_END + 0x036
UF_UNIT_AURA_STATE = UF_OBJECT_END + 0x037
UF_UNIT_COMBAT_REACH = UF_OBJECT_END + 0x03C
UF_UNIT_MOUNT_DISPLAY = UF_OBJECT_END + 0x03F
UF_UNIT_BYTES_1 = UF_OBJECT_END + 0x044
UF_UNIT_PET_NUMBER = UF_OBJECT_END + 0x045
UF_UNIT_NPC_FLAGS = UF_OBJECT_END + 0x04F
UF_UNIT_EMOTE_STATE = UF_OBJECT_END + 0x051
UF_UNIT_BYTES_2 = UF_OBJECT_END + 0x078
UF_UNIT_WILD_BATTLE_PET_LEVEL = UF_OBJECT_END + 0x095
UF_UNIT_END = UF_OBJECT_END + 0x098
UF_PLAYER_DUEL_ARBITER = UF_UNIT_END + 0x000
UF_PLAYER_DUEL_TEAM = UF_UNIT_END + 0x009
UF_PLAYER_FLAGS = UF_UNIT_END + 0x002
REACTION_FIELDS = reactions.Fields(UF_UNIT_FACTION, UF_UNIT_FLAGS, UF_UNIT_FLAGS2, UF_PLAYER_FLAGS,
                                    UF_UNIT_CHARMED_BY, UF_UNIT_SUMMONED_BY)
UF_PLAYER_GUILD_RANK_ID = UF_UNIT_END + 0x003
UF_PLAYER_GUILD_LEVEL = UF_UNIT_END + 0x005
UF_PLAYER_LOOK = UF_UNIT_END + 0x006
UF_PLAYER_BYTES_2 = UF_UNIT_END + 0x007
UF_PLAYER_QUEST_LOG = UF_UNIT_END + 0x00B           # 50 slots x MAX_QUEST_OFFSET 15: id, state, 12 x (2 x u16 counts), time
UF_PLAYER_VISIBLE_ITEMS = UF_UNIT_END + 0x2F9
UF_PLAYER_TITLE = UF_UNIT_END + 0x31F
UF_PLAYER_KNOWN_TITLES = UF_UNIT_END + 0x3D3
UF_PLAYER_INV_SLOTS = UF_UNIT_END + 0x325           # 86 slot guids
UF_PLAYER_COINAGE = UF_UNIT_END + 0x3DD
UF_PLAYER_BYTES = UF_UNIT_END + 0x6A6
UF_PLAYER_SELF_RES_SPELL = UF_UNIT_END + 0x6A7
UF_PLAYER_BUYBACK_PRICE = UF_UNIT_END + 0x6A9
UF_PLAYER_WATCHED_FACTION_INDEX = UF_UNIT_END + 0x6C3
UF_PLAYER_XP = UF_UNIT_END + 0x3DF
UF_PLAYER_NEXT_XP = UF_UNIT_END + 0x3E0
UF_PLAYER_EXPLORED_ZONES = UF_UNIT_END + 0x5BB
UF_PLAYER_REST_XP = UF_UNIT_END + 0x683
UF_PLAYER_MAX_LEVEL = UF_UNIT_END + 0x6F7
UF_PLAYER_RUNE_REGEN = UF_UNIT_END + 0x6F8
UF_PLAYER_SKILLS = UF_UNIT_END + 0x3E1
UF_PLAYER_RESEARCHING = UF_UNIT_END + 0x70E
UF_PLAYER_MAX_TALENT_TIERS = UF_UNIT_END + 0x5A2
UF_PLAYER_TRACK_CREATURES = UF_UNIT_END + 0x5A3
UF_PLAYER_TRACK_RESOURCES = UF_UNIT_END + 0x5A4
UF_MINIMAP_TRACKING = (UF_PLAYER_TRACK_CREATURES, UF_PLAYER_TRACK_RESOURCES, UF_PLAYER_BYTES)
UF_PLAYER_DAILY_HONORABLE_KILLS = UF_UNIT_END + 0x6C1
UF_PLAYER_LIFETIME_HONORABLE_KILLS = UF_UNIT_END + 0x6C2
UF_PLAYER_GLYPH_SLOTS = UF_UNIT_END + 0x700
UF_PLAYER_GLYPH_SLOTS_ENABLED = UF_UNIT_END + 0x70C
UF_PLAYER_LFG_BONUS_FACTION_ID = UF_UNIT_END + 0x71F
UF_PLAYER_LOOT_SPEC_ID = UF_UNIT_END + 0x720
UF_GO_CREATED_BY = UF_OBJECT_END + 0x000
UF_GO_FLAGS = UF_OBJECT_END + 0x003
UF_GO_BYTES_1 = UF_OBJECT_END + 0x00A
UF_CORPSE_OWNER = UF_OBJECT_END + 0x000
UF_CORPSE_FLAGS = UF_OBJECT_END + 0x01A
QUEST_LOG_SLOTS = 50
QUEST_SLOT_FIELDS = 15
QUEST_STATE_COMPLETE = 0x1
QUEST_STATE_FAIL = 0x2
QUEST_TRACKING_UPDATES = {
    SMSG_UPDATE_OBJECT, SMSG_COMPRESSED_UPDATE_OBJECT, SMSG_QUEST_UPDATE_COMPLETE,
    SMSG_QUESTUPDATE_FAILED, SMSG_QUESTUPDATE_FAILEDTIMER, quest_rewards.RECEIPT,
    SMSG_INITIAL_SPELLS, *spellbook.CHANGES, party.packets.ROSTER,
} | quest_progress.REPLIES | currencies.REPLIES | reputation.REPLIES
ESCORT_TRACKING_UPDATES = QUEST_TRACKING_UPDATES | {
    SMSG_DESTROY_OBJECT, SMSG_MONSTER_MOVE, SMSG_PLAYER_MOVE, SMSG_NEW_WORLD,
}
PLAYER_FLAGS_GHOST = 0x10
INVENTORY_SLOT_BAG_0 = inventory.BACKPACK
UNIT_FLAG_NON_ATTACKABLE = 0x2
UNIT_FLAG_IMMUNE_TO_PC = 0x100
UNIT_FLAG_IN_COMBAT = 0x80000
UNIT_FLAG_NOT_SELECTABLE = 0x02000000
UNIT_DYNFLAG_TAPPED = 0x8
UNIT_DYNFLAG_TAPPED_BY_PLAYER = 0x10
UNIT_DYNFLAG_DEAD = 0x40
GO_DYNFLAG_LO_ACTIVATE = 0x2
UNIT_NPC_FLAG_SPELLCLICK = 0x01000000
CMSG_MOVE_SPLINE_DONE = 0x11D9
UNIT_FLAG_TAXI_FLIGHT = 0x00100000
SPLINEFLAG_FLYING = 0x00000200
SPLINEFLAG_PARABOLIC = 0x02000000
SPLINEFLAG_TRANSPORT_ENTER = 0x8000
SPLINEFLAG_TRANSPORT_EXIT = 0x10000
TYPEID_NAMES = {0: "object", 1: "item", 2: "container", 3: "unit", 4: "player", 5: "gameobject",
                6: "dynobj", 7: "corpse", 8: "areatrigger", 9: "sceneobject"}

NAV_Z_LIFT = 0.5

def nav_module():
    return navigation


def db_spawns(kind, entry, map_id):
    """Optional read-only hint: spawn positions of a creature/gameobject entry on `map_id` from the world DB, via the
    mysql command-line client. Needs MOP_MYSQL_BIN (path of mysql) and MOP_DB_HOST / MOP_DB_PORT / MOP_DB_USER /
    MOP_DB_PASS / MOP_DB_WORLD; returns [] when they are not set or the query fails. Never writes."""
    mysql = os.environ.get("MOP_MYSQL_BIN")
    db = os.environ.get("MOP_DB_WORLD")
    if not mysql or not db:
        return []
    table = "creature" if kind == "unit" else "gameobject"
    query = "SELECT position_x, position_y, position_z FROM %s WHERE id=%d AND map=%d" % (table, int(entry), int(map_id))
    cmd = [mysql, "-h", os.environ.get("MOP_DB_HOST", "127.0.0.1"), "-P", os.environ.get("MOP_DB_PORT", "3306"),
           "-u", os.environ.get("MOP_DB_USER", ""), "-N", "-B", db, "-e", query]
    env = dict(os.environ)
    if os.environ.get("MOP_DB_PASS") is not None:
        env["MYSQL_PWD"] = os.environ["MOP_DB_PASS"]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=15, env=env).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        log("db_spawns: lookup failed (%s)" % exc)
        return []
    pts = []
    for line in out.splitlines():
        try:
            pts.append(tuple(float(v) for v in line.split("\t")[:3]))
        except ValueError:
            pass
    return pts


def po_read_values(r):
    """Read static fields and packed dynamic tabs from a values update."""
    nb = r.u8()
    mask = r.raw(4 * nb)
    vals = {}
    for bi, b in enumerate(mask):
        if b:
            for bit in range(8):
                if b & (1 << bit):
                    vals[bi * 8 + bit] = struct.unpack("<I", r.raw(4))[0]
    dynamic = {}
    for block in range(r.u8()):
        tabmask = r.u32()
        for index in range(32):
            if tabmask & (1 << index):
                fields = sum(mv_pop(r.u32()) for _ in range(r.u8() & 0x7F))
                dynamic[block * 32 + index] = tuple(r.u32() for _ in range(fields))
    return vals, dynamic


def _d3(a, b):
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def _d2(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


class TrackedObject:
    """One object this client has been told about (create block + later values / movement packets)."""

    def __init__(self, guid, typeid):
        self.guid = guid
        self.typeid = typeid
        self.fields = {}
        self.dynamic_fields = {}
        self.transport_progress = None
        self.transport_phase = None
        self.deck_attachment = None
        self.out_of_range_position = None
        self.vehicle_id = None
        self.movement_flags = 0
        self.seated_transport = None
        self.pos = None
        self.o = 0.0
        self.spline = None
        self.last_parabolic_spline = None
        self.last_teleport = None
        self.speeds = {}
        self.seen = time.time()

    def observe_transport(self, movement):
        transport = movement.get("transport")
        self.observe_seat(transport, movement.get("transport_seat"))
        offset = movement.get("transport_local")
        self.deck_attachment = ((transport, offset)
                                if transport and transports.is_world_transport(transport) and offset else None)

    def observe_seat(self, transport, seat):
        self.seated_transport = ((transport, seat)
                                 if transport and seat is not None and 0 <= seat < vehicles.SEAT_COUNT else None)

    @property
    def kind(self):
        return {3: "unit", 4: "player", 5: "go", 6: "dynobj", 7: "corpse", 8: "area-trigger",
                1: "item", 2: "item"}.get(self.typeid, "other")

    def u32(self, idx, default=0):
        return self.fields.get(idx, default)

    def u64(self, idx):
        return self.fields.get(idx, 0) | (self.fields.get(idx + 1, 0) << 32)

    def item_modifier(self, index):
        mask = self.u32(UF_ITEM_MODIFIERS_MASK)
        if not mask & (1 << index):
            return 0
        values = self.dynamic_fields.get(0, ())
        if len(values) != mask.bit_count():
            return None
        return values[(mask & ((1 << index) - 1)).bit_count()]

    @property
    def entry(self):
        e = self.fields.get(UF_ENTRY)
        if e:
            return e
        if (self.guid >> 52) in (0xF11, 0xF13, 0xF15, 0xF14):
            return (self.guid >> 32) & 0xFFFFF
        return 0

    @property
    def health(self):
        return self.fields.get(UF_UNIT_HEALTH, 0)

    @property
    def max_health(self):
        return self.fields.get(UF_UNIT_MAX_HEALTH, 0)

    @property
    def dynflags(self):
        return self.fields.get(UF_DYNAMIC_FLAGS, 0)

    @property
    def go_flags(self):
        return self.u32(UF_GO_FLAGS)

    @property
    def go_state(self):
        return self.u32(UF_GO_BYTES_1) & 0xFF

    @property
    def go_type(self):
        return (self.u32(UF_GO_BYTES_1) >> 8) & 0xFF

    @property
    def shapeshift_form(self):
        return self.u32(UF_UNIT_BYTES_2) >> 24

    @property
    def aura_state(self):
        return self.u32(UF_UNIT_AURA_STATE)

    @property
    def unit_flags(self):
        return self.fields.get(UF_UNIT_FLAGS, 0)

    @property
    def npc_flags(self):
        return self.u32(UF_UNIT_NPC_FLAGS)

    @property
    def combat_reach(self):
        return struct.unpack("<f", struct.pack("<I", self.u32(UF_UNIT_COMBAT_REACH)))[0]

    @property
    def release_timer_visible(self):
        return bool(self.u32(UF_PLAYER_BYTES) & 0x08)

    @property
    def self_res_spell_id(self):
        return self.u32(UF_PLAYER_SELF_RES_SPELL) or None

    def is_ghost(self):
        return self.typeid == 4 and bool(self.u32(UF_PLAYER_FLAGS) & PLAYER_FLAGS_GHOST)

    def alive(self):
        # Released players can have one hit point while the ghost flag is set.
        return self.health > 0 and not (self.dynflags & UNIT_DYNFLAG_DEAD) and not self.is_ghost()

    def attackable(self):
        f = self.unit_flags
        return not (f & (UNIT_FLAG_NON_ATTACKABLE | UNIT_FLAG_NOT_SELECTABLE | UNIT_FLAG_IMMUNE_TO_PC))

    def tapped_by_other(self):
        d = self.dynflags
        return bool(d & UNIT_DYNFLAG_TAPPED) and not (d & UNIT_DYNFLAG_TAPPED_BY_PLAYER)

    def position(self, t=None):
        if self.spline is not None:
            return self.spline.pos_at(time.time() if t is None else t)
        return self.pos

    def short(self):
        p = self.position()
        ps = "%.1f,%.1f,%.1f" % p if p else "-"
        extra = ""
        if self.typeid in (3, 4):
            extra = " hp=%d/%d lvl=%d flags=0x%X dyn=0x%X npc=0x%X" % (
                self.health, self.max_health, self.u32(UF_UNIT_LEVEL), self.unit_flags, self.dynflags,
                self.u32(UF_UNIT_NPC_FLAGS))
        elif self.typeid == 5:
            extra = " dyn=0x%X state=%d" % (self.dynflags, self.u32(UF_GO_BYTES_1) & 0xFF)
        return "guid=%d type=%s entry=%d pos=%s%s" % (self.guid, TYPEID_NAMES.get(self.typeid, self.typeid),
                                                      self.entry, ps, extra)


class PlayState:
    """Client-side world model and the real-player step verbs. Attached to a WorldClient as `w.play`."""

    def __init__(self, w):
        self.w = w
        self.objs = {}
        self.pending_speeds = []
        self.known_spells = set()
        self.spellbook_seen = False
        self.talent_layout = None
        self.quest_prev = None          # qid -> (state, counts) at the last own-player update
        self.quest_credit = {}          # (qid, objectId) -> (count, required)
        self.quest_rewarded = set()
        self.quest_receipts = {}
        self.quest_reward_error = None
        self.quest_completed_pkt = set()
        self.quest_failed = set()
        self.quest_details = None
        self.offer = None               # last SMSG_QUESTGIVER_OFFER_REWARD {quest, choices}
        self.request_items = None       # last SMSG_QUESTGIVER_REQUEST_ITEMS {quest, can_complete}
        self.quest_invalid = None
        self.qg_status = {}             # guid -> SMSG_QUESTGIVER_STATUS value
        self.combat = combat_state.CombatState()
        self.control = control.ControlState()
        self.combo_points = combo_points.ComboPoints()
        self.runes = runes.Runes(UF_PLAYER_RUNE_REGEN)
        self.selection = targeting.Selection()
        self.melee = melee.Melee()
        self.auto_repeat = auto_repeat.AutoRepeat()
        self.threat = threat.Threat()
        self.totems = totems.Totems()
        self.capacitor_totem = capacitor_totem.CapacitorTotem()
        self.windwalk_spell_observer = None
        self.cast_control = cast_control.CastControl()
        self.channel_healing = channel_healing.ChannelHealing()
        self.soul_swap = soul_swap.SoulSwap()
        self.seed_of_corruption = seed_of_corruption.SeedOfCorruption()
        self.evocation = evocation.Evocation(UF_UNIT_POWER, UF_UNIT_MAX_POWER)
        self.self_aura_observer = None
        self.alter_time = alter_time.AlterTime(UF_UNIT_POWER)
        self.mirror_image_casts = mirror_image.MirrorImageCasts()
        self.rune_of_power = rune_of_power.RuneOfPower()
        self.healing_auras = {verb: healing_auras.HealingAuras(verb) for verb in healing_auras.SPELLS}
        self.posture = posture.Posture(UF_UNIT_BYTES_1)
        self.roll = roll_movement.RollMovement(self)
        self.knockback = knockback.Knockback(self)
        self.movement_force = movement_force.MovementForce()
        self.cast_fail = []             # (t, spell, result)
        self.death = death_recovery.DeathRecovery()
        self.party_resurrection = party_resurrection.PartyResurrection()
        self.death_gate = death_gate.DeathGate()
        self.zen_pilgrimage = zen_pilgrimage.ZenPilgrimage()
        self.battleground_revive = battleground_revive.BattlegroundRevive()
        self.vehicle = False
        self.vehicle_guid = None
        self.vehicle_seat = None
        self.passenger_offset = None
        self.vehicle_control_guid = None
        self.vehicle_t = 0.0
        self.vehicle_why = None
        self.last_vehicle_status = None
        self.rooted = False
        self.movement_effects = movement_effects.MovementEffects()
        self.flight = flying_mount.Flight()
        self.vehicle_flight = vehicle_flight.VehicleFlight()
        self.pos_corrected = 0          # bumps on every server-side change of this client's position
        self.pending_worldport = None
        self.teleport_arrival = None
        self.cross_map_arrival = None
        self.transfer_aborts = {}
        self.trigger_denials = {}
        self.entry_error = None
        self.own_spline = None          # (t_end, end_pos) of a server spline moving this character
        self.taxi_spline = None         # (t_end, map, spline_id, end_pos) awaiting client confirmation
        self._taxi_motion = None        # Read-only position estimate for the active spline
        self.errors = {}
        self.parsed_updates = 0
        self.auto_shot = set()
        self.rest_s = float(os.environ.get("HEADLESS_REST_S", "45"))   # kill: max out-of-combat rest before a pull (0 = off)
        self.spell_cd = {}
        self.gcd_until = 0.0
        self.dot_until = {}
        self.char_class = None
        self.used_go = {}               # guid -> time (collect from GOs: do not reuse a just-used node)
        self.open_spell_ok = {}         # entry -> opening spell confirmed by this object's loot window
        self._nav_fallback_logged = False
        self.cutscenes = cutscenes.Cutscenes()
        self.control_bar = None
        self.used_targets = {}          # (verb, entry) -> guids already used (distinct-target selection)
        self.extra_move_flags = 0       # Per-command ground, swim or flight flags.
        self.last_seen = {}             # (kind, entry) -> {guid: (map, pos)} of objects that left this client's view
        self.cur_near = None            # the running verb's near=x,y,z hint (goto_object uses it when no target is in view)
        self.spirit_confirm = None      # time of the last SMSG_SPIRIT_HEALER_CONFIRM
        self.spell_seen_t = 0.0         # last SMSG_SPELL_START / SMSG_SPELL_GO
        self.max_deaths = 3             # a kill/collect verb that dies more often than this logs STUCK (deaths=N)
        self.max_dry_kills = 10         # collect from=: kills without the item count changing before STUCK (dry=N)

    # ------------------------------------------------------------------ helpers
    def me(self):
        return self.objs.get(self.w.char_guid)

    def player_level(self):
        me = self.me()
        return me.u32(UF_UNIT_LEVEL) if me is not None else None

    def money_copper(self):
        me = self.me()
        return me.u64(UF_PLAYER_COINAGE) if me is not None else None

    def in_combat(self):
        me = self.me()
        return bool(me and me.unit_flags & UNIT_FLAG_IN_COMBAT)

    def on_taxi(self):
        me = self.me()
        return (self.taxi_spline is not None or self.w.npc_services.awaiting_taxi_spline()
                or bool(me and me.u32(UF_UNIT_FLAGS) & UNIT_FLAG_TAXI_FLIGHT))

    def taxi_grounded(self):
        me = self.me()
        return (self.pending_worldport is None and self.w.map_id is not None and self.w.pos is not None
                and me is not None and UF_UNIT_FLAGS in me.fields and not self.on_taxi())

    def taxi_position(self):
        if not self.on_taxi():
            return {}
        spline = self._taxi_motion
        if (spline is None or self.taxi_spline is None or self.pending_worldport is not None
                or self.taxi_spline[1] != self.w.map_id):
            return {"position_source": "last_known", "taxi": {"status": "awaiting_spline"}}
        now = time.monotonic()
        return {"position": spline.pos_at(now), "position_source": "taxi_spline_estimate",
                "last_known_position": self.w.pos, "taxi": {
                    "status": "in_flight", "spline_id": self.taxi_spline[2],
                    "segment_end_position": spline.pts[-1],
                    "segment_remaining_seconds": round(max(0.0, spline.end_t() - now), 3),
                }}

    def _movement_speed(self, mode, default):
        me = self.me()
        speed = me.speeds.get(mode) if me else None
        return speed if speed is not None and math.isfinite(speed) and speed >= 0 else default

    def run_speed(self):
        return self._movement_speed("run", 7.0)

    def run_back_speed(self):
        return self._movement_speed("runback", movement_speed.DEFAULT_RUN_BACK_SPEED)

    def walk_speed(self):
        return min(self.run_speed(), self._movement_speed("walk", movement_speed.DEFAULT_WALK_SPEED))

    def ground_speed(self):
        return self.walk_speed() if self.extra_move_flags & movement_speed.WALKING else self.run_speed()

    def swim_speed(self):
        return self._movement_speed("swim", movement_speed.DEFAULT_SWIM_SPEED)

    def apply_speeds(self):
        player = self.me()
        world = self.w
        if player is None or world.pos is None:
            return
        for update, counter, speed in self.pending_speeds:
            mode, opcode, fields, _ = movement_speed.UPDATES[update]
            player.speeds[mode] = speed
            body = build_movement_body(
                fields, world.char_guid, *world.pos, world.orientation,
                movement_flags=self.extra_move_flags | self.flight.flags | self.movement_effects.flags,
                timestamp_ms=world._move_ts(),
                transport=world._transport_tuple(), count=counter, extra_float=speed,
            )
            world.send_packet(opcode, body)
            session.emit_data(world, f"{mode}_speed_changed", {
                "yards_per_second": round(speed, 4), "counter": counter,
            })
        self.pending_speeds.clear()

    def is_dead(self):
        me = self.me()
        if me is None:
            return False
        return (me.max_health > 0 and me.health == 0) or me.is_ghost()

    def is_ghost(self):
        me = self.me()
        return bool(me and me.is_ghost())

    def _forget(self, guid, *, out_of_range=False):
        """Drop an object, remembering where it was last seen (a player remembers where the quest giver stood)."""
        self.combat.forget(guid)
        self.combo_points.forget(guid)
        self.melee.forget(guid)
        self.auto_repeat.latest.pop(guid, None)
        self.threat.tables.pop(guid, None)
        self.cast_control.units.pop(guid, None)
        self.totems.forget(guid)
        o = self.objs.pop(guid, None)
        if o is not None and o.kind in ("unit", "go") and o.position():
            per = self.last_seen.setdefault((o.kind, o.entry), {})
            point = o.position()
            if out_of_range and o.kind == "unit" and not o.deck_attachment:
                o.out_of_range_position = point
            per[guid] = (self.w.map_id, point)
            if len(per) > 20:
                per.pop(next(iter(per)))

    def remembered(self, entry, kinds):
        """Last-seen positions (this map) of objects of `entry` that are out of view, nearest first."""
        pts = []
        for k in kinds:
            for _g, (m, p) in self.last_seen.get((k, int(entry)), {}).items():
                if m == self.w.map_id:
                    pts.append(p)
        return sorted(pts, key=lambda p: _d3(p, self.w.pos)) if self.w.pos else pts

    def objects_of(self, entry, kinds):
        return [o for o in self.objs.values() if o.entry == int(entry) and o.kind in kinds and o.position()]

    def nearest(self, entry, kinds, pred=None, exclude=()):
        best, bd = None, 1e18
        me = self.w.pos
        if me is None:
            return None
        # never pick the vehicle this character sits in (riding a Mountain Horse 36540 and lassoing other
        # 36540s: the nearest one was always the own mount, OUT_OF_RANGE / no credit)
        own = (self.vehicle_guid, getattr(self.w, "move_guid", None)) if getattr(self, "vehicle", False) else ()
        for o in self.objects_of(entry, kinds):
            if o.guid in exclude or (own and o.guid in own) or (pred and not pred(o)):
                continue
            d = _d3(o.position(), me)
            if d < bd:
                best, bd = o, d
        return best

    def attackers(self):
        """Live units whose target is this character and that are in combat (fight back)."""
        me = self.w.char_guid
        out = []
        for o in self.objs.values():
            if o.typeid == 3 and o.alive() and o.u64(UF_UNIT_TARGET) == me and o.unit_flags & UNIT_FLAG_IN_COMBAT:
                if o.position() and self.w.pos and _d3(o.position(), self.w.pos) < 40:
                    out.append(o)
        # a unit that hit this character in the last 4 s is an attacker even when the 40 yd check (own position
        # out of date after a server spline) or its target field says otherwise - a careful rest sat through 40 hits
        seen = {o.guid for o in out}
        now = time.time()
        for t, att, vic, _dmg in getattr(self.w, "melee_log", [])[-60:]:
            if vic == me and now - t <= 4.0 and att not in seen:
                o = self.objs.get(att)
                if o is not None and o.typeid == 3 and o.alive():
                    out.append(o)
                    seen.add(att)
        return out

    def too_strong(self, o):
        """careful: a unit with more than 8x this character's health (a quest elite such as Koroth the Hillbreaker,
        7410 hp against 484) is not fought back - a player runs from it and lets the quest script handle it."""
        if getattr(self, "brave", False):
            return False  # kill brave=1: fight the elite whatever its health (an encounter boss the quest needs)
        me_ = self.me()
        if not (getattr(self, "careful", False) and me_ is not None and me_.max_health > 0
                and o.max_health > 8 * me_.max_health):
            return False
        # owner 2026-11-15: an elite that a friendly NPC is tanking (Gorerot on Prince Liam in the 24904 battle) is
        # helped down like a player would - only when its victim is an ally, never when it is on this character
        tv = o.u64(UF_UNIT_TARGET)
        # a unit that hit this character in the last 6 s (melee or spell) is on it, whatever its target field says
        if tv and tv != self.w.char_guid and not self.hit_by(o.guid, 6.0):
            ally = self.objs.get(tv)
            if ally is not None and ally.typeid == 3 and ally.alive() and not ally.attackable():
                return False
        return True

    def pick_attacker(self, att):
        """which attacker to fight first, like a player keeps hitting the mob already on them: the unit this
        character last swung at, else the most damaged one, else the nearest (a hold left a Slavedriver at 8 hp and
        the next kill step turned to a fresh one at full health, and the character died between the two)."""
        last = getattr(self.w, "last_attack_guid", None)
        for a in att:
            if last is not None and a.guid == last:
                return a

        def frac(a):
            return (a.health / float(a.max_health)) if getattr(a, "max_health", 0) else 1.0
        return min(att, key=lambda a: (round(frac(a), 2), _d3(a.position(), self.w.pos)))

    def in_avoid(self, pt, avoid):
        """follow avoid=: the live unit of an avoided entry whose radius contains `pt` (2D), else None."""
        for e, r in avoid:
            for o in self.objects_of(e, ("unit",)):
                op = o.position()
                if o.alive() and op and math.hypot(pt[0] - op[0], pt[1] - op[1]) < r:
                    return (o, r)
        return None

    def avoid_point(self, pt, avoid, margin=2.0):
        """follow avoid=: `pt` moved out to the nearest point just outside every avoided unit's radius (straight
        out from the unit; from the unit toward this character when `pt` is the unit's own spot)."""
        for _k in range(4):
            hit = self.in_avoid(pt, avoid)
            if hit is None:
                return pt
            o, r = hit
            op = o.position()
            vx, vy = pt[0] - op[0], pt[1] - op[1]
            if math.hypot(vx, vy) < 0.5 and self.w.pos:
                vx, vy = self.w.pos[0] - op[0], self.w.pos[1] - op[1]
            vl = math.hypot(vx, vy) or 1.0
            pt = (op[0] + (r + margin) * vx / vl, op[1] + (r + margin) * vy / vl, pt[2])
        return pt

    def camp_foes(self, center, radius, entries=()):
        """positions of the live hostile units within `radius` yd of `center` (units of `entries` when given, else
        every attackable unit without NPC flags above level 1)."""
        out = []
        for o in self.objs.values():
            if o.typeid != 3 or not o.alive() or not o.attackable() or not o.position():
                continue
            if entries:
                if o.entry not in entries:
                    continue
            elif o.u32(UF_UNIT_NPC_FLAGS) or o.u32(UF_UNIT_LEVEL) <= 1:
                continue
            if _d3(o.position(), center) < radius:
                out.append(o.position())
        return out

    def quiet_point(self, center, foes, rings=(30.0,), n=16):
        """the point on a ring around `center` farthest from every foe position. Returns (point, nearest-foe yd)."""
        best_pt, best_d = None, -1.0
        for r in rings:
            for k in range(n):
                ang = k * 2.0 * math.pi / n
                pt = (center[0] + r * math.cos(ang), center[1] + r * math.sin(ang), center[2])
                dmin = min(math.hypot(pt[0] - f[0], pt[1] - f[1]) for f in foes) if foes else 1e9
                if dmin > best_d:
                    best_pt, best_d = pt, dmin
        return best_pt, best_d

    def hit_by(self, guid, secs=4.0):
        """`guid` hit this character in the last `secs` seconds."""
        me = self.w.char_guid
        now = time.time()
        return any(att == guid and vic == me and now - t <= secs for t, att, vic, _d in getattr(self.w, "melee_log", [])[-60:])

    def hit_recently(self, secs=3.0):
        """this character took a melee hit in the last `secs` seconds."""
        me = self.w.char_guid
        now = time.time()
        return any(vic == me and now - t <= secs for t, _a, vic, _d in getattr(self.w, "melee_log", [])[-60:])

    def quest_log(self):
        me = self.me()
        out = {}
        if me is None:
            return out
        for s in range(QUEST_LOG_SLOTS):
            base = UF_PLAYER_QUEST_LOG + s * QUEST_SLOT_FIELDS
            qid = me.fields.get(base, 0)
            if not qid:
                continue
            counts = []
            for i in range(12):
                v = me.fields.get(base + 2 + i, 0)
                counts += [v & 0xFFFF, v >> 16]
            out[qid] = {"slot": s, "state": me.fields.get(base + 1, 0), "counts": counts,
                        "deadline_unix": me.fields.get(base + 14, 0)}
        return out

    def quest_status(self, qid):
        """none | incomplete | complete | failed | rewarded (rewarded = the reward packet came and it left the log)."""
        qid = int(qid)
        log_ = self.quest_log()
        if qid in log_:
            st = log_[qid]["state"]
            if st & QUEST_STATE_FAIL or qid in self.quest_failed:
                return "failed"
            if st & QUEST_STATE_COMPLETE or qid in self.quest_completed_pkt:
                return "complete"
            return "incomplete"
        if qid in self.quest_rewarded or self.w.quest_progress.completed(qid) is True:
            return "rewarded"
        return "none"

    def quest_state_str(self, qid):
        if not qid:
            return "-"
        qid = int(qid)
        st = self.quest_status(qid)
        q = self.quest_log().get(qid)
        cnt = ""
        if q:
            nz = [c for c in q["counts"] if c]
            if nz:
                cnt = "(" + ",".join(str(c) for c in nz) + ")"
        return "%d:%s%s" % (qid, st, cnt)

    def inventory(self):
        """[(bag, slot, item guid, entry, count)] for the backpack and the four bags."""
        return self._storage_items(inventory.PACK_SLOTS, inventory.CARRIED_BAG_SLOTS)

    def equipped_inventory(self):
        """Worn gear and equipped bags in the same format as inventory()."""
        return self._storage_items(range(len(inventory.SLOT_NAMES)), ())

    def bank_inventory(self):
        """Occupied slots in the personal bank and its equipped bags."""
        return self._storage_items(inventory.BANK_SLOTS, inventory.BANK_BAG_SLOTS)

    def buyback_inventory(self):
        return self._storage_items(merchant.BUYBACK_SLOTS, (), unknown_stack=None)

    def _bag_at(self, player, slot):
        return self.objs.get(player.u64(UF_PLAYER_INV_SLOTS + 2 * slot))

    @staticmethod
    def _container_slots(bag):
        return range(min(36, bag.u32(UF_CONTAINER_NUM_SLOTS))) if bag is not None else range(0)

    def carried_slot_range(self, bag):
        if bag == inventory.BACKPACK:
            return inventory.PACK_SLOTS
        me = self.me()
        if me is None or bag not in inventory.CARRIED_BAG_SLOTS:
            return range(0)
        return self._container_slots(self._bag_at(me, bag))

    def _storage_items(self, main_slots, bag_slots, *, unknown_stack=1):
        me = self.me()
        items = []
        if me is None:
            return items
        for slot in main_slots:
            g = me.u64(UF_PLAYER_INV_SLOTS + 2 * slot)
            if g:
                it = self.objs.get(g)
                count = it.u32(UF_ITEM_STACK) if it else 0
                items.append((INVENTORY_SLOT_BAG_0, slot, g, it.entry if it else 0, count or unknown_stack))
        for bslot in bag_slots:
            bag = self._bag_at(me, bslot)
            for s in self._container_slots(bag):
                g = bag.u64(UF_CONTAINER_SLOTS + 2 * s)
                if g:
                    it = self.objs.get(g)
                    items.append((bslot, s, g, it.entry if it else 0, max(1, it.u32(UF_ITEM_STACK)) if it else 1))
        return items

    def item_count(self, entry):
        return sum(c for _b, _s, _g, e, c in self.inventory() if e == int(entry))

    def free_bag_slots(self):
        """Empty slots in the carried bags once their sizes have arrived."""
        if self.me() is None:
            return None
        equipped = inventory.equipment_slots(self, UF_PLAYER_INV_SLOTS)
        return inventory.carried_space(self, self.inventory(), equipped)["free"]

    def find_item(self, entry):
        for b, s, g, e, c in self.inventory():
            if e == int(entry):
                return b, s, g
        return None

    def pos_str(self):
        p = self.w.pos or (0.0, 0.0, 0.0)
        return "%s %.1f %.1f %.1f" % (self.w.map_id, p[0], p[1], p[2])

    def stuck(self, verb, args, reason, quest=None):
        try:
            if not self.control.movement.suspended(self.w):
                self.w.move_stop()
        except Exception:                  # noqa: BLE001 - best effort before exiting
            pass
        log("STUCK verb=%s args=%s reason=%s pos=%s quest=%s"
            % (verb, ",".join(args) or "-", str(reason).replace(" ", "_"), self.pos_str(), self.quest_state_str(quest)))
        raise session.GameplayStopped(verb, reason, self.w.map_id, self.w.pos, quest)

    def ok(self, verb, args, extra=""):
        log("OK %s %s%s" % (verb, " ".join(args), (" " + extra) if extra else ""))

    # ------------------------------------------------------------------ packets
    def tick_forced_movement(self):
        self.knockback.tick()
        self.roll.tick()
        if self.knockback.active:
            return self.knockback.next_at
        if self.roll.active:
            return self.roll.next_at
        return None

    def on_packet(self, op, body):
        try:
            self._on_packet(op, body)
        except Exception as exc:          # noqa: BLE001 - a decode error must never end the session
            n = self.errors.get(op, 0) + 1
            self.errors[op] = n
            if n <= 20:
                log("PLAY-PARSE-ERR op=0x%04X size=%d %s: %s" % (op, len(body), type(exc).__name__, exc))
        else:
            if op in (SMSG_CLIENT_CONTROL_UPDATE, SMSG_MONSTER_MOVE, SMSG_PET_SPELLS_MESSAGE,
                      SMSG_ON_CANCEL_EXPECTED_RIDE_VEHICLE_AURA):
                self._observe_vehicle()
        # a server spline moving this character (knockback, charge, vehicle exit): adopt its end when it is done
        if self.own_spline is not None and time.time() >= self.own_spline[0]:
            self.w.pos = self.own_spline[1]
            self.own_spline = None
            self.pos_corrected += 1

    def _on_packet(self, op, body):
        w = self.w
        if op == SMSG_UPDATE_OBJECT:
            self._update_object(body)
        elif op == SMSG_COMPRESSED_UPDATE_OBJECT:
            self._update_object(zlib.decompress(body[4:]))
        elif op in movement_effects.UPDATES:
            self.movement_effects.receive(w, op, ByteReader(body))
        elif op in movement_force.UPDATES:
            self.movement_force.receive(w, op, ByteReader(body))
        elif op == knockback.START:
            self.knockback.receive(ByteReader(body), nav_module(), build_movement_body)
        elif op == posture.UPDATE:
            self.posture.receive(w, body)
        elif op in (vehicles.SET_VEHICLE_RECORD, vehicles.DISMOUNT):
            vehicles.observe_vehicle_record(w, ByteReader(body), op)
        elif op in flying_mount.UPDATES:
            self.flight.receive(w, ByteReader(body), op, on_vehicle=self.vehicle_flight.receive_direct)
        elif op in vehicle_flight.SPLINE_LAYOUTS:
            self.vehicle_flight.receive_spline(w, ByteReader(body), op)
        elif op in movement_speed.UPDATES:
            _, _, _, decode = movement_speed.UPDATES[op]
            guid, counter, speed = decode(ByteReader(body))
            if guid == w.char_guid:
                self.pending_speeds.append((op, counter, speed))
        elif op in spell_charges.REPLIES:
            if w.spell_charges.receive(w.char_guid, op, ByteReader(body)):
                session.emit_data(w, "spell_charges_changed", w.spell_charges.snapshot())
        elif op == totems.CREATED:
            row = self.totems.receive(w, ByteReader(body))
            self.capacitor_totem.observe_totem(row)
        elif op == combat_state.SPELL_HISTORY:
            self.combat.receive_history(w.char_guid, ByteReader(body))
        elif op in threat_packets.OPCODES:
            self.threat.receive(w, op, ByteReader(body))
        elif op == combat_state.ITEM_COOLDOWN:
            item, spell = struct.unpack("<QI", body)
            obj = self.objs.get(item)
            event = self.combat.observe_equip(w.char_guid, item, obj.entry if obj else 0, spell)
            session.emit_data(w, "item_equip_cooldown", event)
        elif op in (targeting.BREAK_TARGET, targeting.CLEAR_TARGET):
            self.selection.receive(w, UF_UNIT_TARGET, op, ByteReader(body))
        elif op in (runes.CONVERT, runes.RESYNC):
            self.runes.receive(w, op, ByteReader(body))
        elif op in (combo_points.PLAYER, combo_points.MOVER):
            self.combo_points.receive(w, op, ByteReader(body))
        elif op in control.OPCODES:
            self.control.receive(w, op, ByteReader(body))
        elif op in combat_state.OPCODES:
            aura_update = None
            if op == combat_state.AURA_UPDATE:
                active = [tracker for tracker in self.healing_auras.values() if tracker.profile.spell in self.known_spells]
                self_observer = self.self_aura_observer
                watches_seed = seed_of_corruption.SPELL in self.known_spells
                if (active or watches_seed or self_observer is not None or self.evocation.pending is not None
                        or self.evocation.last is not None or self.alter_time.window is not None):
                    def aura_update(guid, before, current):
                        for tracker in active:
                            tracker.observe_auras(w.char_guid, guid, before, current)
                        if watches_seed:
                            self.seed_of_corruption.observe_auras(w, guid, before, current)
                        if guid == w.char_guid:
                            self.evocation.observe(w)
                            self.alter_time.observe_auras(w, current)
                            if self_observer is not None:
                                self_observer(current)

            power = self.combat.handle(op, ByteReader(body), lambda guid: guid == w.char_guid or guid in self.objs,
                                       on_auras=aura_update)
            if power and power[0] == w.char_guid:
                combat_state.merge_player_power(self, power[1], UF_UNIT_POWER)
                self.evocation.observe(w)
        elif op == spell_areas.DESPAWN:
            self.rune_of_power.receive_despawn(ByteReader(body))
        elif op == SMSG_DESTROY_OBJECT:
            r = MvReader(body)
            g = MvGuid()
            g.masks(r, (3, 2, 4, 1))
            on_death = r.bit()
            g.masks(r, (7, 0, 6, 5))
            r.flush()
            g.seqs(r, (0, 4, 7, 2, 6, 3, 1, 5))
            guid = g.value()
            self._forget(guid)
            if on_death and w.escort and w.escort.guid == guid:
                w.escort.alive = False
        elif op == SMSG_MONSTER_MOVE:
            mm = mv_read_monster_move(body)
            g = mm["guid"]
            if g == w.char_guid:
                self._own_spline(mm)
            o = self.objs.get(g)
            if o is not None:
                if not mm["transport"] or mm["flags"] & SPLINEFLAG_TRANSPORT_EXIT:
                    o.deck_attachment = None
                if mm["flags"] & SPLINEFLAG_TRANSPORT_EXIT:
                    o.seated_transport = None
                elif mm["seat"] is not None or (o.seated_transport and mm["transport"] != o.seated_transport[0]):
                    o.observe_seat(mm["transport"], mm["seat"])
                if not mm["transport"]:
                    now = time.time()
                    facing = mm.get("facing")
                    if o.spline is not None:
                        o.o = o.spline.heading_at(now, o.o)
                    driven = self.vehicle and g == self.vehicle_control_guid and g == w.move_guid
                    o.spline = (_MvSpline(now, mm["pts"], mm["duration"], mm["flags"], facing)
                                if mm["duration"] or facing is not None or driven else None)
                    if o.kind == "unit" and mm["duration"] and mm["flags"] & SPLINEFLAG_PARABOLIC:
                        o.last_parabolic_spline = o.spline
                    o.pos = mm["pts"][-1]
        elif op == SMSG_PLAYER_MOVE:
            mi = mv_read_status(body, MV_SEQ_PLAYER_MOVE)
            o = self.objs.get(mi["guid"])
            if o is not None:
                o.observe_transport(mi)
                if not mi["transport"]:
                    o.pos, o.o, o.spline = (mi["x"], mi["y"], mi["z"]), mi["o"], None
        elif op == SMSG_MOVE_UPDATE_TELEPORT:
            mi = mv_read_move_update_teleport(body)
            o = self.objs.get(mi["guid"])
            if o is not None:
                o.observe_transport(mi)
                o.pos, o.o, o.spline = (mi["x"], mi["y"], mi["z"]), mi["o"], None
                o.last_teleport = o.pos
        elif op == SMSG_MOVE_TELEPORT:
            self._move_teleport(body)
        elif op == SMSG_NEW_WORLD and len(body) >= 20:
            x, mapid, y, z, o = struct.unpack("<fIfff", body[:20])
            w.pos, w.orientation = (x, y, z), o
            self.cast_control.reset()
            self.combo_points = combo_points.ComboPoints()
            self.selection = targeting.Selection()
            self.melee.reset()
            self.movement_force = movement_force.MovementForce()
            self.movement_effects = movement_effects.MovementEffects()
            self.auto_repeat = auto_repeat.AutoRepeat()
            self.auto_shot.clear()
            self.threat.tables.clear()
            self.vehicle_flight.reset()
            self.passenger_offset = None
            self.own_spline = self.taxi_spline = self._taxi_motion = None
            self.pos_corrected += 1
            self.pending_worldport = mapid
            keep = {g: ob for g, ob in self.objs.items() if g == w.char_guid or ob.typeid in (1, 2)}
            self.objs = keep
            self.totems.slots.clear()
            log("[MOVE] worldport map=%d pos=(%.1f, %.1f, %.1f)" % (mapid, x, y, z))
        elif op == game_error.OPCODE:
            record = game_error.decode(ByteReader(body))
            code = record["error_code"]
            if code in game_error.ENTRY_ERRORS:
                self.entry_error = record
            w.challenge_mode.observe_game_error(code)
            session.emit_data(w, "game_error", record)
        elif op == character_stats.INEBRIATION:
            character_stats.observe_inebriation(w, ByteReader(body))
        elif op == environment.WEATHER:
            w.environment.receive_weather(w, ByteReader(body))
        elif op == environment.DAMAGE:
            w.environment.receive_damage(w, ByteReader(body))
        elif op in (environment.START, environment.STOP):
            w.environment.receive(w, op, ByteReader(body))
        elif op == vignettes.UPDATE:
            vignettes.receive(w, ByteReader(body))
        elif op == location.PHASE_SHIFT:
            location.receive_phase_shift(w, ByteReader(body))
        elif op == area_triggers.DENIED:
            record = area_triggers.decode_denial(ByteReader(body))
            self.trigger_denials[record["trigger_id"]] = record
            session.emit_data(w, "area_trigger_denied", record)
        elif op == transfer_abort.OPCODE:
            record = transfer_abort.decode(ByteReader(body))
            self.transfer_aborts[record["map_id"]] = record
            session.emit_data(w, "transfer_aborted", record)
        elif op == talents.SMSG_TALENTS_INFO:
            self.talent_layout = talents.parse_talents(body, ByteReader)
        elif op == SMSG_INITIAL_SPELLS:
            r = ByteReader(body)
            r.read_bit()
            n = r.read_bits(22)
            self.known_spells = set(r.read_u32() for _ in range(n))
            w.spell_charges.set_spellbook(self.known_spells)
            self.spellbook_seen = True
            rot = [s for s, _k, _c, _d in CLASS_ROTATIONS.get(self.char_class or 0, []) if s in self.known_spells]
            log("[SPELLS] initial known=%d rotation=%s" % (len(self.known_spells), rot or "-"))
        elif op in spellbook.CHANGES:
            change = spellbook.receive_change(w, op, ByteReader(body))
            if change and change["learned"]:
                log("[SPELLS] learned %s" % change["learned"])
        elif op == SMSG_CAST_FAILED and len(body) >= 9:
            spell, res, sequence = struct.unpack_from("<IIB", body)
            self.combat.last_cast_failure = {"spell_id": spell, "result": res, "cast_sequence": sequence,
                                             **cast_failure_details(res, body[9:])}
            self.cast_fail.append((time.time(), spell, res))
            del self.cast_fail[:-50]
            self.auto_repeat.on_failure(w, self.combat.last_cast_failure)
        elif op in cast_control.REPLIES:
            if op == cast_control.SPELL_FAILURE and w.map_id == unsok.MAP_ID:
                w.unsok_observations.observe_failure(ByteReader(body))
            self.cast_control.receive(w, op, ByteReader(body), channel_field=UF_UNIT_CHANNEL_SPELL)
            self.channel_healing.observe_activity(self.cast_control.active)
            self.evocation.observe(w)
        elif op == auto_repeat.CANCEL:
            self.auto_repeat.cancelled(w, ByteReader(body))
        elif op in melee.OPCODES:
            self.melee.receive(w, op, ByteReader(body))
        elif op == quest_dialog.DETAILS:
            if details := quest_dialog.receive(self, ByteReader(body)):
                w.conversation.receive_quest(op, details)
        elif op in quest_rewards.REPLIES:
            if offer := quest_rewards.receive(self, op, ByteReader(body)):
                w.conversation.receive_quest(op, offer)
        elif op == SMSG_QUEST_UPDATE_COMPLETE and len(body) >= 4:
            qid = struct.unpack_from("<I", body, 0)[0]
            if qid not in self.quest_completed_pkt:
                self.quest_completed_pkt.add(qid)
                log("[QUEST] id=%d event=complete" % qid)
        elif op in (SMSG_QUESTUPDATE_FAILED, SMSG_QUESTUPDATE_FAILEDTIMER, SMSG_QUESTGIVER_QUEST_FAILED) and len(body) >= 4:
            qid = struct.unpack_from("<I", body, 0)[0]
            if op != SMSG_QUESTGIVER_QUEST_FAILED:
                self.quest_failed.add(qid)
            if op == SMSG_QUESTUPDATE_FAILEDTIMER:
                timer = quest_progress.timer_snapshot(self.quest_log().get(qid))
                session.emit_data(w, "quest_timer_failed", {
                    "quest": qid, "deadline_unix": timer["deadline_unix"] if timer else None,
                })
            reason = struct.unpack_from("<I", body, 4)[0] if op == SMSG_QUESTGIVER_QUEST_FAILED and len(body) >= 8 else None
            # SMSG_QUESTGIVER_QUEST_FAILED carries an InventoryResult (e.g. 50 = bags full): the reward did not fit
            log("[QUEST] id=%d event=failed%s" % (qid, "" if reason is None else " reward-error=%d" % reason))
            if reason is not None:
                self.quest_reward_error = (time.time(), qid, reason)
        elif op == quest_progress.PLAYER_KILL_CREDIT:
            quest_progress.player_kill_credit(w, body)
        elif op == SMSG_QUESTUPDATE_ADD_CREDIT and len(body) >= 15:
            cnt, otype, qid, req, obj = struct.unpack_from("<HBIHI", body, 0)
            self.quest_credit[(qid, obj)] = (cnt, req)
            session.emit_data(self.w, "quest_credit", {"quest": qid, "object": obj, "type": otype,
                                                       "count": cnt, "required": req})
        elif op == SMSG_QUESTUPDATE_ADD_CREDIT_SIMPLE and len(body) >= 9:
            obj, qid, otype = struct.unpack_from("<IIB", body, 0)
            self.quest_credit[(qid, obj)] = (1, 1)
            session.emit_data(self.w, "quest_credit", {"quest": qid, "object": obj, "type": otype,
                                                       "count": 1, "required": 1})
            log("[QUEST] id=%d event=progress i=1/1 object=%d" % (qid, obj))
        elif op == SMSG_QUESTGIVER_QUEST_INVALID and len(body) >= 5:
            self.quest_invalid = (time.time(), struct.unpack_from("<I", body, 1)[0])
            log("[QUEST] questgiver refused: QUEST_INVALID reason=%d" % self.quest_invalid[1])
        elif op == SMSG_QUESTLOG_FULL:
            self.quest_invalid = (time.time(), -1)
            log("[QUEST] quest log full")
        elif op == SMSG_QUESTGIVER_STATUS:
            r = MvReader(body)
            g = MvGuid()
            g.masks(r, (1, 7, 4, 2, 5, 3, 6, 0))
            g.seq(r, 7)
            st = r.u32()
            g.seqs(r, (4, 6, 1, 5, 2, 0, 3))
            self.qg_status[g.value()] = st
        elif op == SMSG_QUESTGIVER_STATUS_MULTIPLE:
            self.qg_status = quests.decode_giver_statuses(ByteReader(body))
        elif op == battleground_revive.TIMER:
            self.battleground_revive.receive(self.w, ByteReader(body))
        elif op in death_recovery.REPLIES:
            try:
                self.death.receive(self.w, op, ByteReader(body))
            except (IndexError, ValueError, struct.error) as exc:
                log("death recovery decode failed for 0x%04X: %s" % (op, exc))
        elif op == SMSG_ON_CANCEL_EXPECTED_RIDE_VEHICLE_AURA:
            self._set_vehicle(True, "ride-aura")
        elif op == SMSG_CLIENT_CONTROL_UPDATE and body:
            gv, allow = control.decode_control(ByteReader(body))
            log("[VEHICLE] client control guid=%d allowMove=%d" % (gv, allow))
            if allow and gv and gv != w.char_guid:
                if self.vehicle_guid != gv:
                    self.vehicle_flight.reset()
                    self.vehicle_seat = None
                    self.passenger_offset = None
                self.vehicle_guid = self.vehicle_control_guid = gv
                self._set_vehicle(True, "control")
                w.move_guid = gv
                log("[VEHICLE] driving: movement packets now carry the vehicle guid %d" % gv)
            elif allow and gv == w.char_guid:
                self._set_vehicle(False, "control")
            elif gv and gv == self.vehicle_control_guid:
                self.vehicle_flight.reset()
                self.combo_points.forget(gv)
                self.vehicle_control_guid = None
                if w.move_guid == gv:
                    w.move_guid = None
            self.control.movement.update(w, gv, allow)
        elif op in cutscenes.TRIGGERS:
            self.cutscenes.receive(w, op, body)
        elif op == inventory.ITEM_TIME_UPDATE:
            session.emit_data(w, "item_time_update", inventory.decode_item_time(ByteReader(body)))
        elif op in pet_actions.SPELL_CHANGES:
            pet_actions.spell_change(w, op, ByteReader(body))
        elif op == SMSG_PET_SPELLS_MESSAGE:
            self._parse_action_bar(body)
        elif op == SMSG_SPELL_START:
            self.spell_seen_t = time.time()
            cast = casting.decode_spell_start(ByteReader(body))
            if (encounters := getattr(w, "instance_encounters", None)) is not None:
                encounters.attempts.observe_cast(cast)
            if w.map_id == emperor.MAP_ID:
                w.emperor_observations.observe_start(w, cast)
            if w.map_id == unsok.MAP_ID:
                w.unsok_observations.observe_start(w, cast)
            if cast["caster_guid"] == str(w.char_guid):
                self.cast_control.observe_start(cast)
                self.evocation.observe(w)
                self.combat.observe_cast_start(w.char_guid, cast, w.client_catalog)
                session.emit_data(w, "spell_start", cast)
            else:
                caster = int(cast["caster_guid"])
                if caster in self.objs:
                    self.cast_control.observe_start(cast, caster)
        elif op == SMSG_SPELL_GO:
            self.spell_seen_t = time.time()
        elif op == SMSG_SPIRIT_HEALER_CONFIRM:
            self.spirit_confirm = time.time()
            log("[DEATH] spirit healer asks to confirm the resurrection")
        elif op in movement_root.UPDATES:
            guid = movement_root.target(ByteReader(body), op)
            controlled = guid == w._mguid()
            if TRACE:
                log("[MOVE] root update guid=%d rooted=%d controlled=%d" % (guid, op == movement_root.ROOT, controlled))
            if controlled:
                self.rooted = op == movement_root.ROOT

    def _set_vehicle(self, on, why):
        if self.vehicle != on:
            self.vehicle = on
            self.vehicle_t = time.time()
            self.vehicle_why = why
            log("[VEHICLE] %s (%s)" % ("entered" if on else "left", why))
        if not on:
            self.vehicle_flight.reset()
            if self.control_bar and self.control_bar.owner == self.vehicle_guid:
                self.control_bar = None
            self.combo_points.forget(self.vehicle_control_guid)
            self.vehicle_guid = self.vehicle_seat = self.vehicle_control_guid = None
            self.passenger_offset = None
            self.w.move_guid = None

    def sync_driver_spline(self, now):
        """Adopt a server-driven vehicle path once, then resume local prediction."""
        guid = self.vehicle_control_guid
        if not self.vehicle or guid is None or guid != self.vehicle_guid or guid != self.w.move_guid:
            return False
        unit = self.objs.get(guid)
        if unit is None or unit.spline is None:
            return False

        spline = unit.spline
        self.w.pos = spline.pos_at(now)
        self.w.orientation = spline.heading_at(now, unit.o) % math.tau
        if now < spline.end_t():
            return True

        unit.pos, unit.o = self.w.pos, self.w.orientation
        unit.spline = None
        self.pos_corrected += 1
        return False

    def _sync_passenger_pose(self, now):
        if not self.vehicle or self.passenger_offset is None or self.vehicle_guid == self.vehicle_control_guid:
            return
        base = self.objs.get(self.vehicle_guid)
        if base is None or base.kind not in ("unit", "player"):
            return
        position = base.position(now)
        if position is not None:
            heading = base.spline.heading_at(now, base.o) if base.spline is not None else base.o
            self.w.pos, self.w.orientation = vehicles.passenger_pose(position, heading, self.passenger_offset)

    def _observe_vehicle(self):
        if not self.vehicle and self.last_vehicle_status is None:
            return
        current = vehicles.snapshot(self.w)
        if current != self.last_vehicle_status:
            self.last_vehicle_status = current if self.vehicle else None
            session.emit_data(self.w, "vehicle_changed", current)

    def _own_spline(self, mm):
        self._taxi_motion = None
        fl = mm["flags"]
        if fl & SPLINEFLAG_TRANSPORT_EXIT:
            self._set_vehicle(False, "spline-exit")
        elif fl & SPLINEFLAG_TRANSPORT_ENTER or (mm["transport"] and mm["seat"] is not None):
            prior_seat = (self.vehicle_guid, self.vehicle_seat)
            if mm["transport"] and mm["transport"] != self.vehicle_guid:
                self.vehicle_guid = mm["transport"]
                self.vehicle_seat = None
            if mm["seat"] is not None:
                self.vehicle_seat = mm["seat"]
            if (self.vehicle_guid, self.vehicle_seat) != prior_seat:
                self.passenger_offset = None
            if fl & SPLINEFLAG_TRANSPORT_ENTER and self.vehicle_guid and self.vehicle_seat is not None and mm["pts"]:
                facing = mm.get("facing")
                self.passenger_offset = (*mm["pts"][-1], facing if isinstance(facing, (int, float)) else 0.0)
            self.own_spline = None
            self._set_vehicle(True, "spline-enter")
            self._sync_passenger_pose(time.time())
            return
        if mm["pts"]:
            end = time.time() + mm["duration"] / 1000.0
            destination = mm["pts"][-1]
            self.own_spline = (end, destination)
            if mm["duration"] and fl & SPLINEFLAG_FLYING and self.on_taxi():
                self.taxi_spline = (end, self.w.map_id, mm["id"], destination)
                if len(mm["pts"]) > 1:
                    self._taxi_motion = _MvSpline(time.monotonic(), mm["pts"], mm["duration"], fl)

    def reset_area_triggers(self):
        # A transfer does not walk out of the old area. A stale leave can
        # trigger that portal again on a later visit to the same map.
        self.w._at_inside.clear()
        if self.w._walk_trigger_tracker is not None:
            self.w._walk_trigger_tracker.reset()

    def _move_teleport(self, body):
        """SMSG_MOVE_TELEPORT (MovementStructures.cpp MoveTeleport, Unit::WriteMovementInfo)."""
        r = MvReader(body)
        g, tg = MvGuid(), MvGuid()
        g.masks(r, (0, 6, 5, 7, 2))
        trans = r.bit()
        g.mask(r, 4)
        if trans:
            tg.masks(r, (1, 3, 6, 4, 5, 2, 0, 7))
        g.masks(r, (3, 1))
        r.bit()
        r.flush()
        if trans:
            tg.seqs(r, (4, 3, 7, 1, 6, 0, 2, 5))
        g.seqs(r, (4, 7))
        z = r.f32()
        y = r.f32()
        g.seqs(r, (2, 3, 5))
        x = r.f32()
        r.u32()
        g.seqs(r, (0, 6, 1))
        o = r.f32()
        self.w.pos = (x, y, z)
        self.w.orientation = o
        self.pos_corrected += 1
        if g.value() == self.w.char_guid:
            # A teleport supersedes the pending endpoint of an interrupted move or vehicle exit.
            self.own_spline = self._taxi_motion = None
            if not trans or tg.value() != self.vehicle_guid:
                self.passenger_offset = None
            if not trans:
                transport_ride.observe_self(self.w, {})
            self.teleport_arrival = {"map_id": self.w.map_id, "position": self.w.pos, "kind": "same_map"}
            if trans and transports.is_world_transport(tg.value()):
                self.teleport_arrival["transport_guid"] = tg.value()
            self.alter_time.observe_teleport(self.w, self.teleport_arrival)
            self.reset_area_triggers()
        log("[MOVE] server teleport -> (%.1f, %.1f, %.1f)%s" % (x, y, z, " on transport" if trans else ""))

    def _update_object(self, body):
        r = MvReader(body)
        r.raw(2)
        n = r.u32()
        for _ in range(n):
            typ = r.u8()
            if typ == 3:
                for _ in range(r.u32()):
                    g = mv_read_packed_guid(r)
                    if g != self.w.char_guid:
                        self._forget(g, out_of_range=True)
            elif typ in (1, 2):
                g = mv_read_packed_guid(r)
                tid = r.u8()
                mv = mv_read_create_movement(r)
                vals, dynamic = po_read_values(r)
                self._on_create(g, tid, mv, vals, dynamic)
            elif typ == 0:
                g = mv_read_packed_guid(r)
                vals, dynamic = po_read_values(r)
                o = self.objs.get(g)
                if o is None:
                    o = self.objs[g] = TrackedObject(g, None)
                o.dynamic_fields.update(dynamic)
                self._merge(o, vals)
            else:
                raise MvParseError("update block type %d" % typ)
        self.parsed_updates += 1

    def _on_create(self, g, tid, mv, vals, dynamic=None):
        o = TrackedObject(g, tid)
        if dynamic:
            o.dynamic_fields.update(dynamic)
        prev = self.objs.get(g)
        if prev is not None and g == self.w.char_guid:
            o.speeds = prev.speeds
        self.objs[g] = o
        o.vehicle_id = mv.get("vehicle_id")
        o.movement_flags = mv.get("mflags", 0)
        o.observe_transport(mv)
        if tid == 5 and transports.is_world_transport(g) and "transport_progress" in mv:
            o.transport_progress = (mv["transport_progress"], time.monotonic())
        if mv.get("pos") is not None:
            o.pos = mv["pos"]
            o.o = mv.get("orient", 0.0)
        elif mv.get("stat") is not None:
            o.pos = mv["stat"][:3]
            o.o = mv["stat"][3]
        if mv.get("speeds"):
            o.speeds = mv["speeds"]
        if mv.get("spline") and mv.get("pts") and mv.get("dur", 0) > 0:
            o.spline = _MvSpline(time.time() - mv.get("passed", 0) / 1000.0, mv["pts"], mv["dur"],
                                 mv.get("sflags", 0), mv.get("facing"))
        self._merge(o, vals, created=True)
        if g == self.w.char_guid:
            if mv.get("pos") is not None and mv.get("self"):
                self.w.pos = mv["pos"]
                self.w.orientation = mv.get("orient", self.w.orientation)
                self.rooted = bool(mv.get("mflags", 0) & movement_root.FLAG)
                transport_ride.observe_self(self.w, mv)
                if o.seated_transport and "transport_local" in mv and not transports.is_world_transport(mv["transport"]):
                    self.vehicle_guid, self.vehicle_seat = o.seated_transport
                    self.passenger_offset = mv["transport_local"]
                    self.own_spline = None
                    self._set_vehicle(True, "create-seat")
                    self._observe_vehicle()
                self.movement_effects.observe_self(mv)
                self.flight.observe_self(mv)
                if self.pending_worldport is not None and self.pending_worldport == self.w.map_id:
                    self.cross_map_arrival = {"map_id": self.w.map_id, "position": self.w.pos, "kind": "cross_map"}
                    self.teleport_arrival = self.cross_map_arrival
                    self.pending_worldport = None
            log("[SELF] create level=%d hp=%d/%d run=%.2f quests=%d items=%d" % (
                o.u32(UF_UNIT_LEVEL), o.health, o.max_health, self.run_speed(), len(self.quest_log()),
                len(self.inventory())))

    def _merge(self, o, vals, created=False):
        me = o.guid == self.w.char_guid
        if me:
            last_health = o.health
            was_dead = self.is_dead() if o.fields else False
            was_alive = not created and not was_dead and last_health > 0
            old_lvl = o.u32(UF_UNIT_LEVEL)
            old_focus = o.u64(far_sight.FOCUS)
            track_update = any(field in vals for field in UF_MINIMAP_TRACKING)
            old_tracking = minimap_tracking.flags(o, UF_MINIMAP_TRACKING) if track_update else None
        if o.kind == "player" and UF_UNIT_HEALTH in vals and o.health > 0 and not vals[UF_UNIT_HEALTH]:
            if (encounters := getattr(self.w, "instance_encounters", None)) is not None:
                encounters.attempts.observe_death(self.w, o.guid)
        o.fields.update(vals)
        if me and (UF_UNIT_TARGET in vals or UF_UNIT_TARGET + 1 in vals):
            self.selection.observe(o.u64(UF_UNIT_TARGET))
        if transports.is_world_transport(o.guid) and UF_DYNAMIC_FLAGS in vals:
            fraction = vals[UF_DYNAMIC_FLAGS] >> 16
            if fraction != 0xFFFF:
                o.transport_phase = (fraction, time.monotonic())
        o.seen = time.time()
        if me:
            if track_update:
                tracking = minimap_tracking.flags(o, UF_MINIMAP_TRACKING)
                if tracking != old_tracking:
                    session.emit_data(self.w, "minimap_tracking_changed", tracking)
            if far_sight.FOCUS in vals or far_sight.FOCUS + 1 in vals:
                far_sight.sync(self.w, old_focus, o.u64(far_sight.FOCUS))
            if UF_UNIT_BYTES_0 in vals:
                race = vals[UF_UNIT_BYTES_0] & 0xFF
                if race:
                    self.w.char_race = race
                    self.w.language = RACE_LANGUAGE.get(race, LANG_COMMON)
            if any(UF_PLAYER_QUEST_LOG <= k < UF_PLAYER_QUEST_LOG + QUEST_LOG_SLOTS * QUEST_SLOT_FIELDS for k in vals) \
                    or self.quest_prev is None:
                self._quest_diff()
            lvl = o.u32(UF_UNIT_LEVEL)
            if old_lvl and lvl > old_lvl:
                log("[SELF] level up %d -> %d" % (old_lvl, lvl))
            dead = self.is_dead()
            if dead != was_dead or (o.health > 0 and not was_alive):
                self.death.recap.observe_player(self.w, alive=not dead and o.health > 0,
                                               died=was_alive and dead, last_health=last_health)
            if dead or was_dead:
                self.death.observe_life(unreleased=dead and not self.is_ghost(),
                                        timer_flag=o.release_timer_visible, died_now=was_alive and dead)
            if dead and not was_dead:
                self.battleground_revive.observe_death()
                log("[DEATH] this character died at %s (hp=%d ghost=%d)" % (self.pos_str(), o.health, int(self.is_ghost())))
            elif was_dead and not dead:
                log("[DEATH] alive again at %s hp=%d/%d" % (self.pos_str(), o.health, o.max_health))

    def _quest_diff(self):
        cur = self.quest_log()
        snap = {q: (v["state"], tuple(v["counts"])) for q, v in cur.items()}
        if self.quest_prev is None:
            self.quest_prev = snap
            for q, (st, cnt) in snap.items():
                log("[QUEST] id=%d event=inlog state=%d counts=%s" % (q, st, [c for c in cnt if c] or 0))
            return
        prev = self.quest_prev
        for q, (st, cnt) in snap.items():
            if q not in prev:
                log("[QUEST] id=%d event=accepted" % q)
                pst, pcnt = 0, (0,) * len(cnt)
            else:
                pst, pcnt = prev[q]
            for i, (a, b) in enumerate(zip(pcnt, cnt)):
                if b != a:
                    definition = self.w.quest_discovery.quests.get(q, {})
                    required = next((item["amount"] for item in definition.get("objectives", ())
                                     if item["storage"] == i and item["type"] not in (5, 10)
                                     and item["type"] not in quest_progress.LIVE_REQUIREMENTS), "?")
                    log("[QUEST] id=%d event=progress i=%d/%s obj=%d" % (q, b, required, i))
            if st & QUEST_STATE_COMPLETE and not pst & QUEST_STATE_COMPLETE:
                if q not in self.quest_completed_pkt:
                    log("[QUEST] id=%d event=complete" % q)
                self.quest_completed_pkt.add(q)
            elif pst & QUEST_STATE_COMPLETE and not st & QUEST_STATE_COMPLETE:
                self.quest_completed_pkt.discard(q)
            if st & QUEST_STATE_FAIL and not pst & QUEST_STATE_FAIL:
                log("[QUEST] id=%d event=failed" % q)
        for q in prev:
            if q not in snap:
                self.quest_completed_pkt.discard(q)
                self.quest_failed.discard(q)
                for key in [key for key in self.quest_credit if key[0] == q]:
                    del self.quest_credit[key]
                if self.offer and self.offer["quest"] == q:
                    self.offer = None
                if self.request_items and self.request_items["quest"] == q:
                    self.request_items = None
                if q in self.quest_rewarded:
                    log("[QUEST] id=%d event=left-log (rewarded)" % q)
                else:
                    log("[QUEST] id=%d event=removed" % q)
        self.quest_prev = snap

    # ------------------------------------------------------------------ client packets
    def _guid_packet(self, op, guid, mask_order, byte_order, prefix=b"", extra_bit_after=None):
        gb = int(guid).to_bytes(8, "little")
        bw = BitWriter()
        for k, idx in enumerate(mask_order):
            bw.bit(gb[idx] != 0)
            if extra_bit_after is not None and k == extra_bit_after:
                bw.bit(0)
        body = prefix + bw.flush() + guid_byte_seq(guid, byte_order)
        self.w.send_packet(op, body)

    def questgiver_hello(self, guid):
        """CMSG_QUESTGIVER_HELLO (QuestHandler.cpp:102): bits [5,6,7,3,4,2,1,0], bytes [4,1,7,3,6,0,5,2]."""
        self.w.gossip = None
        self._guid_packet(CMSG_QUESTGIVER_HELLO, guid, (5, 6, 7, 3, 4, 2, 1, 0), (4, 1, 7, 3, 6, 0, 5, 2))
        log("sent CMSG_QUESTGIVER_HELLO guid=%d" % guid)

    def questgiver_query(self, guid, qid):
        """CMSG_QUESTGIVER_QUERY_QUEST (QuestHandler.cpp:365): u32 quest, bits [2,6,5,0,4,3,1,7] + 1 unused bit,
        bytes [2,0,4,7,5,1,3,6]."""
        self._guid_packet(CMSG_QUESTGIVER_QUERY_QUEST, guid, (2, 6, 5, 0, 4, 3, 1, 7), (2, 0, 4, 7, 5, 1, 3, 6),
                          prefix=struct.pack("<I", int(qid)), extra_bit_after=7)
        log("sent CMSG_QUESTGIVER_QUERY_QUEST quest=%d guid=%d" % (qid, guid))

    def questgiver_request_reward(self, guid, qid):
        """CMSG_QUESTGIVER_REQUEST_REWARD (QuestHandler.cpp:521): u32 quest, bits [6,3,1,2,4,0,5,7],
        bytes [3,0,7,6,2,1,5,4]."""
        self._guid_packet(CMSG_QUESTGIVER_REQUEST_REWARD, guid, (6, 3, 1, 2, 4, 0, 5, 7), (3, 0, 7, 6, 2, 1, 5, 4),
                          prefix=struct.pack("<I", int(qid)))
        log("sent CMSG_QUESTGIVER_REQUEST_REWARD quest=%d guid=%d" % (qid, guid))

    def questgiver_status_query(self, guid):
        """CMSG_QUESTGIVER_STATUS_QUERY (QuestHandler.cpp:37): bits [4,3,2,1,0,5,7,6], bytes [5,7,4,0,2,1,6,3]."""
        self._guid_packet(CMSG_QUESTGIVER_STATUS_QUERY, guid, (4, 3, 2, 1, 0, 5, 7, 6), (5, 7, 4, 0, 2, 1, 6, 3))

    def corpse_query(self):
        self.w.send_packet(death_recovery.CORPSE_QUERY_REQUEST, b"")

    def pet_attack(self, target):
        me = self.me()
        pet = me.u64(UF_UNIT_SUMMON) if me else 0
        if not pet:
            return False
        self.pet_action(pet, pet_orders.ATTACK, target)
        return True

    def use_item_target(self, bag, slot, item_guid, target_guid=None, dest=None, *, sequence=1):
        """CMSG_USE_ITEM (SpellHandler.cpp HandleUseItemOpcode) with a unit/GO target (targetGuid mask [1,0,5,3,6,4,7,2],
        byte-seq [1,4,3,6,2,0,7,5] after the itemTargetGuid seq) or a ground dest; plain use otherwise."""
        if target_guid is None:
            return self.w.use_item(bag, slot, item_guid, dest=dest, sequence=sequence)
        igb = int(item_guid).to_bytes(8, "little")
        tgb = int(target_guid).to_bytes(8, "little")
        bw = BitWriter()
        bw.bit(1); bw.bit(igb[6] != 0); bw.bit(1); bw.bit(igb[1] != 0); bw.bit(1); bw.bit(0)
        bw.bit(igb[2] != 0); bw.bit(igb[7] != 0); bw.bit(igb[0] != 0); bw.bit(0); bw.bit(1); bw.bit(0)
        bw.bit(0); bw.bit(1); bw.bit(0); bw.bit(1); bw.bit(0); bw.bit(igb[4] != 0); bw.bit(0)
        bw.bit(igb[3] != 0); bw.bit(igb[5] != 0); bw.bits(0, 2)
        for idx in (1, 0, 5, 3, 6, 4, 7, 2):
            bw.bit(tgb[idx] != 0)
        for _ in range(8):
            bw.bit(0)
        tflag = TARGET_FLAG_GAMEOBJECT if (int(target_guid) >> 52) == 0xF11 else TARGET_FLAG_UNIT
        bw.bits(tflag, 20)
        tail = bytearray()
        for idx in (0, 5, 6, 3, 4, 2, 1):
            if igb[idx]:
                tail.append(igb[idx] ^ 1)
        if igb[7]:
            tail.append(igb[7] ^ 1)
        for idx in (1, 4, 3, 6, 2, 0, 7, 5):
            if tgb[idx]:
                tail.append(tgb[idx] ^ 1)
        tail += struct.pack("<B", sequence)
        self.w.send_packet(CMSG_USE_ITEM, struct.pack("<BB", int(slot), int(bag)) + bw.flush() + bytes(tail))
        log("sent CMSG_USE_ITEM bag=%d slot=%d item=%d target=%d" % (bag, slot, item_guid, target_guid))

    def use_gameobject(self, go, wait=2.0, open_wait=8.0):
        """Use a gameobject like a client: CMSG_GAMEOBJ_USE + CMSG_GAMEOBJ_REPORT_USE; if a chest / goober (type
        from GAMEOBJECT_BYTES_1) opens nothing, cast the character's opening spell on it. Returns loot windows."""
        if "not_selectable" in world_view.interaction_blocks(go.go_flags):
            raise ValueError(f"gameobject {go.entry} not_selectable (go_flags={go.go_flags})")
        w = self.w
        w.loot_state.clear_windows()
        w.gameobject_use(go.guid)
        w.gameobject_use(go.guid, report=True)
        self.used_go[go.guid] = time.time()
        self._wait(lambda: bool(w.loot_state.windows), wait)
        gotype = (go.u32(UF_GO_BYTES_1) >> 8) & 0xFF
        if w.loot_state.windows or gotype not in (3, 10):
            return w.loot_state.windows
        object_opening.open_for_loot(w, go, open_wait)
        return w.loot_state.windows

    def face(self, p):
        if p is None or self.w.pos is None:
            return
        o = math.atan2(p[1] - self.w.pos[1], p[0] - self.w.pos[0]) % (2 * math.pi)
        diff = abs((o - (self.w.orientation or 0.0) + math.pi) % (2 * math.pi) - math.pi)
        if diff > 0.25:
            self.w.move_face(o)

    # ------------------------------------------------------------------ movement
    def nav_path(self, start, end, *, step=None, allow_partial=True, z_lift=NAV_Z_LIFT):
        if self.w.map_id == gilneas_ship.MAP:
            deck = gilneas_ship.path(self, start, end, z_lift)
            if deck is not None:
                return deck
        nav = nav_module()
        if self.w.map_id == high_seas.MAP:
            return high_seas.path(nav, start, end, step, z_lift)
        if nav is None:
            return None, "nonav"
        if self.w.map_id == isle_decks.MAP_ID:
            deck = isle_decks.path(self, nav, start, end, z_lift)
            if deck is not None:
                return deck
        status = "ok"
        try:
            pts = nav.find_path(int(self.w.map_id), tuple(start), tuple(end), step=step)
            if not pts and allow_partial:
                # a partial path (transport, portal, off-mesh goal) still gets this character most of the way
                pts = nav.find_path(int(self.w.map_id), tuple(start), tuple(end), step=step, allow_partial=True)
                status = "partial"
        except navigation.NavTimeout:
            return None, "navigation_timeout"
        except Exception as exc:          # noqa: BLE001
            log("NAV-FALLBACK find_path raised %s: %s" % (type(exc).__name__, exc))
            return None, "error"
        if not pts:
            return None, "nopath"
        # The mesh z is the raw ground surface. The default lift follows the server's own paths.
        out = [(float(p[0]), float(p[1]), float(p[2]) + z_lift) for p in pts]
        if status == "partial":
            log("NAV partial path (%d points) toward (%.1f, %.1f, %.1f)"
                % (len(out), end[0], end[1], end[2]))
        return out, status

    def walk_to(self, goal_fn, stop_range, verb, args, timeout=300.0, stuck_s=30.0, abort_fn=None, quest=None,
                repath=4.0, fail="stuck", require_path=False, allow_ground_links=True, pathfinder=None,
                defer_area_trigger=None, stop_on_transfer=False):
        """Walk with real movement packets (MSG_MOVE_START_FORWARD, a HEARTBEAT every 500 ms at the selected speed,
        MSG_MOVE_STOP) along the navmesh path to goal_fn() until within stop_range. Re-paths when the goal moves
        more than `repath` yd or the server moves this character. Fixed destinations can opt out of resuming
        after a teleport (return "transfer"). Otherwise returns ok | gone | abort. On no progress it
        logs STUCK and exits 3 (fail="return" returns "stuck" instead)."""
        if self.flight.airborne:
            raise ValueError("land with fly-land before walking")
        w = self.w
        t0 = time.time()
        dt = 0.5
        path, idx, goal_used = None, 0, None
        moving = False
        best, last_prog = 1e18, time.time()
        corr = self.pos_corrected
        arrival = self.teleport_arrival
        map_id = w.map_id
        status = "ok"
        result = None
        try:
            while True:
                if stop_on_transfer and (self.pending_worldport is not None or self.teleport_arrival is not arrival):
                    moving = False  # the teleport already superseded client movement
                    return "transfer"
                if w.map_id != map_id:
                    result = "abort"
                    return result
                if self.roll.active or self.knockback.active:
                    moving = False
                    path = None
                    w.pump(roll_movement.HEARTBEAT)
                    continue
                now = time.time()
                suspended = self.control.movement.suspended(w)
                server_driving = self.sync_driver_spline(now) or suspended
                if suspended:
                    # Fear and confusion can move us away from the old route.
                    # Preserve the command deadline but suspend the stuck timer.
                    last_prog = now
                if server_driving:
                    moving = False
                    path = None
                goal = goal_fn()
                if goal is None:
                    result = "gone"
                    return result
                d = _d3(w.pos, goal)
                # arrived: within range on the ground plane and not on another floor (mesh z differs from DB z)
                at_goal = ground_walk.within_range(w.pos, goal, stop_range)
                if at_goal and not server_driving:
                    result = "ok"
                    return result
                if abort_fn is not None and abort_fn():
                    result = "abort"
                    return result
                # progress = the remaining length of the path being walked (a navmesh detour may first lead away
                # from the goal); before the first path and after a re-path the new length is the baseline
                rem = self._path_remaining(w.pos, path, idx) if path else d
                if rem < best - 0.5:
                    best, last_prog = rem, now
                if now - t0 >= timeout or now - last_prog > stuck_s:
                    reason = "timeout" if now - t0 >= timeout else "no-position-progress"
                    if suspended:
                        reason = "movement-control-timeout"
                    elif status == "nopath":
                        reason = "path-not-found"
                    if fail == "return":
                        result = "stuck"
                        return result
                    self.stuck(verb, args, "%s dist=%.1f" % (reason, d), quest)
                if server_driving:
                    w.pump(min(dt, max(0.0, timeout - (now - t0))))
                    continue
                # killed mid-walk and still dead (not released) after 10 s, i.e. no scripted resurrection
                # coming: release, run back to the corpse, then go on walking from there (was: STUCK no-position-progress)
                if self.is_dead() and not self.is_ghost() and not getattr(self, "_walk_corpse_run", False):
                    if getattr(self, "_walk_dead_since", None) is None:
                        self._walk_dead_since = time.time()
                    elif time.time() - self._walk_dead_since > 10.0:
                        if moving:
                            w.move_stop()
                            moving = False
                        self._walk_corpse_run = True
                        try:
                            self.corpse_run(verb, args, quest)
                        finally:
                            self._walk_corpse_run = False
                            self._walk_dead_since = None
                        arrival = self.teleport_arrival  # intentional graveyard trip
                        if getattr(self, "careful", False):
                            self._careful_rest(verb)   # back to full before walking on into what killed it
                        path, idx, goal_used = None, 0, None
                        best, last_prog, t0 = 1e18, time.time(), time.time()
                        continue
                elif not self.is_dead():
                    self._walk_dead_since = None
                # careful: hit while walking -> stop and fight back like a player, then walk on (walking on while
                # nine Slavedrivers hit the character killed it without a swing)
                if (getattr(self, "careful", False) and not self.vehicle and not self.is_dead()
                        and not getattr(self, "_walk_fightback", False) and self.hit_recently(1.5)
                        and [a for a in self.attackers() if not self.too_strong(a)]):
                    if moving:
                        w.move_stop()
                        moving = False
                    self._walk_fightback = True
                    try:
                        n_fb = 0
                        while self.attackers() and not self.is_dead() and n_fb < 8:
                            n_fb += 1
                            if not self.fight_nearby(verb, args, stuck_s, quest, (), 15.0):
                                break
                    finally:
                        self._walk_fightback = False
                    path, idx, goal_used = None, 0, None
                    best, last_prog, t0 = 1e18, time.time(), time.time()
                    continue
                # seated (unless this client drives the vehicle via `mover`), rooted, or dead before release: wait
                if self.rooted or (self.vehicle and not w.move_guid) or (self.is_dead() and not self.is_ghost()):
                    if moving:
                        w.move_stop()
                        moving = False
                    w.pump(dt)
                    continue
                if (path is None or idx >= len(path) or self.pos_corrected != corr
                        or (goal_used is not None and _d3(goal, goal_used) > repath)):
                    if self.pos_corrected != corr and moving:
                        moving = False
                    corr = self.pos_corrected
                    # fly=1 (goto-path): a flying mount/vehicle goes straight through the air, no navmesh
                    if self.extra_move_flags & 0x1000000:
                        pts, status = None, "fly"
                    else:
                        deadline = time.monotonic() + max(0.0, timeout - (now - t0))
                        with navigation.limit_deadline(deadline):
                            if pathfinder is not None:
                                pts, status = pathfinder(w.pos, goal)
                            elif require_path:
                                pts, status = self.nav_path(w.pos, goal, allow_partial=False)
                            else:
                                pts, status = self.nav_path(w.pos, goal)
                    if pts is None and status == "navigation_timeout":
                        if require_path or fail == "return":
                            return "navigation_timeout" if require_path else "stuck"
                        self.stuck(verb, args, status, quest)
                    if pts is None and status == "deck_unreachable":
                        if fail == "return":
                            return "no_path"
                        raise ValueError("deck_unreachable: no supported walk on this deck")
                    if pts is None and require_path:
                        if allow_ground_links and ground_links.supports(map_id):
                            if moving:
                                w.move_stop()
                                moving = False
                            result = ground_links.walk(w, nav_module(), goal_fn, stop_range, verb, args,
                                                       max(0.0, timeout - (now - t0)), stuck_s, abort_fn, quest,
                                                       fail, UF_GO_BYTES_1)
                            if result is not None:
                                return result
                        result = "no_path"
                        return result
                    if pts is None:
                        if status != "nonav" or not self._nav_fallback_logged:
                            log("NAV-FALLBACK %s (%s) -> straight line to (%.1f, %.1f, %.1f)"
                                % (verb, status, goal[0], goal[1], goal[2]))
                            self._nav_fallback_logged = True
                        path = [goal]
                    else:
                        while len(pts) > 1 and _d2(pts[0], w.pos) < 0.5:
                            pts = pts[1:]
                        path = pts
                        if not require_path and _d3(path[-1], goal) > max(stop_range, 2.0):
                            path.append(goal)
                    idx, goal_used = 0, goal
                    # a new path gets its own baseline: the switch itself earns no progress credit
                    best = self._path_remaining(w.pos, path, idx)
                nxt = path[min(idx, len(path) - 1)]
                o = math.atan2(nxt[1] - w.pos[1], nxt[0] - w.pos[0]) % (2 * math.pi)
                if not moving:
                    w.move_forward(w.pos, o, start=True)
                    moving = True
                    w.pump(dt)
                    continue
                # do not overshoot: the last step stops just inside stop_range (min ranges, e.g. Charge, matter)
                remaining = min(self.ground_speed() * dt, max(0.3, self._path_remaining(w.pos, path, idx) - stop_range + 0.5))
                x, y, z = w.pos
                while remaining > 1e-6 and idx < len(path):
                    tx, ty, tz = path[idx]
                    seg = math.hypot(tx - x, ty - y)
                    if seg <= remaining:
                        x, y, z = tx, ty, tz
                        remaining -= seg
                        idx += 1
                    else:
                        f = remaining / seg
                        x, y, z = x + (tx - x) * f, y + (ty - y) * f, z + (tz - z) * f
                        remaining = 0.0
                if idx < len(path):
                    o = math.atan2(path[idx][1] - y, path[idx][0] - x) % (2 * math.pi)
                w.move_forward((x, y, z), o)
                w.pump(dt)
                if (w.map_id == map_id and not self.control.movement.suspended(w)
                        and (not stop_on_transfer or self.teleport_arrival is arrival)):
                    if defer_area_trigger is None:
                        triggered = w._observe_walk_area_triggers()
                    else:
                        triggered = w._observe_walk_area_triggers(defer_enter=defer_area_trigger)
                    if stop_on_transfer and triggered:
                        # Give a final-step trigger a chance to transfer us before reporting arrival.
                        w.pump(min(dt, max(0.0, timeout - (time.time() - t0))))
        finally:
            if moving and w.map_id == map_id and not self.control.movement.suspended(w):
                w.move_stop()
                w.emit("pos", x="%.1f" % w.pos[0], y="%.1f" % w.pos[1], z="%.1f" % w.pos[2])

    @staticmethod
    def _path_remaining(pos, path, idx):
        """Length still to walk: to the next waypoint, then along the rest of the path."""
        if not path or idx >= len(path):
            return 0.0 if not path else _d3(pos, path[-1])
        total = _d3(pos, path[idx])
        for a, b in zip(path[idx:], path[idx + 1:]):
            total += _d3(a, b)
        return total

    def goto_object(self, verb, args, entry, kinds, rng, timeout, stuck_s, wait_s=8.0, near=None, pred=None,
                    quest=None, exclude=(), fresh_key=None, target_guid=None):
        """Walk to the nearest tracked object of `entry`; returns it. When none is in view: walk to `near` or the
        nearest DB spawn (read-only hint) while watching for it, else wait `wait_s` s; then STUCK not-visible."""
        w = self.w
        t0 = time.time()
        target = None
        if target_guid is not None:
            original = pred

            def pred(obj):
                return obj.guid == target_guid and (original is None or original(obj))

        used = self.used_targets.get(fresh_key, set()) if fresh_key else set()
        if w.on_transport and w.transport_local is not None:
            from wowcli.gameplay.transport_deck import in_reach
            skip = set(exclude) | used
            target = in_reach(w, self.objects_of(entry, kinds), rng, pred, skip)
            if target is None and verb in ("goto-go", "use-go", "goto-npc", "talk", "accept", "turnin"):
                from wowcli.gameplay import airships
                target = airships.approach(w, entry, kinds, rng, timeout, pred, skip)
            if target is not None:
                if fresh_key:
                    self.used_targets.setdefault(fresh_key, set()).add(target.guid)
                return target
        if not math.isfinite(wait_s):
            raise ValueError("object wait must be finite")
        while True:
            target = self.nearest(entry, kinds, pred, set(exclude) | used)
            if target is None and used and time.time() - t0 > min(3.0, wait_s / 2):
                target = self.nearest(entry, kinds, pred, exclude)       # only used ones left: take one again
            remaining = wait_s - (time.time() - t0)
            if target or remaining <= 0:
                break
            w.pump(min(0.5, remaining))
        if target is None and target_guid is not None:
            self.stuck(verb, args, f"not-visible entry={entry} guid={target_guid}", quest)
        npc_interaction = kinds == ("unit",) and verb in npc_approach.INTERACTIONS
        if self.flight.airborne and npc_interaction:
            if target is None:
                target = self.nearest(entry, kinds, pred, set(exclude) | used)
            self.flight.check_hover(w, target, entry, rng)
            return target
        if target is None:
            near = near or self.cur_near
            hints = [tuple(near)] if near else []
            if not hints:
                hints = self.remembered(entry, kinds)[:3]
                if hints:
                    log("%s: entry %d not in view; walking to where it was last seen (%.1f, %.1f, %.1f)"
                        % (verb, entry, hints[0][0], hints[0][1], hints[0][2]))
            if not hints:
                sp = db_spawns("unit" if "unit" in kinds else "go", entry, w.map_id)
                if sp:
                    hints = sorted(sp, key=lambda p: _d3(p, w.pos))[:3]
                    log("%s: entry %d not in view; walking to the nearest DB spawn (%.1f, %.1f, %.1f)"
                        % (verb, entry, hints[0][0], hints[0][1], hints[0][2]))
            for h in hints:
                self.walk_to(lambda h=h: h, 5.0, verb, args, timeout=timeout, stuck_s=stuck_s, quest=quest,
                             abort_fn=lambda: self.nearest(entry, kinds, pred, exclude) is not None)
                target = self.nearest(entry, kinds, pred, exclude)
                if target:
                    break
                w.pump(2.0)
                target = self.nearest(entry, kinds, pred, exclude)
                if target:
                    break
        if target is None:
            self.stuck(verb, args, "not-visible entry=%d" % entry, quest)
        guid = target.guid
        if fresh_key:
            self.used_targets.setdefault(fresh_key, set()).add(guid)

        def goal():
            o = self.objs.get(guid)
            return o.position() if o else None
        approach = None
        if npc_interaction and not w.on_transport and not self.vehicle and not target.deck_attachment:
            approach = npc_approach.Approach(w, target, pred)
        res = self.walk_to(approach.goal if approach else goal, rng, verb, args,
                           timeout=timeout, stuck_s=stuck_s, quest=quest)
        if res == "gone" or (approach and (res != "ok" or approach.hidden or guid not in self.objs)):
            if getattr(self, "gone_ok", False):
                return None              # use-item ... fail=ok: a freed NPC that runs off / despawns is not a STUCK
            self.stuck(verb, args, "target-gone entry=%d" % entry, quest)
        return self.objs.get(guid)

    # ------------------------------------------------------------------ combat
    def _cast_result(self, spell, t0, wait, requested=None):
        end = time.time() + wait
        while True:
            for t, s, res in self.cast_fail:
                if t >= t0 and s in (spell, requested):
                    return res
            if time.time() >= end:
                return None
            self.w.pump(min(0.1, max(0.0, end - time.time())))

    def spell_equipment(self, spell):
        return spell_equipment.report(self.w, spell, UF_PLAYER_INV_SLOTS, (UF_ITEM_DURABILITY, UF_ITEM_MAX_DURABILITY))

    def rotation_step(self, tgt, dist):
        return rotation.step(self, tgt, dist, UF_OBJECT_END)

    def _stop_repeat(self, guid):
        self.auto_repeat.finish_rotation(self.w, guid)

    def fight(self, verb, args, guid, stuck_s, quest=None, *, abort_fn=None):
        """Stop this fight's automatic repeat even if the unit disappears or the action times out."""
        try:
            return self._fight_target(verb, args, guid, stuck_s, quest, abort_fn=abort_fn)
        finally:
            self._stop_repeat(guid)

    def _fight_target(self, verb, args, guid, stuck_s, quest=None, *, abort_fn=None):
        """Fight one unit until it dies: approach (melee or spell range by class), face it, auto-attack, pet attack,
        class rotation. Returns dead | gone | died | tapped | evade."""
        w = self.w
        ranged = self.char_class in RANGED_CLASSES and any(
            s in self.known_spells for s, k, _c, _d in CLASS_ROTATIONS.get(self.char_class or 0, []) if k not in ("m", "heal"))
        engage = 24.0 if ranged else 2.5
        engaged = swing_deferred = False
        swing_t = None
        last_hp, last_dmg = None, time.time()
        fails = 0
        t0_obj = self.objs.get(guid)
        fac0 = t0_obj.fields.get(UF_UNIT_FACTION) if t0_obj is not None else None
        was_attackable = t0_obj.attackable() if t0_obj is not None else True
        qsum_f = self._quest_count_sum(quest)
        # the leash is measured from where the target stood when the fight began (not from the character, which may
        # still be walking up to it)
        fight_anchor = t0_obj.position() if t0_obj is not None and t0_obj.position() else None
        while True:
            if abort_fn is not None and abort_fn():
                return "abort"
            if self.is_dead():
                return "died"
            tgt = self.objs.get(guid)
            if tgt is None:
                return "gone"
            if not tgt.alive():
                return "dead"
            # careful: an elite helped down while an NPC tanked it (too_strong() exception) that turns on this
            # character - stop at once and let the caller pull back (Gorerot 38331 switched to Wolfplay and its Smash
            # 71774, a single-target hit on its victim, killed the level 14 warrior three times at -1702,1403)
            if (getattr(self, "careful", False) and (tgt.u64(UF_UNIT_TARGET) == w.char_guid or self.hit_by(tgt.guid, 3.0))
                    and self.too_strong(tgt)):
                log("%s: %s turned on this character - breaking off" % (verb, tgt.short()))
                try:
                    w.attack_stop()
                except OSError:
                    pass
                return "evade"
            # careful: a low-health target that runs (creatures flee) is not chased past 25 yd from where the fight
            # began - chasing a fleeing Slavedriver into the camp pulled the rest of it
            if (getattr(self, "careful", False) and fight_anchor and tgt.position() and tgt.max_health > 0
                    and tgt.health * 4 <= tgt.max_health and _d3(tgt.position(), fight_anchor) > 25.0
                    and tgt.u64(UF_UNIT_TARGET) != w.char_guid):
                log("%s: target guid=%d fled past the 25 yd leash - letting it go" % (verb, guid))
                try:
                    w.attack_stop()
                except OSError:
                    pass
                return "evade"
            fac = tgt.fields.get(UF_UNIT_FACTION)
            low_hp = tgt.max_health > 0 and tgt.health * 20 <= tgt.max_health
            # a faction swap at low health, or one that came with this quest's credit (e.g. "At 30% credit, faction 35")
            credited = quest is not None and self._quest_count_sum(quest) > qsum_f
            if ((low_hp or credited) and fac0 is not None and fac is not None and fac != fac0) or (was_attackable and not tgt.attackable()):
                log("%s: target guid=%d yielded (faction %s->%s attackable=%d)" % (verb, guid, fac0, fac, int(tgt.attackable())))
                try:
                    w.attack_stop()
                except OSError:
                    pass
                return "yielded"
            # A delayed rejection belongs only to the current repeat, never to a later retry.
            error = self.auto_repeat.failure_for(guid)
            if error is not None and guid in self.auto_shot:
                self._stop_repeat(guid)
                if error in (SPELL_FAILED_OUT_OF_RANGE, SPELL_FAILED_LINE_OF_SIGHT) and engage > 5:
                    engage = max(5.0, engage - 8.0)
                    log("%s: auto-repeat failed (%s) - closing in to %.0f yd" % (verb, SPELL_FAILED_NAMES.get(error), engage))
            if tgt.tapped_by_other() and last_hp is not None and tgt.health == tgt.max_health:
                return "tapped"
            hp = tgt.health
            now = time.time()
            if last_hp is None or hp < last_hp:
                last_dmg = now
            last_hp = hp
            if now - last_dmg > stuck_s:
                return "evade"
            if rotation.control_pause(self):
                w.pump(0.2)
                continue
            p = tgt.position()
            d = _d3(w.pos, p)
            thr = engage + 1.5 if engage > 5 else MELEE_RANGE
            if self.char_class == 1 and (not engaged or d > thr):
                opener = rotation.warrior_opener(self, tgt, d, opening=not engaged)
                if opener == 100:
                    log("%s: Charge -> guid=%d (%.1f yd)" % (verb, guid, d))
                    engaged = False
                    continue
                if opener == 6673:
                    log("%s: Battle Shout" % verb)
                if rotation.control_pause(self):
                    continue
                d = _d3(w.pos, tgt.position()) if tgt.position() else d
            if d > thr:
                # walk until inside the same threshold: an engage of exactly 5 yd used to stop walk_to at 5 yd while this
                # check wanted MELEE_RANGE, so the loop spun without ever pumping the socket (the i27 Wandering Isle hang)
                res = self.walk_to(lambda: (self.objs[guid].position() if guid in self.objs else None),
                                   min(engage, thr), verb, args, timeout=stuck_s * 3, stuck_s=stuck_s, quest=quest,
                                   abort_fn=lambda: self.is_dead() or guid not in self.objs
                                   or not self.objs[guid].alive() or (abort_fn is not None and abort_fn()),
                                   fail="return")
                if res == "stuck":
                    return "evade"
                engaged = False
                last_dmg = time.time()
                w.pump(0.1)                      # never spin: a walk that ends at once still yields to the socket
                continue
            self.face(p)
            # re-swing after the server stopped the auto-attack (stun, fear, knock-down: SMSG_ATTACKSTOP)
            if (engaged and not swing_deferred and swing_t is not None and getattr(w, "attackstop_t", 0) > swing_t
                    and time.time() - w.attackstop_t > 0.3):
                log("%s: auto-attack was stopped by the server - swinging again" % verb)
                engaged = False
            if not engaged:
                w.set_selection(guid)
            pacified = rotation.pacified(self)
            wait_for_swing = False
            if not pacified and (not engaged or swing_deferred):
                wait_for_swing = swing_t is None and rotation.opening_swing(self, tgt, d, UF_OBJECT_END) is not None
                w.attack(guid)
                swing_t = time.time()
            if not engaged and not getattr(self, "no_pet_attack", False):
                self.pet_attack(guid)
            engaged, swing_deferred = True, pacified
            code = self.melee.take_recent_error()
            if code is not None:
                if code == 0 and engage > 2.0:
                    engage = max(2.0, engage - 2.0)
                elif code == 1:
                    w.orientation = (w.orientation + 1.0) % (2 * math.pi)   # force a re-face next tick
                engaged = False
            if os.environ.get("HEADLESS_FIGHT_TRACE") == "1" and now - getattr(self, "_ftrace_t", 0) >= 1.0:
                # diagnostics: target and own health, the server's own power slots (UF_UNIT_POWER x5), the attackers on us
                self._ftrace_t = now
                me_t = self.me()
                pw = [me_t.fields.get(UF_UNIT_POWER + i, 0) for i in range(5)] if me_t is not None else []
                log("[FTRACE] tgt=%d hp=%d/%d dist=%.1f my_hp=%s/%s power=%s attackers=%d" % (
                    tgt.entry, tgt.health, tgt.max_health, d, getattr(me_t, "health", "?"), getattr(me_t, "max_health", "?"),
                    pw, len(self.attackers())))
            # Recheck the target after one normal update, even if the first swing misses.
            r = None if wait_for_swing else self.rotation_step(tgt, d)
            if r and r[0] == "fail":
                fails += 1
                if r[2] in (SPELL_FAILED_OUT_OF_RANGE, SPELL_FAILED_LINE_OF_SIGHT) and engage > 5:
                    engage = max(5.0, engage - 8.0)
                    log("%s: cast %d failed (%s) - closing in to %.0f yd" % (verb, r[1], SPELL_FAILED_NAMES.get(r[2]), engage))
                elif r[2] == SPELL_FAILED_UNIT_NOT_INFRONT:
                    w.orientation = (w.orientation + 1.0) % (2 * math.pi)
            w.pump(0.25)

    def loot_unit(self, verb, args, guid, wait=2.0, *, collection=None):
        t0 = time.time()
        while time.time() - t0 < wait:
            o = self.objs.get(guid)
            if o is not None and o.dynflags & loot.LOOTABLE:
                break
            self.w.pump(0.25)
        o = self.objs.get(guid)
        if o is None or not o.dynflags & loot.LOOTABLE:
            return 0
        if self.walk_to(lambda: (self.objs[guid].position() if guid in self.objs else None), 3.0, verb, args,
                        timeout=60, stuck_s=20, fail="return") != "ok":
            return 0
        self.w.loot_state.clear_windows()
        self.w.loot_open(guid)
        try:
            return self.w.loot_all(3.0, collection=collection)
        except _ActionDeadlineExceeded:
            try:
                self.w.loot_release(guid)
            except OSError:
                pass
            raise

    def _quest_count_sum(self, quest):
        if not quest:
            return 0
        q = self.quest_log().get(int(quest))
        return sum(q["counts"]) if q else 0

    def _careful_rest(self, verb, full=0.95, max_s=None):
        result = combat_rest.wait_for_health(self, full, max_s)
        if result["elapsed_seconds"] > 0:
            log("%s: careful rest %s (hp=%s/%s)" % (
                verb, result["status"], result["health"], result["max_health"]))

    def _careful_pick(self, verb, entry, black=(), radius=12.0):
        """careful pull: rest to full, then the live, attackable, untapped unit of `entry` with the fewest other
        live units within `radius` yd of it (packs are one entry; anything already in combat counts too), nearest
        first on a tie."""
        self._careful_rest(verb)
        if self.attackers() or self.is_dead():
            return None
        me = self.w.pos
        cands = [o for o in self.objects_of(entry, ("unit",))
                 if o.guid not in black and o.alive() and o.attackable() and not o.tapped_by_other() and o.position()]
        if not cands or me is None:
            return None
        near = [c for c in cands if _d3(c.position(), me) <= 50.0]
        cands = near or cands
        # with near=x,y,z: clear toward the objective (the camp around near=), still the least crowded one first
        if getattr(self, "cur_near", None):
            wn = getattr(self, "cur_within", 30.0)
            if wn > 0:
                # within=R (default 30 yd, 0 = the old behaviour): only targets that close to near= are candidates; none there
                # means no pull (the loop walks to near= and waits) instead of a unit 80-100 yd away in another camp
                around = [c for c in cands if _d3(c.position(), self.cur_near) <= wn]
                if not around:
                    if time.time() - getattr(self, "_within_log", 0) > 20:
                        self._within_log = time.time()
                        log("%s: careful - no live %d within %.0f yd of near=%.0f,%.0f,%.0f" % (
                            verb, entry, wn, self.cur_near[0], self.cur_near[1], self.cur_near[2]))
                    return None
                cands = around
            else:
                around = [c for c in cands if _d3(c.position(), self.cur_near) <= 25.0]
                cands = around or cands
        units = [o for o in self.objs.values() if o.typeid == 3 and o.alive() and o.position() and o.attackable()]

        def crowd(c):
            cp = c.position()
            # a pack mixes entries (Oomlot Shaman 38644 + 38574 + Tribesman 38575, all faction 14): the same faction template
            # counts as the pack too - "0 others within 28 yd" by entry pulled seven at once
            cf = c.fields.get(UF_UNIT_FACTION)
            return sum(1 for o in units if o.guid != c.guid and _d3(o.position(), cp) <= radius
                       and (o.entry == c.entry or o.unit_flags & UNIT_FLAG_IN_COMBAT
                            or (cf and o.fields.get(UF_UNIT_FACTION) == cf and o.u32(UF_UNIT_LEVEL) > 1)))
        # path-aware (HEADLESS_CAREFUL_PATH=1, opt-in): also count the pack members within aggro range (18 yd) of the navmesh
        # walk to the candidate - a "lone" shaman reached through two other packs pulled five (the walk fights back)
        path_r = float(os.environ.get("HEADLESS_CAREFUL_PATH_R", "18"))
        use_path = os.environ.get("HEADLESS_CAREFUL_PATH", "0") not in ("0", "")
        nav = nav_module() if use_path else None
        path_cache = {}

        def path_crowd(c):
            if not nav:
                return 0
            if c.guid in path_cache:
                return path_cache[c.guid]
            cp = c.position()
            try:
                pth = nav.find_path(self.w.map_id, tuple(me), tuple(cp)) or [tuple(me), tuple(cp)]
            except Exception:             # noqa: BLE001 - no path: the straight line
                pth = [tuple(me), tuple(cp)]
            cf = c.fields.get(UF_UNIT_FACTION)
            pts = []
            for a, b2 in zip(pth, pth[1:]):
                n = max(1, int(_d3(a, b2) / 3.0))
                pts += [tuple(a[k] + (b2[k] - a[k]) * i / n for k in range(3)) for i in range(n)]
            pts.append(tuple(cp))
            hit = set()
            for o in units:
                if o.guid == c.guid or o.u32(UF_UNIT_LEVEL) <= 1:
                    continue
                if not (o.entry == c.entry or o.unit_flags & UNIT_FLAG_IN_COMBAT
                        or (cf and o.fields.get(UF_UNIT_FACTION) == cf)):
                    continue
                op = o.position()
                if _d3(op, cp) <= radius:
                    continue                  # already in crowd(c)
                if any(_d3(op, q) <= path_r for q in pts):
                    hit.add(o.guid)
            path_cache[c.guid] = len(hit)
            return len(hit)
        best = min(cands, key=lambda c: (crowd(c) + path_crowd(c), _d3(c.position(), me)))
        log("%s: careful - picked %s (%d others within %.0f yd, %d along the walk)"
            % (verb, best.short(), crowd(best), radius, path_crowd(best)))
        return best

    def _ensure_hunter_pet(self, verb):
        if (self.char_class != 3 or self.is_dead() or self.vehicle or os.environ.get("HEADLESS_PET", "1") != "1"
                or 883 not in self.known_spells or self.controlled_guid()):
            return
        w = self.w
        try:
            for _ in range(2):
                t_cast = time.time()
                w.cast(883)
                result = self._cast_result(883, t_cast, 6.0)
                w.pump(1.0)
                if self.controlled_guid():
                    log("%s: hunter pet called (Call Pet 883)" % verb)
                    return
                if 982 in self.known_spells:
                    t_cast = time.time()
                    w.cast(982)
                    self._cast_result(982, t_cast, 12.0)
                    w.pump(1.0)
                    log("%s: Call Pet failed (result=%s) - cast Revive Pet 982" % (verb, result))
        except OSError:
            pass

    def stop_automatic_combat(self):
        try:
            self.w.attack_stop()
            if self.auto_shot:
                self.w.cancel_auto_repeat()
        except OSError:
            pass
        self.auto_shot.clear()

    def kill_loop(self, verb, args, entry, done_fn, loot, timeout, stuck_s, quest=None, progress_fn=None,
                  *, leave_vehicle=False, target_guid=None, rest_limit=None, on_counted=None, collection=None):
        """Kill units of `entry` until done_fn(). Fights back when attacked; runs back to the corpse after a death."""
        w = self.w
        kills = 0
        deaths = 0
        resting = False
        rested = False
        last_prog = time.time()
        black = {}
        prog_val = progress_fn() if progress_fn else None
        kills_at_prog = 0
        since = w.combat_log.sequence if target_guid is not None else None
        try:
            with w.action_budget(timeout):
                w.check_action_budget()
                if target_guid is not None:
                    reason = "goal_met" if done_fn(0) else focused_combat.unavailable(self, entry, target_guid)
                    if reason:
                        return focused_combat.report(w, entry, target_guid, reason)
                elif done_fn(0):
                    return 0
                if leave_vehicle and not self.is_dead() and self.vehicle and self.vehicle_guid:
                    log("%s: seated in vehicle %d - stepping out first" % (verb, self.vehicle_guid))
                    w.send_packet(CMSG_REQUEST_VEHICLE_EXIT, b"")
                    if not self._wait(lambda: not self.vehicle, 8.0):
                        self.stuck(verb, args, "in-vehicle guid=%d" % (self.vehicle_guid or 0), quest)
                    w.move_guid = None
                self._ensure_hunter_pet(verb)
                if target_guid is not None:
                    outcome = focused_combat.engage(self, args, entry, target_guid, stuck_s, quest)
                    if outcome == "dead":
                        kills = 1
                        if loot and target_guid in self.objs:
                            self.loot_unit(verb, args, target_guid)
                    return focused_combat.report(w, entry, target_guid, outcome, kills, since=since)
                while not done_fn(kills):
                    w.check_action_budget()
                    now = time.time()
                    if progress_fn:
                        v = progress_fn()
                        if v != prog_val:
                            prog_val, last_prog, kills_at_prog = v, now, kills
                        elif kills - kills_at_prog >= self.max_dry_kills:
                            self.stuck(verb, args, "no-item-progress after %d kills have=%s" % (kills - kills_at_prog, v), quest)
                    if self.is_dead():
                        rested = False
                        deaths += 1
                        if deaths > self.max_deaths:
                            self.stuck(verb, args, "died-%d-times kills=%d" % (deaths, kills), quest)
                        self.corpse_run(verb, args, quest)
                        self._ensure_hunter_pet(verb)
                        if getattr(self, "careful", False):
                            self._careful_rest(verb)   # careful pull: back to full before walking into the camp again
                        last_prog = time.time()
                        continue
                    black = {g: t for g, t in black.items() if t > now}
                    # a blacklisted unit that is hitting the character is fought anyway (a target let go at the leash kept
                    # hitting, was skipped as blacklisted, and the character stood still for two minutes until it died)
                    att = [a for a in self.attackers() if (a.guid not in black or self.hit_by(a.guid)) and not self.too_strong(a)]
                    strong = [a for a in self.attackers() if self.too_strong(a)]
                    if strong and not att:
                        # careful: only a far stronger unit is on the character - run 35 yd straight away from it like a
                        # player (the kill loop used to spin here without pumping the socket until the client stalled)
                        big = min(strong, key=lambda a: _d3(a.position(), w.pos))
                        bp = big.position()
                        vx, vy = w.pos[0] - bp[0], w.pos[1] - bp[1]
                        vl = math.hypot(vx, vy) or 1.0
                        away = (w.pos[0] + 35.0 * vx / vl, w.pos[1] + 35.0 * vy / vl, w.pos[2])
                        log("%s: careful - %s is far too strong, running away to (%.1f, %.1f)" % (verb, big.short(), away[0], away[1]))
                        try:
                            w.attack_stop()
                        except OSError:
                            pass
                        self.walk_to(lambda: away, 4.0, verb, args, timeout=20.0, stuck_s=8.0, quest=quest,
                                     abort_fn=lambda: self.is_dead(), fail="return")
                        w.pump(0.5)
                        continue
                    if att and getattr(self, "careful", False) and len(att) >= 3 and getattr(self, "_careful_anchor", None):
                        # careful pull: two or more adds joined - back off along the way we came, so the fight moves
                        # away from the camp and no further adds join; then fight what followed, nearest first
                        anchor = self._careful_anchor
                        self._careful_anchor = None
                        if _d3(anchor, w.pos) > 8.0:
                            log("%s: careful - %d attackers, backing off to (%.1f, %.1f, %.1f)" % (verb, len(att), anchor[0], anchor[1], anchor[2]))
                            try:
                                w.attack_stop()
                            except OSError:
                                pass
                            self.walk_to(lambda: anchor, 3.0, verb, args, timeout=25.0, stuck_s=10.0, quest=quest,
                                         abort_fn=lambda: self.is_dead(), fail="return")
                        continue
                    if att:
                        tgt = self.pick_attacker(att)
                    elif getattr(self, "careful", False):
                        tgt = self._careful_pick(verb, entry, black, radius=getattr(self, "careful_radius", 12.0))
                        if tgt is not None:
                            self._careful_anchor = tuple(w.pos)
                        if self.attackers() or self.is_dead():
                            w.pump(0.2)                  # never spin without reading the socket
                            continue
                    else:
                        # An absent target can take many searches. Allow one pause per pull.
                        seconds = 0 if rested else combat_rest.duration(self, rest_limit)
                        if seconds > 0:
                            resting = True
                            combat_rest.recover(self, verb, entry, seconds)
                            resting = False
                            rested = True
                            last_prog = time.time()
                            if self.attackers() or self.is_dead():
                                continue
                        tgt = self.nearest(entry, ("unit",), lambda o: o.alive() and o.attackable() and not o.tapped_by_other(),
                                           exclude=black)
                    if tgt is None:
                        if now - last_prog > stuck_s * 2:
                            self.stuck(verb, args, "no-target entry=%d visible=%d kills=%d"
                                       % (entry, len(self.objects_of(entry, ("unit",))), kills), quest)
                        if not self.objects_of(entry, ("unit",)):
                            sp = ([self.cur_near] if self.cur_near else []) or self.remembered(entry, ("unit",))                         or db_spawns("unit", entry, w.map_id)
                            if sp:
                                h = min(sp, key=lambda p: _d3(p, w.pos))
                                if _d3(h, w.pos) > 20:
                                    self.walk_to(lambda: h, 10.0, verb, args, timeout=stuck_s * 4, stuck_s=stuck_s, quest=quest,
                                                 abort_fn=lambda: bool(self.objects_of(entry, ("unit",))), fail="return")
                        w.pump(1.0)
                        continue
                    rested = False
                    log("%s: engaging %s" % (verb, tgt.short()))
                    qsum0 = self._quest_count_sum(quest)
                    started = w.combat_log.sequence
                    res = focused_combat.observe_fight(self, verb, args, tgt, stuck_s, quest)
                    if res in ("yielded", "gone") and quest and tgt.entry == entry:
                        # sparring/duel NPCs give credit and despawn instead of dying: give the quest update a moment
                        self._wait(lambda: self._quest_count_sum(quest) > qsum0 or self.quest_status(quest) in ("complete", "rewarded"), 3.0)
                        if self._quest_count_sum(quest) > qsum0 or self.quest_status(quest) in ("complete", "rewarded"):
                            kills += 1
                            if on_counted:
                                on_counted(kills, tgt.guid, res, started)
                            last_prog = time.time()
                            log("[KILL] entry=%d guid=%d kills=%d (%s, quest credit)" % (tgt.entry, tgt.guid, kills, res))
                        else:
                            log("[KILL] entry=%d guid=%d %s with NO quest credit" % (tgt.entry, tgt.guid, res))
                        black[tgt.guid] = time.time() + 120
                        continue
                    if res == "yielded":
                        black[tgt.guid] = time.time() + 120
                        continue
                    if res == "dead":
                        if tgt.entry == int(entry):
                            kills += 1
                            if on_counted:
                                on_counted(kills, tgt.guid, res, started)
                            last_prog = time.time()
                            log("[KILL] entry=%d guid=%d kills=%d" % (tgt.entry, tgt.guid, kills))
                        else:
                            log("[KILL] entry=%d guid=%d (attacker, not counted)" % (tgt.entry, tgt.guid))
                        try:
                            w.attack_stop()
                        except OSError:
                            pass
                        if loot and self.objs.get(tgt.guid) is tgt:
                            self.loot_unit(verb, args, tgt.guid, collection=collection)
                    elif res in ("evade", "tapped"):
                        log("%s: giving up on guid=%d (%s)" % (verb, tgt.guid, res))
                        black[tgt.guid] = time.time() + 120
                        w.attack_stop()
                        if time.time() - last_prog > stuck_s * 3:
                            self.stuck(verb, args, "no-damage entry=%d kills=%d" % (entry, kills), quest)
                    elif res == "died":
                        continue
        except _ActionDeadlineExceeded:
            self.stop_automatic_combat()
            detail = {"verb": verb, "entry": entry, "kills": kills, "timeout": timeout}
            if resting:
                detail.update(phase="resting", **combat_rest.health(self.me()))
            if target_guid is not None:
                detail["guid"] = str(target_guid)
                focused_combat.report(w, entry, target_guid, "timed_out", kills, since=since)
            session.emit_data(w, "combat_timeout", detail)
            self.stuck(verb, args, "timeout kills=%d" % kills, quest)
        return kills


    def corpse_run(self, verb, args, quest=None, timeout=420.0):
        """Death: CMSG_REPOP_REQUEST, walk back to the corpse as a ghost (CMSG_CORPSE_QUERY position), and
        CMSG_RECLAIM_CORPSE once in range and the reclaim delay has passed."""
        w = self.w
        if w.map_id in pvp.BATTLEGROUND_MAPS:
            result = self.battleground_revive.report(w, BitWriter, packed_guid, min(timeout, battleground_revive.DEFAULT_TIMEOUT))
            if result["status"] not in ("resurrected", "already_alive"):
                self.stuck(verb, args, result["status"], quest)
            return
        death_pos = (w.map_id,) + tuple(w.pos)
        log("[DEATH] releasing spirit (died at %s)" % self.pos_str())
        t0 = time.time()
        if not self.is_ghost():
            w.release_spirit()
            while not self.is_ghost() and time.time() - t0 < 20:
                if not self.is_dead():
                    break                 # resurrected on the spot (a scripted revive, e.g. aboard the Vengeance Wake)
                w.pump(0.5)
            if not self.is_dead():
                log("[DEATH] resurrected without a corpse run (%s)" % self.pos_str())
                return
            if not self.is_ghost():
                self.stuck(verb, args, "release-failed", quest)
        w.pump(2.0)
        # HEADLESS_SPIRIT_RES_BELOW=N (opt-in): below level N the spirit healer costs nothing (no resurrection sickness before
        # level 10), so take it instead of walking back into the pack that killed the character
        lim = int(os.environ.get("HEADLESS_SPIRIT_RES_BELOW", "0") or 0)
        me_ = self.me()
        shp = self.death.graveyard
        if lim and me_ is not None and me_.u32(UF_UNIT_LEVEL) < lim and shp and shp[0] == w.map_id:
            log("[DEATH] level %d < %d: resurrecting at the spirit healer" % (me_.u32(UF_UNIT_LEVEL), lim))
            # the spirit healer entry differs per zone (6491, 39660 on the Lost Isles...): take any visible unit with the
            # spirit-healer NPC flag (0x4000), waiting a moment for the graveyard to come into view
            sh_entry = None
            t_sh = time.time()
            while time.time() - t_sh < 10.0 and sh_entry is None:
                shs = [o for o in self.objs.values() if o.typeid == 3 and o.u32(UF_UNIT_NPC_FLAGS) & 0x4000 and o.position()]
                if shs:
                    sh_entry = min(shs, key=lambda o: _d3(o.position(), w.pos)).entry
                else:
                    w.pump(0.5)
            npc = self.goto_object(verb, args, sh_entry or 6491, ("unit",), 4.0, 300.0, 45.0, wait_s=10.0,
                                   near=tuple(shp[1:]))
            self.face(npc.position())
            w.gossip_hello(npc.guid)
            self._wait(lambda: self.spirit_confirm is not None, 3.0)
            self._guid_packet(CMSG_SPIRIT_HEALER_ACTIVATE, npc.guid, (2, 7, 6, 0, 5, 4, 1, 3), (1, 5, 6, 3, 2, 0, 7, 4))
            if self._wait(lambda: not self.is_dead(), 10.0):
                log("[DEATH] resurrected at the spirit healer (%s)" % self.pos_str())
                w.pump(1.0)
                return
            log("[DEATH] spirit healer resurrection failed - walking back to the corpse")
        self.death.corpse = None
        self.corpse_query()
        w.pump(2.0)
        if os.environ.get("HEADLESS_SPIRIT_RES") == "1" and self.death.graveyard and self.death.graveyard[0] == w.map_id:
            # opt-in: take the spirit healer's resurrection (a real player's choice when the corpse lies in a mob pack);
            # when the healer cannot be reached (not in view, a STUCK) fall back to the ordinary corpse run
            shp = self.death.graveyard
            try:
                w.pump(4.0)   # the graveyard's objects arrive a few seconds after the release teleport
                npc = self.goto_object(verb, args, 6491, ("unit",), 4.0, timeout, 45, wait_s=20, near=tuple(shp[1:]))
                self.face(npc.position())
                w.gossip_hello(npc.guid)
                self._wait(lambda: self.spirit_confirm is not None, 3.0)
                self._guid_packet(CMSG_SPIRIT_HEALER_ACTIVATE, npc.guid, (2, 7, 6, 0, 5, 4, 1, 3), (1, 5, 6, 3, 2, 0, 7, 4))
                log("sent CMSG_SPIRIT_HEALER_ACTIVATE guid=%d" % npc.guid)
                if self._wait(lambda: not self.is_dead(), 10.0):
                    log("[DEATH] resurrected by the spirit healer (%s)" % self.pos_str())
                    w.pump(1.0)
                    return
            except SystemExit:
                log("[DEATH] spirit healer not reachable - falling back to the corpse run")
        corpse = self.death.corpse
        cp = (corpse.map_id, *corpse.position) if corpse else death_pos
        if cp[0] != w.map_id:
            self.stuck(verb, args, "corpse-on-other-map map=%s" % cp[0], quest)
        goal = tuple(cp[1:4])
        # like a player: reclaim from the edge of the reclaim radius (39 yd), not on top of the corpse, so the mobs that killed the
        # character do not catch it again at half health (a corpse in a mob pack gave a death loop)
        # HEADLESS_RECLAIM_TOWARD=x,y,z (opt-in): reclaim from the side of the corpse that faces a safe spot (a quest camp), up to
        # 35 yd from the body, so the character comes back to life next to safety instead of inside the pack
        tow = os.environ.get("HEADLESS_RECLAIM_TOWARD")
        if tow:
            try:
                tx, ty, tz = (float(v) for v in tow.split(","))
                dx, dy = tx - goal[0], ty - goal[1]
                dl = math.hypot(dx, dy)
                if 0 < dl < 200:
                    k = min(35.0, dl) / dl
                    goal = (goal[0] + dx * k, goal[1] + dy * k, goal[2] + (tz - goal[2]) * k)
                    log("[DEATH] reclaiming toward (%.0f, %.0f): from (%.1f, %.1f, %.1f)" % (tx, ty, goal[0], goal[1], goal[2]))
            except ValueError:
                pass
        if not tow and getattr(self, "careful", False):
            # careful: as a ghost the pack around the body is in sight - come back to life on the point of the
            # reclaim circle (33 yd) farthest from every live hostile unit (two reclaims inside a pack ended in two deaths)
            body = goal
            self.walk_to(lambda: body, 45.0, verb, args, timeout=timeout, stuck_s=45, quest=quest)
            foes = [o.position() for o in self.objs.values() if o.typeid == 3 and o.alive() and o.attackable()
                    and o.position() and _d3(o.position(), body) < 80.0]
            if foes:
                best_pt, best_d = None, -1.0
                for k in range(16):
                    ang = k * math.pi / 8.0
                    pt = (body[0] + 30.0 * math.cos(ang), body[1] + 30.0 * math.sin(ang), body[2])
                    dmin = min(math.hypot(pt[0] - f[0], pt[1] - f[1]) for f in foes)
                    if dmin > best_d:
                        best_pt, best_d = pt, dmin
                goal = best_pt
                tow = "edge"
                log("[DEATH] reclaiming from the quiet edge (%.1f, %.1f): nearest hostile %.0f yd (%d in sight)"
                    % (goal[0], goal[1], best_d, len(foes)))
        self.walk_to(lambda: goal, 1.5 if tow else float(os.environ.get("HEADLESS_RECLAIM_DIST", "28")), verb, args,
                     timeout=timeout, stuck_s=45, quest=quest)
        # the server ignores CMSG_RECLAIM_CORPSE from more than 39 yd (CORPSE_RECLAIM_RADIUS, Corpse.h): make sure we are
        # within 38 yd of the body before asking (an edge point reached within the walk tolerance can be just outside)
        body_pos = tuple(cp[1:4])
        if w.pos and _d3(w.pos, body_pos) > 38.0:
            log("[DEATH] %.1f yd from the body - closing in to reclaim" % _d3(w.pos, body_pos))
            self.walk_to(lambda: body_pos, 30.0, verb, args, timeout=60, stuck_s=30, quest=quest)
        t1 = time.time()
        # the reclaim delay grows with repeated deaths (Player::GetCorpseReclaimDelay), so keep asking for a while
        closed_in = False
        while self.is_dead() and time.time() - t1 < 360:
            corpse = next((o for o in self.objs.values() if o.typeid == 7 and o.u64(UF_CORPSE_OWNER) == w.char_guid), None)
            w.reclaim_corpse(corpse.guid if corpse else w.char_guid)
            w.pump(5.0)
            if not closed_in and self.is_dead() and time.time() - t1 > 75.0 and w.pos and _d3(w.pos, body_pos) > (12.0 if os.environ.get("HEADLESS_CAREFUL", "0") in ("0", "") else 36.0):
                # the reclaim is silently ignored (no reply packet) when the ghost is not really inside the radius, e.g. its
                # last walk did not reach the edge point: after 75 s go to the body itself and ask there
                # (HEADLESS_CAREFUL: only when really outside the 39 yd radius - at 75 s the reclaim delay of repeated deaths is still running, and
                # walking onto the body walked the half-health ghost into the tiger that guards it: a death loop on the Wandering Isle)
                closed_in = True
                log("[DEATH] reclaim ignored for 75 s at %.1f yd - walking to the body" % _d3(w.pos, body_pos))
                try:
                    self.walk_to(lambda: body_pos, 5.0, verb, args, timeout=60, stuck_s=30, quest=quest)
                except SystemExit:
                    pass
        if self.is_dead():
            self.stuck(verb, args, "reclaim-failed", quest)
        log("[DEATH] resurrected at the corpse (%s)" % self.pos_str())
        w.pump(1.0)
        if tow == "edge" and len(self.attackers()) <= 2:
            # careful: alive at half health on the quiet edge - walk 30 yd further out, away from the body and the
            # pack, before resting (a rest on the reclaim spot was found by the pack 20 s later); one or two units already
            # on the character are led out too and fought there, away from the camp, by the step that follows
            vx, vy = goal[0] - body[0], goal[1] - body[1]
            vl = math.hypot(vx, vy) or 1.0
            out = (goal[0] + 30.0 * vx / vl, goal[1] + 30.0 * vy / vl, goal[2])
            try:
                self.walk_to(lambda: out, 4.0, verb, args, timeout=40, stuck_s=12, quest=quest)
            except SystemExit:
                pass

    # ------------------------------------------------------------------ quest giver flows
    def _wait(self, cond, timeout, step=0.25):
        if not math.isfinite(timeout) or not math.isfinite(step) or (timeout > 0 and step <= 0):
            raise ValueError("expected a finite timeout and a positive polling interval")
        end = time.monotonic() + timeout
        while True:
            if cond():
                return True
            remaining = end - time.monotonic()
            if remaining <= 0:
                return False
            self.w.pump(min(step, remaining))

    def accept(self, verb, args, entry, qid, kv):
        st = self.quest_status(qid)
        if st in quest_acceptance.IN_LOG:
            session.emit_data(self.w, "quest_accept_result", {"quest": qid, "status": "already_in_log", "quest_status": st})
            self.ok(verb, args, "already-in-log")
            return
        is_go = kv.get("go", "0") not in ("0", "")
        npc, _, _ = npc_approach.approach(self.w, verb, args, entry, "go" if is_go else "unit", kv,
                                           float(kv.get("timeout", 300)), float(kv.get("stuck", 30)), quest=qid)
        result = quest_acceptance.request(self, npc, qid, is_go)
        session.emit_data(self.w, "quest_accept_result", dict(result, giver_guid=str(npc.guid)))
        if result["status"] == "accepted":
            self.ok(verb, args, "state=%s" % self.quest_state_str(qid))
            return
        reason = result.get("reason", result["status"])
        self.stuck(verb, args, f"accept-failed {reason}", qid)

    def choose_reward(self, verb, args, guid, qid, index):
        offer = self.offer
        if offer is None or offer["quest"] != qid:
            return False
        if guid is not None and str(guid) != offer["giver_guid"]:
            raise ValueError("reward giver does not match the active offer")
        item = quest_rewards.item_at(offer, index)
        result = quest_rewards.claim(self.w, qid, item, UF_PLAYER_COINAGE)
        if result["status"] == "rewarded":
            self.ok(verb, args, "reward-item=%d" % item)
            return True
        if result["status"] == "rejected":
            code = result.get("inventory_error", result.get("reason_code"))
            reason = result.get("inventory_reason", f"code={code}")
            self.stuck(verb, args, f"reward-rejected {reason}", qid)
        return False

    def turnin(self, verb, args, entry, qid, kv):
        status = self.quest_status(qid)
        if status == "rewarded":
            session.emit_data(self.w, "quest_claim", {"quest": qid, "status": "already_rewarded"})
            self.ok(verb, args, "already-rewarded")
            return
        if status == "none":
            self.stuck(verb, args, "quest-not-in-log", qid)
        is_go = kv.get("go", "0") not in ("0", "")
        idx = int(kv.get("reward", 0))
        npc, _, _ = npc_approach.approach(self.w, verb, args, entry, "go" if is_go else "unit", kv,
                                           float(kv.get("timeout", 300)), float(kv.get("stuck", 30)), quest=qid)
        for _ in range(3):
            offer = quest_rewards.open_offer(self.w, npc, qid, is_go)
            if offer["status"] != "unconfirmed":
                story_journal.emit_story(self.w, "quest_offer", offer)
            if offer["status"] == "offered":
                if self.choose_reward(verb, args, npc.guid, qid, idx):
                    return
                break
            if offer["status"] != "unconfirmed":
                self.stuck(verb, args, offer["status"], qid)
        err = self.quest_reward_error
        self.stuck(verb, args, "turnin-failed status=%s%s" % (
            self.quest_status(qid), " reward-error=%d" % err[2] if err and err[1] == qid else ""), qid)

    # ------------------------------------------------------------------ cinematics, action bars, conditions
    def tick(self):
        now = time.time()
        self.sync_driver_spline(now)
        self._sync_passenger_pose(now)
        # The ride-aura notification can also describe the character's own vehicle kit.
        if self.vehicle and self.vehicle_why == "ride-aura" and not self.vehicle_guid and now - self.vehicle_t > 3.0:
            self._set_vehicle(False, "ride-aura without a seat")
            self._observe_vehicle()
        if self.taxi_spline is not None and now >= self.taxi_spline[0]:
            _, map_id, spline, position = self.taxi_spline
            self.taxi_spline = self._taxi_motion = None
            w = self.w
            if map_id == w.map_id:
                w.npc_services.finish_taxi_spline(map_id, position)
                w.pos = position
                if self.own_spline is not None and self.own_spline[0] <= now:
                    self.own_spline = None
                movement = build_movement_body(MSE_SPLINE_DONE, w.char_guid, *position, w.orientation,
                                               timestamp_ms=w._move_ts())
                w.send_packet(CMSG_MOVE_SPLINE_DONE, struct.pack("<I", spline) + movement)
                session.emit_data(w, "taxi_spline_done", {"map": map_id, "position": position, "spline_id": spline})
        self.cutscenes.tick(self.w)
        if self.alter_time.window is not None:
            self.alter_time.tick(self.w)

    def _parse_action_bar(self, body):
        self.control_bar = vehicles.decode_control_bar(ByteReader(body))
        if self.control_bar:
            log("[ACTIONBAR] %s" % " ".join("%d:%d/0x%X" % (i + 1, s, t)
                                         for i, (s, t) in enumerate(self.control_bar.buttons) if s))
        else:
            log("[ACTIONBAR] cleared")

    def bar_spell(self, tok):
        """SLOT (1-10, an action-bar button) or a spell id -> (spellId, raw button value)."""
        n = int(tok)
        buttons = self.control_bar.buttons if self.control_bar else ()
        if 1 <= n <= 10 and buttons and buttons[n - 1][0]:
            s, t = buttons[n - 1]
            return s, s | (t << 24)
        for s, t in buttons:
            if s == n:
                return s, s | (t << 24)
        return n, n | (0xC1 << 24)          # ACT_ENABLED spell

    def controlled_guid(self):
        me = self.me()
        if me is None:
            return 0
        return me.u64(UF_UNIT_CHARM) or me.u64(UF_UNIT_SUMMON)

    def pet_action(self, pet, action, target=0, pos=(0.0, 0.0, 0.0)):
        self.w.send_packet(CMSG_PET_ACTION, pet_orders.action_packet(pet, action, target, pos))
        log("sent CMSG_PET_ACTION action=0x%08X pet=%d target=%d" % (int(action), pet, target))

    def cond(self, spec):
        """until= conditions: quest:Q:complete|rewarded|accepted|none, obj:Q:i:COUNT, level:N, item:ENTRY:N,
        vehicle:on|off, map:M, dead:0|1, visible:ENTRY, gone:ENTRY."""
        p = spec.split(":")
        k = p[0]
        if k == "quest":
            st = self.quest_status(int(p[1]))
            want = p[2] if len(p) > 2 else "complete"
            return {"complete": st in ("complete", "rewarded"), "rewarded": st == "rewarded",
                    "accepted": st in ("incomplete", "complete", "rewarded"), "none": st == "none"}.get(want, st == want)
        if k == "obj":
            q = self.quest_log().get(int(p[1]))
            if q is None:
                return self.quest_status(int(p[1])) == "rewarded"
            return q["counts"][int(p[2])] >= int(p[3]) or bool(q["state"] & QUEST_STATE_COMPLETE)
        if k == "level":
            me = self.me()
            return bool(me) and me.u32(UF_UNIT_LEVEL) >= int(p[1])
        if k == "item":
            return self.item_count(int(p[1])) >= int(p[2] if len(p) > 2 else 1)
        if k == "vehicle":
            return self.vehicle == (p[1] in ("on", "1"))
        if k == "map":
            return self.w.map_id == int(p[1])
        if k == "dead":
            return self.is_dead() == (p[1] == "1")
        if k == "visible":
            return any(o.alive() or o.kind == "go" for o in self.objects_of(int(p[1]), ("unit", "go")))
        if k == "gone":
            return not self.objects_of(int(p[1]), ("unit", "go"))
        raise ValueError("unknown condition %r" % spec)

    def fight_nearby(self, verb, args, stuck_s, quest=None, entries=(), radius=30.0, center=None, protect=None,
                     avoid=(), *, abort_fn=None):
        """One engagement: an attacker of this character (or of `protect`), else a live unit of `entries` within
        `radius` of `center`. Returns True when something was fought. avoid=[(entry, R)]: no target standing within R yd
        of a live unit of that entry (follow avoid=)."""
        tgt = None
        # careful: never take on a far stronger unit (Gorerot 38331, 81900 hp, one-shot a level 13 warrior in the
        # 24904 battle) - keep doing the step (follow Liam, hold the spot) and let the NPC army deal with it
        att = [a for a in self.attackers() if a.guid != protect and not self.too_strong(a)]
        if protect:
            att += [o for o in self.objs.values() if o.typeid == 3 and o.alive() and o.u64(UF_UNIT_TARGET) == protect
                    and o.unit_flags & UNIT_FLAG_IN_COMBAT and o.position() and _d3(o.position(), self.w.pos) < radius
                    and not self.too_strong(o)]
        if avoid:
            att = [a for a in att if a.position() and not self.in_avoid(a.position(), avoid)]
        if att:
            tgt = self.pick_attacker(att)
        elif entries:
            c = center or self.w.pos
            cands = [o for e in entries for o in self.objects_of(e, ("unit",))
                     if o.alive() and o.attackable() and not o.tapped_by_other() and _d3(o.position(), c) <= radius]
            if cands:
                tgt = min(cands, key=lambda a: _d3(a.position(), self.w.pos))
        if tgt is None:
            return False
        log("%s: fighting %s" % (verb, tgt.short()))
        res = self.fight(verb, args, tgt.guid, stuck_s, quest, abort_fn=abort_fn)
        if res == "died" and abort_fn is None:
            self.corpse_run(verb, args, quest)
        if res == "dead":
            o = self.objs.get(tgt.guid)
            log("[KILL] entry=%d guid=%d (%s)" % (o.entry if o else 0, tgt.guid, verb))
        try:
            self.w.attack_stop()
        except OSError:
            pass
        if getattr(self, "careful", False) and abort_fn is None:
            self._careful_rest(verb)       # careful pull: back to full health before the next fight
        return True


def _kv_split(rest):
    kv = dict(t.split("=", 1) for t in rest if "=" in t)
    pos = [t for t in rest if "=" not in t]
    return pos, kv


def _xyz(tok):
    return tuple(float(v) for v in tok.split(","))


def _is_int(tok):
    try:
        int(tok)
        return True
    except (TypeError, ValueError):
        return False


PLAY_VERBS = ("goto-path", "goto-npc", "goto-go", "kill", "accept", "accept-go", "turnin", "turnin-go", "talk",
              "use-go", "use-item", "spellclick", "collect", "wait-quest", "vehicle-wait", "wait-map", "wait-level",
              "choose-reward", "hold", "follow", "pet-cast", "vehicle-cast", "quest-log", "inventory", "objects",
              "equip", "pet-attack", "pet-follow", "pet-stay", "vehicle-exit", "relog", "spirit-healer", "sell", "destroy", "cast-on", "buy", "react", "abandon", "repair", "repair-all", "repair-item", "rest", "probe-attack", "pet-passive", "pet-defensive", "pet-assist",
              "gear-up", "spec", "leave-camp", "select-nearest")


def run_play_verb(w, args_cli, verb, rest):
    """The real-player verbs. Returns False when the line is an old-style verb of the same name (group `accept`,
    bag/slot `use-item`, guid `spellclick`, GM `kill` without an entry) so run_verb handles it as before."""
    pos, kv = _kv_split(rest)
    if verb == "goto-path" and "map" in kv and w.map_id != int(kv["map"]):
        w.play.stuck(verb, rest, f'wrong-map have={w.map_id} want={kv["map"]}')
    if verb == "cast-on":
        request = cast_on.parse(rest, pos, kv)
        with npc_approach.interaction_budget(w, verb, rest, pos[1:], kv):
            return _run_play_verb(w, args_cli, verb, rest, pos, kv, cast_request=request)
    if verb in ("accept", "accept-go", "turnin", "turnin-go") and (verb != "accept" or len(pos) >= 2):
        if len(pos) != 2 or not 0 < int(pos[1]) < 1 << 32:
            raise ValueError(f"usage: {verb} ENTRY QUEST_ID [guid=GUID] [wait=S] [timeout=S]")
        with npc_approach.interaction_budget(w, verb, rest, pos[:1], kv, quest=int(pos[1])):
            return _run_play_verb(w, args_cli, verb, rest, pos, kv)
    if verb == "spellclick":
        if not pos or not _is_int(pos[0]) or int(pos[0]) > 0xFFFFFFFF:
            if kv:
                raise ValueError("spellclick options require an NPC entry")
            return False
        with npc_approach.interaction_budget(w, verb, rest, pos, kv):
            return _run_play_verb(w, args_cli, verb, rest, pos, kv)
    if verb in ("goto-npc", "goto-go", "use-go", "talk") or (
            verb == "use-item" and len(pos) == 1 and item_use.approaches_object(kv)):
        with npc_approach.interaction_budget(w, verb, rest, pos, kv):
            return _run_play_verb(w, args_cli, verb, rest, pos, kv)
    return _run_play_verb(w, args_cli, verb, rest, pos, kv)


def _run_play_verb(w, args_cli, verb, rest, pos, kv, *, cast_request=None):
    ps = w.play
    if verb == "accept" and len(pos) < 2:
        return False
    # A full unit GUID, including an expanded @target, cannot be a bag slot.
    if verb == "use-item" and len(pos) >= 2 and _is_int(pos[0]) and _is_int(pos[1]) and int(pos[1]) <= 0xFFFFFFFF:
        return False
    if verb == "kill":
        target_guid = focused_combat.parse_guid(rest, pos, kv)
        if not pos or not _is_int(pos[0]):
            return False
    if verb == "equip" and (len(pos) != 1 or not _is_int(pos[0]) or kv.get("gm") == "1"):
        return False
    args = list(rest)
    if verb == "goto-path" and "walk" in kv:
        ground_walk.validate_walk(w, kv)
    if verb == "goto-path" and "preview" in kv:
        if kv["preview"] not in ("0", "1"):
            raise ValueError("expected preview=0 or preview=1")
        if kv["preview"] == "1":
            # A preflight must not release a corpse, fight, call a pet or cancel Auto Shot.
            result = ground_walk.execute(w, args, pos, kv, float(kv.get("timeout", 300)), float(kv.get("stuck", 30)))
            session.emit_data(w, "goto_result", result)
            return True
    order = vendor_purchase.parse(args, pos, kv) if verb == "buy" else None
    if order and order.preview:
        result = vendor_purchase.preview(w, BitWriter, order, UF_UNIT_NPC_FLAGS, UF_PLAYER_INV_SLOTS)
        session.emit_data(w, "vendor_buy", result)
        return True
    sale = vendor_sales.parse(args, pos, kv) if verb == "sell" else None
    gear = gear_up.parse(args, kv) if verb == "gear-up" else None
    repairs = repair.parse_order(verb, args, pos, kv) if verb in ("repair", "repair-all", "repair-item") else None
    preview = bool((sale and sale.preview) or (gear and gear.preview))
    ps.cur_near = _xyz(kv["near"]) if "near" in kv else None
    # HEADLESS_CAREFUL_WITHIN=R (opt-in): the default within= for every step (0 = the old "prefer 25 yd of near=, else any" pick,
    # which spread-out targets such as the 24954 children and the 25024 paratroopers need)
    _wdef = os.environ.get("HEADLESS_CAREFUL_WITHIN", "30")
    ps.cur_within = float(kv.get("within", _wdef)) if "near" in kv else float(_wdef)
    ps.max_deaths = int(kv.get("deaths", 3))
    ps.max_dry_kills = int(kv.get("dry", 10))
    # careful pull (kill / collect from= / hold): least-crowded target, rest to full, back off from adds.
    # Also on for every verb when HEADLESS_CAREFUL=1.
    ps.careful = kv.get("careful", os.environ.get("HEADLESS_CAREFUL", "0")) not in ("0", "")
    # crowd=R: the careful pull counts the other mobs within R yd of a candidate (default 12; the Oomlot shamans that joined a
    # "lone" pull came from 23-25 yd)
    ps.careful_radius = float(kv.get("crowd", os.environ.get("HEADLESS_CAREFUL_CROWD", "12")))
    # onlyif=x,y,z,R: run the step only when the character is within R yd of that point (a waypoint walk that only applies from one
    # starting area, e.g. out of a graveyard; later iterations of a resumed block skip it)
    if "onlyif" in kv and not ps.is_dead():
        try:
            _ox, _oy, _oz, _orr = (float(v_) for v_ in kv["onlyif"].split(","))
            if w.pos is not None and _d3(w.pos, (_ox, _oy, _oz)) > _orr:
                log("%s: onlyif %s - not near, skipped" % (verb, kv["onlyif"]))
                return True
        except ValueError:
            pass
    if verb == "rest":
        result = combat_rest.manual_rest(ps, args, kv)
        session.emit_data(w, "rest_result", result)
        ps.ok(verb, args, "hp=%s/%s status=%s" % (result["health"], result["max_health"], result["status"]))
        return True
    # Automatic combat handles initial death recovery inside its own deadline.
    automatic_combat = verb in ("kill", "collect")
    if automatic_combat:
        rest_limit = combat_rest.parse_limit(verb, args, kv, ps.careful)
    if not preview and ps.is_dead() and not automatic_combat and verb not in (
            "spirit-healer", "quest-log", "inventory", "destroy", "objects", "relog", "wait-quest",
            "wait-map", "wait-level", "vehicle-wait"):
        ps.corpse_run(verb, args, quest=int(kv["quest"]) if "quest" in kv else None)
    # HEADLESS_AUTOFIGHT=1 (opt-in): like a player, fight off what is attacking before a non-combat step (walking, talking,
    # equipping, using). Without it, mobs that followed the character into a quest camp killed it during turn-ins and equips.
    if (not preview and os.environ.get("HEADLESS_AUTOFIGHT", "0") not in ("0", "") and not ps.vehicle and not ps.is_dead()
            and verb in ("goto-path", "goto-npc", "goto-go", "accept", "accept-go", "turnin", "turnin-go", "talk", "equip",
                         "use-item", "use-go", "spellclick", "cast-on", "buy", "sell", "repair", "follow", "repair-all", "repair-item")):
        for _n in range(8):
            att = ps.attackers()
            if not att or ps.is_dead():
                break
            a0 = ps.pick_attacker(att)
            log("%s: autofight - %s attacks first" % (verb, a0.short()))
            ps.fight(verb, list(rest), a0.guid, 30.0, None)
    if not automatic_combat and verb in ("goto-path", "goto-npc", "goto-go", "follow", "hold",
                                          "accept", "turnin", "talk"):
        ps._ensure_hunter_pet(verb)
    if (ps.char_class == 3 and not ps.is_dead() and verb in ("use-item", "use-go", "talk", "accept", "accept-go", "turnin",
            "turnin-go", "equip", "spellclick", "collect", "goto-path", "goto-npc", "goto-go")):
        # Stop Auto Shot when switching interactions so a dead target does not flood the log.
        try:
            w.cancel_auto_repeat()
        except OSError:
            pass
    stuck_s = float(kv.get("stuck", 30))
    timeout = float(kv.get("timeout", 300))
    quest = int(kv["quest"]) if "quest" in kv else None

    if verb == "goto-path":
        session.emit_data(w, "goto_result", ground_walk.execute(w, args, pos, kv, timeout, stuck_s))
    elif verb in ("goto-npc", "goto-go"):
        npc_approach.execute(w, verb, args, pos, kv, timeout, stuck_s)
    elif verb == "kill":
        hunt.execute(ps, args, pos, kv, target_guid, quest, stuck_s, rest_limit)
    elif verb in ("accept", "accept-go"):
        if verb == "accept-go":
            kv["go"] = "1"
        ps.accept(verb, args, int(pos[0]), int(pos[1]), kv)
    elif verb in ("turnin", "turnin-go"):
        if verb == "turnin-go":
            kv["go"] = "1"
        ps.turnin(verb, args, int(pos[0]), int(pos[1]), kv)
    elif verb == "wait-level":
        # wait-level N [timeout=S]
        want = int(pos[0])
        if not ps._wait(lambda: ps.cond("level:%d" % want), float(kv.get("timeout", 60)), 0.5):
            me = ps.me()
            ps.stuck(verb, args, "level=%d" % (me.u32(UF_UNIT_LEVEL) if me else 0))
        ps.ok(verb, args, "level=%d" % ps.me().u32(UF_UNIT_LEVEL))
    elif verb == "hold":
        # hold x,y,z seconds=S [fight=1] [entries=a,b] [radius=R] [until=COND] [leash=R]
        spot = _xyz(pos[0])
        secs = float(kv.get("seconds", 60))
        fight_on = kv.get("fight", "1") not in ("0", "")
        entries = [int(e) for e in kv["entries"].split(",")] if "entries" in kv else []
        radius = float(kv.get("radius", 30))
        leash = float(kv.get("leash", 8))
        until = kv.get("until")
        ps.walk_to(lambda: spot, 2.0, verb, args, timeout=timeout, stuck_s=stuck_s, quest=quest)
        if getattr(ps, "careful", False):
            ps._careful_rest(verb)   # a careful hold starts at full health (it was walked into at half after a death)
        t0 = time.time()
        fought = 0
        while time.time() - t0 < secs and not (until and ps.cond(until)):
            if ps.is_dead():
                ps.corpse_run(verb, args, quest)
                if getattr(ps, "careful", False):
                    ps._careful_rest(verb)
            if fight_on and ps.fight_nearby(verb, args, stuck_s, quest, entries, radius, center=spot):
                fought += 1
                continue
            if _d3(w.pos, spot) > leash:
                ps.walk_to(lambda: spot, 2.0, verb, args, timeout=timeout, stuck_s=stuck_s, quest=quest)
            w.pump(0.5)
        ps.ok(verb, args, "fights=%d until=%s quest=%s" % (fought, until and int(ps.cond(until)), ps.quest_state_str(quest)))
    elif verb == "follow":
        # follow ENTRY [range=R] [until=COND] [timeout=S] [fight=1] [lost=S] [avoid=ENTRY:R[,ENTRY:R]]
        # avoid= : never step within R yd of a live unit of that entry; when the escort stands inside that radius,
        # hold at the nearest point outside it (Liam held the 24904 jail next to Gorerot 38331, each new follow leg walked
        # Wolfplay onto Gorerot and his Smash 71774 one-shot it)
        avoid = [(int(a.split(":")[0]), float(a.split(":")[1])) for a in kv["avoid"].split(",")] if kv.get("avoid") else []
        # sticky=1 : keep following the same unit across follow steps (and relogs); when it is out of view, walk to
        # where it was last seen instead of taking the nearest other unit of ENTRY - after Gorerot died the march leader
        # Liam walked on out of view and the next leg took the static Liam 38218 world spawn at the jail instead
        sticky = kv.get("sticky", "0") not in ("0", "")
        if not hasattr(ps, "follow_sticky"):
            ps.follow_sticky = {}
        entry = int(pos[0])
        rng = float(kv.get("range", 8))
        until = kv.get("until")
        fight_on = kv.get("fight", "1") not in ("0", "")
        tmo = float(kv.get("timeout", 1800))
        lost_s = float(kv.get("lost", 45))
        t0 = time.time()
        guid, last_seen = None, time.time()
        if sticky and entry in ps.follow_sticky:
            guid = ps.follow_sticky[entry][0]
        while not (until and ps.cond(until)):
            if time.time() - t0 > tmo:
                if until:
                    ps.stuck(verb, args, "timeout-until=%s" % until, quest)
                break
            if ps.is_dead():
                ps.corpse_run(verb, args, quest)
            o = ps.objs.get(guid) if guid else None
            if sticky and guid and (o is None or not o.position() or not o.alive()) and entry in ps.follow_sticky:
                sg, sp, st = ps.follow_sticky[entry]
                if time.time() - st < max(lost_s, 120.0):
                    if sp and w.pos and _d3(w.pos, sp) > 8.0:
                        log("%s: sticky - guid=%d out of view, walking to where it was last seen (%.1f, %.1f)" % (verb, sg, sp[0], sp[1]))
                        gp = ps.avoid_point(sp, avoid) if avoid else sp
                        ps.walk_to(lambda: gp, 4.0, verb, args, timeout=90, stuck_s=max(stuck_s, 45), quest=quest, fail="return",
                                   abort_fn=lambda: (sg in ps.objs and ps.objs[sg].position() is not None) or bool(ps.attackers()))
                    w.pump(0.5)
                    if sg in ps.objs and ps.objs[sg].position() is not None:
                        continue
                    if fight_on and ps.attackers():
                        ps.fight_nearby(verb, args, stuck_s, quest, avoid=avoid)
                    continue
                log("%s: sticky - guid=%d not seen for %.0f s, taking the nearest %d" % (verb, sg, time.time() - st, entry))
                del ps.follow_sticky[entry]
                guid, o = None, None
            if o is None or not o.position():
                o = ps.nearest(entry, ("unit",), lambda x: x.alive())
                guid = o.guid if o else None
            if sticky and o is not None and o.position():
                ps.follow_sticky[entry] = (o.guid, o.position(), time.time())
            if o is None:
                if time.time() - last_seen > lost_s:
                    ps.stuck(verb, args, "lost-entry=%d" % entry, quest)
                w.pump(0.5)
                continue
            last_seen = time.time()
            if avoid and w.pos:
                hit = ps.in_avoid(w.pos, avoid)
                if hit is not None:
                    out = ps.avoid_point(tuple(w.pos), avoid, margin=3.0)
                    log("%s: avoid - within %.0f yd of %s, stepping out to (%.1f, %.1f)" % (verb, hit[1], hit[0].short(), out[0], out[1]))
                    try:
                        w.attack_stop()
                    except OSError:
                        pass
                    ps.walk_to(lambda: out, 1.5, verb, args, timeout=20, stuck_s=8, quest=quest, fail="return")
                    w.pump(0.5)
                    continue
            # careful: an elite that turned on this character (Gorerot's 71774 smash) - pull back ~25 yd straight away
            # from it and come back to the escort once an NPC holds it again (too_strong() is False then)
            if getattr(ps, "careful", False) and fight_on:
                big = [a for a in ps.attackers() if ps.too_strong(a) and a.position()]
                if big:
                    b = min(big, key=lambda a: _d3(a.position(), w.pos))
                    bp = b.position()
                    if _d3(bp, w.pos) < 25.0:
                        vx, vy = w.pos[0] - bp[0], w.pos[1] - bp[1]
                        vl = math.hypot(vx, vy) or 1.0
                        away = (bp[0] + 27.0 * vx / vl, bp[1] + 27.0 * vy / vl, w.pos[2])
                        log("%s: %s is on this character - pulling back to (%.1f, %.1f)" % (verb, b.short(), away[0], away[1]))
                        try:
                            w.attack_stop()
                        except OSError:
                            pass
                        ps.walk_to(lambda: away, 3.0, verb, args, timeout=20, stuck_s=8, quest=quest, fail="return")
                        w.pump(1.0)
                        continue
            if fight_on and ps.fight_nearby(verb, args, stuck_s, quest, protect=guid, radius=25.0, avoid=avoid):
                if getattr(ps, "careful", False):
                    # rest between fights like a player (fight after fight killed Wolfplay), but only while the
                    # escort stands still - resting while Liam marched on left the character behind in the respawns
                    lp0 = ps.objs[guid].position() if guid in ps.objs else None
                    w.pump(1.5)
                    lp1 = ps.objs[guid].position() if guid in ps.objs else None
                    if lp0 and lp1 and _d3(lp0, lp1) < 2.0:
                        ps._careful_rest(verb, max_s=10)
                continue
            if avoid and ps.in_avoid(o.position(), avoid) is not None:
                # the escort stands inside an avoided radius: hold at the nearest point outside it
                g = guid
                goal_fn = lambda: (ps.avoid_point(ps.objs[g].position(), avoid) if g in ps.objs and ps.objs[g].position() else None)
                gp = goal_fn()
                if gp and _d3(w.pos, gp) > 4.0:
                    ps.walk_to(goal_fn, 2.0, verb, args, timeout=60, stuck_s=max(stuck_s, 45), quest=quest, fail="return",
                               abort_fn=lambda: bool(ps.attackers()) or ps.in_avoid(w.pos, avoid) is not None)
                else:
                    w.pump(0.5)
            elif _d3(w.pos, o.position()) > rng:
                g = guid
                ps.walk_to(lambda: (ps.objs[g].position() if g in ps.objs else None), rng * 0.6, verb, args,
                           timeout=60, stuck_s=max(stuck_s, 45), quest=quest, fail="return",
                           abort_fn=(lambda: bool(ps.attackers()) or (bool(avoid) and ps.in_avoid(w.pos, avoid) is not None))
                           if fight_on else ((lambda: ps.in_avoid(w.pos, avoid) is not None) if avoid else None))
            else:
                w.pump(0.5)
        ps.ok(verb, args, "until=%s quest=%s" % (until, ps.quest_state_str(quest)))
    elif verb == "pet-cast":
        # pet-cast SLOT|SPELL [target=ENTRY|at=x,y,z]  (CMSG_PET_ACTION with the button the server sent)
        pet = ps.controlled_guid()
        if not pet:
            ps.stuck(verb, args, "no-pet-or-charm")
        spell, button = ps.bar_spell(pos[0])
        tgt, at = 0, (0.0, 0.0, 0.0)
        if "target" in kv:
            o = ps.nearest(int(kv["target"]), ("unit", "go"), lambda x: x.kind == "go" or x.alive())
            if o is None:
                ps.stuck(verb, args, "target-not-visible=%s" % kv["target"], quest)
            tgt = o.guid
        elif "at" in kv:
            at = _xyz(kv["at"])
        t0 = time.time()
        ps.pet_action(pet, button, tgt, at)
        w.pump(float(kv.get("wait", 1.0)))
        ps.ok(verb, args, "spell=%d pet=%d" % (spell, pet))
    elif verb == "vehicle-cast":
        # vehicle-cast SLOT|SPELL [target=ENTRY|vehicle|at=x,y,z] [aim=PITCH] [speed=S]
        # CMSG_CAST_SPELL: the server casts it from the vehicle when the vehicle has the spell. `at=` adds the
        # ground target; `aim=` (radians, default 0.785 with at=) and the missile speed derived from the distance
        # fill the 5.4.8 elevation / missile-speed fields used by trajectory spells (catapults, throwers, bombs).
        if len(pos) != 1:
            raise ValueError("usage: vehicle-cast SLOT|SPELL [target=ENTRY|vehicle] [at=X,Y,Z] [wait=SECONDS]")
        spell, slot = vehicles.resolve_spell(ps, pos[0])
        vehicle_guid = ps.vehicle_guid
        wait = float(kv.get("wait", 3))
        if not math.isfinite(wait) or wait <= 0:
            raise ValueError("vehicle cast wait must be a positive finite number")
        tgt, dest, elev, spd = None, None, None, None
        destination_only = ("aim" not in kv and "speed" not in kv and ("at" in kv or "target" in kv)
                            and w.client_catalog.destination_only_spell(spell))
        if kv.get("target") == "vehicle":
            tgt = vehicles.current_cast_target(ps, kv, destination_only)
        elif "target" in kv:
            o = ps.nearest(int(kv["target"]), ("unit", "go"), lambda x: x.kind == "go" or x.alive(),
                           exclude=ps.used_targets.get((verb, int(kv["target"])), set()) if kv.get("fresh") == "1" else ())
            if o is not None and "cluster" in kv:
                # cluster=R: aim an area spell at the live target with the most others of that entry within R yd
                # (nearest-target aiming killed too few Alliance Sailors before the 15-minute cyclone ran out)
                cr = float(kv["cluster"])
                live = [x for x in ps.objects_of(int(kv["target"]), ("unit",)) if x.alive() and x.position()]
                if live:
                    o = max(live, key=lambda x: (sum(1 for y in live if _d3(x.position(), y.position()) <= cr),
                                                 -_d3(x.position(), w.pos)))
            if o is None and kv.get("optional", "0") == "1":
                # optional=1: nothing to shoot in view yet (fighters that fly in around a moving vehicle) is OK
                ps.ok(verb, args, "none-in-view")
                return True
            if o is None:
                ps.stuck(verb, args, "target-not-visible=%s" % kv["target"], quest)
            tgt = o.guid
            if kv.get("fresh") == "1":
                ps.used_targets.setdefault((verb, int(kv["target"])), set()).add(o.guid)
            if destination_only or "aim" in kv or kv.get("ground") == "1":
                dest = o.position()
                # beyond=D: aim D yd past the target, on the line from the vehicle, so a knockback from the impact point
                # pushes the target toward the shooter instead of away (24681 War Machines knocked uphill out of sight)
                if dest and "beyond" in kv and w.pos:
                    bx, by = dest[0] - w.pos[0], dest[1] - w.pos[1]
                    bl = math.hypot(bx, by) or 1.0
                    bd = float(kv["beyond"])
                    dest = (dest[0] + bd * bx / bl, dest[1] + bd * by / bl, dest[2])
        if "at" in kv:
            dest = _xyz(kv["at"])
        if destination_only:
            # Spell 133556 and similar actions accept the destination alone.
            if dest is None:
                raise ValueError("vehicle spell needs a visible target position")
            tgt = None
        elif dest is not None:
            if "aim" in kv or "speed" in kv or kv.get("ground") == "1" or "at" in kv:
                elev = float(kv.get("aim", 0.785))
                src = w.pos
                x = max(1.0, _d2(src, dest))
                h = dest[2] - src[2]
                denom = 2.0 * math.cos(elev) ** 2 * (x * math.tan(elev) - h)
                spd = float(kv["speed"]) if "speed" in kv else (math.sqrt(19.2911 * x * x / denom) if denom > 0 else 30.0)
            if tgt is not None and "aim" not in kv:
                dest = None
        # like a player, turn the vehicle toward what it shoots at first. Vehicle spells with a cone
        # (e.g. the Gilneas Rebel Cannon 67279/67278, SpellTargetRestrictions ConeAngle 60) never hit anything
        # outside the vehicle's facing. Only when this client drives the vehicle (w.move_guid), so a passenger seat
        # or a plain character cast is untouched; face=0 turns it off.
        # A deck-mounted turret keeps its own transport offset. A player
        # facing packet would use the character's offset rather than the turret's.
        unit = ps.objs.get(vehicle_guid)
        mounted_on_deck = unit is not None and unit.deck_attachment is not None
        scripted_flight = destination_only and unit is not None and unit.spline is not None
        if not mounted_on_deck and not scripted_flight and kv.get("face", "1") not in ("0", "") and w.move_guid:
            aim_p = dest if destination_only else None
            if "at" in kv:
                aim_p = _xyz(kv["at"])
            elif tgt and tgt != vehicle_guid and ps.objs.get(tgt) is not None:
                aim_p = ps.objs[tgt].position()
            if aim_p is not None:
                ps.face(aim_p)
                w.pump(0.3)
        result = vehicles.cast(w, spell, slot, vehicle_guid, tgt, destination=dest, elevation=elev,
                               speed=spd, timeout=wait)
        if result["status"] == "rejected" and kv.get("strict", "0") == "1":
            code = result["reason"]
            ps.stuck(verb, args, "cast-failed result=%d(%s)" % (code, SPELL_FAILED_NAMES.get(code, "?")), quest)
        ps.ok(verb, args, "spell=%d result=%s quest=%s" % (spell, result["status"], ps.quest_state_str(quest)))
    elif verb == "choose-reward":
        # choose-reward [i] - answer the pending SMSG_QUESTGIVER_OFFER_REWARD (e.g. after an auto-complete quest)
        off = ps.offer
        if not off:
            ps.stuck(verb, args, "no-offer-pending")
        if not ps.choose_reward(verb, args, int(kv["guid"]) if "guid" in kv else None,
                                off["quest"], int(pos[0]) if pos else 0):
            ps.stuck(verb, args, "reward-not-confirmed", off["quest"])
    elif verb == "talk":
        cost = gossip.parse_cost(kv.get("cost"))
        if cost is not None and "option" not in kv:
            raise ValueError("cost requires a talk option")
        is_go = kv.get("go", "0") not in ("0", "")
        npc, _, _ = npc_approach.approach(w, verb, args, int(pos[0]), "go" if is_go else "unit", kv, timeout, stuck_s)
        ps.face(npc.position())
        w.gossip = None
        previous = w.conversation.quest_window
        gossip.open_dialogue(w, npc, is_go)

        def answered():
            window = w.conversation.quest_window
            return ((w.gossip is not None and w.gossip["guid"] == npc.guid)
                    or (window is not None and window is not previous and window["guid"] == str(npc.guid)))

        if not ps._wait(answered, 8.0):
            if kv.get("optional", "0") == "1":      # e.g. an event NPC that is busy (no gossip) on a resumed run
                ps.ok(verb, args, "no-gossip-menu (optional)")
                return True
            ps.stuck(verb, args, "no-gossip-menu")
        if w.gossip is None or w.gossip["guid"] != npc.guid:
            # the NPC answered with a quest window only (quest list / details / request items / reward), no gossip menu
            if "option" in kv and kv.get("optional", "0") != "1":
                ps.stuck(verb, args, "quest-window-only no-option=%s" % kv["option"])
            ps.ok(verb, args, "quest-window (no gossip menu)")
            return True
        menu = w.gossip
        w.conversation.record_talk_greeting(w, BitWriter, packed_guid, npc.entry)
        if "option" in kv:
            want = kv["option"].replace("_", " ").lower()
            opt = next((o for o in menu["options"] if want in o["text"].lower()), None)
            if opt is None:
                if kv.get("optional", "0") == "1":
                    ps.ok(verb, args, "no-option-matching (optional)")
                    return True
                ps.stuck(verb, args, "no-option-matching=%s" % kv["option"])
            result = w.conversation.choose(w, BitWriter, packed_guid, menu, opt, kv.get("code", ""),
                                           expected_cost=cost, wait=2.0)
            story_journal.emit_story(w, "gossip_choose", result)
            if result["status"] == "not_sent":
                ps.stuck(verb, args, result["reason"])
        ps.ok(verb, args, "menu=%s" % (w.gossip or {}).get("menu"))
    elif verb == "use-go":
        object_opening.execute(w, args, pos, kv, timeout, stuck_s, quest)
    elif verb == "use-item":
        item_use.use_carried(w, args, pos, kv, timeout, stuck_s, quest)
    elif verb == "spellclick":
        spell_click.execute(w, args, int(pos[0]), kv, timeout, stuck_s, quest)
    elif verb == "collect":
        item_collection.execute(w, args, pos, kv, stuck_s, quest, rest_limit)
    elif verb == "wait-quest" and ("objective" in kv or "count" in kv):
        if len(args) != len(pos) + len(kv):
            raise ValueError("duplicate wait-quest option")
        result = quest_progress.wait_objective(w, pos, kv)
        if result["status"] != "reached":
            ps.stuck(verb, args, "objective-" + result["status"], result["quest"])
        ps.ok(verb, args, "progress=%s" % result["objective"]["progress"])
    elif verb == "wait-quest":
        # wait-quest QUEST complete|rewarded|accepted [timeout=S]
        qid, want = int(pos[0]), (pos[1] if len(pos) > 1 else "complete")
        ok_states = {"complete": ("complete", "rewarded"), "rewarded": ("rewarded",),
                     "accepted": ("incomplete", "complete", "rewarded")}.get(want, (want,))
        if not ps._wait(lambda: ps.quest_status(qid) in ok_states, float(kv.get("timeout", 60)), 0.5):
            ps.stuck(verb, args, "quest-not-%s" % want, qid)
        ps.ok(verb, args, "state=%s" % ps.quest_state_str(qid))
    elif verb == "vehicle-wait":
        # vehicle-wait [on|off] [timeout=S]
        want_on = not (pos and pos[0].lower() == "off")
        if not ps._wait(lambda: ps.vehicle == want_on, float(kv.get("timeout", 60)), 0.25):
            ps.stuck(verb, args, "vehicle-%s-not-seen" % ("enter" if want_on else "exit"))
        ps.ok(verb, args, "vehicle=%d" % int(ps.vehicle))
    elif verb == "wait-map":
        # wait-map MAP [timeout=S]
        want = int(pos[0])
        if not ps._wait(lambda: w.map_id == want, float(kv.get("timeout", 120)), 0.5):
            ps.stuck(verb, args, "map-not-reached have=%s" % w.map_id)
        ps.ok(verb, args, "pos=%s" % ps.pos_str())
    elif verb == "equip":
        # equip ITEM_ENTRY - CMSG_AUTOEQUIP_ITEM (ItemHandler.cpp: u8 slot, u8 bag) from the bag slot holding it
        item = int(pos[0])
        found = next((row for row in ps.inventory() if row[3] == item), None)
        if found is None:
            worn = next(((slot, guid) for slot, guid in inventory.equipment_slots(ps, UF_PLAYER_INV_SLOTS).items()
                         if getattr(ps.objs.get(guid), "entry", 0) == item), None)
            if worn:
                slot, guid = worn
                session.emit_data(w, "equipment_move", dict(equipment.report(w, slot, guid, item),
                                                              direction="equip", status="already_equipped"))
                ps.ok(verb, args, "already-equipped slot=%d" % slot)
                return True
            ps.stuck(verb, args, "item-not-in-bags item=%d" % item)
        log("equipping item=%d bag=%d slot=%d" % (item, found[0], found[1]))
        result = equipment.equip_carried(w, UF_PLAYER_INV_SLOTS, found, timeout=float(kv.get("wait", 5)))
        session.emit_data(w, "equipment_move", result)
        if result["status"] != "equipped":
            ps.stuck(verb, args, "equip-failed item=%d" % item)
        ps.ok(verb, args, "equipped slot=%d" % result["slot"])
    elif verb in ("pet-attack", "pet-follow", "pet-stay"):
        # pet-attack [target=ENTRY] / pet-follow / pet-stay - CMSG_PET_ACTION with ACT_COMMAND (7) << 24 | command
        pet = ps.controlled_guid()
        if not pet:
            ps.stuck(verb, args, "no-pet-or-charm")
        tgt = 0
        if verb == "pet-attack":
            if "target" in kv:
                o = ps.nearest(int(kv["target"]), ("unit",), lambda x: x.alive())
                if o is None:
                    ps.stuck(verb, args, "target-not-visible=%s" % kv["target"])
                tgt = o.guid
            else:
                att = ps.attackers()
                tgt = att[0].guid if att else 0
            if not tgt:
                ps.stuck(verb, args, "no-target")
        ps.pet_action(pet, 0x07000000 | {"pet-attack": 2, "pet-follow": 1, "pet-stay": 0}[verb], tgt)
        w.pump(1.0)
        ps.ok(verb, args, "pet=%d target=%d" % (pet, tgt))
    elif verb in ("pet-passive", "pet-defensive", "pet-assist"):
        # the pet bar's reaction buttons: CMSG_PET_ACTION with ACT_REACTION (6) << 24 | REACT_PASSIVE 0 / DEFENSIVE 1 / ASSIST 3
        pet = ps.controlled_guid()
        if not pet:
            ps.stuck(verb, args, "no-pet-or-charm")
        ps.pet_action(pet, 0x06000000 | {"pet-passive": 0, "pet-defensive": 1, "pet-assist": 3}[verb], 0)
        w.pump(1.0)
        ps.ok(verb, args, "pet=%d" % pet)
    elif verb == "vehicle-exit":
        # vehicle-exit [timeout=S] - CMSG_REQUEST_VEHICLE_EXIT (VehicleHandler.cpp), then wait to be off it
        w.send_packet(CMSG_REQUEST_VEHICLE_EXIT, b"")
        log("sent CMSG_REQUEST_VEHICLE_EXIT")
        if not ps._wait(lambda: not ps.vehicle, float(kv.get("timeout", 10))):
            ps.stuck(verb, args, "still-on-vehicle")
        w.move_guid = None
        ps.ok(verb, args, "pos=%s" % ps.pos_str())
    elif verb == "cast-on":
        cast_on.execute(w, args, cast_request, timeout, stuck_s, quest)
    elif verb == "sell":
        fields = (UF_ITEM_DYNAMIC_FLAGS, UF_ITEM_DURABILITY, UF_ITEM_MAX_DURABILITY)
        rows = vendor_sales.plan(w, BitWriter, sale, fields)

        def approach():
            return merchant.approach(w, UF_UNIT_NPC_FLAGS, verb, args, sale.vendor, sale.guid,
                                     float(kv.get("range", 3.5)), timeout, stuck_s)

        result = vendor_sales.execute(w, BitWriter, packed_guid, sale, rows, approach,
                                      UF_PLAYER_COINAGE, UF_PLAYER_BUYBACK_PRICE)
        if result["status"] not in ("sold", "empty", "preview"):
            ps.stuck(verb, args, result["status"], quest)
        ps.ok(verb, args, "sold=%d free-slots-used=%d" % (result["sold_stacks"], len(ps.inventory())))
    elif verb == "abandon":
        result = quest_progress.abandon(w, pos, kv)
        if result["status"] == "unconfirmed":
            ps.stuck(verb, args, "still-in-log", result["quest"])
        ps.ok(verb, args, "removed" if result["status"] == "abandoned" else "not-in-log")
    elif verb == "react":
        # react SECONDS map=KEY:SPELL,KEY:SPELL... [until=COND] [once=1]: watch incoming chat (whispers, emotes, raid-boss
        # whispers) and cast the mapped spell (self/vehicle-bar cast) when a new line contains KEY (case-insensitive,
        # `_` = space). Answers each line once. Used for prompts such as "Use your Blastcrackers!" in the Kezan vault.
        secs = float(pos[0]) if pos else 60.0
        pairs = []
        for item_ in kv.get("map", "").split(","):
            if ":" in item_:
                k_, v_ = item_.rsplit(":", 1)
                pairs.append((k_.replace("_", " ").lower(), int(v_)))
        until = kv.get("until")
        t0 = time.time()
        seen_t = t0
        answered = 0
        while time.time() - t0 < secs and not (until and ps.cond(until)):
            new = [(t_, ty_, m_) for t_, ty_, m_ in getattr(w, "chat_lines", []) if t_ > seen_t]
            if new:
                seen_t = new[-1][0]
            for _t, _ty, m_ in new:
                low = m_.lower()
                hit = next((sp for k_, sp in pairs if k_ in low), None)
                if hit:
                    w.pump(float(kv.get("delay", 0.6)))
                    w.cast(hit)
                    answered += 1
                    log("react: '%s' -> cast %d" % (m_[:60], hit))
            w.pump(0.25)
        if until and not ps.cond(until):
            ps.stuck(verb, args, "until-not-met answered=%d" % answered, quest)
        ps.ok(verb, args, "answered=%d quest=%s" % (answered, ps.quest_state_str(quest)))
    elif verb == "probe-attack":
        # probe-attack ENTRY at=x,y,z [seconds=S]: walk next to the unit of ENTRY nearest to the point and try to melee it like a
        # player (CMSG_ATTACKSWING); report its flags and whether any swing landed. For "should not be attackable" checks.
        entry = int(pos[0])
        pt = _xyz(kv["at"])
        cand = [o for o in ps.objects_of(entry, ("unit",)) if o.position()]
        if not cand:
            ps.stuck(verb, args, "not-visible entry=%d" % entry)
        o = min(cand, key=lambda x: _d3(x.position(), pt))
        ps.walk_to(lambda: o.position(), 2.0, verb, args, timeout=60, stuck_s=stuck_s, fail="return")
        ps.face(o.position())
        log("[PROBE-ATTACK] target %s dist-to-point=%.1f" % (o.short(), _d3(o.position(), pt)))
        t0 = time.time()
        w.set_selection(o.guid)
        w.attack(o.guid)
        w.pump(float(kv.get("seconds", 5)))
        hits = [(t, a, v, d) for t, a, v, d in getattr(w, "melee_log", []) if t >= t0 and v == o.guid and a == w.char_guid]
        log("[PROBE-ATTACK] guid=%d unit_flags=0x%X hits=%d dmg=%d hp=%d/%d" % (o.guid, o.unit_flags, len(hits),
            sum(d for _t, _a, _v, d in hits), o.health, o.max_health))
        try:
            w.attack_stop()
        except OSError:
            pass
        ps.ok(verb, args, "guid=%d hits=%d" % (o.guid, len(hits)))
    elif verb == "leave-camp":
        # leave-camp [entries=a,b] [radius=R] [dist=D] [fights=N]: like a player who logged in (or came back to life)
        # inside a camp - when live hostile units are within R yd (default 30), walk D yd (default 35) to the side farthest
        # from all of them, even when one is already hitting, then fight what followed out there (no adds join) before the
        # next step. A level 10 warrior that logged in between two Slavedrivers 37701 and fought on the spot died in 45 s.
        entries = [int(e) for e in kv["entries"].split(",")] if "entries" in kv else []
        radius = float(kv.get("radius", 30))
        dist = float(kv.get("dist", 35))
        here = tuple(w.pos)
        foes = ps.camp_foes(here, radius, entries)
        moved = 0
        if foes:
            pt, dmin = ps.quiet_point(here, foes, rings=(dist, dist * 0.7))
            log("%s: %d hostile within %.0f yd - walking out to (%.1f, %.1f), nearest hostile there %.0f yd"
                % (verb, len(foes), radius, pt[0], pt[1], dmin))
            try:
                w.attack_stop()
            except OSError:
                pass
            ps.walk_to(lambda: pt, 3.0, verb, args, timeout=40.0, stuck_s=10.0, quest=quest,
                       abort_fn=lambda: ps.is_dead(), fail="return")
            moved = 1
        fights = 0
        for _n in range(int(kv.get("fights", 6))):
            if ps.is_dead() or not ps.attackers():
                break
            if ps.fight_nearby(verb, args, stuck_s, quest):
                fights += 1
        ps.ok(verb, args, "foes=%d moved=%d fights=%d" % (len(foes), moved, fights))
    elif repairs:
        vendor, target = repair.approach(w, verb, args, repairs, UF_UNIT_NPC_FLAGS, timeout, stuck_s)
        outcome = repair.execute(w, BitWriter, vendor, target, UF_PLAYER_INV_SLOTS,
                                 (UF_ITEM_DURABILITY, UF_ITEM_MAX_DURABILITY), UF_PLAYER_COINAGE)
        ps.ok(verb, args, "npc=%d status=%s" % (vendor.guid, outcome["status"]))
    elif verb == "buy":
        result = vendor_purchase.execute(w, BitWriter, packed_guid, order, args, UF_UNIT_NPC_FLAGS,
                                         UF_PLAYER_COINAGE, timeout, stuck_s)
        session.emit_data(w, "vendor_buy", result)
        if result["status"] not in ("bought", "partially_bought"):
            ps.stuck(verb, args, "%s item=%d have=%d" % (result["status"], order.item, result["total"]), quest)
        ps.ok(verb, args, "have=%d quest=%s" % (result["total"], ps.quest_state_str(quest)))
    elif verb == "gear-up":
        result = gear_up.execute(w, BitWriter, packed_guid, args, gear, UF_PLAYER_INV_SLOTS, UF_PLAYER_SKILLS,
                                 (UF_ITEM_DYNAMIC_FLAGS, UF_ITEM_DURABILITY, UF_ITEM_MAX_DURABILITY),
                                 (UF_UNIT_NPC_FLAGS, UF_PLAYER_COINAGE, UF_PLAYER_BUYBACK_PRICE),
                                 enchantment_field=UF_ITEM_ENCHANTMENT)
        if result["status"] not in ("equipped", "unchanged", "preview"):
            ps.stuck(verb, args, result["status"], quest)
        sold = (result["cleanup"] or {}).get("sold_stacks", 0)
        ps.ok(verb, args, "equipped=%s sold=%d" % (",".join(map(str, result["equipped"])) or "-", sold))
    elif verb == "spec":
        result = specializations.legacy_select(w, UF_UNIT_LEVEL, pos)
        ps.ok(verb, args, "tab=%d status=%s" % (result["tab"], result["status"]))
    elif verb == "destroy":
        result = item_destroy.execute(w, BitWriter, args, pos, kv)
        if result["status"] not in ("empty", "preview", "destroyed"):
            ps.stuck(verb, args, result["status"])
        ps.ok(verb, args, "destroyed=%d left=%d" % (result["destroyed_count"], result["remaining_count"]))
    elif verb == "spirit-healer":
        # spirit-healer [ENTRY=6491] - as a ghost, walk to the spirit healer, talk to it and accept its resurrection
        # (CMSG_GOSSIP_HELLO -> SMSG_SPIRIT_HEALER_CONFIRM -> CMSG_SPIRIT_HEALER_ACTIVATE, NPCHandler.cpp:556)
        entry = int(pos[0]) if pos else 6491
        if not ps.is_dead():
            ps.ok(verb, args, "alive")
            return True
        if not ps.is_ghost():
            w.release_spirit()
            if not ps._wait(ps.is_ghost, 20):
                ps.stuck(verb, args, "release-failed")
        shp = ps.death.graveyard
        near = ps.cur_near or (tuple(shp[1:]) if shp and shp[0] == w.map_id else None)
        # near=x,y,z picks the healer standing there (within=R yd, default 60), not the one at the graveyard the ghost
        # was sent to: a player may walk to any spirit healer
        sh_pred = None
        if ps.cur_near:
            nx_, wr_ = tuple(ps.cur_near), float(kv.get("within", 60))
            sh_pred = lambda o, nx_=nx_, wr_=wr_: o.position() is not None and _d3(o.position(), nx_) < wr_
        npc = ps.goto_object(verb, args, entry, ("unit",), float(kv.get("range", 4.0)), timeout, stuck_s,
                             wait_s=float(kv.get("wait", 10)), near=near, pred=sh_pred)
        ps.face(npc.position())
        w.gossip_hello(npc.guid)
        ps._wait(lambda: ps.spirit_confirm is not None, 3.0)
        ps._guid_packet(CMSG_SPIRIT_HEALER_ACTIVATE, npc.guid, (2, 7, 6, 0, 5, 4, 1, 3), (1, 5, 6, 3, 2, 0, 7, 4))
        log("sent CMSG_SPIRIT_HEALER_ACTIVATE guid=%d" % npc.guid)
        if not ps._wait(lambda: not ps.is_dead(), float(kv.get("reswait", 10))):
            ps.stuck(verb, args, "not-resurrected")
        ps.ok(verb, args, "pos=%s" % ps.pos_str())
    elif verb == "relog":
        # relog [wait=S] - log out like a client and log the same character back in, in the same run
        relog_client(w, args_cli, float(kv.get("wait", 2)))
        ps = w.play
        ps.ok(verb, args, "pos=%s" % ps.pos_str())
    elif verb == "quest-log":
        for q, v in sorted(ps.quest_log().items()):
            log("[QUEST-LOG] id=%d slot=%d status=%s counts=%s" % (q, v["slot"], ps.quest_status(q),
                                                                   [c for c in v["counts"] if c] or 0))
        log("[QUEST-LOG] current session reward receipts: %s" % (sorted(ps.quest_rewarded) or "-"))
    elif verb == "inventory":
        for b, s, g, e, c in ps.inventory():
            log("[INV] bag=%d slot=%d entry=%d count=%d guid=%d" % (b, s, e, c, g))
        me_ = ps.me()
        for es in range(19):   # worn items: equipment slots 0-18 (15 main hand, 16 off hand)
            g = me_.u64(UF_PLAYER_INV_SLOTS + 2 * es) if me_ is not None else 0
            if g:
                log("[EQUIP] slot=%d entry=%d guid=%d" % (es, getattr(ps.objs.get(g), "entry", 0), g))
    elif verb == "select-nearest":
        # select-nearest ENTRY: CMSG_SET_SELECTION on the nearest visible unit/GO of ENTRY (a GM observer's `.npc info`)
        o = ps.nearest(int(pos[0]), ("unit", "go"))
        if o is None:
            ps.ok(verb, args, "none-in-view")
            return True
        w.set_selection(o.guid)
        w.pump(0.5)
        ps.ok(verb, args, o.short())
    elif verb == "objects":
        want = int(pos[0]) if pos else None
        for o in sorted(ps.objs.values(), key=lambda o: _d3(o.position(), w.pos) if o.position() else 1e9):
            if want is None or o.entry == want:
                if o.kind in ("item",):
                    continue
                p = o.position()
                log("[OBJ] %s dist=%s" % (o.short(), "%.1f" % _d3(p, w.pos) if p else "-"))
    else:
        return False
    return True


def relog_client(w, args_cli, wait=2.0):
    """Log the character out (CMSG_LOGOUT_REQUEST), then authenticate again and log the same character in on a
    new world connection; the WorldClient object `w` is kept so the step runner keeps going."""
    guid = w.char_guid
    log("relog: logging out %s" % w.char_name)
    result = session.logout_result(w)
    if not result["confirmed"]:
        session.emit_data(w, "relog_result", {"status": "logout_" + result["status"], "logout": result})
        reason = result.get("reason", result["status"])
        if getattr(args_cli, "interactive", False):
            raise ValueError(f"relog stopped because logout was not confirmed ({reason})")
        raise SystemExit(3)
    try:
        w.s.close()
    except OSError:
        pass
    w.pump_sleep = None
    time.sleep(max(0.0, wait))
    K = auth_login(args_cli.host, args_cli.auth_port, args_cli.account, args_cli.password)
    nw = WorldClient(args_cli.host, args_cli.world_port, K, args_cli.account)
    nw.event_log = w.event_log
    nw.instance_journal = w.instance_journal
    nw.story_journal = getattr(w, "story_journal", None)
    nw.plugins = w.plugins
    nw.bf_accept = w.bf_accept
    try:
        nw.handshake(K, realm_id=args_cli.realm)
        target = characters.choose_login(nw, nw.char_enum(), str(guid))
        nw.bind_character(target)
        if not nw.player_login(target["guid"]):
            raise ConnectionError("the realm did not confirm character entry")
    except (OSError, RuntimeError, ValueError, struct.error) as exc:
        nw.s.close()
        session.emit_data(w, "relog_result", {"status": "login_failed", "error": str(exc)})
        if getattr(args_cli, "interactive", False):
            raise ConnectionError(str(exc)) from exc
        raise SystemExit(3) from exc
    auto = w.__dict__.get("auto")             # a --log-movement wrapper installed on the old object stays
    w.__dict__.clear()
    w.__dict__.update(nw.__dict__)
    if auto is not None:
        w.auto = auto
    w.play.w = w
    w.play.char_class = w.char_class
    log("relog: back in world map=%s pos=(%.1f, %.1f, %.1f)" % (w.map_id, w.pos[0], w.pos[1], w.pos[2]))
    w.pump(3)
    session.emit_data(w, "relog_result", {"status": "logged_in", "character_guid": str(w.char_guid),
                                           "map_id": w.map_id})


def expand_inline_blocks(steps):
    """`repeat ... { a ; b ; c } end` on one line -> repeat / a / b / c / end lines (nesting allowed)."""
    out = []
    for line in steps:
        if "{" in line and "}" in line:
            head, rest = line.split("{", 1)
            body, tail = rest.rsplit("}", 1)
            out.append(head.strip())
            out.extend(expand_inline_blocks([b.strip() for b in _split_top(body) if b.strip()]))
            out.append(tail.strip() or "end")
        else:
            out.append(line)
    return out


def _split_top(body):
    parts, depth, cur = [], 0, ""
    for ch in body:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        if ch == ";" and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return parts


def _step_verb(line):
    parts = line.split()
    return parts[0].lower() if parts else ""


def _block_end(steps, i):
    """Index of the `end` matching the `repeat` at steps[i]."""
    depth = 0
    for j in range(i + 1, len(steps)):
        v = _step_verb(steps[j])
        if v == "repeat":
            depth += 1
        elif v == "end":
            if depth == 0:
                return j
            depth -= 1
    log("STUCK verb=repeat args=%s reason=repeat-without-end pos=- quest=-" % steps[i].replace(" ", ","))
    raise SystemExit(3)


def exec_steps(w, args_cli, steps, state):
    """Run step lines in order. Control lines:
      repeat N | repeat until=COND [max=N] [timeout=S]  ...  end    (COND: see PlayState.cond)
      retry VERB ... until=COND [every=S] [max=N]   - run VERB, then wait up to S s for COND; again up to N times
    A STUCK inside a retried verb counts as one failed try; anywhere else it ends the run with exit code 3."""
    i = 0
    while i < len(steps):
        line = steps[i]
        state["line"] = line
        verb = _step_verb(line)
        if time.time() - state["t0"] > state["budget"]:
            _session_timeout(w, state["n"] + 1, line, state["budget"])
        if verb == "repeat":
            j = _block_end(steps, i)
            body = steps[i + 1:j]
            pos, kv = _kv_split(line.split()[1:])
            count = int(pos[0]) if pos else None
            until = kv.get("until")
            mx = int(kv.get("max", count if count is not None else 1000))
            tmo = float(kv.get("timeout", 3600))
            ts, k = time.time(), 0
            log("step: %s (%d body lines)" % (line, len(body)))
            while True:
                if until and w.play.cond(until):
                    break
                if count is not None and k >= count:
                    break
                if k >= mx or time.time() - ts > tmo:
                    if until:
                        w.play.stuck("repeat", line.split()[1:], "until-not-met=%s iterations=%d" % (until, k))
                    break
                exec_steps(w, args_cli, body, state)
                k += 1
            log("OK repeat iterations=%d%s" % (k, (" until=%s" % until) if until else ""))
            i = j + 1
            continue
        if verb == "end":
            i += 1
            continue
        state["n"] += 1
        if verb == "retry":
            toks = line.split()[1:]
            own = [t for t in toks if t.split("=", 1)[0] in ("until", "every", "max")]
            inner = " ".join(t for t in toks if t not in own)
            kv = dict(t.split("=", 1) for t in own)
            until = kv.get("until")
            every = float(kv.get("every", 10))
            mx = int(kv.get("max", 10))
            log("step: %s" % line)
            done = False
            for k in range(1, mx + 1):
                try:
                    run_verb(w, args_cli, inner, strict=True)
                except SystemExit as exc:
                    if exc.code != 3:
                        raise
                    log("RETRY try=%d/%d of %r failed (STUCK above); trying again" % (k, mx, inner))
                if not until:
                    done = True
                    break
                if w.play._wait(lambda: w.play.cond(until), every, 0.5):
                    done = True
                    break
            if not done:
                w.play.stuck("retry", toks, "until-not-met=%s tries=%d" % (until, mx))
            log("OK retry %s tries=%d" % (inner, k))
        else:
            log("step: %s" % line)
            run_verb(w, args_cli, line, strict=True)
        w.pump(1)
        i += 1


def _load_local_defaults():
    """Optional JSON file of local defaults at WOWCLI_CONFIG or wowcli.local.json in the repository.
    Keys: account, password, host, auth_port, world_port, soap_host, soap_port, soap_user,
    soap_pass, server_log. Missing or unreadable file = no local defaults."""
    path = os.environ.get("WOWCLI_CONFIG") or os.path.join(PROJECT_ROOT, "wowcli.local.json")
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _default(env, key, fallback, local):
    """Command-line default for one option: environment variable, then local defaults file, then fallback."""
    value = os.environ.get(env)
    if value is not None:
        return value
    return local.get(key, fallback)


def main():
    _stall_watchdog_start()
    local = _load_local_defaults()
    ap = argparse.ArgumentParser(
        prog="python -m wowcli",
        usage="%(prog)s [--cmd MODE] [--char CHARACTER] [--batch | --interactive] [options]",
        description="WoWCli game client for World of Warcraft 5.4.8 (18414)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples\n"
            "  python -m wowcli --char NAME                         Enter the game and stay connected\n"
            '  python -m wowcli --batch --step "state"              Read character state and log out\n'
            "  python -m wowcli --cmd test                          Check account authentication\n"
            "\n"
            "Browse gameplay commands with python -m wowcli help [COMMAND].\n"
            "Get a machine-readable gameplay catalog with python -m wowcli help --json.\n"
            "Explore client data with python -m wowcli data --help."
        ),
    )

    session_args = ap.add_argument_group("Session and startup commands")
    session_args.add_argument(
        "--cmd", default="play", metavar="MODE",
        choices=["test", "login", "play", "botchecks", "create", "characters", "character-name", "character-options",
                 "character-delete", "rename"],
        help="play (default) enters the game. test checks account authentication and exits. "
             "login checks the auth and world handshakes and exits. "
             "Other modes are characters, create, character-name, character-options, character-delete, rename and botchecks.",
    )
    mode = session_args.add_mutually_exclusive_group()
    mode.add_argument("--batch", action="store_true",
                      help="play only. Run startup commands, wait for any --hold, then log out. Do not read stdin.")
    mode.add_argument("--interactive", action="store_true",
                      help="play only. The default runs startup commands and stays online, reading stdin "
                           "until exit or end of input.")
    session_args.add_argument("--step", action="append", default=[], metavar="COMMAND",
                              help="Run a gameplay command at startup. Repeat to run commands in the given order.")
    session_args.add_argument("--script", default="", metavar="FILE",
                              help="Run commands from a file, one per line, before any --step commands.")
    session_args.add_argument("--invite", default="", metavar="NAME",
                              help="Invite a character by name after entering the game, then wait 20 seconds before "
                                   "startup commands. Use invite NAME once online.")
    session_args.add_argument("--hold", type=int, metavar="SECONDS", help="Time to wait before --batch logs out.")
    session_args.add_argument("--reconnect", type=int, default=0, metavar="ATTEMPTS",
                              help="Persistent play only. Retry a lost world connection, then wait for resume. Default 0.")
    session_args.add_argument("--max-session", type=int, default=0, metavar="SECONDS",
                              help="Time limit for --step and --script playback. With 0, derive it from the startup commands and hold time.")

    connection = ap.add_argument_group("Connection and character selection")
    connection.add_argument("--host", default=_default("MOP_HOST", "host", "127.0.0.1", local),
                            help="Realm hostname or IP address.")
    connection.add_argument("--auth-port", type=int, default=int(_default("MOP_AUTH_PORT", "auth_port", 3724, local)),
                            help="Authentication port. Built-in default 3724.")
    connection.add_argument("--world-port", type=int, default=int(_default("MOP_WORLD_PORT", "world_port", 8085, local)),
                            help="World server port. Built-in default 8085.")
    connection.add_argument("--account", default=_default("MOP_ACCOUNT", "account", None, local),
                            help="Game account. Can also come from MOP_ACCOUNT or wowcli.local.json.")
    connection.add_argument("--password", default=_default("MOP_PASSWORD", "password", None, local),
                            help="Game account password. Can also come from MOP_PASSWORD or wowcli.local.json.")
    connection.add_argument("--realm", type=int, default=1, help="Realm ID from the server list. Default 1.")
    connection.add_argument("--char", metavar="CHARACTER",
                            help="Character name, full GUID or counter. auto/0 selects the first listed character. "
                                 "first-ready skips locked characters.")

    character = ap.add_argument_group("Character setup")
    character.add_argument("--create-name", default="", metavar="NAME", help="Name for --cmd create.")
    character.add_argument("--create-race", type=int, default=0, metavar="RACE_ID",
                           help="Race ID for create, character-name or character-options. For example, 24 is Pandaren.")
    character.add_argument("--create-class", type=int, default=0, metavar="CLASS_ID",
                           help="Class ID for create or character-options. For example, 10 is Monk.")
    character.add_argument("--create-gender", type=int, metavar="GENDER",
                           help="0 (male) or 1 (female). Create and character-name default to 0. "
                                "With character-options and a race, show appearance choices.")
    character.add_argument("--appearance", nargs="+", action="extend", metavar="FIELD=ID",
                           help="Appearance for --cmd create. Fields are skin, face, hair-style, hair-color and "
                                "facial-hair. Use character-options with a race and gender to see valid IDs.")
    character.add_argument("--confirm-name", metavar="EXACT_NAME",
                           help="Confirm --cmd character-delete with the roster name. Omit to preview.")
    character.add_argument("--new-name", metavar="NAME",
                           help="New name for --cmd rename. Select the character with --char.")

    records = ap.add_argument_group("Plugins and records")
    records.add_argument("--plugin", action="append", default=[], metavar="NAME_OR_MODULE",
                         help="Enable a plugin for play. Repeat to enable more than one.")
    records.add_argument("--event-log", metavar="FILE", help="Write game events to a JSON Lines file during play.")
    records.add_argument("--play-notes", metavar="FILE", help="Save quest focus and named places for later play sessions.")
    records.add_argument("--pet-presets", metavar="FILE", help="Store named battle-pet lineups in a reusable SQLite file.")
    records.add_argument("--story-journal", metavar="FILE", help="Save observed story dialogue in a reusable SQLite file.")
    records.add_argument("--transmog-profiles", metavar="FILE",
                         help="Store named local appearance plans for transmog-profile.")
    records.add_argument("--instance-history", metavar="FILE", help="Save instance visits in a reusable SQLite file during play.")

    playtest = ap.add_argument_group("Playtest tools")
    playtest.add_argument("--queue", type=int, default=0, metavar="TYPE_ID",
                          help="Queue for a battleground type at startup. Use with --batch in play mode.")
    playtest.add_argument("--accept", action="store_true", help="Accept the battleground invitation from --queue.")
    playtest.add_argument("--bf-accept", action="store_true", default=os.environ.get("MOP_BF_ACCEPT", "") == "1",
                          help="Accept Wintergrasp or Tol Barad battlefield and queue invitations.")
    playtest.add_argument("--duel-guid", type=int, default=0, metavar="COUNTER",
                          help="Send a duel request to a character counter in --cmd botchecks.")
    playtest.add_argument("--events-out", default="", metavar="FILE", help="Write the --cmd botchecks summary as JSON.")

    diagnostics = ap.add_argument_group("Diagnostics")
    diagnostics.add_argument("--trace", action="store_true", help="Log packets.")
    diagnostics.add_argument("--log-movement", default="", metavar="MOVERS",
                             help="Log MOVEPKT lines for all, units, or a comma-separated list of names or GUID counters.")
    diagnostics.add_argument("--log-movement-out", default="", metavar="FILE",
                             help="Append movement packet lines to a file and print the summary to both outputs.")
    diagnostics.add_argument("--server-log", default=_default("MOP_SERVER_LOG", "server_log", "Server.log", local),
                             metavar="FILE", help="Server log to read for wait-for-server-pos.")

    gm = ap.add_argument_group("GM tools")
    gm.add_argument("--soap-host", default=_default("MOP_SOAP_HOST", "soap_host", "127.0.0.1", local),
                    help="Server hostname or IP address for GM commands over SOAP.")
    gm.add_argument("--soap-port", type=int, default=int(_default("MOP_SOAP_PORT", "soap_port", 7878, local)),
                    help="SOAP port. Built-in default 7878.")
    gm.add_argument("--soap-user", default=_default("MOP_SOAP_USER", "soap_user", None, local),
                    help="Administrator account for SOAP.")
    gm.add_argument("--soap-pass", default=_default("MOP_SOAP_PASSWORD", "soap_pass", None, local),
                    help="Password for the SOAP account.")
    args = ap.parse_args()
    if args.confirm_name is not None and args.cmd != "character-delete":
        ap.error("--confirm-name applies to --cmd character-delete")
    if args.cmd == "character-delete":
        try:
            character_delete.validate(args.char, args.confirm_name)
        except ValueError as exc:
            ap.error(str(exc))
    elif args.cmd == "rename":
        try:
            character_rename.validate(args.char, args.new_name)
        except ValueError as exc:
            ap.error(str(exc))
    elif args.char is None:
        args.char = os.environ.get("MOP_CHAR_GUID", "auto")
    if args.appearance and args.cmd != "create":
        ap.error("--appearance applies to --cmd create")
    if args.cmd in ("create", "character-name") and args.create_gender is None:
        args.create_gender = 0
    if args.cmd == "create":
        try:
            args.appearance = character_appearance.parse(args.appearance or [])
            characters.validate_creation(args.create_name, args.create_race, args.create_class, args.create_gender)
        except ValueError as exc:
            log("ERROR: %s" % exc)
            return 1
    if args.cmd == "character-options":
        try:
            character_options.validate(args.create_race, args.create_class, args.create_gender)
        except ValueError as exc:
            ap.error(str(exc))
    if args.cmd == "character-name":
        try:
            characters.validate_name_request(args.create_race, args.create_gender)
        except ValueError as exc:
            ap.error(str(exc))
    if (args.batch or args.interactive) and args.cmd != "play":
        ap.error("--batch and --interactive apply to play mode")
    args.interactive = args.cmd == "play" and not args.batch
    if args.interactive and args.hold is not None:
        ap.error("--hold in play mode requires --batch")
    if args.hold is not None and args.hold < 0:
        ap.error("--hold must be non-negative")
    if args.hold is None:
        args.hold = 0 if args.cmd == "play" else 30
    if args.interactive and (args.queue or args.accept):
        ap.error("use bg-join and bg-accept in a live session, or pass --batch with --queue")
    if args.reconnect < 0 or args.reconnect and not args.interactive:
        ap.error("--reconnect requires persistent play and a non-negative attempt count")
    if not args.account or args.password is None:
        ap.error("no account: pass --account and --password (or set MOP_ACCOUNT / MOP_PASSWORD)")
    if args.plugin and args.cmd != "play":
        ap.error("--plugin requires --cmd play")
    try:
        args.plugin_host = plugins.load(args.plugin)
    except ValueError as exc:
        ap.error(str(exc))
    args.instance_journal = None
    args.story_journal_db = None
    if not (args.event_log or args.instance_history or args.story_journal):
        return _run_client(args)
    if args.cmd != "play":
        ap.error("logging and journal options require --cmd play")
    with ExitStack() as resources:
        event_log = None
        if args.instance_history:
            try:
                journal = instance_history.InstanceJournal(
                    args.instance_history, args.host, args.auth_port, args.world_port, args.realm,
                )
                args.instance_journal = resources.enter_context(closing(journal))
            except (OSError, sqlite3.Error, ValueError) as exc:
                ap.error(f"could not open instance history: {exc}")
        if args.story_journal:
            try:
                journal = story_journal.StoryJournal(
                    args.story_journal, args.host, args.auth_port, args.world_port, args.realm,
                )
                args.story_journal_db = resources.enter_context(closing(journal))
            except (OSError, sqlite3.Error, ValueError) as exc:
                ap.error(f"could not open story journal: {exc}")
        if args.event_log:
            try:
                stream = resources.enter_context(open(args.event_log, "x", encoding="utf-8"))
            except OSError as exc:
                ap.error(f"could not open event log: {exc}")
            event_log = session.EventLog(stream)
        try:
            return _run_client(args, event_log)
        finally:
            _graceful_logout()


def _open_world(args, key, event_log):
    world = WorldClient(args.host, args.world_port, key, args.account)
    world.event_log = event_log
    world.instance_journal = getattr(args, "instance_journal", None)
    world.story_journal = getattr(args, "story_journal_db", None)
    world.plugins = args.plugin_host
    world.bf_accept = args.bf_accept
    try:
        world.handshake(key, realm_id=args.realm)
        if args.log_movement:
            atexit.register(attach_movement_log(world, args.log_movement, args.log_movement_out).summary)
    except BaseException:
        world.s.close()
        raise
    return world


def _reconnect_character(args, previous, guid):
    global _PUMP_CLIENT
    previous.instance_progress.flush_history(previous)
    key = auth_login(args.host, args.auth_port, args.account, args.password)
    world = _open_world(args, key, previous.event_log)
    try:
        chosen = characters.choose_login(world, world.char_enum(), str(guid))
        world.bind_character(chosen)
        if not world.player_login(chosen["guid"]):
            raise TimeoutError("the realm did not confirm character entry")
        if not world.play._wait(lambda: bool(world.play.me() and world.play.me().kind == "player"), 12):
            raise TimeoutError("the realm did not send current character state")
    except BaseException:
        world.s.close()
        raise
    _PUMP_CLIENT = world
    return world


def _run_client(args, event_log=None):
    global TRACE, _PUMP_CLIENT
    TRACE = args.trace
    t0 = time.time()   # issue #61/perf: login-latency measurement point

    K = auth_login(args.host, args.auth_port, args.account, args.password)
    if args.cmd == "test":
        log("auth-only test complete")
        return 0

    w = _open_world(args, K, event_log)

    if args.cmd == "login":
        try:
            w.pump(10)  # auth response burst and time sync replies
        finally:
            w.s.close()
        return 0
    if args.cmd in ("characters", "character-name", "character-options", "character-delete", "rename"):
        try:
            if args.cmd == "character-delete":
                return character_delete.run(w, args.char, args.confirm_name)
            if args.cmd == "character-options":
                return character_options.run(w, args.create_race, args.create_class, args.create_gender)
            if args.cmd == "rename":
                return character_rename.run(w, args.char, args.new_name)
            if args.cmd == "character-name":
                return characters.suggest_name(w, args.create_race, args.create_gender)
            w.char_enum()
            characters.execute(w, "characters", [])
        finally:
            w.s.close()
        return 0
    if args.cmd == "create":
        try:
            result = characters.create(w, args.create_name, args.create_race, args.create_class, args.create_gender,
                                       appearance=args.appearance)
        finally:
            w.s.close()
        code = result["code"]
        print("CREATE-RESULT code=%s name=%s char=%s race=%d class=%d"
              % ("-" if code is None else code, result["reason"], args.create_name,
                 args.create_race, args.create_class), flush=True)
        print("CREATE-DONE", flush=True)
        return {"created": 0, "not_sent": 1, "rejected": 1, "unconfirmed": 2}[result["status"]]
    # --- play ---
    chars = w.char_enum()
    for c in chars:
        log("char: guid=%d name=%s level=%d" % (c["guid"], c["name"], c["level"]))

    try:
        chosen = characters.choose_login(w, chars, args.char)
    except ValueError as exc:
        log("ERROR: %s" % exc)
        w.s.close()
        return 1
    char_guid = chosen["guid"]
    w.bind_character(chosen)
    if not w.player_login(char_guid):
        log("ERROR: player login did not reach SMSG_LOGIN_VERIFY_WORLD")
        w.s.close()
        return 1
    _PUMP_CLIENT = w
    if args.cmd == "botchecks":
        return _play_in_world(w, args, t0)

    try:
        code = _play_in_world(w, args, t0)
    finally:
        active, _PUMP_CLIENT = _PUMP_CLIENT, None
        confirmed = session.finish_interactive(active)
    return code or int(not confirmed)


def _play_in_world(w, args, started):
    char_guid = w.char_guid
    print("LOGIN-OK map=%d pos=(%.1f, %.1f, %.1f)" %
          (w.map_id, w.pos[0], w.pos[1], w.pos[2]), flush=True)
    # Perf harness: time from process start of main() to a fully-loaded world session.
    print("LOGIN-MS %d" % int((time.time() - started) * 1000), flush=True)
    w.emit("login", account=args.account, guid=char_guid, map=w.map_id)
    w.emit("pos", x="%.1f" % w.pos[0], y="%.1f" % w.pos[1], z="%.1f" % w.pos[2])
    w.pump(3)

    if args.invite:
        w.invite_to_group(args.invite)
        # The bot answers on its own AI tick via AcceptInvitationAction, which runs on the
        # "often" trigger, so give it a few ticks rather than expecting an immediate reply.
        log("invited %r, waiting 20s for the bot to accept..." % args.invite)
        w.pump(20)

    # Let the caller inspect any match restored by the realm before choosing an action.
    steps = list(args.step)
    if args.script:
        with open(args.script, "r", encoding="utf-8-sig") as fh:
            steps = [ln for ln in (l.split("#", 1)[0].strip() for l in fh) if ln] + steps
    if steps:
        run_steps(w, args, steps)

    if args.interactive:
        return session.run_interactive(
            w, lambda world, command: run_verb(world, args, command, strict=True), sys.stdin,
            reconnect=lambda previous, guid: _reconnect_character(args, previous, guid), attempts=args.reconnect,
        )

    if args.cmd == "botchecks":
        # Bot-checks mode: run whatever was requested, then ALWAYS write a JSON
        # summary so the runner can distinguish "check ran, expected event
        # absent" (e.g. no BG popup because bot BG joining is not implemented
        # yet) from "check never ran".
        if args.duel_guid:
            w.duel(args.duel_guid)
            w.pump(30, stop_on=(duels.COUNTDOWN, duels.COMPLETE))

        if args.queue:
            w.queue_bg(args.queue)
            log("waiting up to 180s for the battleground popup...")
            got = w.pump(180, stop_on=(SMSG_BATTLEFIELD_STATUS_NEEDCONFIRMATION,))
            if not got:
                log("no popup within timeout (queue may not have filled yet)")
            elif args.accept:
                w.accept_bg()
                log("accepted, waiting for the worldport...")
                if not w.pump(60, stop_on=(SMSG_NEW_WORLD,)):
                    log("no worldport after accept")
                else:
                    w.pump(5)   # let the destination map's initial packets arrive
                    log("arrived on map %s" % w.map_id)

        summary = {
            "account": args.account,
            "char_guid": w.char_guid,
            "map": w.map_id,
            "pos": w.pos,
            "bg_slot": w.bg_slot,
            "duel_request": w.duels.last_initiator,
            "events": w.events,
        }
        out = json.dumps(summary, indent=2)
        print("BOTCHECKS-SUMMARY " + json.dumps(summary), flush=True)
        if args.events_out:
            with open(args.events_out, "w", encoding="utf-8") as fh:
                fh.write(out)
        return 0

    if args.queue:
        w.queue_bg(args.queue)
        log("waiting up to 180s for the battleground popup...")
        got = w.pump(180, stop_on=(SMSG_BATTLEFIELD_STATUS_NEEDCONFIRMATION,))
        if not got:
            log("no popup within timeout (queue may not have filled yet)")
            return 1
        if args.accept:
            w.accept_bg()
            log("accepted, waiting for the worldport...")
            got = w.pump(60, stop_on=(SMSG_NEW_WORLD,))
            if not got:
                log("ERROR: no worldport after accept")
                return 1
            w.pump(5)   # let the destination map's initial packets arrive
            log("arrived on map %s" % w.map_id)

    log("holding session for %ds (Ctrl+C to stop)" % args.hold)
    w.pump(args.hold)
    log("done, map=%s" % w.map_id)

    if w.ws_log:
        log("--- battleground objective world states (%d changes) ---" % len(w.ws_log))
        for t, name, value in w.ws_log:
            log("  t=%6.1fs  %-24s = %d" % (t, name, value))
        print("OBJECTIVE-SUMMARY " + json.dumps({
            "map": w.map_id,
            "final": {WORLD_STATES[f]: v for f, v in w.world_states.items()},
            "changes": w.ws_log,
        }), flush=True)
    else:
        log("no battleground objective world states observed")
    return 0


def _graceful_logout():
    """#8 (wave27): opt-in (WOWCLI_LOGOUT=1) clean logout when the run ends, so the character does not linger
    in the world for the server's 60 s disconnect tolerance answering nothing (3 'possible cheater' lines per
    client exit). Off by default: drivers that touch the master after the client exits rely on it staying online."""
    global _PUMP_CLIENT
    w, _PUMP_CLIENT = _PUMP_CLIENT, None   # once only
    if w is None:
        return
    w.instance_progress.flush_history(w)
    if os.environ.get("WOWCLI_LOGOUT", "0") == "1":
        w.logout()


def run():
    """Run the game client and close its world session when requested."""
    try:
        return main()
    except KeyboardInterrupt:
        return 130
    except SystemExit as exc:
        return exc.code
    finally:
        _graceful_logout()
