import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.cli import ByteReader, packed_guid
from wowcli.gameplay import gossip, respec, talents


GUID = 0xF130000044002202


def packet(kind):
    return bytes.fromhex("6d 23 03") + bytes([kind]) + bytes.fromhex("f0 45 31 10 27 00 00")


class TrainerResetTests(unittest.TestCase):
    def setUp(self):
        self.conversation = gossip.Conversation()
        self.money = 50000
        self.trainer = SimpleNamespace(position=lambda: (0, 0, 0))
        self.play = SimpleNamespace(
            talent_layout=self.layout(), objs={GUID: self.trainer}, is_dead=lambda: False,
            in_combat=lambda: False, vehicle=None, on_taxi=lambda: False,
            pending_worldport=None, money_copper=lambda: self.money,
            _wait=lambda done, timeout: done(),
        )
        self.world = SimpleNamespace(play=self.play, send_packet=Mock(), wild_battle=SimpleNamespace(active=False),
                                     pos=(2, 0, 0), emit=Mock(), gossip=None, pump=Mock())

    @staticmethod
    def layout(spec=71, selected=(16035,), group=1):
        return talents.TalentLayout(group, (talents.TalentGroup(73, (15775,), (0,) * 6),
                                           talents.TalentGroup(spec, selected, (0, 489, 0, 0, 0, 0))))

    def quote(self, kind=0, source=GUID):
        def send():
            self.conversation.receive_close(self.world)
            self.conversation.receive_reset_quote(self.world, ByteReader(packet(kind)))

        return self.conversation._request(self.world, None, None, source, send)

    def confirm(self, arguments="talents 10000"):
        self.conversation.execute(self.world, None, packed_guid, "respec-confirm", "respec-confirm " + arguments)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_trainer_quote_must_match_an_active_conversation(self):
        self.conversation.receive_reset_quote(self.world, ByteReader(packet(0)))
        self.assertIsNone(self.conversation.reset_quote)
        self.assertNotIn("quote", self.quote(source=GUID + 1))
        with self.assertRaisesRegex(ValueError, "trainer"):
            self.confirm()
        for body in (packet(2), packet(1) + bytes(1)):
            with self.assertRaises(ValueError):
                respec.decode_quote(ByteReader(body))
        reply = self.quote(1)
        self.assertEqual((reply["window"], reply["quote"]["kind"], reply["quote"]["cost_copper"]),
                         ("respec", "specialization", 10000))
        self.assertEqual(reply["quote"]["trainer_guid"], str(GUID))
        self.conversation._request(self.world, None, None, GUID, lambda: None)
        self.assertIsNone(self.conversation.reset_quote)

    def test_rejects_wrong_type_or_price_stale_layout_and_remote_trainer(self):
        self.quote()
        for bad in ("talents", "talents -1", "spec 10000", "talents 10000 1"):
            with self.assertRaisesRegex(ValueError, "usage"):
                self.confirm(bad)
        for mismatch in ("talents 1000", "specialization 10000"):
            self.assertEqual(self.confirm(mismatch)["status"], "quote_mismatch")
        self.play.talent_layout = self.layout(group=0)
        self.assertEqual(self.confirm()["status"], "talents_changed")
        self.quote()
        self.world.pos = (80, 0, 0)
        self.assertEqual(self.confirm()["status"], "trainer_unavailable")
        self.world.send_packet.assert_not_called()

    def test_do_not_bill_empty_talents_or_attempt_if_short_on_money(self):
        self.play.talent_layout = self.layout(selected=())
        self.quote()
        self.assertEqual(self.confirm()["status"], "already_empty")
        self.money = 9900
        self.quote(1)
        self.assertEqual(self.confirm("specialization 10000")["status"], "insufficient_funds")
        self.world.send_packet.assert_not_called()

    def test_reset_is_one_shot_and_preserves_the_other_selection(self):
        for kind, label in enumerate(respec.KINDS):
            self.play.talent_layout = self.layout()
            self.quote(kind)

            def respond(opcode, payload):
                self.assertEqual(opcode, 0x0275)
                self.assertEqual(payload, bytes([kind]) + bytes.fromhex("b6 23 45 03 f0 31"))
                self.play.talent_layout = self.layout(spec=0) if kind else self.layout(selected=())
                self.money -= 10000

            self.world.send_packet.side_effect = respond
            result = self.confirm(label + " 10000")
            self.assertEqual((result["status"], result["group"], result["spent_copper"]), ("reset", 1, 10000))
            with self.assertRaisesRegex(ValueError, "trainer"):
                self.confirm(label + " 10000")
        self.assertEqual(self.world.send_packet.call_count, 2)

    def test_wait_for_both_layout_and_actual_charge(self):
        for layout, cost in [(self.layout(), 10000), (self.layout(selected=()), 0),
                             (self.layout(spec=0, selected=()), 10000)]:
            self.play.talent_layout = self.layout()
            self.quote()

            def respond(opcode, payload):
                self.play.talent_layout = layout
                self.money -= cost

            self.world.send_packet.side_effect = respond
            self.assertEqual(self.confirm()["status"], "unconfirmed")
