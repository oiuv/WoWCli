"""Care and permanent ownership changes for the active 18414 hunter pet."""

import shlex
import struct

from wowcli.session import emit_data


USAGE = {"hunter-rename": "NAME", "hunter-mend": "", "hunter-revive": "", "hunter-abandon": "PET_ID confirm=1"}
COMMANDS = USAGE.keys()
NAME_QUERY, NAME_REPLY, RENAME, NAME_INVALID, ABANDON = 0x1C62, 0x0ABE, 0x0A32, 0x028E, 0x07D0
MEND, REVIVE = 136, 982
REPLIES = {NAME_REPLY, NAME_INVALID}
CAN_RENAME, CAN_ABANDON = 0x01, 0x02
NAME_ERRORS = {
    1: "invalid_name", 2: "empty_name", 3: "name_too_short", 4: "name_too_long",
    6: "invalid_characters_or_mixed_languages", 7: "profane_name", 8: "reserved_name",
    11: "repeated_characters", 12: "invalid_space", 13: "consecutive_spaces", 16: "declension_mismatch",
}

# N is the permanent pet number and G is the summoned object's GUID.
QUERY_MASKS = ("n0", "n5", "g1", "g7", "n7", "g6", "g4", "g5", "g0", "n3", "n6", "n2", "g3", "g2", "n1", "n4")
QUERY_BYTES = ("n2", "n1", "n0", "n7", "g5", "g0", "n6", "g4", "n5", "g2", "g6", "n3", "g3", "n4", "g1", "g7")


def name_query_packet(writer, guid, pet_id):
    parts = {"n": pet_id.to_bytes(8, "little"), "g": guid.to_bytes(8, "little")}
    bits = writer()
    for key, index in QUERY_MASKS:
        bits.bit(bool(parts[key][int(index)]))
    packet = bytearray(bits.flush())
    for key, index in QUERY_BYTES:
        value = parts[key][int(index)]
        if value:
            packet.append(value ^ 1)
    return bytes(packet)


def rename_packet(writer, pet_id, name):
    encoded = name.encode("utf-8")
    bits = writer()
    bits.bit(False)  # A name is present.
    bits.bit(False)  # No locale-specific declined names.
    bits.bits(len(encoded), 8)
    return struct.pack("<I", pet_id) + bits.flush() + encoded


def decode_name_reply(reader):
    name = None
    if reader.read_bit():
        declined_lengths = [reader.read_bits(7) for _ in range(5)]
        reader.read_bit()
        size = reader.read_bits(8)
        reader.skip(sum(declined_lengths))
        name = reader.read_string(size).decode("utf-8", errors="replace")
        reader.read_u32()  # Name timestamp.
    number = reader.read_u64()
    if reader.remaining():
        raise ValueError("unexpected bytes at end of pet name reply")
    return number, name


def decode_name_error(reader):
    size = 0 if reader.read_bit() else reader.read_bits(8)
    if reader.read_bit():
        reader.skip(sum(reader.read_bits(7) for _ in range(5)))
    name = reader.read_string(size).decode("utf-8", errors="replace")
    reader.read_u8()  # Reserved.
    reason = reader.read_u32()
    if reader.remaining():
        raise ValueError("unexpected bytes at end of pet name error")
    return name, reason


