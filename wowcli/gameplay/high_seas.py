"""Movement on and between the ships in Battle on the High Seas."""

import math


MAP = 1099


def path(terrain, start, goal, step, lift):
    """Only a complete path on the deck is walkable, including for ghosts."""
    blocked = None, "deck_unreachable"
    if terrain is None:
        return blocked
    try:
        points = terrain.find_path(MAP, tuple(start), tuple(goal), step=step, allow_partial=False)
    except (RuntimeError, OSError, ValueError):
        return blocked
    if not points or math.dist(start, points[0]) > 2.:
        return blocked
    lifted = [(x, y, z + lift) for x, y, z in points]
    # walk_to may append a straight segment if the mesh ended short.
    if math.dist(lifted[-1], goal) > 2.:
        return blocked
    return lifted, "ok"
