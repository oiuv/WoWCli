"""Silithus Silithyst delivery counters and personal aura observations."""

SLUG = "silithus"
MAP_ID = 1
ZONE_ID = 1377
INITIAL_FIELD = 2317
_CARRY_SILITHYST = 29519
_TRACES_OF_SILITHYST = 29534
OBJECTIVE_FIELDS = {
    "alliance_silithyst": 2313,
    "horde_silithyst": 2314,
    "silithyst_goal": INITIAL_FIELD,
}
OBSERVED_FIELDS = set(OBJECTIVE_FIELDS.values())


def describe(states):
    if not states.get(INITIAL_FIELD):
        return {}
    return {name: states.get(field) for name, field in OBJECTIVE_FIELDS.items()}


def personal_silithyst(combat, guid):
    active = {aura["spell_id"] for _, aura in combat.auras.get(guid, {}).values()}
    absent = False if guid in combat.complete_auras else None
    return {
        "carrying": True if _CARRY_SILITHYST in active else absent,
        "traces_of_silithyst": True if _TRACES_OF_SILITHYST in active else absent,
    }
