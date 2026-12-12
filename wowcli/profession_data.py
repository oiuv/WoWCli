"""Build 18414 profession spell families used by the realm's gameplay scripts."""

# Active specialization spells. The realm controls how the character learns them.
SPECIALIZATIONS = {
    164: (9787, 9788, 17039, 17040, 17041),  # Blacksmithing
    165: (10656, 10658, 10660),             # Leatherworking
    171: (28672, 28675, 28677),             # Alchemy
    197: (26797, 26798, 26801),             # Tailoring
    202: (20219, 20222),                    # Engineering
}

# CMSG_UNLEARN_SPECIALIZATION uses a one-byte index unrelated to the spell
# or profession IDs. SkillHandler.cpp also clears one quest per specialty.
UNLEARN_SPECIALIZATIONS = {
    # spell -> (index, profession, quest)
    20219: (0, 202, 29477),
    20222: (1, 202, 29475),
    28677: (2, 171, 29481),
    28675: (3, 171, 29067),
    28672: (4, 171, 29482),
}
SPECIALTY_RECIPES = {
    20219: {12759, 12895, 12897, 12899, 12902, 12903, 12905, 12906, 12907, 23096, 23129,
            23489, 30568, 30569, 30570, 30574, 30575, 36955, 56473, 95705},
    20222: {8895, 12715, 12716, 12717, 12718, 12754, 12755, 12758, 12760, 12908, 13240,
            23078, 23486, 30558, 30560, 30563, 30565, 30566, 36954, 56514, 95707},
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
