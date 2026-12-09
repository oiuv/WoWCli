"""Temple of Kotmogu orb world states and carrier markers for build 18414."""

from wowcli.packet import PacketGuid


MAP_ID = 998
CARRIER_POSITIONS = 0x060A
WORLD_FIELDS = {
    6303: "alliance_resources", 6304: "horde_resources", 1600: "resource_limit",
    4247: "match_timer_visible", 4248: "match_minutes_remaining",
}
# This order matches OrbsWorldStates and GetOrbPickersGUID on the realm.
ORB_FIELDS = {6714: "blue_orb", 6715: "purple_orb", 6716: "green_orb", 6717: "orange_orb"}
ORB_STATUS = {0: "held", 1: "available"}
TEAMS = {1: "alliance", 2: "horde"}


def decode_carriers(reader):
    count = reader.read_bits(20)
    if count > len(ORB_FIELDS):
        raise ValueError("too many Temple of Kotmogu carriers")
    guids = [PacketGuid() for _ in range(count)]
    for guid in guids:
        guid.masks(reader, (1, 5, 0, 4, 6, 3, 7, 2))
    carriers = []
    for guid in guids:
        guid.seqs(reader, (0, 3, 7))
        team = TEAMS.get(reader.read_u8())
        y = reader.read_f32()
        guid.seqs(reader, (4, 2, 1, 5))
        x = reader.read_f32()
        reader.read_u8()  # Minimap icon.
        guid.seqs(reader, (6,))
        carriers.append({"guid": str(guid.value()), "team": team, "position": [x, y]})
    if reader.remaining():
        raise ValueError("unexpected Temple of Kotmogu carrier trailer")
    return carriers


def associate_orbs(carriers, world_states):
    held = [orb for field, orb in ORB_FIELDS.items() if world_states.get(field) == 0]
    if all(world_states.get(field) in ORB_STATUS for field in ORB_FIELDS) and len(held) == len(carriers):
        return [dict(carrier, orb=orb) for carrier, orb in zip(carriers, held)]
    return [dict(carrier, orb=None) for carrier in carriers]
