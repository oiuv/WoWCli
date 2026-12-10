"""Eye of the Storm world states and flag observations for build 18414."""

MAP_ID = 566
CENTRAL_FLAG = 2757
CARRIER_FIELDS = {2769: "alliance_carried", 2770: "horde_carried"}
FLAG_CAPTURE_SOUNDS = {8173: "alliance", 8213: "horde"}
FLAG_OBJECTIVE = "netherstorm_flag"
FLAG_WITHOUT_CARRIER = {"at_center", "dropped", "respawning"}

WORLD_FIELDS = {
    2718: "capture_bar_visible", 2719: "capture_bar_progress", 2720: "capture_bar_neutral_width",
    2749: "alliance_resources", 2750: "horde_resources",
    2752: "alliance_bases", 2753: "horde_bases",
}

POINT_FIELDS = {
    2722: ("blood_elf_tower", "neutral"),
    2723: ("blood_elf_tower", "alliance_controlled"),
    2724: ("blood_elf_tower", "horde_controlled"),
    2725: ("fel_reaver_ruins", "neutral"),
    2726: ("fel_reaver_ruins", "alliance_controlled"),
    2727: ("fel_reaver_ruins", "horde_controlled"),
    2728: ("mage_tower", "neutral"),
    2729: ("mage_tower", "horde_controlled"),
    2730: ("mage_tower", "alliance_controlled"),
    2731: ("draenei_ruins", "neutral"),
    2732: ("draenei_ruins", "alliance_controlled"),
    2733: ("draenei_ruins", "horde_controlled"),
}


def flag_carriers(markers):
    # This map returns the same flag picker for both team queries.
    by_guid = {marker["guid"]: dict(marker, flag_owner="neutral") for marker in markers}
    return list(by_guid.values())


def flag_status(previous, field, value):
    if field == CENTRAL_FLAG:
        if value == 1:
            return "at_center"
        if value == 0 and previous in (None, "at_center"):
            return "away_from_center"
    if field in CARRIER_FIELDS:
        if value == 2:
            return CARRIER_FIELDS[field]
        if value == 1 and previous not in (None, "at_center", "respawning"):
            return "dropped"
    return previous
