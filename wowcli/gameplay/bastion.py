"""Resolve the Twilight Portal's current destination in the Bastion of Twilight."""

import math
import struct

from wowcli.creature_portals import CreaturePortal


MAP_ID = 671
PORTAL = 51551
# npc_bt_instance_portal checks these bosses in this order. DungeonEncounter
# IDs identify the saved kills, AreaTrigger IDs supply the actual landing.
CHECKPOINTS = (
    (1029, 6444),  # Cho'gall
    (1028, 6626),  # Ascendant Council
    (1032, 6442),  # Theralion and Valiona
    (1030, 6437),  # Halfus Wyrmbreaker
)


def checkpoint(world, remaining):
    if world.map_id != MAP_ID:
        return {"status": "outside_instance"}
    visit = world.instance_progress.visit_token
    difficulty = (world.party.group or {}).get("raid_difficulty", world.raid_difficulty)
    saved = world.instance_lockouts.current_progress(world, difficulty, timeout=min(5.0, remaining()))
    if not remaining():
        return {"status": "timed_out"}
    if (world.map_id != MAP_ID or world.play.pending_worldport is not None
            or visit is not world.instance_progress.visit_token):
        return {"status": "context_changed"}

    defeats = {row["encounter_id"]: row for row in world.instance_progress.defeats.values()}
    completed = {row["encounter_id"]: row for row in saved.get("completed_encounters", ())}
    result = {"difficulty_id": difficulty, "progress_status": saved["status"]}
    for encounter, trigger in CHECKPOINTS:
        boss = completed.get(encounter) or defeats.get(encounter)
        if boss:
            break
    else:
        if saved["status"] == "confirmed" and not saved["encounter_mask"]:
            return dict(result, status="checkpoint_locked")
        return dict(result, status="checkpoint_unconfirmed")

    source = saved["source"] if encounter in completed else "defeat_observed"
    result.update(encounter_id=encounter, name=boss["name"], source=source, trigger_id=trigger)
    try:
        area = next((a for a in world.client_catalog.area_triggers()
                     if a.id == trigger and a.map_id == MAP_ID), None)
    except (OSError, ValueError, struct.error):
        area = None
    if area is None or not all(map(math.isfinite, area.center)) or not any(area.center):
        return dict(result, status="portal_data_unavailable")
    return dict(result, status="available", destination=area.center)


def portals(world, destination, flag):
    # Only the actual portals in view are candidates. Several entrances use
    # the same entry, but all lead to the same checkpoint in this raid.
    return [CreaturePortal(None, PORTAL, "Twilight Portal", MAP_ID, tuple(obj.position()), destination, "spellclick")
            for obj in world.play.objects_of(PORTAL, ("unit",)) if obj.npc_flags & flag]
