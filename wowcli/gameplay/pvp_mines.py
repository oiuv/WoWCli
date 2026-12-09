"""Silvershard Mines scores and visible mine cart control."""

MAP_ID = 727
WORLD_FIELDS = {
    6437: "alliance_resources", 6438: "horde_resources",
    6875: "cart_control_visible", 6876: "cart_control_progress",
}
CARTS = {60378: 1, 60379: 2, 60380: 3}
CONTROL_AURAS = {118001: "neutral", 116086: "alliance", 116085: "horde"}
DELIVERY_SOUNDS = {8173: "alliance", 8213: "horde"}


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
