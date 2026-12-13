"""Wild pet battle protocol and session state for client build 18414."""

import math
import struct
from typing import NamedTuple

from wowcli.gameplay.pets import battle_moves, battle_request, battle_view, capture, round_log
from wowcli.gameplay.pets.battle_moves import REPLACE_FRONT, TRAP_READY
from wowcli.session import emit_data

REQUEST_WILD = 0x06C5
SET_FRONT_PET = 0x1A07
BATTLE_INPUT = 0x17BA

FINALIZE_LOCATION = 0x082E
INITIAL_UPDATE = 0x0E1E
FIRST_ROUND = 0x0613
ROUND_RESULT = 0x0C1A
FINAL_ROUND = 0x1C2F
FINISHED = 0x04BB
REQUEST_FAILED = 0x022F
REPLIES = (FINALIZE_LOCATION, INITIAL_UPDATE, FIRST_ROUND, ROUND_RESULT, FINAL_ROUND, FINISHED, REQUEST_FAILED)

WILD_PET_FLAG = 0x40000000
MOVE_LEAVE = 0
MOVE_CAST = 1
MOVE_SWAP_OR_PASS = 2
MOVE_CATCH = 3
COMMANDS = {
    "pet-battle-start", "pet-battle-cast", "pet-battle-pass",
    "pet-battle-swap", "pet-battle-catch", "pet-battle-forfeit",
}


def wild_request(writer, guid, player_pos, target_pos):
    px, py, pz = player_pos
    tx, ty, tz = target_pos
    # Both teams start on terrain already occupied by a world unit.
    player_height = pz + 0.35
    target_height = tz + 0.35
    body = struct.pack(
        "<9f", px, player_height, py, tx, target_height, ty,
        (player_height + target_height) / 2, (py + ty) / 2, (px + tx) / 2,
    )
    parts = guid.to_bytes(8, "little")
    writer.bit(parts[0])
    writer.bit(0)  # Battle facing included
    for index in (6, 3, 5, 2, 7, 1, 4):
        writer.bit(parts[index])
    writer.bit(0)  # Supply a zero location result explicitly, even on a clear site.
    packed = bytes(parts[index] ^ 1 for index in (3, 6, 5, 2, 7, 1, 0, 4) if parts[index])
    return body + writer.flush() + packed + struct.pack("<fI", math.atan2(ty - py, tx - px), 0)


def battle_input(writer, move, round_number, ability=None, front=None):
    if move == MOVE_SWAP_OR_PASS and front not in (0, 1, 2):
        raise ValueError("a swap or pass needs a player pet slot")
    for bit in (ability is None, front is None, 1, 0, 1, 0, 0):
        writer.bit(bit)
    return (
        writer.flush()
        + struct.pack("<BI", move, round_number)
        + (struct.pack("<I", ability) if ability is not None else b"")
        + (struct.pack("<B", front) if front is not None else b"")
    )


def _expect_empty(reader, bits, description):
    if reader.read_bits(bits):
        raise ValueError("unsupported initial battle " + description)


def _initial_pet_header(reader):
    _expect_empty(reader, 21, "pet auras")
    guid = bytearray(8)
    guid[3] = reader.read_bit()
    _expect_empty(reader, 21, "pet states")
    guid[0] = reader.read_bit()
    flags = not reader.read_bit()
    guid[5] = reader.read_bit()
    guid[1] = reader.read_bit()
    ability_count = reader.read_bits(20)
    reader.read_bit()
    nickname_length = reader.read_bits(7)
    guid[2] = reader.read_bit()
    guid[4] = reader.read_bit()
    reader.read_bits(ability_count)
    guid[6] = reader.read_bit()
    guid[7] = reader.read_bit()
    return guid, flags, ability_count, nickname_length


def _read_guid_bytes(reader, guid, order):
    for index in order:
        guid[index] = reader.read_byte_seq(guid[index])


