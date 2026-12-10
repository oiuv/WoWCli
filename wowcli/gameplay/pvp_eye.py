"""Eye of the Storm world states and flag observations for build 18414."""

import math


MAP_ID = 566
CAPTURE_RADIUS = 70
APPROACH_RANGE = 55
DEFAULT_CAPTURE_TIMEOUT = 210
CAPTURE_BAR_VISIBLE = 2718
CAPTURE_BAR_PROGRESS = 2719

# The server measures presence from these capture objects, separately from flag deliveries.
POINT_POSITIONS = {
    "fel_reaver_ruins": (2024.600708, 1742.819580, 1195.157715),
    "blood_elf_tower": (2050.493164, 1372.235962, 1194.563477),
    "draenei_ruins": (2301.010498, 1386.931641, 1197.183472),
    "mage_tower": (2282.121582, 1760.006958, 1189.707153),
}
CENTRAL_FLAG = 2757
CARRIER_FIELDS = {2769: "alliance_carried", 2770: "horde_carried"}
FLAG_CAPTURE_SOUNDS = {8173: "alliance", 8213: "horde"}
FLAG_OBJECTIVE = "netherstorm_flag"
FLAG_WITHOUT_CARRIER = {"at_center", "dropped", "respawning"}

WORLD_FIELDS = {
    CAPTURE_BAR_VISIBLE: "capture_bar_visible", CAPTURE_BAR_PROGRESS: "capture_bar_progress",
    2720: "capture_bar_neutral_width",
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


def point_at(position):
    if position is None:
        return None
    return next((point for point, center in POINT_POSITIONS.items()
                 if math.dist(position, center) <= CAPTURE_RADIUS), None)


def _point_progress(world, match, point):
    if (world.pos is not None and match.eye_capture_point == point and match.world_states.get(CAPTURE_BAR_VISIBLE) == 1
            and math.dist(world.pos, POINT_POSITIONS[point]) <= CAPTURE_RADIUS):
        return match.world_states.get(CAPTURE_BAR_PROGRESS)
    return None


def describe_points(world, objectives, match):
    if world.pos is None:
        return []
    points = [
        {"point": point, "state": objectives.get(point), "position": list(position),
         "distance": round(math.dist(world.pos, position), 2), "radius": CAPTURE_RADIUS,
         "progress": _point_progress(world, match, point)}
        for point, position in POINT_POSITIONS.items()
    ]
    return sorted(points, key=lambda row: row["distance"])


def capture(world, point, team, remaining, availability_error):
    if world.pos is None:
        return {"status": "position_unconfirmed", "team": team}
    match = world.pvp_match
    play = world.play
    position = POINT_POSITIONS[point]
    own_state = team + "_controlled"
    previous = match.objective_icons.get(point)

    def progress():
        return _point_progress(world, match, point)

    def stopped():
        error = availability_error()
        if error:
            return error
        if match.scoreboard and match.scoreboard["finished"]:
            return "match_finished"
        return None

    def ownership():
        return match.objective_icons.get(point)

    def result(status):
        return {"status": status, "team": team, "state": ownership(),
                "previous_state": previous, "progress": progress()}

    if progress() is None:
        reached = play.walk_to(lambda: position, APPROACH_RANGE, "pvp-capture", [point],
                               timeout=remaining(), abort_fn=stopped, fail="return", require_path=True)
        if reached != "ok":
            return result(stopped() or ("timed_out" if not remaining() else "capture_point_unreachable"))
    play._wait(lambda: stopped() or ownership() == own_state or progress() is not None, min(6, remaining()))
    if error := stopped():
        return result(error)
    if progress() is None:
        if ownership() == own_state:
            return result("already_held")
        return result("timed_out" if not remaining() else "capture_bar_unconfirmed")

    play._wait(lambda: stopped() or ownership() == own_state or progress() is None, remaining())
    if error := stopped():
        return result(error)
    if progress() is None:
        return result("capture_area_lost")
    return result("captured" if ownership() == own_state else "timed_out")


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
