import json
import struct
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import auction, bank, dialogue_text, gossip, services, story_journal
from wowcli.gameplay.pets import hunter


GUID = 0xF130000044002202


def giver_list(guid):
    parts = guid.to_bytes(8, "little")
    bits = BitWriter()
    bits.bit(bool(parts[2]))
    bits.bits(5, 11)
    bits.bit(bool(parts[6]))
    bits.bit(bool(parts[0]))
    bits.bits(1, 19)
    bits.bit(0)
    bits.bits(4, 9)
    for index in (1, 3, 4, 5, 7):
        bits.bit(bool(parts[index]))

    def seq(*indices):
        return bytes(parts[i] ^ 1 for i in indices if parts[i])

    row = struct.pack("<II4sIIi", 0, 333, b"Test", 0, 2, -1)
    return bytes(8) + bits.flush() + seq(1, 0, 6, 7) + row + seq(5, 3, 2) + b"Hello" + seq(4)


class GossipTests(unittest.TestCase):
    def test_talk_records_the_first_menu_greeting_when_journaling(self):
        with patch("wowcli.cli.socket.create_connection"):
            world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        world.char_guid, world.pos = 42, (0., 0., 0.)
        world.pump, world.emit = Mock(), Mock()
        world.play.face, world.play.walk_to = Mock(), Mock(return_value="ok")
        actor = world.play.objs[GUID] = cli.TrackedObject(GUID, 3)
        actor.fields[cli.UF_ENTRY], actor.pos = 68, (1., 0., 0.)
        actor.fields[cli.UF_UNIT_NPC_FLAGS] = 1

        def open_menu(guid):
            world.gossip = {"guid": guid, "menu": 11, "text": 12, "options": [], "quests": []}

        world.gossip_hello = Mock(side_effect=open_menu)
        world.conversation.text.resolve = Mock(return_value=[{"variants": ["Hello there"]}])
        command = f"talk 68 guid={GUID} wait=0"
        cli.run_verb(world, None, command, strict=True)
        world.conversation.text.resolve.assert_not_called()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "story.sqlite"
            with closing(story_journal.StoryJournal(path, "localhost", 3724, 8085, 1)) as journal:
                world.story_journal = journal
                cli.run_verb(world, None, command, strict=True)
            with closing(story_journal.StoryJournal(path, "localhost", 3724, 8085, 1)) as journal:
                entries = journal.recent(42, {"kind": "dialogue", "text": "hello"})["entries"]
        self.assertEqual([(row["event"], row["data"]["guid"]) for row in entries],
                         [("gossip_open", str(GUID))])

    def test_talk_and_open_wait_for_a_new_decoded_list_from_the_speaker(self):
        with patch("wowcli.cli.socket.create_connection"):
            world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        world.pos = (0., 0., 0.)
        world.pump, world.emit, world.gossip_hello = Mock(), Mock(), Mock()
        actor = world.play.objs[GUID] = cli.TrackedObject(GUID, 3)
        actor.fields[cli.UF_ENTRY], actor.pos = 68, (1., 0., 0.)
        actor.fields[cli.UF_UNIT_NPC_FLAGS] = 2
        world.play.questgiver_hello = Mock()
        world.play.face, world.play.walk_to = Mock(), Mock(return_value="ok")
        op, packet = cli.quests.QUEST_LIST, giver_list(GUID)
        world.auto(op, packet)

        def wait(done, timeout):
            self.assertFalse(done())  # Same giver, earlier conversation.
            world.auto(op, giver_list(GUID + 1))
            self.assertFalse(done())
            for bad in (packet[:-1], packet + b"x"):
                world.auto(op, bad)
                self.assertFalse(done())
            world.auto(op, packet)
            self.assertTrue(done())
            return True

        world.play._wait = wait
        for verb in ("talk", "gossip-open"):
            cli.run_verb(world, None, f"{verb} 68 guid={GUID} wait=0", strict=True)
        self.assertEqual(world.play.questgiver_hello.call_count, 2)
        world.gossip_hello.assert_not_called()
        actor.fields[cli.UF_UNIT_NPC_FLAGS] = 3
        cli.run_verb(world, None, f"gossip-open 68 guid={GUID} wait=0", strict=True)
        world.gossip_hello.assert_called_once_with(GUID)
        self.assertEqual(world.play.questgiver_hello.call_count, 2)
        self.assertEqual(world.emit.call_args.args, ("gossip_open",))
        row = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((row["status"], row["window"], row["greeting"]), ("window", "quest_list", "Hello"))
        self.assertEqual((row["quests"][0]["quest"], row["quests"][0]["level"]), (333, -1))

    def test_single_quest_windows_match_the_requested_speaker(self):
        conversation = gossip.Conversation()
        conversation.source_guid = GUID
        for opcode, window in ((cli.quest_dialog.DETAILS, "quest_details"),
                               (cli.quest_rewards.REQUEST_ITEMS, "quest_request_items"),
                               (cli.quest_rewards.OFFER, "quest_reward")):
            conversation.response = {}
            data = {"quest": 333, "title": "Test"}
            if opcode == cli.quest_rewards.REQUEST_ITEMS:
                data["can_complete"] = False
            conversation.receive_quest(opcode, dict(data, giver_guid=str(GUID + 1)))
            self.assertEqual(conversation.response, {})
            conversation.receive_quest(opcode, dict(data, giver_guid=str(GUID)))
            self.assertEqual(conversation.response, {"window": window, "guid": str(GUID), "quests": [data]})

    def test_service_windows_require_a_fresh_decoded_reply_from_the_current_speaker(self):
        with patch("wowcli.cli.socket.create_connection"):
            world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        conversation = world.conversation
        conversation.source_guid = GUID
        cases = (
            (services.SHOW_MAILBOX, "mailbox", lambda g: g.to_bytes(8, "little")),
            (services.BINDER_CONFIRM, "bind_confirmation", lambda g: cli.packed_guid(
                g, (4, 6, 2, 1, 5, 3, 0, 7), (6, 2, 5, 0, 4, 7, 1, 3))),
            (bank.SHOW_BANK, "bank", lambda g: cli.packed_guid(
                g, (2, 4, 3, 6, 5, 1, 7, 0), (7, 0, 5, 3, 6, 1, 4, 2))),
        )
        for opcode, window, wire in cases:
            with self.subTest(window=window):
                conversation.response = {}
                world.npc_services.replies[opcode] = GUID
                for bad in (wire(GUID)[:-1], wire(GUID) + b"x", wire(GUID + 1)):
                    world.auto(opcode, bad)
                    self.assertEqual(conversation.response, {})
                world.auto(opcode, wire(GUID))
                self.assertEqual(conversation.response, {"window": window})

    def test_unrelated_service_replies_never_replace_the_window(self):
        conversation = gossip.Conversation()
        conversation.source_guid = GUID
        cases = (
            (services.VENDOR_LIST, "vendor", {"offers": [1, 2], "reason": 0}, "offer_count", 2),
            (services.TRAINER_LIST, "trainer", {"spells": [1], "trainer_type": 4}, "spell_count", 1),
            (services.TAXI_LIST, "flight_map", {"source": 5, "known_nodes": [4, 5]}, "known_node_count", 2),
            (auction.HELLO, "auction_house", {"house_id": 7, "enabled": True}, "house_id", 7),
            (hunter.STABLE_LIST, "pet_stable", [], "pet_count", 0),
        )
        for opcode, window, data, field, expected in cases:
            with self.subTest(window=window):
                conversation.response = {}

                def reply(guid):
                    return (guid, data) if opcode == hunter.STABLE_LIST else dict(data, guid=str(guid))

                conversation.receive_window(opcode, reply(GUID + 1))
                self.assertEqual(conversation.response, {})
                conversation.receive_window(opcode, reply(GUID))
                self.assertEqual(conversation.response["window"], window)
                self.assertEqual(conversation.response["service"][field], expected)
                conversation.receive_window(bank.SHOW_BANK, GUID + 1)
                self.assertEqual(conversation.response["window"], window)

    def test_menu_contains_quest_and_priced_coded_option(self):
        title = "\u4efb\u52a1".encode()
        prompt = b"Pay?"
        text = b"|cFF0008E8Open|r"
        parts = GUID.to_bytes(8, "little")
        bits = BitWriter()
        bits.bits(1, 19)
        bits.bit(1)
        bits.bits(len(title), 9)
        for index in (5, 7, 4, 0):
            bits.bit(parts[index] != 0)
        bits.bits(1, 20)
        for index in (6, 2):
            bits.bit(parts[index] != 0)
        bits.bits(len(prompt), 12)
        bits.bits(len(text), 12)
        for index in (3, 1):
            bits.bit(parts[index] != 0)

        def seq(order):
            return bytes(parts[index] ^ 1 for index in order if parts[index])

        payload = (bits.flush() + title + struct.pack("<Ii3I", 3, -1, 2, 123, 4)
                   + seq((1, 0)) + struct.pack("<I", 520) + prompt + struct.pack("<IB", 7, 1)
                   + text + bytes([9]) + seq((5, 3)) + struct.pack("<I", 400)
                   + seq((2, 6, 4)) + bytes(4) + seq((7,)) + struct.pack("<I", 101))
        menu = gossip.decode_menu(ByteReader(payload))
        self.assertEqual((menu["guid"], menu["menu"], menu["text"]), (GUID, 400, 101))
        self.assertEqual(menu["options"], [
            {"id": 7, "text": "Open", "money": 520, "box": "Pay?", "icon": 9, "coded": True},
        ])
        self.assertEqual(menu["quests"][0], {
            "id": 123, "title": title.decode(), "level": -1, "icon": 2,
            "repeatable": True, "flags": 3, "flags_ex": 4,
        })

    def test_npc_dialogue_id_and_hotfix_text_use_wire_lengths(self):
        update = struct.pack("<2I8f8IB", 101, 64, 1.0, *[0.0] * 7, 1234, *[0] * 7, 0x80)
        self.assertEqual(dialogue_text.decode_npc_text(ByteReader(update)), (101, [(1234, 1.0)]))
        string = "\u4f60\u597d".encode()
        data = struct.pack("<IIH", 1234, 0, len(string)) + string + bytes(3 + 36)
        reply = struct.pack("<4I", 1234, 999, dialogue_text.BROADCAST_TEXT_HASH, len(data)) + data
        self.assertEqual(dialogue_text.decode_hotfix(ByteReader(reply)), (1234, [string.decode(), ""]))

    def test_current_menu_required_and_choice_observes_close(self):
        dialogue = gossip.Conversation()
        world = SimpleNamespace(gossip=None, emit=Mock(), pump=Mock(),
                                play=SimpleNamespace(objs={}, _wait=lambda done, timeout: done()))
        world.gossip_select = Mock(side_effect=lambda *args: dialogue.receive_close(world))
        dialogue.receive_menu(world, {"guid": GUID, "menu": 5, "text": 0, "quests": [],
                                      "options": [{"id": 7, "text": "Done", "coded": False, "money": 0}]})
        with self.assertRaisesRegex(ValueError, "menu changed"):
            dialogue.execute(world, BitWriter, None, "gossip-choose", "gossip-choose 7 revision=0")
        world.gossip_select.assert_not_called()
        dialogue.execute(world, BitWriter, None, "gossip-choose", "gossip-choose 7 revision=1")
        world.gossip_select.assert_called_once_with(7, GUID, 5, "")
        self.assertIsNone(world.gossip)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["option_id"]), ("closed", 7))

    def test_priced_choice_previews_guards_and_observes_a_delayed_charge(self):
        dialogue = gossip.Conversation()
        balance = [300]
        play = SimpleNamespace(objs={}, money_copper=lambda: balance[0])
        world = SimpleNamespace(gossip=None, emit=Mock(), pump=Mock(), play=play, gossip_select=Mock())
        menu = {"guid": GUID, "menu": 5, "text": 0, "quests": [], "options": [
            {"id": 7, "text": "Open", "coded": True, "money": 175, "box": "Pay the fee?"}]}
        dialogue.receive_menu(world, menu)

        def run(suffix):
            dialogue.execute(world, BitWriter, None, "gossip-choose", "gossip-choose 7 " + suffix)
            return json.loads(world.emit.call_args.kwargs["data"])

        preview = run("preview=1")
        self.assertEqual((preview["status"], preview["payment"]["quoted_copper"]), ("preview", 175))
        self.assertEqual(preview["payment"]["confirmation_prompt"], "Pay the fee?")
        self.assertEqual(run("cost=174 code=key")["reason"], "cost_changed")
        balance[0] = 100
        self.assertEqual(run("cost=175 code=key")["reason"], "insufficient_money")
        self.assertIs(world.gossip, menu)
        world.gossip_select.assert_not_called()

        def wait(done, timeout):
            self.assertFalse(done())
            balance[0] = 125
            return done()

        balance[0] = 300
        play._wait = wait
        result = run("cost=175 code=key")
        self.assertTrue(result["sent"])
        self.assertEqual(result["status"], "unconfirmed")
        self.assertEqual((result["payment"]["status"], result["payment"]["observed_change_copper"]),
                         ("matched", -175))
        world.gossip_select.assert_called_once_with(7, GUID, 5, "key")

    def test_quest_observation_can_follow_the_menu_close(self):
        for credit in (True, False):
            with self.subTest(credit=credit):
                dialogue = gossip.Conversation()
                objective = {"id": 200, "type": 0, "storage": 0, "object": 42, "amount": 1}
                log = {101: {"counts": [0]}}
                play = SimpleNamespace(objs={}, quest_status=lambda _: "incomplete", quest_log=lambda: log)
                discovery = SimpleNamespace(quest=lambda *_: {"found": True, "objectives": [objective]})
                world = SimpleNamespace(gossip=None, emit=Mock(), pump=Mock(), play=play, quest_discovery=discovery)
                world.gossip_select = Mock(side_effect=lambda *args: dialogue.receive_close(world))
                dialogue.receive_menu(world, {"guid": GUID, "menu": 5, "text": 0, "quests": [],
                                              "options": [{"id": 7, "text": "Clue", "coded": False, "money": 0}]})

                def wait(done, timeout):
                    self.assertEqual(timeout, 3)
                    self.assertFalse(done())
                    if credit:
                        log[101]["counts"][0] = 1
                    return done()

                play._wait = wait
                line = "gossip-choose 7 quest=101 wait=3"
                dialogue.execute(world, BitWriter, None, "gossip-choose", line)
                result = json.loads(world.emit.call_args.kwargs["data"])
                self.assertEqual(result["status"], "closed")
                self.assertEqual(result["quest_progress"]["status"], "changed" if credit else "unchanged")
                before, after = (result["quest_progress"][key]["objectives"][0] for key in ("before", "after"))
                self.assertEqual((before["progress"], after["progress"]), (0, int(credit)))
                world.gossip_select.assert_called_once_with(7, GUID, 5, "")

    def test_quest_lookup_cannot_send_a_choice_from_a_replaced_menu(self):
        dialogue = gossip.Conversation()
        world = SimpleNamespace(gossip=None, emit=Mock(), gossip_select=Mock(),
                                play=SimpleNamespace(objs={}, quest_log=lambda: {101: {}}))
        menu = {"guid": GUID, "menu": 5, "text": 0, "quests": [],
                "options": [{"id": 7, "text": "Clue", "coded": False, "money": 0}]}
        dialogue.receive_menu(world, menu)

        def lookup(*_):
            dialogue.receive_menu(world, dict(menu, menu=6))
            return {"found": True, "objectives": []}

        world.quest_discovery = SimpleNamespace(quest=lookup)
        line = "gossip-choose 7 revision=1 quest=101"
        with self.assertRaisesRegex(ValueError, "menu changed"):
            dialogue.execute(world, BitWriter, None, "gossip-choose", line)
        world.gossip_select.assert_not_called()
