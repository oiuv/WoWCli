"""Native NPC and game object conversations for build 18414."""

import math
import shlex

from wowcli.gameplay import auction, bank, npc_approach, quest_dialog, quest_progress, quest_rewards, quests, respec, services
from wowcli.gameplay.dialogue_text import DialogueText, display_text
from wowcli.gameplay.pets import hunter
from wowcli.gameplay.story_journal import StoryJournal, emit_story
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


COMMANDS = {"gossip-open", "gossip-menu", "gossip-choose", "respec-confirm"}
CHOOSE_USAGE = ("usage: gossip-choose ID|text=TEXT [revision=N] [code=TEXT] [cost=COPPER]"
                " [preview=1 | quest=ID [wait=SECONDS]]")
RESPEC_QUOTE = 0x02AB
MESSAGE, COMPLETE, POINT_OF_INTEREST = 0x0244, 0x034E, 0x0785
GOSSIP_FLAG, QUESTGIVER_FLAG = 0x01, 0x02
QUEST_WINDOWS = {
    quests.QUEST_LIST: "quest_list", quest_dialog.DETAILS: "quest_details",
    quest_rewards.REQUEST_ITEMS: "quest_request_items", quest_rewards.OFFER: "quest_reward",
}
WINDOWS = {
    services.SHOW_MAILBOX: "mailbox", services.BINDER_CONFIRM: "bind_confirmation",
    services.VENDOR_LIST: "vendor", services.TRAINER_LIST: "trainer", services.TAXI_LIST: "flight_map",
    bank.SHOW_BANK: "bank", hunter.STABLE_LIST: "pet_stable", auction.HELLO: "auction_house",
}


def parse_cost(value):
    if value is None:
        return None
    if not value.isdecimal() or not 0 <= int(value) <= 0xFFFFFFFF:
        raise ValueError("cost must be a nonnegative amount in copper")
    return int(value)


def open_dialogue(world, source, is_go):
    """A quest giver can offer quests without accepting CMSG_GOSSIP_HELLO."""
    if is_go:
        world.gameobject_use(source.guid)
    elif source.npc_flags & QUESTGIVER_FLAG and not source.npc_flags & GOSSIP_FLAG:
        world.play.questgiver_hello(source.guid)
    else:
        world.gossip_hello(source.guid)


def decode_menu(reader):
    """Read the menu and quest records in GossipDef.cpp's write order."""
    count = reader.read_bits(19)
    if count > reader.remaining() // 20:
        raise ValueError("invalid gossip quest count")
    quests = [(bool(reader.read_bit()), reader.read_bits(9)) for _ in range(count)]
    guid = PacketGuid()
    guid.masks(reader, (5, 7, 4, 0))
    count = reader.read_bits(20)
    if count > reader.remaining() // 10:
        raise ValueError("invalid gossip option count")
    guid.masks(reader, (6, 2))
    sizes = [(reader.read_bits(12), reader.read_bits(12)) for _ in range(count)]
    guid.masks(reader, (3, 1))

    quest_list = []
    for repeatable, length in quests:
        title = reader.read_string(length).decode("utf-8", errors="replace")
        flags, level = reader.read_u32(), reader.read_i32()
        icon, quest, flags_ex = (reader.read_u32() for _ in range(3))
        quest_list.append({"id": quest, "title": display_text(title), "level": level, "icon": icon,
                           "repeatable": repeatable, "flags": flags, "flags_ex": flags_ex})
    guid.seqs(reader, (1, 0))
    options = []
    for box_length, length in sizes:
        money = reader.read_u32()
        box = reader.read_string(box_length).decode("utf-8", errors="replace")
        option, coded = reader.read_u32(), bool(reader.read_u8())
        text = reader.read_string(length).decode("utf-8", errors="replace")
        options.append({"id": option, "text": display_text(text), "icon": reader.read_u8(),
                        "coded": coded, "money": money, "box": display_text(box)})
    guid.seqs(reader, (5, 3))
    menu = reader.read_u32()
    guid.seqs(reader, (2, 6, 4))
    reader.skip(4)  # Friend faction ID.
    guid.seqs(reader, (7,))
    text_id = reader.read_u32()
    if reader.remaining():
        raise ValueError("unexpected gossip menu trailer")
    return {"guid": guid.value(), "menu": menu, "text": text_id, "options": options, "quests": quest_list}


