"""Read the trade skill and recipes a player shares through the profession link protocol."""

import struct

from wowcli.gameplay import targeting
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


REQUEST = 0x179F
RESPONSE = 0x00BA
COMMANDS = {"profession-inspect"}
USAGE = "usage: profession-inspect NAME_OR_GUID SKILL_ID [spell=RECIPE_ID]"


def decode(reader):
    # HandleShowTradeSkill emits one skill, its value and its cap.
    spell = reader.read_u32()
    guid = PacketGuid()
    counts = [reader.read_bits(22), reader.read_bits(22)]
    guid.masks(reader, (5, 6, 0, 2))
    counts.append(reader.read_bits(22))
    guid.masks(reader, (4, 1, 3))
    recipe_count = reader.read_bits(22)
    guid.masks(reader, (7,))
    rank = reader.read_u32()
    guid.seqs(reader, (3,))
    skill = reader.read_u32()
    guid.seqs(reader, (0, 1))
    cap = reader.read_u32()
    guid.seqs(reader, (6, 7, 5, 4))
    if counts != [1, 1, 1] or recipe_count * 4 > reader.remaining():
        raise ValueError("unexpected trade skill counts")
    recipes = [reader.read_u32() for _ in range(recipe_count)]
    guid.seqs(reader, (2,))
    if reader.remaining():
        raise ValueError("unexpected trade skill trailer")
    return {"guid": str(guid.value()), "skill_id": skill, "link_spell_id": spell,
            "rank": rank, "max_rank": cap, "spell_ids": recipes}


class ProfessionInspection:
    def __init__(self):
        self.pending = None
        self.reply = None

    def receive(self, reader):
        if not self.pending:
            return
        row = decode(reader)
        if (row["guid"], row["skill_id"], row["link_spell_id"]) == self.pending:
            self.reply = row

    def execute(self, world, args):
        if len(args) not in (2, 3) or (len(args) == 3 and not args[2].startswith("spell=")):
            raise ValueError(USAGE)
        skill_id = int(args[1])
        recipe = int(args[2][6:]) if len(args) == 3 else None
        if not 0 < skill_id <= 0xFFFFFFFF or (recipe is not None and not 0 < recipe <= 0xFFFFFFFF):
            raise ValueError(USAGE)
        guid = targeting.resolve(world, args[0])
        unit = world.play.objs.get(guid)
        if guid is None:
            raise ValueError("unknown player name or GUID")
        if guid != world.char_guid and guid not in world.group_members.values():
            if unit is None or unit.kind != "player":
                raise ValueError("choose yourself, a group member or a visible player")
        try:
            name, spell = world.client_catalog.profession_link(skill_id)
        except (OSError, struct.error) as exc:
            raise ValueError(f"profession data unavailable: {exc}") from exc
        result = {"guid": str(guid), "skill_id": skill_id, "skill_name": name, "link_spell_id": spell}
        self.pending, self.reply = (str(guid), skill_id, spell), None
        try:
            world.play._guid_packet(REQUEST, guid, (0, 4, 1, 5, 2, 6, 7, 3), (5, 2, 7, 3, 4, 0, 1, 6),
                                    prefix=struct.pack("<II", spell, skill_id))
            world.play._wait(lambda: self.reply is not None, 5.0)
            if self.reply is None:
                emit_data(world, "profession_inspection", dict(result, status="unconfirmed"))
                return
            result.update(self.reply, status="observed")
        finally:
            self.pending, self.reply = None, None

        spells = set(result["spell_ids"])
        result["spell_count"] = len(spells)
        if recipe is not None:
            spells.intersection_update({recipe})
            result.update(requested_spell_id=recipe, listed=bool(spells))
        result["spell_ids"] = sorted(spells)
        try:
            result["recipes"] = world.client_catalog.profession_recipes(skill_id, spells) if spells else []
        except (OSError, ValueError, struct.error) as exc:
            result.update(recipes=[], recipe_data_error=str(exc))
        emit_data(world, "profession_inspection", result)
