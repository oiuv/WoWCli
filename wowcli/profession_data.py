"""Build 18414 profession spell families used by the realm's gameplay scripts."""

# Active specialization spells. The realm controls how the character learns them.
SPECIALIZATIONS = {
    164: (9787, 9788, 17039, 17040, 17041),  # Blacksmithing
    165: (10656, 10658, 10660),             # Leatherworking
    171: (28672, 28675, 28677),             # Alchemy
    197: (26797, 26798, 26801),             # Tailoring
    202: (20219, 20222),                    # Engineering
}

# spell_generic.cpp research handlers. Normal Alchemy crafting can also
# discover recipes through the Discovery spell mechanic.
RESEARCH_SPELLS = {
    60893, 61177, 61288, 112996, 125557, 138646, 143011, 140040, 140041, 142976, 143255,
    131759, 131686, 131593, 131695, 131688, 131690, 131691,
    138882, 138885, 138888, 138890, 138876, 138878, 138889, 138891, 138877, 138879, 138883, 138884,
}
DISCOVERY_MECHANIC = 28
RANDOM_ITEM_EFFECT = 59
REPLACEABLE_ITEM_EFFECT = 157
SCRIPT_EFFECT = 77
