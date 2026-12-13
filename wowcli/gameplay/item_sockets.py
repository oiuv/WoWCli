"""Inspect and socket owned items through the build 18414 item protocol."""

from dataclasses import dataclass
import struct

from wowcli.gameplay import equipment, inventory, socket_limits
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


SOCKET_GEMS = 0x02CB
SOCKET_GEMS_RESULT = 0x12A6
COMMANDS = {"item-sockets", "socket-gems"}
COLORS = {1: "meta", 2: "red", 4: "yellow", 8: "blue", 14: "prismatic",
          16: "sha-touched", 32: "cogwheel"}
SOCKET_COUNT = 3
FIRST_GEM_ENCHANTMENT = 2
BONUS_ENCHANTMENT = 5
EXTRA_SOCKET_ENCHANTMENT = 6


@dataclass(frozen=True)
class SocketResult:
    guid: int
    bonus: int
    enchantments: tuple[int, int, int]


def encode_request(writer_type, target, gems):
    item = target.to_bytes(8, "little")
    parts = tuple(guid.to_bytes(8, "little") for guid in gems)
    writer = writer_type()
    for index in (4, 0, 6, 2, 1, 7, 3, 5):
        for gem in parts:
            writer.bit(gem[index])
    for index in (5, 0, 6, 2, 3, 4, 7, 1):
        writer.bit(item[index])

    output = bytearray(writer.flush())
    output.extend(item[index] ^ 1 for index in (7, 2, 6) if item[index])
    output.extend(gem[index] ^ 1 for index in (6, 4, 3, 2, 0, 1, 7, 5)
                  for gem in parts if gem[index])
    output.extend(item[index] ^ 1 for index in (4, 3, 1, 5, 0) if item[index])
    return bytes(output)


def decode_result(reader):
    item = PacketGuid()
    item.masks(reader, (2, 5, 7, 6, 0, 1, 3, 4))
    item.seqs(reader, (2,))
    bonus = reader.read_u32()
    item.seqs(reader, (3, 7, 4))
    enchantments = tuple(reader.read_u32() for _ in range(SOCKET_COUNT))
    item.seqs(reader, (5, 0, 1, 6))
    if reader.remaining():
        raise ValueError("unexpected socket result data")
    return SocketResult(item.value(), bonus, enchantments)


def enchantment(item, field, slot):
    return item.u32(field + slot * 3)


def available_colors(item, field, template):
    colors = list(template.colors)
    if 0 in colors and enchantment(item, field, EXTRA_SOCKET_ENCHANTMENT):
        colors[colors.index(0)] = 14
    return colors


def read_optional(method, *args):
    try:
        return method(*args)
    except (OSError, ValueError, struct.error):
        return None


def socket_entries(catalog, item, field):
    """Map occupied socket numbers to gem entries, preserving unknown gems as zero."""
    entries = {}
    for index in range(SOCKET_COUNT):
        value = enchantment(item, field, FIRST_GEM_ENCHANTMENT + index)
        if value:
            info = read_optional(catalog.socket_enchantment, value)
            entries[index + 1] = info[0] if info and info[0] else 0
    return entries


