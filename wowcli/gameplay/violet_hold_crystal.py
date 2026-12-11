"""Use a Violet Hold Activation Crystal and observe its defense spells."""

import math
import time


CRYSTAL = 193611
DEFENSE_SYSTEM = 30837
_ARCANE_LIGHTNING = 57912
_FINAL_PULSE = 58152
_DEFENSE_SPELLS = {57886, 57887, _ARCANE_LIGHTNING, _FINAL_PULSE}
_NOT_SELECTABLE = 0x10
_INTERACT_RANGE = 4.0
_EFFECT_WAIT = 11.0


class DefenseCast:
    def __init__(self, visible_sources):
        self.visible_sources = visible_sources
        self.source = None
        self.spells = []
        self.hits = set()

    def observe(self, cast):
        spell = cast["spell_id"]
        source = int(cast["caster_guid"])
        # The packet can arrive before the summoned creature's object update.
        if (spell not in _DEFENSE_SPELLS or source >> 52 != 0xF13
                or (source >> 32) & 0xFFFFF != DEFENSE_SYSTEM or source in self.visible_sources):
            return
        if self.source is None:
            self.source = source
        if source == self.source:
            self.spells.append(spell)
            if spell in (_ARCANE_LIGHTNING, _FINAL_PULSE):
                self.hits.update(cast["hits"])

    def result(self):
        if self.source is None:
            return {"status": "activation_unconfirmed"}
        return {"status": "activated", "defense_guid": str(self.source),
                "spell_ids": self.spells, "final_pulse_observed": _FINAL_PULSE in self.spells,
                "hit_guids": sorted(self.hits, key=int)}


def _selectable(obj, flags_field):
    return not obj.u32(flags_field) & _NOT_SELECTABLE


def visible(world, flags_field):
    if world.pos is None:
        return []
    rows = []
    for obj in world.play.objects_of(CRYSTAL, ("go",)):
        position = obj.position()
        rows.append({"guid": str(obj.guid), "position": position,
                     "distance": round(math.dist(world.pos, position), 2),
                     "selectable": _selectable(obj, flags_field)})
    return sorted(rows, key=lambda row: (row["distance"], row["guid"]))


def activate(world, guid, timeout, flags_field, world_ready):
    play = world.play
    if error := world_ready():
        return {"status": error}
    rows = visible(world, flags_field)
    if not rows:
        return {"status": "crystal_unavailable"}
    candidates = [row for row in rows if row["guid"] == guid] if guid is not None else rows
    target = next((row for row in candidates if row["selectable"]), None)
    if target is None:
        return {"status": "crystal_locked" if candidates else "crystal_unavailable"}
    crystal_guid = int(target["guid"])
    end = time.monotonic() + timeout

    def remaining():
        return max(0.0, end - time.monotonic())

    def position():
        obj = play.objs.get(crystal_guid)
        if obj is not None and _selectable(obj, flags_field):
            return obj.position()
        return None

    if target["distance"] > _INTERACT_RANGE:
        reached = play.walk_to(position, _INTERACT_RANGE, "violet-hold", ["crystal", str(crystal_guid)],
                               timeout=remaining(), abort_fn=world_ready, fail="return", require_path=True)
        if error := world_ready():
            return {"status": error}
        if reached != "ok":
            return {"status": "crystal_unreachable" if remaining() else "timed_out"}
    point = position()
    if point is None:
        return {"status": "crystal_unavailable"}
    if math.dist(world.pos, point) > _INTERACT_RANGE + 0.5:
        return {"status": "crystal_unreachable"}
    if not remaining():
        return {"status": "timed_out"}
    watcher = DefenseCast({obj.guid for obj in play.objects_of(DEFENSE_SYSTEM, ("unit",))})
    progress = world.violet_hold
    progress.defense_cast = watcher
    try:
        world.gameobject_use(crystal_guid, report=True)
        play._wait(lambda: world_ready() or _FINAL_PULSE in watcher.spells, min(_EFFECT_WAIT, remaining()))
    finally:
        progress.defense_cast = None
    return dict(watcher.result(), crystal_guid=str(crystal_guid))
