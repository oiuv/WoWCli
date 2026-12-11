"""Violet Hold event progress and Sinclari's native start and return menus."""

import math
import time

from wowcli.gameplay import violet_hold_crystal
from wowcli.session import emit_data


MAP_ID = 608
SINCLARI = 30658
MAIN_DOOR = 191723
WAVE, SEAL, SHOW_WAVES = 3810, 3815, 3816
FIELDS = {WAVE, SEAL, SHOW_WAVES}
DEFAULT_TIMEOUT = 75
_START, _CONFIRM, _END, _REENTER = 9997, 9998, 10030, 10275
_ARRIVAL = (1830.531006, 803.939758, 44.340508)
_INTERACT_RANGE = 4.0
_USAGE = "usage: violet-hold status|start|reenter | crystal [GUID] [timeout=SECONDS]"


class Progress:
    def __init__(self):
        self.reset()

    def reset(self):
        self.fields = {}
        self.wave_revision = 0
        self.defense_cast = None

    def snapshot(self):
        return {"wave": self.fields.get(WAVE), "total_waves": 18,
                "seal_integrity_percent": self.fields.get(SEAL),
                "wave_displayed": self.fields.get(SHOW_WAVES)}

    def observe(self, world, fields):
        before = self.fields.copy()
        wave = fields.get(WAVE)
        if wave is not None and 0 <= wave <= 18:
            self.fields[WAVE] = wave
            self.wave_revision += 1
        seal = fields.get(SEAL)
        if seal is not None and 0 <= seal <= 100:
            self.fields[SEAL] = seal
        shown = fields.get(SHOW_WAVES)
        if shown in (0, 1):
            self.fields[SHOW_WAVES] = bool(shown)
        if before != self.fields:
            emit_data(world, "violet_hold_progress", self.snapshot())


def _unavailable(world):
    play = world.play
    return (world.map_id != MAP_ID or world.pos is None or play.is_dead()
            or play.vehicle or play.flight.airborne or play.on_taxi())


def _open_menu(world, remaining):
    play = world.play
    npc = play.nearest(SINCLARI, ("unit",))
    if npc is None:
        return None, "sinclari_unavailable"

    def position():
        obj = play.objs.get(npc.guid)
        return obj.position() if obj is not None else None

    target = position()
    if target is None:
        return None, "sinclari_unavailable"
    if math.dist(world.pos, target) > _INTERACT_RANGE:
        reached = play.walk_to(position, _INTERACT_RANGE, "violet-hold", ["sinclari"],
                               timeout=remaining(), abort_fn=lambda: _unavailable(world),
                               fail="return", require_path=True)
        if _unavailable(world):
            return None, "character_unavailable"
        target = position()
        if reached != "ok" or target is None or math.dist(world.pos, target) > 5:
            return None, "sinclari_unreachable"
    if not remaining():
        return None, "timed_out"
    world.gossip = None
    play.face(target)
    world.gossip_hello(npc.guid)
    play._wait(lambda: _unavailable(world) or
               (world.gossip is not None and world.gossip["guid"] == npc.guid), min(6, remaining()))
    if _unavailable(world):
        return None, "character_unavailable"
    menu = world.gossip
    if menu is None or menu["guid"] != npc.guid:
        return None, "menu_unconfirmed"
    return menu, None


def _select(world, menu, remaining):
    option = next((row for row in menu["options"] if row["id"] == 0), None)
    if option is None or option["coded"] or option["money"] or not remaining():
        return False
    world.gossip_select(option["id"], menu["guid"], menu["menu"])
    return True


