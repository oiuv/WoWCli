"""Select a spell-click source and distinguish a click from a confirmed ride."""

import math

from wowcli.gameplay import npc_approach, vehicles
from wowcli.session import ActionDeadlineExceeded, GameplayStopped, emit_data


def execute(world, args, entry, options, timeout, stuck, quest):
    play = world.play
    requested = npc_approach.exact_guid(args, options)
    radius = float(options.get("range", 3.5))
    wait = float(options.get("wait", 10))
    if not math.isfinite(radius) or radius <= 0 or not math.isfinite(wait) or wait < 0:
        raise ValueError("range must be positive and wait non-negative")
    flags = ("vehicle", "fresh", "optional")
    if len(args) != 1 + len(options) or any(options.get(k, "0") not in ("0", "1") for k in flags):
        raise ValueError("expected one value per option and 0 or 1 for vehicle, fresh and optional")
    ride = options.get("vehicle") == "1"
    key = None if requested or options.get("fresh") == "0" else ("spellclick", entry)
    result = {"entry": entry, "requested_guid": str(requested) if requested else None,
              "guid": None, "sent": False, "vehicle_requested": ride}

    def report(status):
        vehicle = vehicles.snapshot(world)
        match = vehicle["vehicle_guid"] == result["guid"] if result["guid"] and vehicle["vehicle_guid"] else None
        emit_data(world, "spellclick_result", dict(result, status=status, vehicle=vehicle, same_vehicle=match))

    def seated():
        return (play.vehicle and play.vehicle_guid is not None
                and play.vehicle_seat is not None and 0 <= play.vehicle_seat < vehicles.SEAT_COUNT)

    def occupied():
        if not ride or not play.vehicle:
            return False
        current = play.objs.get(play.vehicle_guid)
        if (seated() and current and current.entry == entry
                and (requested is None or requested == play.vehicle_guid)):
            result["guid"] = str(play.vehicle_guid)
            report("already_boarded")
            play.ok("spellclick", args, "already-boarded")
            return True
        report("different_vehicle" if seated() else "boarding_in_progress")
        play.stuck("spellclick", args, "already-on-vehicle", quest)

    if occupied():
        return
    if options.get("optional") == "1":
        used = play.used_targets.get(key, set()) if key else set()
        if not any(o.alive() and o.guid not in used and (not requested or requested == o.guid)
                   for o in play.objects_of(entry, ("unit",))):
            report("not_visible")
            play.ok("spellclick", args, "none-in-view")
            return

    try:
        try:
            npc = play.goto_object("spellclick", args, entry, ("unit",), radius, timeout, stuck,
                                   wait_s=wait if "wait" in options else 8, target_guid=requested,
                                   fresh_key=key, pred=lambda obj: obj.alive(), quest=quest)
        except GameplayStopped as exc:
            report("not_visible" if exc.details["reason"].startswith("not-visible") else "approach_failed")
            raise
        if occupied():
            return
        if npc is None or npc.entry != entry or not npc.alive() or npc.position() is None:
            report("target_gone")
            play.stuck("spellclick", args, f"target-gone entry={entry}", quest)
        result["guid"] = str(npc.guid)
        play.face(npc.position())
        world.check_action_budget()
        world.spellclick(npc.guid)
        result["sent"] = True
        if ride:
            if not play._wait(seated, wait):
                report("not_boarded")
                play.stuck("spellclick", args, "no-vehicle-after-click", quest)
        else:
            world.pump(1.5)
    except ActionDeadlineExceeded:
        report("timed_out")
        raise
    report("boarded" if ride else "sent")
    play.ok("spellclick", args, f"guid={npc.guid} vehicle={int(play.vehicle)}")