def free_text_option(menu, expected):
    choices = [option for option in menu["options"]
               if option["text"] == expected and not option["coded"] and not option["money"]]
    return choices[0] if len(choices) == 1 else None


def decode_point(reader, map_id):
    flags, x, y = reader.read_u32(), reader.read_f32(), reader.read_f32()
    icon, importance = reader.read_u32(), reader.read_u32()
    name = reader.read_cstr().decode("utf-8", errors="replace")
    if reader.remaining():
        raise ValueError("unexpected gossip point trailer")
    return {"name": name, "map": map_id, "position": [x, y], "flags": flags,
            "icon": icon, "importance": importance}


class Conversation:
    def __init__(self):
        self.revision = 0
        self.quest_window = None
        self.reset_quote = None
        self.text = DialogueText()
        self.source_guid = None
        self.response = None

    def snapshot(self, world):
        menu = world.gossip
        if menu is None:
            return None
        obj = world.play.objs.get(menu["guid"])
        return {"guid": str(menu["guid"]), "entry": obj.entry if obj is not None else None,
                "menu_id": menu["menu"], "text_id": menu["text"], "revision": self.revision,
                "options": menu["options"], "quests": menu["quests"]}

    def receive_menu(self, world, menu):
        world.gossip = menu
        self.reset_quote = None
        self.revision += 1
        snapshot = self.snapshot(world)
        if self.source_guid == menu["guid"] and self.response is not None:
            self.response["menu"] = snapshot
        emit_data(world, "gossip_menu", snapshot)

    def receive_close(self, world):
        previous = world.gossip
        world.gossip = None
        if self.response is not None:
            self.response.pop("menu", None)
            self.response["closed"] = True
        if previous is not None:
            emit_data(world, "gossip_closed", {"guid": str(previous["guid"]), "revision": self.revision})

    def receive_point(self, world, point):
        if self.response is not None:
            self.response["point_of_interest"] = point
        emit_data(world, "gossip_point", point)

    def receive_reset_quote(self, world, reader):
        guid, kind, cost = respec.decode_quote(reader)
        layout = world.play.talent_layout
        if self.response is None or self.source_guid != guid or layout is None or layout.active_group is None:
            return
        self.reset_quote = respec.Quote(guid, kind, cost, layout)
        self.response.update(window="respec", quote=self.reset_quote.describe())
        emit_data(world, "respec_quote", self.response["quote"])

    def receive_quest(self, opcode, record):
        """Observe only a successfully decoded reply. Shared quests have no NPC window."""
        if opcode == quests.QUEST_LIST:
            guid = record["guid"]
            data = {"greeting": record["greeting"], "quests": record["quests"]}
        else:
            guid = int(record["giver_guid"])
            data = {"quests": [{key: record[key] for key in ("quest", "title", "can_complete") if key in record}]}
        self.quest_window = dict(data, guid=str(guid), window=QUEST_WINDOWS[opcode])
        if self.response is not None and self.source_guid == guid:
            self.response.update(self.quest_window)

    def receive_window(self, opcode, reply):
        """Accept only the speaker's decoded service reply for the pending request."""
        if self.response is None:
            return
        if opcode == hunter.STABLE_LIST:
            guid = reply[0]
        elif opcode in (bank.SHOW_BANK, services.SHOW_MAILBOX, services.BINDER_CONFIRM):
            guid = reply
        else:
            guid = int(reply["guid"])
        if guid != self.source_guid:
            return

        self.response["window"] = WINDOWS[opcode]
        self.response.pop("service", None)
        if opcode == services.VENDOR_LIST:
            self.response["service"] = {"offer_count": len(reply["offers"]), "reason": reply["reason"],
                                        "revision": reply.get("revision")}
        elif opcode == services.TRAINER_LIST:
            self.response["service"] = {"spell_count": len(reply["spells"]), "trainer_type": reply["trainer_type"]}
        elif opcode == services.TAXI_LIST:
            self.response["service"] = {"source": reply["source"], "known_node_count": len(reply["known_nodes"])}
        elif opcode == hunter.STABLE_LIST:
            self.response["service"] = {"pet_count": len(reply[1])}
        elif opcode == auction.HELLO:
            self.response["service"] = {"house_id": reply["house_id"], "enabled": reply["enabled"]}

    def _with_text(self, world, writer, packed, menu):
        if menu is not None:
            menu["greeting"] = self.text.resolve(world, writer, packed, int(menu["guid"]), menu["text_id"])
        return menu

    def record_talk_greeting(self, world, writer, packed, entry):
        journal = getattr(world, "story_journal", None)
        if isinstance(journal, StoryJournal):
            menu = self._with_text(world, writer, packed, self.snapshot(world))
            journal.observe(world, "gossip_open",
                            {"status": "menu", "guid": menu["guid"], "entry": entry, "menu": menu})

    def _request(self, world, writer, packed, guid, send, *, observe=None, wait=6.0):
        self.response = {}
        self.reset_quote = None
        self.source_guid = guid
        try:
            send()
            settled = world.play._wait(observe or (lambda: bool(self.response)), wait)
            if self.response or (observe is not None and settled):
                world.pump(0.3)  # Related replies can arrive in separate packets.
            response = self.response
        finally:
            self.response = None
            self.source_guid = None

        menu = self._with_text(world, writer, packed, response.get("menu"))
        if menu is not None:
            status = "menu"
        elif "window" in response:
            status = "window"
        elif "point_of_interest" in response:
            status = "point_of_interest"
        elif response.get("closed"):
            status = "closed"
        else:
            status = "unconfirmed"
        return dict(response, status=status, guid=str(guid))

    def choose(self, world, writer, packed, menu, option, code, *, expected_cost=None, preview=False,
               observe=None, wait=6.0):
        if world.gossip is not menu:
            raise ValueError("gossip menu changed. Read gossip-menu before choosing again.")
        guid = menu["guid"]
        quoted = option["money"]
        play = world.play
        track_payment = preview or quoted > 0 or expected_cost is not None
        balance = play.money_copper() if track_payment else None
        affordable = True if quoted == 0 else (balance >= quoted if balance is not None else None)
        payment = {"quoted_copper": quoted, "expected_copper": expected_cost,
                   "confirmation_prompt": option.get("box") or None, "balance_before_copper": balance,
                   "affordable": affordable}
        result = {"guid": str(guid), "option_id": option["id"], "previous_menu_id": menu["menu"],
                  "previous_revision": self.revision, "sent": False}
        if track_payment:
            result["payment"] = payment
        if preview:
            return dict(result, status="preview")
        if expected_cost is not None and expected_cost != quoted:
            return dict(result, status="not_sent", reason="cost_changed")
        if payment["affordable"] is False:
            return dict(result, status="not_sent", reason="insufficient_money")

        def send():
            world.gossip_select(option["id"], guid, menu["menu"], code)

        def wallet_changed():
            if self.response or world.play is not play:
                return True
            current = play.money_copper()
            return current is not None and current != balance

        if observe is None and quoted and balance is not None:
            observe = wallet_changed
        response = self._request(world, writer, packed, guid, send, observe=observe, wait=wait)
        if track_payment:
            after = play.money_copper() if world.play is play else None
            change = after - balance if balance is not None and after is not None else None
            if change == -quoted:
                status = "matched"
            elif not change:
                status = "unobserved"
            else:
                status = "different"
            payment.update(balance_after_copper=after, observed_change_copper=change, status=status)
        return {**result, **response, "sent": True}

    def execute(self, world, writer, packed, verb, line):
        args = shlex.split(line)[1:]
        if verb == "respec-confirm":
            kind, cost = respec.parse_confirmation(args)
            quote = self.reset_quote
            if quote is None:
                raise ValueError("select a reset option from the class trainer's gossip menu first")
            self.reset_quote = None
            result = quote.confirm(world, packed, kind, cost)
            if result["status"] == "quote_mismatch":
                self.reset_quote = quote
            emit_data(world, "respec_result", result)
            return
        if verb == "gossip-menu":
            if args:
                raise ValueError("usage: gossip-menu")
            menu = self._with_text(world, writer, packed, self.snapshot(world))
            emit_data(world, "gossip_state", {"menu": menu})
            return

        if verb == "gossip-open":
            with npc_approach.dialogue_source(world, verb, args) as (source, requested, is_go, _):
                world.play.face(source.position())
                world.gossip = None
                result = self._request(world, writer, packed, source.guid,
                                       lambda: open_dialogue(world, source, is_go))
                emit_story(world, "gossip_open", dict(result, entry=source.entry, requested_guid=requested))
            return

        menu = world.gossip
        if menu is None:
            raise ValueError("no gossip menu is open")
        if not args:
            raise ValueError(CHOOSE_USAGE)
        requested, *flags = args
        opts = {}
        for flag in flags:
            key, sep, value = flag.partition("=")
            if not sep or key not in {"code", "revision", "quest", "wait", "preview", "cost"} or key in opts:
                raise ValueError(CHOOSE_USAGE)
            opts[key] = value
        if "revision" in opts and int(opts["revision"]) != self.revision:
            raise ValueError("gossip menu changed. Read gossip-menu before choosing again.")
        if requested.startswith("text=") and requested[5:]:
            needle = requested[5:].casefold()
            exact = [row for row in menu["options"] if row["text"].casefold() == needle]
            matches = exact or [row for row in menu["options"] if needle in row["text"].casefold()]
        elif requested.isdecimal():
            matches = [row for row in menu["options"] if row["id"] == int(requested)]
        else:
            raise ValueError("choose an option ID or use text=TEXT")
        if len(matches) != 1:
            raise ValueError("option is missing or ambiguous. Read gossip-menu for option IDs.")
        preview = "preview" in opts
        if ("wait" in opts and "quest" not in opts) or (preview and (opts["preview"] != "1" or "quest" in opts)):
            raise ValueError(CHOOSE_USAGE)
        option = matches[0]
        code = opts.get("code", "")
        if (not preview or code) and (option["coded"] != bool(code) or len(code.encode("utf-8")) > 255 or "\x00" in code):
            raise ValueError("use a code only when the option requires one, with up to 255 UTF-8 bytes")
        expected = parse_cost(opts.get("cost"))

        def choose(**kwargs):
            return self.choose(world, writer, packed, menu, option, code, expected_cost=expected,
                               preview=preview, **kwargs)

        result = self._choose_with_quest(world, menu, choose, opts) if "quest" in opts else choose()
        emit_story(world, "gossip_choose", result)

    def _choose_with_quest(self, world, menu, choose, options):
        try:
            quest = int(options["quest"])
            wait = float(options.get("wait", 2.0))
        except ValueError:
            raise ValueError(CHOOSE_USAGE) from None
        if not 0 < quest <= 0xFFFFFFFF or not math.isfinite(wait) or wait <= 0:
            raise ValueError(CHOOSE_USAGE)
        play = world.play
        if quest not in play.quest_log():
            raise ValueError("choose an active quest from quest-journal")
        definition = world.quest_discovery.quest(world, quest)
        if not definition or not definition.get("found"):
            raise ValueError("quest details unavailable")
        if world.play is not play or world.gossip is not menu:
            raise ValueError("gossip menu changed. Read gossip-menu before choosing again.")
        before = quest_progress.snapshot(world, quest, definition)

        def observe():
            return world.play is not play or quest_progress.snapshot(world, quest, definition) != before

        result = choose(observe=observe, wait=wait)
        after = quest_progress.snapshot(world, quest, definition) if world.play is play else None
        status = "session_changed" if after is None else "unchanged" if after == before else "changed"
        result["quest_progress"] = {"quest": quest, "status": status, "before": before, "after": after}
        return result
