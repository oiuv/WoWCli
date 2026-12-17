"""Remote party member observations on the 18414 realm."""

from wowcli.packet import PacketGuid


UPDATE = 0x0A9A
# GROUP_UPDATE_PLAYER plus status and current power, added by the writer.
FULL_PLAYER = 0x01001FDF
STATUS_BITS = {"online": 1, "pvp": 2, "dead": 4, "ghost": 8, "free_for_all": 16, "afk": 64, "dnd": 128}


def _auras(reader):
    # The realm writes the slots in its update mask, even on a full request.
    reader.read_u8()
    mask = reader.read_u64()
    slots = reader.read_u32()
    if slots > 64 or mask >> slots:
        raise ValueError("invalid group aura mask")
    changes = []
    for slot in range(slots):
        if mask & (1 << slot):
            spell, flags, effects = reader.read_u32(), reader.read_u8(), reader.read_u32()
            amounts = []
            if flags & 8:
                count = reader.read_u8()
                if count > 32:
                    raise ValueError("invalid group aura amount count")
                amounts = [reader.read_f32() for _ in range(count)]
            changes.append({"slot": slot, "spell_id": spell, "flags": flags,
                            "effect_mask": effects, "amounts": amounts})
    return changes


def _phases(reader):
    reader.read_u32()  # Phase flags
    count = reader.read_bits(23)
    if count > reader.remaining() // 2:
        raise ValueError("invalid group phase count")
    return [reader.read_u16() for _ in range(count)]


def _position(reader):
    # The realm casts world positions to uint16, including negative values.
    return [v - 65536 if v >= 32768 else v for v in (reader.read_u16(), reader.read_u16(), reader.read_u16())]


def decode(reader):
    guid = PacketGuid()
    guid.masks(reader, (0, 5))
    reader.read_bit()
    guid.masks(reader, (1, 4))
    reader.read_bit()
    guid.masks(reader, (6, 2, 7, 3))
    guid.seqs(reader, (3, 2, 6, 7, 5))
    mask = reader.read_u32()
    guid.seqs(reader, (1, 4, 0))
    size = reader.read_u32()
    if not guid.value() or size != reader.remaining() or not mask & 1:
        raise ValueError("invalid group member stats header")

    # GroupHandler.cpp writes player and pet fields in ascending mask order.
    fields = {}
    for bit, key, read in (
        (0, "status", reader.read_u16), (1, None, reader.read_u16),
        (2, "cur_hp", reader.read_u32), (3, "max_hp", reader.read_u32),
        (4, "power_type", reader.read_u8), (5, None, reader.read_u16),
        (6, "cur_power", reader.read_u16), (7, "max_power", reader.read_u16),
        (8, "level", reader.read_u16), (9, "area", reader.read_u16), (10, None, reader.read_u16),
        (11, "position", lambda: _position(reader)), (12, "aura_updates", lambda: _auras(reader)),
        (13, "pet_guid", reader.read_u64), (14, "pet_name", lambda: reader.read_cstr().decode("utf-8", "replace")),
        (15, "pet_model", reader.read_u16), (16, "pet_cur_hp", reader.read_u32), (17, "pet_max_hp", reader.read_u32),
        (18, "pet_power_type", reader.read_u8), (19, "pet_cur_power", reader.read_u16),
        (20, "pet_max_power", reader.read_u16), (21, None, reader.read_u16),
        (22, "pet_aura_updates", lambda: _auras(reader)), (23, "vehicle_seat", reader.read_u32),
        (24, "phases", lambda: _phases(reader)), (25, None, reader.read_u16), (26, None, reader.read_u32),
    ):
        if mask & (1 << bit):
            value = read()
            if key:
                fields[key] = value
    if reader.remaining():
        raise ValueError("unexpected group member stats trailer")
    return guid.value(), mask, fields


def _describe(fields):
    result = {name: bool(fields["status"] & bit) for name, bit in STATUS_BITS.items()}
    if not result["online"]:
        return result
    result.update(health=fields["cur_hp"], max_health=fields["max_hp"],
                  power=fields["cur_power"], max_power=fields["max_power"], power_type=fields["power_type"],
                  level=fields["level"], area_id=fields["area"], position=fields["position"],
                  phases=fields["phases"], aura_updates=fields["aura_updates"], pet=None)
    if fields.get("pet_guid"):
        names = {"pet_cur_hp": "health", "pet_max_hp": "max_health", "pet_cur_power": "power"}
        result["pet"] = {names.get(k, k[4:]): v for k, v in fields.items() if k.startswith("pet_")}
        result["pet"]["guid"] = str(fields["pet_guid"])
    return result


class MemberStats:
    def __init__(self):
        self.target = None
        self.reply = None

    def receive(self, world, reader):
        guid, mask, fields = decode(reader)
        # Keep compact incremental events for existing observers.
        summary = {k: v for k, v in fields.items() if isinstance(v, int)}
        if "aura_updates" in fields:
            summary["auras"] = "present"
        world.emit("party_stats", guid=guid, mask=f"0x{mask:X}", **summary)
        if guid == self.target and (mask & FULL_PLAYER == FULL_PLAYER or not fields["status"] & 1):
            self.reply = _describe(fields)

    def query(self, world, state, target, *, timeout=5.0):
        group = state.group
        if not group:
            raise ValueError("join a group first")
        guid = world.resolve_target(target)
        member = next((row for row in group["members"] if row["guid"] == str(guid)), None)
        if not member:
            raise ValueError("choose a current group member by name or GUID")
        result = {"group_guid": group["guid"], "guid": str(guid), "name": member["name"]}

        def left():
            current = state.group
            return (not current or current["guid"] != group["guid"]
                    or not any(row["guid"] == str(guid) for row in current["members"]))

        self.target, self.reply = guid, None
        try:
            world.group_member_stats(group["slot"], guid)
            world.play._wait(lambda: self.reply is not None or left(), timeout)
            if left():
                return dict(result, status="group_changed")
            if self.reply is None:
                return dict(result, status="unconfirmed")
            return dict(result, status="online" if self.reply["online"] else "offline", **self.reply)
        finally:
            self.target = self.reply = None
