"""Light the Gate of the Setting Sun signal and observe native arrival and credit."""

import math
import time

from wowcli.gameplay import travel
from wowcli.portal_data import GameObjectPortal
from wowcli.session import emit_data


MAP_ID = 962
SIGNAL = GameObjectPortal(534902, 211129, None, "Signal Flame", MAP_ID,
                          (1376.82, 2280.45, 401.588), MAP_ID, (1370.0, 2283.6, 402.328))
QUEST = 31363
_SIGNAL_OBJECTIVE_INDEX = 0
_NOT_SELECTABLE = 0x10
_USAGE = "usage: gate-signal status | light [timeout=SECONDS]"


def _credit(play):
    entry = play.quest_log().get(QUEST)
    return entry["counts"][_SIGNAL_OBJECTIVE_INDEX] if entry else 0


def _status(world, flags_field):
    obj = travel._visible_interactive(world.play, SIGNAL, "go")
    signal = None
    if obj is not None:
        signal = {"guid": str(obj.guid), "entry": obj.entry, "position": obj.position(),
                  "selectable": not obj.u32(flags_field) & _NOT_SELECTABLE}
    return {"status": "inside", "signal": signal,
            "quest": {"id": QUEST, "status": world.play.quest_status(QUEST)}}


def _light(world, flags_field, remaining):
    play = world.play
    obj, failure = travel._approach_interactive(world, SIGNAL, "go", remaining)
    if failure is not None:
        return failure
    guid = str(obj.guid)
    if obj.u32(flags_field) & _NOT_SELECTABLE:
        return {"status": "already_lit", "signal_guid": guid}

    before = _credit(play)
    quest_active = play.quest_status(QUEST) == "incomplete"
    previous = travel._portal_snapshot(play, SIGNAL)
    world.gameobject_use(obj.guid)
    result = travel._wait_arrival(world, SIGNAL, previous, remaining)
    if result["status"] == "arrived":
        if quest_active and _credit(play) == before:
            play._wait(lambda: _credit(play) > before, min(2, remaining()))
        result["status"] = "lit"
    return dict(result, signal_guid=guid, quest={"id": QUEST, "status": play.quest_status(QUEST),
                                                 "new_credit": max(0, _credit(play) - before)})


def execute(world, args, flags_field):
    if args == ["status"]:
        timeout = None
    elif args == ["light"]:
        timeout = 25.0
    elif len(args) == 2 and args[0] == "light" and args[1].startswith("timeout="):
        timeout = float(args[1].partition("=")[2])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
    else:
        raise ValueError(_USAGE)

    action = args[0]
    if world.map_id != MAP_ID:
        result = {"status": "outside_instance"}
    elif world.pos is None or world.play.pending_worldport is not None or world.play.is_dead():
        result = {"status": "character_unavailable"}
    elif action == "status":
        result = _status(world, flags_field)
    else:
        deadline = time.monotonic() + timeout
        result = _light(world, flags_field, lambda: max(0.0, deadline - time.monotonic()))
    emit_data(world, "gate_signal_result", dict(result, action=action, map_id=world.map_id))
