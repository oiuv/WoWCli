"""Isle of Conquest objectives and reinforcement counters in build 18414."""

MAP_ID = 628
WORLD_FIELDS = {4226: "alliance_reinforcements", 4227: "horde_reinforcements"}

_NODE_STATES = ("neutral", "alliance_contested", "horde_contested",
                "alliance_controlled", "horde_controlled")
_NODE_FIELDS = {
    "docks": (4301, 4305, 4302, 4304, 4303),
    "hangar": (4296, 4300, 4297, 4299, 4298),
    "quarry": (4306, 4310, 4307, 4309, 4308),
    "refinery": (4311, 4315, 4312, 4314, 4313),
    "workshop": (4294, 4228, 4293, 4229, 4230),
    "alliance_keep": (4341, 4342, 4343, 4339, 4340),
    "horde_keep": (4346, 4347, 4348, 4344, 4345),
}
_GATE_FIELDS = {
    "alliance_front_gate": (4328, 4323),
    "alliance_west_gate": (4327, 4324),
    "alliance_east_gate": (4326, 4325),
    "horde_front_gate": (4317, 4322),
    # Match the gate entries and their destruction announcements on the realm.
    "horde_west_gate": (4319, 4320),
    "horde_east_gate": (4318, 4321),
}
ICON_FIELDS = {
    (field, 1): (node, state)
    for node, fields in _NODE_FIELDS.items()
    for field, state in zip(fields, _NODE_STATES)
}
ICON_FIELDS.update({
    (field, 1): (gate, state)
    for gate, fields in _GATE_FIELDS.items()
    for field, state in zip(fields, ("unbreached", "breached"))
})
