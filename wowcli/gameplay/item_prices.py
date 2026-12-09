"""Equipment service fees for build 18414, calculated from realm templates and client price tables."""

import math
import struct


NORMAL_PRICE = 0x00004000
MINIMUM_PRICE = 10000
_ARMOR_TYPES = {1, 3, 5, 6, 7, 8, 9, 10, 16}
_WEAPON_PRICE_ROWS = {21: 1, 22: 2, 13: 3, 17: 4, 15: 5, 26: 5, 28: 5}
_WEAPON_BASE_TYPES = {13, 15, 17, 21, 22, 25, 26}


def _f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def equipment_service_price(catalog, template, appearance):
    if template.flags2 & NORMAL_PRICE:
        return max(MINIMUM_PRICE, template.sell_price)

    kind = template.inventory_type
    inventory = 5 if kind == 20 else kind
    if inventory not in _ARMOR_TYPES and inventory not in _WEAPON_PRICE_ROWS and inventory != 14:
        return max(MINIMUM_PRICE, template.sell_price)

    factor = catalog.item_price_factor
    quality = factor("price-quality", template.quality + 1, 1)
    base = factor("price-base", template.item_level, 3 if kind in _WEAPON_BASE_TYPES else 2)
    if inventory in _ARMOR_TYPES:
        column = {0: 1, 1: 1, 2: 2, 3: 3, 4: 4}.get(appearance.subclass)
        if column is None:
            return max(MINIMUM_PRICE, template.sell_price)
        type_factor = factor("price-armor", inventory, column)
    elif inventory == 14:
        type_factor = factor("price-shield", 1, 1)
    else:
        type_factor = factor("price-weapon", _WEAPON_PRICE_ROWS[inventory], 1)

    # Item.cpp truncates a single-precision product to copper before applying its class factor.
    amount = quality
    for multiplier in (template.price_random, template.price_variance, type_factor, base):
        amount = _f32(amount * multiplier)
    copper = math.trunc(amount)
    if template.buy_count <= 1:
        copper = math.trunc(_f32(_f32(copper) * factor("price-class", appearance.item_class, 2)))
    else:
        copper //= 4 * template.buy_count
    return max(MINIMUM_PRICE, copper)
