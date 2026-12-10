"""Silvershard Mines scores and visible mine cart control."""

from dataclasses import dataclass
import math


MAP_ID = 727
WORLD_FIELDS = {
    6437: "alliance_resources", 6438: "horde_resources",
    6875: "cart_control_visible", 6876: "cart_control_progress",
}
CARTS = {60378: 1, 60379: 2, 60380: 3}
CONTROL_AURAS = {118001: "neutral", 116086: "alliance", 116085: "horde"}
DELIVERY_SOUNDS = {8173: "alliance", 8213: "horde"}
CONTROL_RADIUS = 22
CART_SPAWNS = {
    1: (744.542, 183.546, 319.658),
    2: (739.400, 203.599, 319.603),
    3: (760.185, 198.845, 319.447),
}
DEPOTS = {
    "waterfall": (566.951, 337.058, 347.295),
    "lava": (619.470, 79.720, 299.068),
    "diamond": (895.974, 27.211, 364.391),
    "troll": (778.445, 500.950, 359.739),
}
CART_DEPOTS = {1: ("lava", "diamond"), 2: ("waterfall",), 3: ("diamond", "troll")}
SWITCH_ENTRY = 60283
SWITCH_OPEN = 120228
SWITCH_CLOSED = 120229
SWITCH_COOLDOWN = 135846


@dataclass(frozen=True)
class TrackSwitch:
    cart: int
    position: tuple[float, float, float]
    approach: tuple[float, float, float]
    open_route: str
    closed_route: str


SWITCHES = {
    "east": TrackSwitch(1, (715.585, 101.272, 319.995), (715.6, 93.3, 320.147), "lava", "diamond"),
    "north": TrackSwitch(3, (847.482, 308.033, 346.573), (847.5, 300.0, 347.081), "diamond", "troll"),
}


def visible_switches(world):
    if world.pos is None:
        return []
    rows = []
    for obj in world.play.objs.values():
        if obj.kind != "unit" or obj.entry != SWITCH_ENTRY or obj.position() is None:
            continue
        position = obj.position()
        name = next((name for name, switch in SWITCHES.items()
                     if math.dist(switch.position, position) < 2.0), None)
        if name is None:
            continue
        switch = SWITCHES[name]
        combat = world.play.combat.snapshot(obj.guid)
        spells = {aura["spell_id"] for aura in combat["auras"]}
        route = None
        if SWITCH_OPEN in spells:
            route = switch.open_route
        elif SWITCH_CLOSED in spells or combat["aura_baseline_received"]:
            route = switch.closed_route
        rows.append({"switch": name, "cart": switch.cart, "guid": str(obj.guid),
                     "position": list(position), "distance": round(math.dist(world.pos, position), 2),
                     "route": route, "switching": SWITCH_COOLDOWN in spells})
    return sorted(rows, key=lambda row: row["switch"])


def visible_carts(play):
    carts = []
    for obj in play.objs.values():
        cart = CARTS.get(obj.entry)
        if cart is None or obj.kind != "unit":
            continue
        position = obj.position()
        if position is None:
            continue
        auras = play.combat.snapshot(obj.guid)["auras"]
        owners = {CONTROL_AURAS[aura["spell_id"]] for aura in auras
                  if aura["spell_id"] in CONTROL_AURAS}
        owner = owners.pop() if len(owners) == 1 else None
        carts.append({"cart": cart, "entry": obj.entry, "guid": str(obj.guid),
                      "position": list(position), "owner": owner})
    return sorted(carts, key=lambda row: row["cart"])