class ItemSockets:
    def __init__(self, templates):
        self.templates = templates
        self.pending_guid = None
        self.result = None

    def receive_result(self, reader):
        result = decode_result(reader)
        if result.guid == self.pending_guid:
            self.result = result

    def describe(self, world, field, target, result=None, level=None):
        guid, item, count = target
        template = self.templates.records[item.entry]
        colors = available_colors(item, field, template)
        contents = result.enchantments if result else tuple(
            enchantment(item, field, FIRST_GEM_ENCHANTMENT + index) for index in range(SOCKET_COUNT)
        )
        bonus = result.bonus if result else enchantment(item, field, BONUS_ENCHANTMENT)
        item_data = {"guid": str(guid), "entry": item.entry, "count": count, "name": template.name or None}
        sockets = []
        for number, (color, enchant_id) in enumerate(zip(colors, contents), 1):
            if color:
                details = read_optional(world.client_catalog.socket_enchantment, enchant_id, level) if enchant_id else None
                gem_entry, effect = details or (0, None)
                gem = inventory.describe_item(world, 0, gem_entry, 1) if gem_entry else None
                sockets.append({"socket": number, "color": COLORS.get(color, "unknown"), "color_mask": color,
                                "enchantment_id": enchant_id or None, "gem_entry": gem_entry or None,
                                "gem_name": gem["name"] if gem else None, "effect": effect})
        bonus_details = read_optional(world.client_catalog.socket_enchantment, template.bonus, level) if template.bonus else None
        return {"item": item_data, "sockets": sockets,
                "socket_bonus": {"enchantment_id": template.bonus, "active": bonus == template.bonus,
                                 "effect": bonus_details[1] if bonus_details else None} if template.bonus else None}

    def preview(self, world, field, target, selection, level):
        current = self.describe(world, field, target, level=level)
        template = self.templates.records[target[1].entry]
        projected, replaced, required = [], [], []
        catalog = world.client_catalog
        for socket in current["sockets"]:
            number = socket["socket"]
            old = socket["enchantment_id"]
            if number in selection:
                guid, entry, props = selection[number]
                if old:
                    replaced.append(number)
                enchant, color = props or (None, None)
                details = read_optional(catalog.socket_enchantment, enchant, level) if enchant else None
                gem = dict(socket, gem_entry=entry, gem_name=self.templates.records[entry].name,
                           enchantment_id=enchant, effect=details[1] if details else None,
                           consume_guid=str(guid), action="replace" if old else "insert")
            else:
                color = read_optional(catalog.socket_gem_color, old) if old else 0
                gem = dict(socket, consume_guid=None, action="keep" if old else "empty")
            matches = bool(socket["color_mask"] & color) if color is not None else None
            gem.update(gem_color_mask=color or None, matches=matches)
            # Item::GemsFitSockets only checks the original template sockets.
            if template.colors[number - 1]:
                required.append(matches)
            projected.append(gem)
        active = False if False in required else (None if None in required else True)
        bonus = current["socket_bonus"]
        projection = {"sockets": projected, "socket_bonus": dict(bonus, active=active) if bonus else None,
                      "replaced_sockets": replaced, "requires_replace": bool(replaced)}
        return dict(current, status="preview", projection=projection)

    def socket(self, world, writer_type, field, target, selected, replace, level=None, *, preview=False):
        player = world.play
        target_guid, item, _ = target
        carried = {guid: (entry, count) for _, _, guid, entry, count in player.inventory()}
        gem_guids = tuple(selected.get(number, 0) for number in range(1, SOCKET_COUNT + 1))
        counts = {}
        selection = {}
        colors = available_colors(item, field, self.templates.records[item.entry])
        for number, guid in selected.items():
            if not colors[number - 1]:
                raise ValueError(f"the item has no socket {number}")
            if enchantment(item, field, FIRST_GEM_ENCHANTMENT + number - 1) and not (replace or preview):
                raise ValueError(f"socket {number} is occupied; replace=1 destroys the existing gem")
            if guid not in carried or guid == target_guid:
                raise ValueError(f"gem GUID {guid} is not a separate carried item")
            entry, counts[guid] = carried[guid]
            template = self.templates.records.get(entry)
            if not template or not template.gem_properties:
                raise ValueError(f"item GUID {guid} cannot be socketed as a gem")
            props = read_optional(world.client_catalog.gem_properties, template.gem_properties)
            selection[number] = guid, entry, props
            if props:
                for special in (1, 32):  # The realm restricts meta and cogwheel sockets.
                    if (props[1] == special) != (colors[number - 1] == special):
                        raise ValueError(f"gem GUID {guid} is incompatible with socket {number}")

        if preview:
            return self.preview(world, field, target, selection, level)
        expected = {number: props[0] for number, (_, _, props) in selection.items() if props}

        def confirmed():
            if not self.result or any(
                not self.result.enchantments[number - 1]
                or (number in expected and self.result.enchantments[number - 1] != expected[number])
                for number in selected
            ):
                return False
            remaining = {guid: count for _, _, guid, _, count in player.inventory()}
            return all(remaining.get(guid, 0) == old_count - 1 for guid, old_count in counts.items())

        self.pending_guid = target_guid
        self.result = None
        try:
            body = encode_request(writer_type, target_guid, gem_guids)
            outcome = inventory.send_move(world, SOCKET_GEMS, body, target_guid, confirmed, 5.0, "socketed")
            result = self.result if outcome["status"] == "socketed" else None
            return dict(self.describe(world, field, target, result, level), **outcome,
                        requested={str(number): str(guid) for number, guid in selected.items()})
        finally:
            self.pending_guid = None
            self.result = None

    def execute(self, world, writer_type, inventory_field, field, command, args, *, level_field=None):
        usage = ("usage: item-sockets ITEM_GUID|EQUIPMENT_SLOT" if command == "item-sockets" else
                 "usage: socket-gems ITEM_GUID|EQUIPMENT_SLOT 1=GEM_GUID [2=GEM_GUID] [3=GEM_GUID] [replace=1] [preview=1]")
        if not args or world.play.me() is None:
            raise ValueError(usage if not args else "the player must be in the world")
        level = world.play.me().u32(level_field) if level_field is not None else None
        owned = equipment.owned_item(world.play, inventory_field, args[0])
        target = owned.guid, owned.obj, owned.count
        target_guid, item, _ = target
        if command == "item-sockets":
            if len(args) != 1:
                raise ValueError(usage)
            self.templates.fetch(world, writer_type, [(target_guid, item.entry)])
            emit_data(world, "item_sockets", self.describe(world, field, target, level=level))
            return
        if world.play.is_dead():
            raise ValueError("the player must be alive to socket equipment")
        options = {}
        for arg in args[1:]:
            key, separator, value = arg.partition("=")
            if not separator or key in options or key not in {"1", "2", "3", "replace", "preview"}:
                raise ValueError(usage)
            options[key] = value
        replace = options.pop("replace", "0")
        preview = options.pop("preview", "0")
        if not options or replace not in {"0", "1"} or preview not in {"0", "1"}:
            raise ValueError(usage)
        selected = {int(number): int(value, 16 if value.lower().startswith("0x") else 10)
                    for number, value in options.items()}
        if len(set(selected.values())) != len(selected):
            raise ValueError("use a different gem stack GUID for each socket in the same request")
        carried = {guid: entry for _, _, guid, entry, _ in world.play.inventory()}
        if target_guid in selected.values() or not set(selected.values()) <= carried.keys():
            raise ValueError("every gem GUID must identify a separate carried item")
        self.templates.fetch(world, writer_type, [(target_guid, item.entry),
                             *((guid, carried[guid]) for guid in selected.values())])
        result = self.socket(world, writer_type, field, target, selected, replace == "1", level,
                             preview=preview == "1")
        if preview == "1":
            projection = result["projection"]
            projection["limits"] = socket_limits.preview(
                world, self.templates, writer_type, inventory_field, target_guid, projection["sockets"],
                lambda obj: socket_entries(world.client_catalog, obj, field).values())
        emit_data(world, "item_socket_result", result)
