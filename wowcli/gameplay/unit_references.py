"""Resolve combat unit references against the current character at dispatch time."""

PARTY_SLOTS = ("@party1", "@party2", "@party3", "@party4")
GROUP_ROLES = ("@tank", "@healer")
REFERENCES = {
    "@self": "your character",
    "@target": "your current target",
    "@targettarget": "the unit selected by your target",
    "@focus": "your saved focus",
    "@focustarget": "the unit selected by your focus",
    "@leader": "the active group leader",
    "@tank": "the only assigned tank in your active group",
    "@healer": "the only assigned healer in your active group",
    **{key: f"party member {key[-1]} in roster order, skipping yourself" for key in PARTY_SLOTS},
    "@pet": "your summoned pet",
    "@pettarget": "the unit selected by your pet",
    "@vehicle": "the vehicle you are riding",
}
# Each value identifies a positional slot or option that accepts a unit GUID.
COMMANDS = {"target": 0, "target-state": 0, "assist": 0, "focus": 0, "cast-state": 0, "face-target": 0, "combat-state": 0,
            "pet-attack-confirm": 0, "pet-move": 0, "masters-call": 0, "pickpocket": 0,
            "follow-member": 0, "taunt": 0, "war-banner": 1, "intervene": 0, "leap-of-faith": 0, "profession-inspect": 0, "pet-inspect": 0, "attack": 0, "attack-confirm": 0, "attack-state": 0,
            "auto-repeat-state": 0, "cast": 1, "cast-confirm": 1, "cast-move": 3, "pet-cast-confirm": 1, "action-cast": 1,
            "paladin-hand": 1, "guardian-spirit": 0, "pain-suppression": 0, "ironbark": 0, "vigilance": 0, "heal": 1, "atonement": 1, "void-shift": 0, "prayer-of-mending": 0, "earth-shield": 0, "renewing-mist": 0, "beacon-of-light": 0, "group-heal": 1, "ground-heal": 1, "shields": 0, "shield": 1, "use-item": 1, "use-item-confirm": 2, "quest-use": 1,
            "interrupt": 1, "spell-info": 1, "rotation-preview": 0, "threat": 0, "combat-log": 0, "auras": 0, "dispel": 1, "cleanse": 0, "mass-dispel": 0,
            "crowd-control": 0, "crowd-control-state": 0, "raid-debuff": 0, "touch-of-karma": 0, "drain-life": 0, "drain-soul": 0, "malefic-grasp": 0,
            "metamorphosis": 1, "hand-of-guldan": 0, "shadow-bolt": 0, "mortal-coil": 0, "soul-fire": 0, "doom": (0, 1), "imp-swarm": 0, "chaos-bolt": 0, "conflagrate": 0, "incinerate": 0, "fel-flame": 0, "void-ray": 0, "immolate": (0, 1), "rain-of-fire": 0, "haunt": 0, "havoc": -1, "shadowburn": 0, "fire-and-brimstone": -1, "soul-swap": (1, 2), "seed-of-corruption": (0, 1), "affliction-dots": (0, 1),
            "death-grip": 0, "gorefiends-grasp": 0, "symbiosis": 0, "control-undead": 0, "enslave-demon": 0,
            "storm-earth-fire": 1, "ring-of-frost": "on", "shadowfury": "on", "solar-beam": 1, "wild-mushroom": 1, "holy-prism": 0,
            "lights-hammer": "on", "lightwell": "on", "anti-magic-zone": "on", "power-word-barrier": "on",
            "rune-of-power": "on"}


def group_targets(group, char_guid):
    """Assign references before filtering by visibility, health or distance."""
    members = group["members"]
    targets = {}
    if not group.get("raid"):
        others = (member for member in members if member["guid"] != str(char_guid))
        targets.update(zip(PARTY_SLOTS, others))
    for key in GROUP_ROLES:
        matches = [member for member in members if key[1:] in member["role_names"]]
        if len(matches) == 1 and set(matches[0]["role_names"]) <= {"leader", key[1:]}:
            targets[key] = matches[0]
    return targets


def _resolve(world, target_field, summon_field, key):
    def visible(guid):
        obj = world.play.objs.get(guid)
        if obj is None or obj.kind not in ("unit", "player"):
            raise ValueError(f"{key} has no visible unit")
        return obj

    if key in GROUP_ROLES or key in PARTY_SLOTS:
        group = world.party.group
        if not group:
            raise ValueError(f"{key} requires a group")
        member = group_targets(group, world.char_guid).get(key)
        if member is None:
            if key in GROUP_ROLES:
                raise ValueError(f"{key} requires one unambiguous role assignment. Check group-state")
            raise ValueError(f"{key} requires that slot in a non-raid party. Check group-state")
        if not member["online"]:
            raise ValueError(f"{key} is offline")
        return visible(int(member["guid"])).guid
    if key == "@leader":
        return visible(world.leader_guid).guid
    if key in ("@focus", "@focustarget"):
        focus = visible(world.unit_focus_guid)
        return visible(focus.u64(target_field)).guid if key == "@focustarget" else focus.guid
    if key == "@vehicle":
        return visible(world.play.vehicle_guid if world.play.vehicle else None).guid
    me = visible(world.char_guid)
    if key == "@self":
        return me.guid
    if key in ("@pet", "@pettarget"):
        pet = visible(me.u64(summon_field))
        return visible(pet.u64(target_field)).guid if key == "@pettarget" else pet.guid
    target = visible(me.u64(target_field))
    if key == "@targettarget":
        return visible(target.u64(target_field)).guid
    return target.guid


def expand(world, target_field, summon_field, command, args):
    slot = COMMANDS[command]
    if isinstance(slot, str):
        prefix = slot + "="
        options = [i for i, arg in enumerate(args) if arg.startswith(prefix)]
        if not any(args[i].startswith(prefix + "@") for i in options):
            return args
        if len(options) != 1:
            raise ValueError(f"expected one {prefix}TARGET for {command}")
        index = options[0]
    else:
        if not any(arg.startswith("@") for arg in args):
            return args
        positional = [i for i, arg in enumerate(args) if "=" not in arg]
        slots = slot if isinstance(slot, tuple) else (slot,)
        target_indices = {positional[i] for i in slots if -len(positional) <= i < len(positional)}
        if not target_indices:
            raise ValueError(f"missing unit argument for {command}")
        expanded = list(args)
        for index, arg in enumerate(args):
            if not arg.startswith("@"):
                continue
            key = arg.casefold()
            if index not in target_indices or key not in REFERENCES:
                raise ValueError(f"invalid unit reference for {command}. Use help @target")
            expanded[index] = str(_resolve(world, target_field, summon_field, key))
        if command == "cast" and any(arg.startswith("item=") for arg in args):
            raise ValueError("cast accepts either a unit or an item")
        return expanded
    key = args[index][len(prefix):].casefold()
    if key not in REFERENCES or any(arg.startswith("@") for i, arg in enumerate(args) if i != index):
        raise ValueError(f"invalid unit reference for {command}. Use help @target")
    guid = _resolve(world, target_field, summon_field, key)
    return [*args[:index], f"{prefix}{guid}", *args[index + 1:]]
