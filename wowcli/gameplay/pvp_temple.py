"""Temple of Kotmogu orb world states and carrier markers for build 18414."""

MAP_ID = 998
WORLD_FIELDS = {
    6303: "alliance_resources", 6304: "horde_resources", 1600: "resource_limit",
    4247: "match_timer_visible", 4248: "match_minutes_remaining",
}
# This order matches OrbsWorldStates and GetOrbPickersGUID on the realm.
ORB_FIELDS = {6714: "blue_orb", 6715: "purple_orb", 6716: "green_orb", 6717: "orange_orb"}
ORB_STATUS = {0: "held", 1: "available"}


def associate_orbs(carriers, world_states):
    held = [orb for field, orb in ORB_FIELDS.items() if world_states.get(field) == 0]
    if all(world_states.get(field) in ORB_STATUS for field in ORB_FIELDS) and len(held) == len(carriers):
        return [dict(carrier, orb=orb) for carrier, orb in zip(carriers, held)]
    return [dict(carrier, orb=None) for carrier in carriers]
