"""Resolve combat unit references against the current character at dispatch time."""

REFERENCES = {
    "@self": "your character",
    "@target": "your current target",
    "@targettarget": "the unit selected by your target",
    "@focus": "your saved focus",
    "@focustarget": "the unit selected by your focus",
    "@leader": "the active group leader",
    "@pet": "your summoned pet",
}
# The value identifies the positional argument that accepts a unit GUID.
COMMANDS = {"target": 0, "target-state": 0, "assist": 0, "focus": 0, "cast-state": 0, "face-target": 0, "combat-state": 0,
            "profession-inspect": 0, "attack": 0, "attack-confirm": 0, "attack-state": 0,
            "auto-repeat-state": 0, "cast": 1, "cast-confirm": 1, "action-cast": 1,
            "interrupt": 1, "spell-info": 1, "threat": 0, "combat-log": 0, "auras": 0, "dispel": 1}


def _resolve(world, target_field, summon_field, key):
    def visible(guid):
        obj = world.play.objs.get(guid)
        if obj is None or obj.kind not in ("unit", "player"):
            raise ValueError(f"{key} has no visible unit")
        return obj

    if key == "@leader":
        return visible(world.leader_guid).guid
    if key in ("@focus", "@focustarget"):
        focus = visible(world.unit_focus_guid)
        return visible(focus.u64(target_field)).guid if key == "@focustarget" else focus.guid
    me = visible(world.char_guid)
    if key == "@self":
        return me.guid
    if key == "@pet":
        return visible(me.u64(summon_field)).guid
    target = visible(me.u64(target_field))
    if key == "@targettarget":
        return visible(target.u64(target_field)).guid
    return target.guid


def expand(world, target_field, summon_field, command, args):
    if not any(arg.startswith("@") for arg in args):
        return args
    positional = [i for i, arg in enumerate(args) if "=" not in arg]
    slot = COMMANDS[command]
    if len(positional) <= slot:
        raise ValueError(f"missing unit argument for {command}")
    index = positional[slot]
    key = args[index].casefold()
    if key not in REFERENCES or any(arg.startswith("@") for i, arg in enumerate(args) if i != index):
        raise ValueError(f"invalid unit reference for {command}. Use help @target")
    if command == "cast" and any(arg.startswith("item=") for arg in args):
        raise ValueError("cast accepts either a unit or an item")
    guid = _resolve(world, target_field, summon_field, key)
    return [*args[:index], str(guid), *args[index + 1:]]
