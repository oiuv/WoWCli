"""The fixed gunship in Gilneas, map 654, during Endgame."""

import math

from navpath import nav
from wowcli.gameplay import flight_route, transport_deck
from wowcli.gameplay.knockback import GRAVITY


QUEST = 26706
MAP = 654
HIPPOGRYPH = 43747
VEHICLE = 43751
TOBIAS = 43749
EJECTION = (-1465.15, 3256.89, 191.68)
TOP_Z = 178.554
# Static GO 800100 in phase 4194304. Terrain at this point is the water below.
_ORIGIN = (-1465.76, 3251.48, 93.84)
_HEADING = 2.14335

# Broadcast texts 43814 and 43813. Only an NPC say from Tobias can signal departure.
_SIGNALS = {
    "Hop on a hippogryph, now's our chance!", "Time to go!",
    "骑上一只角鹰兽，我们的机会来了！", "该出发了！",
    "跳上角鷹獸，現在正是我們的機會!", "該走了!",
    "Zeit, loszuschlagen!", "¡Hora de partir!", "Faut y aller\xa0!", "이제 갈 시간입니다!", "Пора!",
}


def departure_heard(world, since):
    for stamp, guid, text in reversed(world.npc_say_lines):
        if stamp < since:
            break
        speaker = world.play.objs.get(guid)
        if speaker and speaker.entry == TOBIAS and text.strip() in _SIGNALS:
            return True
    return False


def deck_hit():
    collision = flight_route.model_data(nav)
    if collision is None:
        return None
    return lambda a, b: collision.object_surface_hit(8253, _ORIGIN, _HEADING, 1., a, b)


def _upper(point):
    return abs(point[2] - TOP_Z) < 2. and math.dist(point[:2], _ORIGIN[:2]) < 65.


def path(play, start, goal, lift):
    """Walk on the fixed ship and keep the water mesh out of cross-deck routes."""
    if not (_upper(start) or _upper(goal)):
        return None
    blocked = None, "deck_unreachable"
    ship = play.nearest(800100, ("go",))
    if (not _upper(start) or not _upper(goal) or ship is None
            or math.dist(ship.position(), _ORIGIN) > 1.):
        return blocked
    try:
        hit = deck_hit()
        points = transport_deck.supported_path(hit, start, goal) if hit else None
    except flight_route.COLLISION_ERRORS:
        return blocked
    if not points or math.dist(points[-1], goal) > 1.3:
        return blocked
    return [(x, y, z + lift) for x, y, z in points], "ok"


def floor_below(hit, point):
    if hit is None or math.dist(point, EJECTION) > 2:
        return None
    depth = hit(point, (*point[:2], TOP_Z - 1.))
    if depth is None or abs(point[2] - depth - TOP_Z) > 0.5:
        return None
    return (*point[:2], point[2] - depth)


def ejected(world, previous):
    arrival = world.play.teleport_arrival
    return (arrival is not None and arrival is not previous and arrival["map_id"] == MAP
            and arrival["kind"] == "same_map" and math.dist(arrival["position"], EJECTION) < 2.
            and not world.play.vehicle and not world.on_transport and world._mguid() == world.char_guid)


def land(world, hit):
    """Finish the short vertical fall after the realm ejects the passenger."""
    start = world.pos
    try:
        floor = floor_below(hit, start)
    except flight_route.COLLISION_ERRORS:
        return "collision_data_unavailable"
    if floor is None:
        return "deck_unconfirmed"
    correction = world.play.pos_corrected
    duration = math.sqrt(2 * (start[2] - floor[2]) / GRAVITY)
    elapsed = 0.
    while elapsed < duration:
        point = (*start[:2], start[2] - 0.5 * GRAVITY * elapsed ** 2)
        world.move_fall(point, world.orientation, round(elapsed * 1000), 0.)
        tick = min(0.125, duration - elapsed)
        world.pump(tick)
        elapsed += tick
        if (world.map_id != MAP or world.play.pos_corrected != correction or world.play.is_dead()
                or world.on_transport or world.play.vehicle):
            return "landing_interrupted"
    world.move_fall(floor, world.orientation, round(duration * 1000), 0., landed=True)
    world.pump(0.5)
    if world.map_id != MAP or math.dist(world.pos, floor) > 1. or world.play.is_dead() or world.play.vehicle:
        return "landing_unconfirmed"
    return "arrived"
