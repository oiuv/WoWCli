import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import capacitor_totem


class CapacitorTotemTests(unittest.TestCase):
    def setUp(self):
        self.capacitor = capacitor_totem.CapacitorTotem()
        self.totem = {"guid": "91", "slot": 4, "spell_id": 108269}
        self.capacitor.observe_totem(self.totem)
        self.play = Mock(totems=Mock(), combat=Mock(), pending_worldport=None, talent_layout=None,
                         cast_control=SimpleNamespace(units={}),
                         objs={20: SimpleNamespace(kind="unit", entry=94, alive=lambda: True)})
        self.play.totems.slots = {4: (1.0, self.totem)}
        self.play.totems.place.return_value = {"status": "placed", "totem": self.totem}
        self.play.totems.describe.return_value = self.totem
        self.world = SimpleNamespace(play=self.play, map_id=0, char_guid=7)

    def discharge(self, caster, hits):
        self.capacitor.observe_spell({"caster_guid": caster, "spell_id": 118905,
                                     "server_time_ms": 6000, "hits": hits, "misses": []})

    def test_discharge_waits_for_own_aura_after_totem_is_removed(self):
        aura = {"spell_id": 118905, "caster_guid": "91", "remaining_ms": 4900}
        foreign = dict(aura, caster_guid="81")
        self.play.combat.snapshot.return_value = {"auras": []}

        def receive(done, wait, step):
            self.discharge("81", ["20"])
            self.play.totems.slots.clear()
            self.play.combat.snapshot.return_value = {"auras": [foreign]}
            self.assertFalse(done())
            self.discharge("91", ["20"])
            self.assertFalse(done())
            self.play.combat.snapshot.return_value = {"auras": [aura, foreign]}
            self.assertTrue(done())

        self.play._wait.side_effect = receive
        result = self.capacitor._place(self.world, False, 6, 6)
        self.assertEqual(result["phase"], "discharged")
        self.assertEqual(result["placement"]["guid"], "91")
        self.assertFalse(result["slot_current"])
        self.assertEqual(result["discharge"]["hits"], ["20"])
        self.assertEqual(result["targets"], [{"guid": "20", "entry": 94, "aura": aura}])

    def test_removed_without_a_matching_cast_remains_unconfirmed(self):
        self.play.totems.slots.clear()
        self.discharge("81", [])
        state = self.capacitor._state(self.world, [])
        self.assertEqual(state["phase"], "removed")
        self.assertIsNone(state["discharge"])

        self.discharge("91", [])
        state = self.capacitor._state(self.world, [])
        self.assertEqual(state["phase"], "discharged")
        self.assertEqual(state["targets"], [])

    def test_preview_uses_active_glyph_layout_without_receiving_a_passive_aura(self):
        self.play.talent_layout = SimpleNamespace(active_group=1, groups=[
            SimpleNamespace(glyph_ids=()), SimpleNamespace(glyph_ids=(215,)),
        ])
        self.play.totems.place.return_value = {"status": "ready", "request_sent": False}
        result = self.capacitor._place(self.world, True, 6, 6)
        self.assertEqual(result["nominal_charge_ms"], 3000)
        self.assertFalse(result["request_sent"])
