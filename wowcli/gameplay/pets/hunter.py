"""Hunter pet ownership, summoning and stable interaction for build 18414."""

import math
import struct

from wowcli.gameplay import control_bar
from wowcli.gameplay.pets import actions
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


COMMANDS = {"combat-pet", "hunter-pets", "hunter-spec", "hunter-tame", "hunter-call", "hunter-dismiss", "stable-list", "stable-move"}
LIST_PETS, STABLE_LIST, SET_SLOT, STABLE_RESULT = 0x02CA, 0x1613, 0x10A7, 0x14BE
TAME_FAILURE, STABLE_MASTER = 0x040E, 0x00400000
SPEC_CHANGED = 0x060F
REPLIES = {STABLE_LIST, STABLE_RESULT, TAME_FAILURE, SPEC_CHANGED}
TAME, DISMISS = 1515, 2641
CALL = (883, 83242, 83243, 83244, 83245)
LEARN_SPEC = 0x1463
# Client selection index, then the specialization ID returned by the realm.
SPECS = {"ferocity": (0, 74), "tenacity": (1, 81), "cunning": (2, 79)}
SPEC_NAMES = {spec: name for name, (_, spec) in SPECS.items()}
STABLE_SLOTS = 50
STABLE_ACCEPTED = {8, 9}
STABLE_ERRORS = {1: "insufficient_money", 3: "locked_slot", 11: "exotic_pet", 12: "stable_error"}
TAME_ERRORS = (
    "unknown", "invalid_creature", "too_many_pets", "already_owned", "not_tameable", "another_pet_active",
    "cannot_tame", "no_pet", "internal_error", "target_level_too_high", "dead", "not_dead", "exotic_pet",
    "invalid_slot",
)


def slot_label(slot):
    return f"active:{slot + 1}" if slot < len(CALL) else f"stable:{slot - len(CALL) + 1}"


def parse_slot(text):
    kind, separator, number = text.partition(":")
    if not separator or not number.isdecimal():
        raise ValueError("use active:1 through active:5 or stable:1 through stable:50")
    slot = int(number)
    if kind == "active" and 1 <= slot <= len(CALL):
        return slot - 1
    if kind == "stable" and 1 <= slot <= STABLE_SLOTS:
        return len(CALL) + slot - 1
    raise ValueError("use active:1 through active:5 or stable:1 through stable:50")


def decode_list(reader):
    npc = PacketGuid()
    npc.masks(reader, (3, 0, 4, 7, 2, 1, 6, 5))
    count = reader.read_bits(19)
    if count > len(CALL) + STABLE_SLOTS:
        raise ValueError("invalid stable pet count")
    lengths = [reader.read_bits(8) for _ in range(count)]
    pets = []
    for length in lengths:
        entry, level = reader.read_u32(), reader.read_u32()
        reader.read_u8()  # Group marker also represented by the slot.
        display = reader.read_u32()
        name = reader.read_string(length).decode("utf-8", errors="replace")
        pet_id, slot = reader.read_u32(), reader.read_u32()
        if slot >= len(CALL) + STABLE_SLOTS:
            raise ValueError("invalid stable pet slot")
        pets.append({"pet_id": pet_id, "entry": entry, "name": name, "level": level,
                     "display": display, "slot": slot_label(slot), "server_slot": slot})
    npc.seqs(reader, (3, 5, 7, 2, 0, 4, 1, 6))
    if reader.remaining():
        raise ValueError("unexpected bytes at end of stable list")
    return npc.value(), pets


def _own_guid(world, summon_field):
    player = world.play.me()
    return player.u64(summon_field) if player else 0


def _guest_slot(pets, slot):
    return next((pet for pet in pets if pet["server_slot"] == slot), None)


def _pet_number(pets, number):
    return next((pet for pet in pets if pet["pet_id"] == number), None)


