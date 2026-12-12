import json
import struct
import unittest
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, run_verb
from wowcli.gameplay import quest_choice


def packet(responses=(64, 65)):
    bits = BitWriter()
    bits.bits(6, 8)
    bits.bits(2, 20)
    data = bytearray()
    for index, response in enumerate(responses):
        bits.bit(response is not None)
        if response is None:
            continue
        bits.bit(False)
        bits.bits(index + 2, 25)
        bits.bit(True)
        for _ in range(index + 2):
            bits.bits(4, 3)
        bits.bits(1, 25)
        bits.bits(3, 2)
        bits.bits(1, 25)
        bits.bits(12, 4)
        bits.bits(0, 25)
        bits.bits(49, 6)
        bits.bits(5, 11)
        bits.bits(3, 9)
        data.extend(struct.pack("<IIIII", 2 - index, 120950, 95622, 2150, 1387))
        for number in range(index + 2):
            data.extend(struct.pack("<II", 390 + number, 60))
        data.extend(struct.pack("<Q3sI5sI", 2826000, b"PvE", 839172, b"route", response))
    return struct.pack("<I", 23) + bits.flush() + data + b"Choose"


class QuestChoiceTests(unittest.TestCase):
    def setUp(self):
        self.world = world = Mock(map_id=1064, pos=(1, 2, 3))
        world.play.is_dead.return_value = False
        world.play.nearest.return_value.position.return_value = (2, 2, 3)
        self.done = set()
        world.quest_progress.completed.side_effect = self.done.__contains__
        world.quest_choice = quest_choice.QuestChoice()
        world.quest_choice.receive(world, ByteReader(packet()))

    def result(self, line):
        run_verb(self.world, None, line, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_distinguishes_routes_despite_duplicate_labels(self):
        info = self.result("quest-choice")
        self.assertEqual(info["status"], "available")
        offer = info["offer"]
        self.assertEqual((offer["choice_id"], offer["prompt"]), (23, "Choose"))
        pve, pvp = offer["options"]
        self.assertEqual((pve["label"], pvp["label"]), ("PvE", "PvE"))
        self.assertEqual((pve["quest"], pvp["quest"]), (32260, 32261))
        self.assertTrue(pvp["flags_for_pvp"])
        self.assertEqual(pve["preview"]["item"]["count"], 2)
        self.assertEqual(pvp["preview"]["money_copper"], 2826000)
        self.assertEqual(len(pvp["preview"]["currencies"]), 3)
        self.world.send_packet.assert_not_called()

    def test_answer_waits_for_correct_daily_bit_and_consumes_offer(self):
        def wait(check, _timeout):
            self.assertFalse(check())
            self.done.add(32260)
            return check()

        self.world.play._wait.side_effect = wait
        self.assertEqual(self.result("quest-choice pve")["status"], "confirmed")
        self.world.send_packet.assert_called_once_with(0x0447, struct.pack("<II", 64, 23))
        self.assertEqual(self.result("quest-choice")["completed"]["route"], "pve")
        with self.assertRaisesRegex(ValueError, "already"):
            self.result("quest-choice pve")
        self.done.clear()
        self.assertEqual(self.result("quest-choice")["status"], "no_offer")

    def test_missing_template_and_explicit_horde_pvp(self):
        world = self.world
        world.quest_choice.receive(world, ByteReader(packet((None, 55))))
        for line in ("quest-choice pve", "quest-choice pvp", "quest-choice 55", "quest-choice pvp confirm=0"):
            with self.assertRaises(ValueError):
                self.result(line)
        world.send_packet.assert_not_called()
        world.play._wait.return_value = False
        world.quest_progress.completed.side_effect = lambda _: None
        result = self.result("quest-choice pvp confirm=1")
        self.assertEqual((result["status"], result["quest"], result["rewarded_bit"]), ("unconfirmed", 32258, None))
        world.send_packet.assert_called_once_with(0x0447, struct.pack("<II", 55, 23))
        with self.assertRaisesRegex(ValueError, "click"):
            self.result("quest-choice pvp confirm=1")

    def test_bad_or_distant_offer_is_not_actionable(self):
        world = self.world
        world.pos = (1, 2, 100)
        with self.assertRaisesRegex(ValueError, "click"):
            self.result("quest-choice pve")
        for data in (packet()[:-2], packet() + b"x", packet((54, 65)), packet((64, 64)), packet((None, None))):
            with self.assertRaises(ValueError):
                world.quest_choice.receive(world, ByteReader(data))
            self.assertIsNone(world.quest_choice.offer)
        world.send_packet.assert_not_called()