def _initial_pet(reader, header, team):
    guid, flags, ability_count, nickname_length = header
    local_index = reader.read_u8()
    abilities = []
    for _ in range(ability_count):
        ability_id = reader.read_u32()
        slot = reader.read_u8()
        index = reader.read_u8()
        cooldown = reader.read_u16()
        lockdown = reader.read_u16()
        abilities.append({"id": ability_id, "slot": slot, "index": index,
                          "cooldown": cooldown, "lockdown": lockdown})

    reader.read_u32()
    _read_guid_bytes(reader, guid, (4,))
    level = reader.read_u16()
    _read_guid_bytes(reader, guid, (7,))
    quality = reader.read_u16()
    _read_guid_bytes(reader, guid, (6,))
    power = reader.read_u32()
    _read_guid_bytes(reader, guid, (0,))
    max_health = reader.read_u32()
    _read_guid_bytes(reader, guid, (5, 2))
    speed = reader.read_u32()
    health = reader.read_u32()
    _read_guid_bytes(reader, guid, (3,))
    reader.read_u32()
    _read_guid_bytes(reader, guid, (1,))
    reader.read_u32()
    xp = reader.read_u16()
    if flags:
        reader.read_u16()
    reader.read_string(nickname_length)
    return {
        "team": team, "index": team * 3 + local_index,
        "pet_id": int.from_bytes(guid, "little"), "species": reader.read_u32(),
        "level": level, "quality": quality, "health": health, "max_health": max_health,
        "power": power, "speed": speed, "xp": xp, "abilities": abilities,
    }


class Opening(NamedTuple):
    pets: list
    fronts: list
    round_number: int
    wild_guid: int | None
    trap_ability: int | None
    forfeit_penalty: int | None


def decode_initial(reader):
    for _ in range(3):
        _expect_empty(reader, 21, "environment auras")
        _expect_empty(reader, 21, "environment states")
    headers = []
    for _ in range(2):
        trap = not reader.read_bit()
        pet_count = reader.read_bits(2)
        owner = bytearray(8)
        owner[2] = reader.read_bit()
        pet_headers = [_initial_pet_header(reader) for _ in range(pet_count)]
        front = not reader.read_bit()
        round_time = not reader.read_bit()
        for index in (5, 3, 4, 6, 7, 0, 1):
            owner[index] = reader.read_bit()
        headers.append((trap, owner, pet_headers, front, round_time))

    penalty = not reader.read_bit()
    reader.read_bit()  # Can award XP
    pvp = reader.read_bit()
    display = not reader.read_bit()
    creature = not reader.read_bit()
    waiting = not reader.read_bit()
    has_wild_guid = not reader.read_bit()
    wild_guid = bytearray(8)
    for index in (2, 4, 5, 1, 3, 6, 7, 0):
        wild_guid[index] = reader.read_bit()
    pvp_time = not reader.read_bit()
    reader.read_bit()
    if pvp:
        raise ValueError("expected a wild pet battle")

    pets, fronts = [], []
    trap_ability = None
    for team, (trap, owner, pet_headers, front, round_time) in enumerate(headers):
        pets.extend(_initial_pet(reader, header, team) for header in pet_headers)
        if trap:
            reader.read_u32()
        ability = reader.read_u32()
        if team == 0:
            trap_ability = ability or None
        _read_guid_bytes(reader, owner, (5, 7, 6, 1, 4, 0))
        fronts.append(team * 3 + reader.read_u8() if front else None)
        reader.read_u8()
        if round_time:
            reader.read_u16()
        _read_guid_bytes(reader, owner, (3, 2))

    forfeit_penalty = reader.read_u8() if penalty else None
    reader.read_u8()
    _read_guid_bytes(reader, wild_guid, (5, 4, 3, 2, 7, 0, 1, 6))
    if display:
        reader.read_u32()
    if pvp_time:
        reader.read_u16()
    round_number = reader.read_u32()
    if waiting:
        reader.read_u16()
    if creature:
        reader.read_u32()
    if reader.pos != len(reader.data):
        raise ValueError("unexpected bytes at end of initial battle data")
    guid = int.from_bytes(wild_guid, "little") if has_wild_guid else None
    return Opening(pets, fronts, round_number, guid, trap_ability, forfeit_penalty)


# Optional stats carried by each round effect target.
TARGET_FIELD_COUNTS = {0: 1, 1: 2, 2: 3, 5: 1, 6: 1, 7: 4}


def _round_target_header(reader):
    kind = reader.read_bits(3)
    fields = [not reader.read_bit() for _ in range(TARGET_FIELD_COUNTS.get(kind, 0))]
    has_target = not reader.read_bit()
    if kind == 3:  # Health update
        fields.append(not reader.read_bit())
    elif kind == 1:
        fields.reverse()  # Masks are value, state ID. The payload sends ID first.
    elif kind == 7:
        fields[2], fields[3] = fields[3], fields[2]  # Current turn before ability ID.
    return kind, has_target, fields


