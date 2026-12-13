"""Preview and verify sales of whole carried stacks against a build 18414 realm."""

from dataclasses import dataclass

from wowcli.gameplay import merchant, npc_approach
from wowcli.gameplay.inventory import REFUNDABLE
from wowcli.session import emit_data


USAGE = "usage: sell VENDOR_ENTRY junk|items=A,B|all [guid=GUID] [except=A,B] [preview=1]"
WRAPPED = 0x8
QUEST_CLASS = 12


@dataclass(frozen=True)
class Selection:
    vendor: int
    mode: str
    items: frozenset[int] = frozenset()
    keep: frozenset[int] = frozenset()
    preview: bool = False
    guid: int | None = None


def _entries(text):
    ids = text.split(",")
    if any(not part.isdecimal() or not 0 < int(part) <= 0xFFFFFFFF for part in ids):
        raise ValueError(USAGE)
    return frozenset(map(int, ids))


def parse(args, pos, options):
    allowed = {"guid", "preview", "items", "except", "near", "range", "deaths", "dry", "careful", "crowd",
               "within", "onlyif", "stuck", "timeout", "quest"}
    if (not pos or not pos[0].isdecimal() or int(pos[0]) <= 0 or options.keys() - allowed
            or len(args) != len(pos) + len(options) or options.get("preview", "0") not in ("0", "1")):
        raise ValueError(USAGE)
    if len(pos) == 1 and "items" in options:
        mode = "items"
    elif len(pos) == 2 and pos[1] in ("all", "junk") and "items" not in options:
        mode = pos[1]
    else:
        raise ValueError(USAGE)
    return Selection(int(pos[0]), mode, _entries(options["items"]) if "items" in options else frozenset(),
                     _entries(options["except"]) if "except" in options else frozenset(),
                     options.get("preview") == "1", npc_approach.exact_guid(args, options))


def _quest_items(world):
    active = list(world.play.quest_log())
    world.quest_discovery.prime_quests(world, active)
    protected = set()
    for quest in active:
        detail = world.quest_discovery.quests.get(quest)
        if not detail or not detail["found"]:
            raise ValueError(f"cannot check quest {quest} for protected items")
        protected.add(detail["source_item"])
        protected.update(obj["object"] for obj in detail["objectives"] if obj["type"] == 1)
    return protected


def plan(world, writer, selection, item_fields):
    flags, durability, maximum = item_fields
    carried = [row for row in world.play.inventory() if row[3] not in selection.keep
               and (selection.mode != "items" or row[3] in selection.items)]
    if any(not row[3] for row in carried):
        raise ValueError("wait for inventory details before selling")
    templates = world.item_templates
    junk = selection.mode == "junk"
    templates.fetch(world, writer, [(guid, entry) for _, _, guid, entry, _ in carried], appearance=junk)
    protected = _quest_items(world) if junk and any(templates.records[r[3]].quality == 0 for r in carried) else set()
    rows = []
    for bag, slot, guid, entry, count in carried:
        template = templates.records[entry]
        if junk and (template.quality != 0 or entry in protected or template.bonding in (4, 5)
                     or templates.appearances[entry].item_class == QUEST_CLASS):
            continue
        obj = world.play.objs.get(guid)
        if obj is None or obj.entry != entry:
            raise ValueError("inventory changed while checking prices, run the command again")
        if (not template.sell_price or obj.u32(flags) & (WRAPPED | REFUNDABLE)
                or (obj.u32(maximum) and not obj.u32(durability))):
            continue
        rows.append({"bag": bag, "slot": slot, "entry": entry, "guid": str(guid), "count": count,
                     "name": template.name, "quality": template.quality, "price_copper": template.sell_price * count})
    return rows


def execute(world, writer, encode, selection, rows, approach, money_field, price_field):
    result = {"vendor": selection.vendor, "mode": selection.mode, "items": rows,
              "estimated_copper": sum(row["price_copper"] for row in rows),
              "sold_stacks": 0, "sold_count": 0, "received_copper": 0, "sales": []}
    if selection.guid is not None:
        result["requested_guid"] = str(selection.guid)
    if selection.preview:
        result["status"] = "preview"
    elif not rows:
        result["status"] = "empty"
    else:
        npc = approach()
        if (npc is None or npc.entry != selection.vendor
                or (selection.guid is not None and npc.guid != selection.guid)):
            raise ValueError("selected merchant is no longer visible")
        result["guid"] = str(npc.guid)
        world.npc_services.open_vendor(world, encode, npc)
        for row in rows:
            bag, slot, count = row["bag"], row["slot"], row["count"]
            expected = (bag, slot, int(row["guid"]), row["entry"], count)
            if expected not in world.play.inventory():
                result.update(status="inventory_changed", stopped_at=row["guid"])
                break
            sale = merchant.sell_stack(world, writer, npc, bag, slot, count, money_field, price_field)
            result["sales"].append(sale)
            if sale["status"] != "sold":
                result.update(status=sale["status"], stopped_at=row["guid"])
                break
            result["sold_stacks"] += 1
            result["sold_count"] += count
            result["received_copper"] += sale["received_copper"]
            if sale["received_copper"] != row["price_copper"]:
                result.update(status="price_changed", stopped_at=row["guid"])
                break
        else:
            result["status"] = "sold"
    emit_data(world, "vendor_sales", result)
    return result
