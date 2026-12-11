"""Dalaran Sewers waterfall state from the realm's visual and collision objects."""

MAP_ID = 617
_GATES = {192642, 192643}
_COLLISION = 194395
_CURTAIN = 191877
_OPEN, _CLOSED = 0, 1
_ENTRIES = {*_GATES, _COLLISION, _CURTAIN}


def describe(world, bytes_field):
    objects = {obj.entry: obj for obj in world.play.objs.values() if obj.kind == "go" and obj.entry in _ENTRIES}
    states = {}
    for entry, obj in objects.items():
        value = obj.u32(bytes_field, None)
        if value is not None:
            states[entry] = value & 0xFF
    collision = states.get(_COLLISION)
    curtain = states.get(_CURTAIN)
    gates = {states[entry] for entry in _GATES if entry in states}
    if gates == {_CLOSED}:
        phase = "waiting_for_start"
    elif collision == _CLOSED:
        phase = "active"
    elif collision == _OPEN and curtain == _CLOSED:
        phase = "warning"
    elif collision == _OPEN and curtain == _OPEN:
        phase = "clear"
    else:
        phase = "awaiting_objects"
    blocking = {"active": True, "warning": False, "clear": False}.get(phase)
    return {"phase": phase, "blocks_movement": blocking, "position": [1291.56, 790.837, 7.1]}