class HunterPets:
    def __init__(self):
        self.pets = None
        self.names = {}
        self.list_reply = None
        self.stable_result = None
        self.tame_failure = None
        self.spec_reply = None

    def receive(self, opcode, reader):
        if opcode == STABLE_LIST:
            self.list_reply = decode_list(reader)
            self.pets = self.list_reply[1]
        elif opcode == SPEC_CHANGED:
            if reader.remaining() != 2:
                raise ValueError("invalid pet specialization reply")
            self.spec_reply = reader.read_u16()
        elif opcode == STABLE_RESULT:
            self.stable_result = reader.read_u8()
        else:
            self.tame_failure = reader.read_u8()

    def active(self, world, fields):
        summon_field, pet_number, level_field, _ = fields
        guid = _own_guid(world, summon_field)
        if not guid:
            return {"status": "none"}
        pet = world.play.objs.get(guid)
        if pet is None:
            return {"status": "unconfirmed", "guid": str(guid)}
        number = pet.u32(pet_number)
        registered = _pet_number(self.pets or (), number)
        bar = world.play.control_bar
        if bar and bar.owner != guid:
            bar = None
        spec = bar.specialization_id if bar else None
        buttons = [{"slot": i, "action": action, "type": kind}
                   for i, (action, kind) in enumerate(bar.buttons, 1) if action] if bar else []
        return {"status": "active", "guid": str(guid), "entry": pet.entry, "pet_id": number or None,
                "name": self.names.get(number, registered["name"] if registered else None),
                "slot": registered["slot"] if registered else None,
                "level": pet.u32(level_field), "health": pet.health, "max_health": pet.max_health,
                "specialization_id": spec, "specialization": SPEC_NAMES.get(spec),
                "alive": pet.alive(), "buttons": buttons, "control": actions.control_state(bar)}

    @staticmethod
    def _unlocked(world):
        return [slot_label(i) for i, spell in enumerate(CALL) if spell in world.play.known_spells]

    def roster(self, world, fields):
        pets = [dict(row, name=self.names.get(row["pet_id"], row["name"])) for row in self.pets or ()]
        return {"status": "ok" if self.pets is not None else "unconfirmed",
                "pets": sorted(pets, key=lambda row: row["server_slot"]),
                "unlocked_active_slots": self._unlocked(world), "active": self.active(world, fields)}

    def _open_stable(self, world, pack, guid):
        self.list_reply = None
        world.send_packet(LIST_PETS, pack(guid, (0, 5, 1, 3, 6, 7, 2, 4), (0, 5, 7, 1, 2, 3, 4, 6)))
        return world.play._wait(lambda: self.list_reply is not None and self.list_reply[0] == guid, 6.0)

    def _stable(self, world, pack, fields, verb, args):
        entry = int(args[0])
        if not 0 < entry <= 0xFFFFFFFF:
            raise ValueError("stable master entry must be a positive ID")
        if verb == "stable-move":
            number = int(args[1])
            if not 0 < number <= 0xFFFFFFFF:
                raise ValueError("pet ID must be a positive 32-bit integer")
            destination = parse_slot(args[2])
            if destination < len(CALL) and CALL[destination] not in world.play.known_spells:
                raise ValueError("the requested active slot is locked")

        npc = world.play.goto_object(verb, args, entry, ("unit",), 3.5, 90, 15,
                                     pred=lambda obj: bool(obj.u32(fields[3]) & STABLE_MASTER))
        if not self._open_stable(world, pack, npc.guid):
            return {"status": "unconfirmed", "npc_entry": entry}
        if verb == "stable-list":
            return dict(self.roster(world, fields), npc_entry=entry)

        pet = _pet_number(self.pets, number)
        if pet is None:
            raise ValueError("pet ID is absent from the stable list")
        source = pet["server_slot"]
        result = {"npc_entry": entry, "pet_id": number, "from_slot": pet["slot"], "to_slot": slot_label(destination)}
        if source == destination:
            return dict(result, status="unchanged")

        previous = _guest_slot(self.pets, destination)
        self.stable_result = None
        npc_bytes = pack(npc.guid, (5, 7, 3, 2, 6, 1, 0, 4), (0, 3, 2, 6, 5, 7, 4, 1))
        world.send_packet(SET_SLOT, struct.pack("<IB", number, destination) + npc_bytes)
        world.play._wait(lambda: self.stable_result is not None, 6.0)
        code = self.stable_result
        result["result_code"] = code
        if code is not None and code not in STABLE_ACCEPTED:
            return dict(result, status="rejected", reason=STABLE_ERRORS.get(code, "unknown"))
        if not self._open_stable(world, pack, npc.guid):
            return dict(result, status="unconfirmed")

        updated = _pet_number(self.pets, number)
        other = _guest_slot(self.pets, source)
        expected_other = previous["pet_id"] if previous else None
        observed_other = other["pet_id"] if other else None
        moved = updated and updated["server_slot"] == destination and expected_other == observed_other
        status = "swapped" if moved and previous else "moved" if moved else "unconfirmed"
        return dict(result, status=status, swapped_pet_id=expected_other, roster=self.roster(world, fields))

    def cast_pet(self, world, spell, target, observe, timeout):
        cooldown = world.play.combat.blocking_cooldown(world.char_guid, spell_id=spell)
        if cooldown is not None:
            return {"status": "cooldown", "spell_id": spell, "cooldown": cooldown}

        self.tame_failure = None
        with world.casts.expect(spell=spell) as sequence:
            world.cast(spell, target, sequence=sequence)

            def finished():
                cast = world.casts.result
                return observe() or (cast and cast["status"] == "rejected") or (
                    spell == TAME and self.tame_failure is not None
                )

            world.play._wait(finished, timeout)
            cast = world.casts.result
        result = {"spell_id": spell, "cast": cast}
        if observe():
            return dict(result, status="confirmed")
        if spell == TAME and self.tame_failure is not None:
            reason = self.tame_failure
            return dict(result, status="rejected", reason_code=reason,
                        reason=TAME_ERRORS[reason] if reason < len(TAME_ERRORS) else "unknown")
        return dict(result, status="rejected" if cast and cast["status"] == "rejected" else "unconfirmed")

    def _tame(self, world, fields, args):
        if TAME not in world.play.known_spells:
            raise ValueError("Tame Beast is not learned")
        if _own_guid(world, fields[0]):
            raise ValueError("dismiss the current pet before taming another")
        entry = int(args[0])
        if not 0 < entry <= 0xFFFFFFFF:
            raise ValueError("creature entry must be a positive ID")
        target = world.play.goto_object("hunter-tame", args, entry, ("unit",), 15, 90, 15,
                                        pred=lambda obj: obj.alive())
        world.play.face(target.position())

        def tamed():
            pet = self.active(world, fields)
            return (pet["status"] == "active" and pet["entry"] == entry
                    and pet["guid"] != str(target.guid) and pet["pet_id"])

        result = self.cast_pet(world, TAME, target.guid, tamed, 25)
        return dict(result, status="tamed" if result["status"] == "confirmed" else result["status"],
                    target_guid=str(target.guid), target_entry=entry, pet=self.active(world, fields))

    def _call(self, world, fields, args):
        number = int(args[0])
        if not 1 <= number <= len(CALL):
            raise ValueError("hunter-call needs an active slot numbered 1 through 5")
        spell = CALL[number - 1]
        if spell not in world.play.known_spells:
            raise ValueError("the requested active slot is locked")
        if self.pets is None:
            raise ValueError("pet roster is unavailable. Use stable-list NPC_ENTRY.")
        pet = _guest_slot(self.pets, number - 1)
        if pet is None:
            return {"status": "empty_slot", "slot": slot_label(number - 1)}

        def called():
            return self.active(world, fields).get("pet_id") == pet["pet_id"]

        if called():
            return {"status": "already_active", "pet": self.active(world, fields)}
        if _own_guid(world, fields[0]):
            raise ValueError("dismiss the current pet before calling another")
        result = self.cast_pet(world, spell, None, called, 10)
        return dict(result, status="summoned" if result["status"] == "confirmed" else result["status"],
                    pet=self.active(world, fields))

    def _specialization(self, world, pack, fields, args):
        if world.char_class != 3:
            raise ValueError("this command requires a hunter")
        if len(args) > 1 or (args and args[0].lower() not in SPECS):
            raise ValueError("usage: hunter-spec [ferocity|tenacity|cunning]")
        pet = self.active(world, fields)
        desired = args[0].lower() if args else None
        result = {"pet": pet, "choices": list(SPECS), "requested": desired}
        if pet["status"] == "none":
            return dict(result, status="no_pet")
        if pet.get("specialization_id") is None or not pet.get("pet_id"):
            return dict(result, status="unconfirmed")
        if not desired:
            return dict(result, status="ok")
        if pet["specialization"] == desired:
            return dict(result, status="unchanged")
        if world.play.is_dead() or not pet["alive"]:
            raise ValueError("the hunter and pet must be alive")
        if world.play.in_combat():
            return dict(result, status="in_combat")

        owner = int(pet["guid"])
        index, spec_id = SPECS[desired]
        before = world.play.control_bar
        guid = pack(owner, (5, 7, 3, 0, 6, 4, 1, 2), (7, 5, 4, 3, 0, 2, 6, 1))
        self.spec_reply = None
        world.send_packet(LEARN_SPEC, struct.pack("<I", index) + guid)

        def confirmed():
            # The specialization notification has no GUID. Check the pet's
            # refreshed action bar, which identifies both owner and spec.
            bar = world.play.control_bar
            return (bar is not None and bar is not before and bar.owner == owner
                    and bar.specialization_id == spec_id and _own_guid(world, fields[0]) == owner)

        # LearnSpell can send a new bar for each skill. SetSpecialization sends
        # the final bar followed by the specialization ID.
        world.play._wait(lambda: self.spec_reply == spec_id and confirmed(), 5.0)
        changed = confirmed()
        changes = None
        if changed and self.spec_reply == spec_id:
            changes = actions.spell_changes(world, before, world.play.control_bar)
        return dict(result, status="changed" if changed else "unconfirmed", spell_changes=changes,
                    previous=pet["specialization"], pet=self.active(world, fields))

    def _dismiss(self, world, fields):
        def dismissed():
            return not _own_guid(world, fields[0])

        if dismissed():
            return {"status": "already_dismissed"}
        if DISMISS not in world.play.known_spells:
            raise ValueError("Dismiss Pet is not learned")
        result = self.cast_pet(world, DISMISS, None, dismissed, 10)
        return dict(result, status="dismissed" if result["status"] == "confirmed" else result["status"],
                    pet=self.active(world, fields))

    def execute(self, world, pack, fields, verb, args, unit_start, target_field):
        if verb == "combat-pet":
            if args and args != ["refresh"]:
                raise ValueError("usage: combat-pet [refresh]")
            if args:
                status, pet, bar = actions.refresh(world, fields)
                result = dict(pet, refresh_status=status, control=actions.control_state(bar))
            else:
                result = dict(self.active(world, fields), refresh_status="not_requested")
            # Refresh can pump a dismissal or replacement. Inspect only the returned summon.
            unit = world.play.objs.get(int(result["guid"])) if result["status"] == "active" else None
            result["vitals"] = control_bar.unit_vitals(unit, unit_start)
            position = unit.position() if unit else None
            target = unit.u64(target_field) if unit else 0
            result.update(target_guid=str(target) if target else None, position=position,
                          distance=round(math.dist(position, world.pos), 3) if position and world.pos else None)
            emit_data(world, "combat_pet", result)
            return
        if verb == "hunter-spec":
            emit_data(world, "hunter_spec", self._specialization(world, pack, fields, args))
            return
        usage = {"hunter-tame": "CREATURE_ENTRY", "hunter-call": "SLOT", "stable-list": "NPC_ENTRY",
                 "stable-move": "NPC_ENTRY PET_ID active:N|stable:N"}.get(verb, "")
        if len(args) != len(usage.split()):
            raise ValueError(f"usage: {verb} {usage}".rstrip())
        if world.char_class != 3:
            raise ValueError("this command requires a hunter")
        if verb == "hunter-pets":
            emit_data(world, "hunter_pets", self.roster(world, fields))
            return
        if world.play.is_dead():
            raise ValueError("the hunter must be alive")
        if verb in {"stable-list", "stable-move"}:
            result = self._stable(world, pack, fields, verb, args)
            event = "hunter_stable"
        elif verb == "hunter-tame":
            result, event = self._tame(world, fields, args), "hunter_pet_result"
        elif verb == "hunter-call":
            result, event = self._call(world, fields, args), "hunter_pet_result"
        else:
            result, event = self._dismiss(world, fields), "hunter_pet_result"
        emit_data(world, event, dict(result, command=verb))