def decode_round(reader, *, trace=None):
    trap, flags = reader.read_u8(), reader.read_u8()
    reader.read_u16()  # Player timer
    reader.read_u32()  # Opponent trap status, input flags, and timer
    round_number = reader.read_u32()
    effects = []
    for _ in range(reader.read_bits(22)):
        ability_effect, effect_type = not reader.read_bit(), not reader.read_bit()
        target_count = reader.read_bits(25)
        auxiliary = not reader.read_bit()
        targets = [_round_target_header(reader) for _ in range(target_count)]
        source, turn, depth, effect_flags = (not reader.read_bit() for _ in range(4))
        effects.append((ability_effect, effect_type, auxiliary, targets,
                        source, turn, depth, effect_flags))
    has_result = not reader.read_bit()
    reader.read_bits(3)
    cooldown_targets = [not reader.read_bit() for _ in range(reader.read_bits(20))]
    cooldowns = []
    for has_target in cooldown_targets:
        cooldown, lockdown = reader.read_u16(), reader.read_u16()
        ability, slot = reader.read_u32(), reader.read_u8()
        index = reader.read_u8() if has_target else None
        cooldowns.append((index, ability, cooldown, lockdown))

    health, swaps = {}, []
    for ability_effect, effect_type, auxiliary, targets, source, turn, depth, effect_flags in effects:
        tags = reader.read_u16() if effect_flags else 0
        if auxiliary:
            reader.read_u16()
        effect_id = reader.read_u32() if ability_effect else None
        details = []
        for kind, has_target, fields in targets:
            index = reader.read_u8() if has_target else None
            # Ability-change, trigger, and emote updates write reserved values.
            reserved = {2: 3, 5: 1, 6: 1}.get(kind, 0)
            values = [reader.read_u32() for _ in range(reserved)] if reserved else [
                reader.read_u32() if present else 0 for present in fields
            ]
            details.append((kind, index, values))
            if index is not None and kind == 3:
                health[index] = values[0]
            if index is not None and kind == 1 and values == [1, 1]:
                health[index] = 0
        effect = reader.read_u8() if effect_type else 0
        if turn:
            reader.read_u16()
        source_index = reader.read_u8() if source else None
        if trace is not None:
            trace.append((effect, source_index, effect_id, tags, details))
        if effect == 4 and source_index is not None:
            swaps.append(source_index)
        if depth:
            reader.read_u8()
    if has_result:
        reader.read_u8()
    if reader.pos != len(reader.data):
        raise ValueError("unexpected bytes at end of battle round")
    return round_number, trap, flags, health, swaps, cooldowns


def decode_final(reader):
    winner, pet_bits = battle_view.final_header(reader)
    return winner, sum(1 for bits in pet_bits if bits & 0x04)