class HunterPetCare:
    def __init__(self):
        self.name_reply = None
        self.name_error = None

    def receive(self, opcode, reader):
        if opcode == NAME_REPLY:
            self.name_reply = decode_name_reply(reader)
        else:
            self.name_error = decode_name_error(reader)

    def _rename(self, world, writer, fields, pet, flags, value):
        if not value or not value.isprintable() or len(value.encode("utf-8")) > 255:
            raise ValueError("use a non-empty printable name within 255 UTF-8 bytes")
        number = pet["pet_id"]
        result = {"pet_id": number, "requested_name": value}
        if pet["name"] == value:
            return dict(result, status="unchanged", pet=pet)
        if not flags & CAN_RENAME:
            return dict(result, status="rename_unavailable", pet=pet)

        self.name_reply = self.name_error = None
        world.send_packet(RENAME, rename_packet(writer, number, value))
        world.send_packet(NAME_QUERY, name_query_packet(writer, int(pet["guid"]), number))
        def rejected():
            return self.name_error is not None and self.name_error[0] == value

        def replied():
            reply = self.name_reply
            return reply is not None and reply[0] == number and (reply[1] == value or rejected())

        world.play._wait(replied, 6.0)
        if rejected():
            code = self.name_error[1]
            return dict(result, status="rejected", reason_code=code, reason=NAME_ERRORS.get(code, "unknown"))
        if self.name_reply is not None and self.name_reply[0] == number and self.name_reply[1] is not None:
            actual = self.name_reply[1]
            world.hunter_pets.names[number] = actual
            if actual == value:
                return dict(result, status="renamed", pet=world.hunter_pets.active(world, fields))
        return dict(result, status="unconfirmed", pet=world.hunter_pets.active(world, fields))

    def _abandon(self, world, pack, fields, pet, flags, requested, confirmation):
        number = pet["pet_id"]
        if confirmation != "confirm=1" or int(requested) != number:
            raise ValueError("provide the active pet ID and confirm=1 to permanently abandon it")
        if not flags & CAN_ABANDON:
            return {"status": "abandon_unavailable", "pet": pet}
        hunter = world.hunter_pets
        previous = hunter.pets
        guid = int(pet["guid"])
        world.send_packet(ABANDON, pack(guid, (7, 3, 4, 2, 5, 6, 1, 0), (0, 2, 5, 6, 7, 1, 4, 3)))

        def removed():
            active = hunter.active(world, fields)
            return (hunter.pets is not previous and all(row["pet_id"] != number for row in hunter.pets)
                    and active.get("guid") != pet["guid"])

        confirmed = world.play._wait(removed, 7.0)
        if confirmed:
            hunter.names.pop(number, None)
        return {"status": "abandoned" if confirmed else "unconfirmed", "pet_id": number,
                "pet": hunter.active(world, fields)}

    def _restore(self, world, fields, pet, spell):
        mend = spell == MEND
        if mend and not pet["alive"]:
            return {"status": "pet_dead", "pet": pet}
        if mend and pet["max_health"] > 0 and pet["health"] >= pet["max_health"]:
            return {"status": "already_healthy", "pet": pet}
        if not mend and pet["alive"]:
            return {"status": "already_alive", "pet": pet}
        if spell not in world.play.known_spells:
            raise ValueError("the requested pet spell is not learned")

        def restored():
            current = world.hunter_pets.active(world, fields)
            cast = world.casts.result
            if not cast or cast["status"] != "executed" or (mend and pet["guid"] not in cast["hits"]):
                return False
            return current.get("pet_id") == pet["pet_id"] and current["alive"] and current["health"] > pet["health"]

        result = world.hunter_pets.cast_pet(world, spell, None, restored, 15)
        after = world.hunter_pets.active(world, fields)
        outcome = "healing" if mend else "revived"
        return dict(result, status=outcome if result["status"] == "confirmed" else result["status"], pet=after,
                    health_before=pet["health"])

    def execute(self, world, pack, writer, fields, flags_field, verb, line):
        args = shlex.split(line)[1:]
        usage = USAGE[verb]
        if len(args) != len(usage.split()):
            raise ValueError(f"usage: {verb} {usage}".rstrip())
        if world.char_class != 3:
            raise ValueError("this command requires a hunter")
        if world.play.is_dead():
            raise ValueError("the hunter must be alive")

        pet = world.hunter_pets.active(world, fields)
        if pet["status"] != "active" or pet["pet_id"] is None:
            raise ValueError("the hunter needs an observed active pet")
        if verb in {"hunter-mend", "hunter-revive"}:
            result = self._restore(world, fields, pet, MEND if verb == "hunter-mend" else REVIVE)
        else:
            unit = world.play.objs[int(pet["guid"])]
            flags = unit.u32(flags_field) >> 16
            if verb == "hunter-rename":
                result = self._rename(world, writer, fields, pet, flags, args[0])
            else:
                result = self._abandon(world, pack, fields, pet, flags, *args)
        emit_data(world, "hunter_pet_result", dict(result, command=verb))
