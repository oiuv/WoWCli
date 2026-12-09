"""Mine ownership and gold carts in the original Deepwind Gorge."""

MAP_ID = 1105
WORLD_FIELDS = {
    7880: "alliance_resources", 7881: "horde_resources",
    8230: "alliance_bases", 8231: "horde_bases",
}
POINT_FIELDS = {}
for name, neutral, alliance_contest, horde_contest, controlled in (
    ("goblin_mine", 7938, 7864, 7865, 7856),
    ("central_mine", 7939, 7934, 7936, 7932),
    ("pandaren_mine", 7935, 7857, 7861, 7855),
):
    POINT_FIELDS.update({
        (neutral, 1): (name, "neutral"),
        (alliance_contest, 1): (name, "alliance_contested"),
        (horde_contest, 1): (name, "horde_contested"),
        (controlled, 2): (name, "alliance_controlled"),
        (controlled, 1): (name, "horde_controlled"),
    })

# Initial fields are keyed by the owner's team. Live fields identify the thief's team.
INITIAL_CART_FIELDS = {7904: "alliance_cart", 7887: "horde_cart"}
CART_BY_THIEF = {"alliance": "horde_cart", "horde": "alliance_cart"}
LIVE_CART_FIELDS = {7904: CART_BY_THIEF["alliance"], 7887: CART_BY_THIEF["horde"]}
CART_OBJECTS = {
    220164: ("alliance_cart", "at_base"), 220165: ("alliance_cart", "dropped"),
    220166: ("horde_cart", "at_base"), 220174: ("horde_cart", "dropped"),
}


def label_carriers(markers, carried):
    carriers = []
    for marker in markers:
        cart = CART_BY_THIEF.get(marker["team"])
        if cart is not None and carried.get(cart) is not False:
            carriers.append(dict(marker, cart=cart))
    return carriers


def visible_carts(play):
    carts = []
    for obj in play.objs.values():
        info = CART_OBJECTS.get(obj.entry)
        if obj.kind != "go" or info is None:
            continue
        position = obj.position()
        if position is not None:
            cart, status = info
            carts.append({"cart": cart, "status": status, "guid": str(obj.guid), "position": list(position)})
    return sorted(carts, key=lambda row: (row["cart"], row["status"], row["guid"]))
