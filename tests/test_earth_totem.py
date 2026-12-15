import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import earth_totem


class EarthTotemTests(unittest.TestCase):
    def setUp(self):
        self.log = Mock()
        self.totem_book = Mock()
        self.totem = {"guid": "91", "slot": 2, "spell_id": 51485}
        captured = (1.0, self.totem)
        self.totem_book.slots = {2: captured}
        self.totem_book.last_created = {2: captured}
        self.totem_book.place.return_value = {"status": "placed", "totem": self.totem}
        self.totem_book.describe.return_value = self.totem
        self.play = Mock(totems=self.totem_book, combat=self.log,
                         objs={20: SimpleNamespace(kind="unit", entry=94, alive=lambda: True)},
                         pending_worldport=None)
        self.world = SimpleNamespace(play=self.play, map_id=0, char_guid=7)

    def test_placement_keeps_root_and_later_slow_separate(self):
        root = {"spell_id": 64695, "remaining_ms": 5000, "caster_guid": "91"}
        slow = {"spell_id": 116947, "remaining_ms": 5000, "caster_guid": "91"}
        other = dict(slow, caster_guid="55")

        def check_pulses(done, wait, step):
            self.log.snapshot.return_value = {"auras": [root, other]}
            self.assertFalse(done())
            self.log.snapshot.return_value = {"auras": [slow]}
            self.assertTrue(done())

        self.play._wait.side_effect = check_pulses
        result = earth_totem._place(self.world, False, 6, 5)
        self.assertEqual(result["effect_status"], "observed")
        target, = result["targets"]
        self.assertEqual(target["guid"], "20")
        self.assertEqual(target["auras"], {"root": root, "slow": slow})
        self.totem_book.place.assert_called_once_with(self.world, 2484, False, 6, 0)

    def test_state_identifies_lingering_effect_from_a_removed_totem(self):
        self.totem_book.slots.clear()
        self.log.snapshot.return_value = {"auras": [
            {"spell_id": 116946, "remaining_ms": 3000, "caster_guid": "91"},
            {"spell_id": 116947, "remaining_ms": 0, "caster_guid": "91"},
        ]}
        result = earth_totem._state(self.world)
        self.assertIsNone(result["totem"])
        self.assertEqual(result["last_control_guid"], "91")
        self.assertEqual(set(result["targets"][0]["auras"]), {"root_lockout"})