class WildBattle:
    def __init__(self):
        self.packets = {}
        self.log = round_log.BattleLog()
        self.journal_additions = {}
        self.pets = {}
        self.fronts = []
        self.round = 0
        self.trap = 0
        self.trap_ability = self.forfeit_penalty = None
        self.flags = 0
        self.active = False
        self.winner = None
        self.captured = 0
        self.wild_guid = None
        self.location = None
        self.result = None
        self.error = None

    def observe_journal(self, notice):
        # PetBattle::EndBattle announces the new pet before the final round.
        if self.active and notice["kind"] == "updated" and notice["notification"]:
            self.journal_additions[notice["pet_id"]] = notice

    def receive(self, world, reader, op, body):
        if op in (FINALIZE_LOCATION, INITIAL_UPDATE, FIRST_ROUND, REQUEST_FAILED):
            self.packets[op] = body
            return
        if not self.active:
            return
        # Apply replies in arrival order, including automatic turns and late settlements.
        try:
            self._update(world, reader(body), op)
        except (ValueError, IndexError, struct.error) as exc:
            self.error = "invalid pet battle update: " + str(exc)
            if op == FINAL_ROUND:
                self.active = False
                self.result = {"status": "invalid", "error": self.error}

    def _update(self, world, reader, op):
        if op == ROUND_RESULT:
            trace = []
            last, self.trap, self.flags, health, swaps, cooldowns = decode_round(reader, trace=trace)
            if any(slot not in self.pets for slot in (*health, *swaps)):
                raise ValueError("unknown pet in round result")
            self.log.record(world, self, last, trace)
            self.round = last + 1
            for index, value in health.items():
                self.pets[index]["health"] = value
            for index in swaps:
                self.fronts[self.pets[index]["team"]] = index
            for index, ability, cooldown, lockdown in cooldowns:
                if index in self.pets:
                    for option in self.pets[index]["abilities"]:
                        if option["id"] == ability:
                            option.update(cooldown=cooldown, lockdown=lockdown)
            self._emit_state(world)
        elif op == FINAL_ROUND:
            self.result = battle_view.settlement(self, reader)
            self.result["location"] = self.location
            if self.result["captured"]:
                self.result["capture"] = capture.receipt(self.result["pets"], self.journal_additions)
            self.error = None
            self.active = False
            self.winner, self.captured = self.result["winner"], self.result["captured"]
            emit_data(world, "pet_battle_result", self.result)
            world.emit("pet_battle_finished", winner=self.winner, captured=self.captured)
        elif op == FINISHED:
            self.error = None
            self.active = False
            self.result = {"status": "interrupted", "wild_guid": str(self.wild_guid) if self.wild_guid else None}
            emit_data(world, "pet_battle_result", self.result)

    def _wait(self, world, *opcodes):
        for _ in range(15):
            for opcode in opcodes:
                if opcode in self.packets:
                    return opcode, self.packets.pop(opcode)
            world.pump(0.35)
        for opcode in opcodes:
            if opcode in self.packets:
                return opcode, self.packets.pop(opcode)
        raise ValueError("pet battle reply not received")

    def _emit_state(self, world):
        own = self.pets[self.fronts[0]]
        wild = self.pets[self.fronts[1]]
        world.emit("pet_battle_state", round=self.round, player_pet=own["index"] + 1,
                   player_hp=own["health"], player_max_hp=own["max_health"],
                   wild_hp=wild["health"], wild_max_hp=wild["max_health"],
                   wild_species=wild["species"], wild_quality=wild["quality"],
                   trap_ready=int(self.trap == TRAP_READY), input_flags=self.flags)

    def start(self, world, reader, writer, target, position):
        if self.active:
            raise ValueError("a wild pet battle is already in progress")
        self.packets.clear()
        world.send_packet(REQUEST_WILD, wild_request(writer(), target, world.pos, position))
        opcode, body = self._wait(world, INITIAL_UPDATE, REQUEST_FAILED)
        if opcode == REQUEST_FAILED:
            response = reader(body)
            response.read_bit()
            battle_request.reject(world, target, response.read_u8())
        opening = decode_initial(reader(body))
        pets, self.fronts = opening.pets, opening.fronts
        self.round, self.wild_guid = opening.round_number, opening.wild_guid
        self.trap_ability, self.forfeit_penalty = opening.trap_ability, opening.forfeit_penalty
        self.log.rounds.clear()
        self.journal_additions.clear()
        self.result, self.error, self.winner, self.captured = None, None, None, 0
        self.pets = {pet["index"]: pet for pet in pets}
        if any(index not in self.pets for index in self.fronts):
            raise ValueError("initial battle data did not identify both front pets")

        world.send_packet(SET_FRONT_PET, struct.pack("<B", self.fronts[0]))
        _, body = self._wait(world, FIRST_ROUND)
        _, self.trap, self.flags, _, _, _, initial = struct.unpack_from("<HBBHBBI", body)
        self.round = initial + 1
        self.location = battle_request.location(self.packets.pop(FINALIZE_LOCATION, None), world.map_id)
        self.active = True
        status = "confirmed" if self.wild_guid == target else "different" if self.wild_guid else "unconfirmed"
        emit_data(world, "pet_battle_target", {"requested_guid": str(target), "status": status,
                                               "location": self.location,
                                               "wild_guid": str(self.wild_guid) if self.wild_guid else None})
        for pet in pets:
            world.emit("pet_battle_entry", side="player" if pet["team"] == 0 else "wild",
                       slot=pet["index"] + 1, species=pet["species"], level=pet["level"],
                       quality=pet["quality"], quality_name=capture.quality_name(pet["quality"]),
                       health=pet["health"], max_health=pet["max_health"],
                       abilities=",".join(str(ability["id"]) for ability in pet["abilities"]))
        self._emit_state(world)

    def move(self, world, reader, writer, verb, args):
        if not self.active:
            raise ValueError("no active wild pet battle")
        if self.error and verb != "pet-battle-forfeit":
            raise ValueError(self.error)
        moves = {
            "pet-battle-cast": MOVE_CAST, "pet-battle-swap": MOVE_SWAP_OR_PASS,
            "pet-battle-pass": MOVE_SWAP_OR_PASS, "pet-battle-catch": MOVE_CATCH,
            "pet-battle-forfeit": MOVE_LEAVE,
        }
        ability, front = battle_moves.select(self, world, verb, args)
        if front is not None and self.flags & REPLACE_FRONT:
            world.send_packet(SET_FRONT_PET, struct.pack("<B", front))
        else:
            world.send_packet(BATTLE_INPUT, battle_input(writer(), moves[verb], self.round, ability, front))
        previous_round, previous_error = self.round, self.error
        for _ in range(15):
            world.pump(0.35)
            if self.error and self.error != previous_error:
                raise ValueError(self.error)
            if not self.active or self.round != previous_round:
                return
        raise ValueError("pet battle reply not received")
