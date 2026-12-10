import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import bonus_roll_data
from wowcli.cli import ByteReader, run_verb
from wowcli.gameplay import bonus_rolls


class BonusRollTests(unittest.TestCase):
    def setUp(self):
        self.caster = str((0xF15 << 52) | (69465 << 32) | 1)
        self.aura = {"spell_id": 139674, "caster_guid": self.caster, "remaining_ms": 60000}
        self.offers = {
            139674: [{"source_entry": 69465, "currency_id": 752,
                      "source_kind": "unit", "name": "Jin'rokh the Breaker"}],
        }
        self.balance, self.update, self.money = 2, 0, 500
        self.bag = []
        self.world = SimpleNamespace(
            bonus_rolls=bonus_rolls.BonusRolls(), char_guid=42, events=[], emit=Mock(),
            client_catalog=SimpleNamespace(bonus_roll_templates=self.offers, bonus_roll_trigger=lambda aura: 139673),
            play=SimpleNamespace(pending_worldport=None, combat=SimpleNamespace(auras={}), objs={},
                                 inventory=lambda: self.bag, money_copper=lambda: self.money),
            currency_wallet=SimpleNamespace(observation=lambda currency: (self.balance, self.update)),
            instance_progress=SimpleNamespace(visit_token=object(), observe_loot=Mock()),
            cast=Mock(),
        )

    def test_export_preserves_sources_that_share_an_aura(self):
        exported = bonus_roll_data.export_templates([
            b"INSERT INTO `bonus_loot_template` VALUES "
            b"(71952,148317,776,0,0,'LOOT_SOURCE_CREATURE','Chi-Ji'),"
            b"(71953,148317,776,0,0,'LOOT_SOURCE_CREATURE','Xuen');",
        ])
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            self.assertIsNone(bonus_roll_data.load_templates(directory))
            (directory / bonus_roll_data.FILENAME).write_text(json.dumps(exported), encoding="utf-8")
            rows = bonus_roll_data.load_templates(directory)[148317]
        self.assertEqual([row["source_entry"] for row in rows], [71952, 71953])

    def test_bonus_toast_distinguishes_personal_loot_from_bonus_loot(self):
        item = struct.pack("<7IB", 0, 0, 0, 12, 94508, 257, 0, 1)
        self.assertIsNone(bonus_rolls.decode_reward(ByteReader(b"\x00" + item)))
        self.assertEqual(bonus_rolls.decode_reward(ByteReader(b"\x80" + item)),
                         {"kind": "items", "entry": 94508, "count": 1})
        self.assertEqual(bonus_rolls.decode_reward(ByteReader(b"\xe0" + struct.pack("<IB", 1234, 1))),
                         {"kind": "money", "received_copper": 1234})

    def test_expired_and_unobserved_offers_do_not_send_a_cast(self):
        self.world.play.combat.auras[42] = {7: (time.monotonic() - 65, self.aura)}
        run_verb(self.world, None, "bonus-roll 1 confirm=1", strict=True)
        self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"])["status"], "not_offered")
        self.world.cast.assert_not_called()

    def test_world_transfer_discards_offers_from_the_previous_map(self):
        tracker = self.world.bonus_rolls
        self.world.play.combat.auras[42] = {7: (time.monotonic() - 1, self.aura)}
        tracker.observe_auras(self.world)
        self.assertIn(7, tracker.active)
        tracker.leave_map()

        tracker.observe_auras(self.world)
        self.assertEqual(tracker.active, {})
        run_verb(self.world, None, "bonus-roll 1 confirm=1", strict=True)
        self.world.cast.assert_not_called()

    def test_reward_toast_and_deduction_require_actual_copper_in_wallet(self):
        tracker = self.world.bonus_rolls
        self.world.play.combat.auras[42] = {7: (time.monotonic(), self.aura)}
        tracker.observe_auras(self.world)
        offer = tracker.active[7]
        token = self.world.instance_progress.visit_token
        tracker.pending = dict(offer=offer, balance=2, currency_update=0, money=500, visit=token, reward=None)
        toast = b"\xe0" + struct.pack("<IB", 1234, 1)
        tracker.receive(self.world, ByteReader(toast))
        self.balance, self.update = 1, 1
        tracker.check_receipt(self.world)
        self.world.instance_progress.observe_loot.assert_not_called()

        self.money += 1234
        tracker.check_receipt(self.world)
        tracker.check_receipt(self.world)
        receipt = dict(kind="money", received_copper=1234, status="received", source="bonus_roll",
                       offer_id=offer["offer_id"], source_guid=self.caster, source_entry=69465,
                       currency_id=752, currency_spent=1)
        self.world.instance_progress.observe_loot.assert_called_once_with(self.world, token, "money", [receipt])
