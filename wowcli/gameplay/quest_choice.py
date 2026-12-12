"""Isle of Thunder Assignment Map choices and daily quest receipts, build 18414."""

import math
import struct

from wowcli.session import emit_data


DISPLAY, RESPOND = 0x1282, 0x0447
# Response ID -> (route, hidden tracking quest, Assignment Map NPC).
# The realm labels both buttons "PvE". Only the response ID distinguishes them.
ROUTES = {
    54: ("pve", 32259, 70567), 55: ("pvp", 32258, 70567),
    64: ("pve", 32260, 70561), 65: ("pvp", 32261, 70561),
}
USAGE = "quest-choice [pve|pvp confirm=1]"


def _header(reader):
    if not reader.read_bit():
        return None  # The realm skips a missing quest template in both passes.
    reader.read_bit()  # Money presence bit. SendPlayerChoice always writes the uint64.
    currencies = reader.read_bits(25)
    if currencies not in (2, 3):
        raise ValueError("unexpected assignment currency count")
    reader.read_bits(1 + currencies * 3)
    factions = reader.read_bits(25)
    reader.read_bits(2)
    items = reader.read_bits(25)
    reader.read_bit()
    if factions != 1 or items != 1:
        raise ValueError("unexpected assignment reward counts")
    reader.read_bits(3)  # faction flags
    if reader.read_bits(25):
        raise ValueError("unexpected assignment reward group")
    reader.read_bits(6)  # two reserved flags, item flags and trailing flag
    return currencies, reader.read_bits(11), reader.read_bits(9)


def decode(reader):
    choice = reader.read_u32()
    prompt_size = reader.read_bits(8)
    if not choice or reader.read_bits(20) != 2:
        raise ValueError("unexpected assignment header")
    headers = [_header(reader), _header(reader)]
    options = []
    for header in headers:
        if header is None:
            continue
        count, description_size, label_size = header
        item = {"count": reader.read_u32(), "display_id": reader.read_u32(), "item_id": reader.read_u32()}
        reputation = {"amount": reader.read_u32(), "faction_id": reader.read_u32()}
        currencies = [{"currency_id": reader.read_u32(), "amount": reader.read_u32()} for _ in range(count)]
        money = reader.read_u64()
        label = reader.read_string(label_size).decode("utf8")
        art = reader.read_u32()
        description = reader.read_string(description_size).decode("utf8")
        response = reader.read_u32()
        if response not in ROUTES:
            raise ValueError("unknown assignment response")
        route, quest, entry = ROUTES[response]
        if any(row["route"] == route or row["entry"] != entry for row in options):
            raise ValueError("inconsistent assignment options")
        options.append({
            "response_id": response, "route": route, "quest": quest, "entry": entry,
            "flags_for_pvp": route == "pvp", "label": label, "description": description, "art_id": art,
            "command": "quest-choice pvp confirm=1" if route == "pvp" else "quest-choice pve",
            "preview": {"item": item, "reputation": reputation, "currencies": currencies, "money_copper": money},
        })
    prompt = reader.read_string(prompt_size).decode("utf8")
    if reader.remaining() or not options:
        raise ValueError("invalid assignment body")
    return {"choice_id": choice, "prompt": prompt, "options": options}


def _completed(world):
    for route, quest, entry in ROUTES.values():
        if world.quest_progress.completed(quest) is True:
            return {"route": route, "quest": quest, "entry": entry}
    return None


def _near_map(world, entry):
    if world.map_id != 1064 or not world.pos or world.play.is_dead():
        return False
    npc = world.play.nearest(entry, ("unit",))
    return npc is not None and math.dist(world.pos, npc.position()) <= 7.0


class QuestChoice:
    def __init__(self):
        self.offer = None

    def receive(self, world, reader):
        self.offer = None
        self.offer = decode(reader)
        emit_data(world, "quest_choice_offer", self.offer)

    def execute(self, world, args):
        if args not in ([], ["pve"], ["pvp", "confirm=1"]):
            raise ValueError("usage: " + USAGE + " (PvP flags your character for combat with other players)")
        done = _completed(world)
        if self.offer and (done or not _near_map(world, self.offer["options"][0]["entry"])):
            self.offer = None
        if not args:
            status = "completed" if done else "available" if self.offer else "no_offer"
            emit_data(world, "quest_choice", {"status": status, "completed": done, "offer": self.offer})
            return
        if done:
            raise ValueError("an assignment is already complete")
        if self.offer is None:
            raise ValueError("click your Assignment Map on the Isle of Thunder first")
        option = next((row for row in self.offer["options"] if row["route"] == args[0]), None)
        if not option:
            raise ValueError("the realm did not offer this route")
        choice = self.offer["choice_id"]
        self.offer = None
        quest = option["quest"]
        world.send_packet(RESPOND, struct.pack("<II", option["response_id"], choice))
        confirmed = world.play._wait(lambda: world.quest_progress.completed(quest) is True, 5.0)
        emit_data(world, "quest_choice_result", {
            "status": "confirmed" if confirmed else "unconfirmed", "choice_id": choice,
            "response_id": option["response_id"], "route": option["route"], "quest": quest,
            "rewarded_bit": world.quest_progress.completed(quest),
        })