def _start(world, first, remaining):
    play = world.play
    if not _select(world, first, remaining):
        return {"status": "start_option_unavailable", "menu_id": _START}
    play._wait(lambda: _unavailable(world) or
               (world.gossip is not None and world.gossip is not first), min(6, remaining()))
    if _unavailable(world):
        return {"status": "character_unavailable"}
    confirmation = world.gossip
    if (confirmation is None or confirmation["menu"] != _CONFIRM or confirmation["guid"] != first["guid"]):
        return {"status": "confirmation_unavailable", "menu_id": confirmation["menu"] if confirmation else None}

    progress = world.violet_hold
    revision = progress.wave_revision
    if not _select(world, confirmation, remaining):
        return {"status": "start_option_unavailable", "menu_id": _CONFIRM}

    def wave_started():
        return progress.wave_revision > revision and (progress.fields.get(WAVE) or 0) > 0

    play._wait(lambda: _unavailable(world) or wave_started(), remaining())
    status = "character_unavailable" if _unavailable(world) else (
        "started" if wave_started() else "start_unconfirmed")
    return {"status": status, "menu_id": _CONFIRM}


def _reenter(world, menu, remaining):
    play = world.play
    previous = play.teleport_arrival
    if not _select(world, menu, remaining):
        return {"status": "return_option_unavailable", "menu_id": _REENTER}
    play._wait(lambda: _unavailable(world) or play.teleport_arrival is not previous, min(12, remaining()))
    arrival = play.teleport_arrival
    if arrival is None or arrival is previous:
        return {"status": "return_unconfirmed", "menu_id": _REENTER}
    arrived = (world.map_id == MAP_ID == arrival["map_id"] and arrival["kind"] == "same_map"
               and math.dist(arrival["position"], _ARRIVAL) <= 6)
    return {"status": "returned" if arrived else "unexpected_arrival", "arrival": arrival, "menu_id": _REENTER}


def _interact(world, action, timeout):
    if _unavailable(world):
        return {"status": "character_unavailable"}
    deadline = time.monotonic() + timeout

    def remaining():
        return max(0.0, deadline - time.monotonic())

    menu, error = _open_menu(world, remaining)
    if error:
        return {"status": error}
    menu_id = menu["menu"]
    if menu_id == _END:
        return {"status": "event_finished", "menu_id": menu_id}
    if action == "start":
        if menu_id == _START:
            return _start(world, menu, remaining)
        status = "already_in_progress" if menu_id == _REENTER else "start_option_unavailable"
    else:
        if menu_id == _REENTER:
            return _reenter(world, menu, remaining)
        status = "event_not_started" if menu_id == _START else "return_option_unavailable"
    return {"status": status, "menu_id": menu_id}


def _door(world, gameobject_bytes):
    door = world.play.nearest(MAIN_DOOR, ("go",))
    value = door.u32(gameobject_bytes, None) if door is not None else None
    return {0: "open", 1: "closed"}.get(value & 0xFF) if value is not None else None


def execute(world, args, gameobject_bytes, gameobject_flags):
    parts = list(args)
    timeout = DEFAULT_TIMEOUT
    if parts and parts[-1].startswith("timeout="):
        timeout = float(parts.pop().partition("=")[2])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
    if not parts:
        raise ValueError(_USAGE)
    action, *options = parts
    if action == "crystal":
        if len(options) > 1 or (options and not (options[0].isascii() and options[0].isdecimal())):
            raise ValueError(_USAGE)
    elif options or action not in ("status", "start", "reenter"):
        raise ValueError(_USAGE)
    if world.map_id != MAP_ID:
        result = {"status": "outside_instance"}
    else:
        if action == "status":
            result = {"status": "inside", "crystals": violet_hold_crystal.visible(world, gameobject_flags)}
        elif action == "crystal":
            def world_ready():
                if _unavailable(world):
                    return "character_unavailable"
                if _door(world, gameobject_bytes) != "closed":
                    return "event_not_active"
                return None

            result = violet_hold_crystal.activate(world, options[0] if options else None, timeout,
                                                  gameobject_flags, world_ready)
        else:
            result = _interact(world, action, timeout)
        if world.map_id == MAP_ID:
            result.update(world.violet_hold.snapshot(), door=_door(world, gameobject_bytes))
    emit_data(world, "violet_hold_result", dict(result, action=action, map_id=world.map_id))
