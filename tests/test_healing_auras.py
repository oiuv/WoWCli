import unittest
from types import SimpleNamespace

from wowcli.gameplay.healing_auras import HealingAuras


def aura(caster, charges):
    return {"spell_id": 41635, "caster_guid": str(caster), "remaining_ms": None, "stacks_or_charges": charges}


class HealingAurasTests(unittest.TestCase):
    def test_history_tracks_only_own_auras_and_heals(self):
        track = HealingAuras("prayer-of-mending")
        initial = {0: (1, aura(1, 5)), 1: (1, aura(3, 5))}
        bounce = {2: (2, aura(1, 4))}
        track.observe_auras(1, 2, {}, initial)
        track.observe_auras(1, 2, initial, initial)
        track.observe_auras(1, 2, initial, {1: initial[1]})
        track.observe_auras(1, 1, {}, bounce)
        track.observe_heal(1, {"sequence": 57, "source_guid": "3", "target_guid": "2", "spell_id": 33110})
        track.observe_heal(1, {"sequence": 58, "source_guid": "1", "target_guid": "2", "spell_id": 33110,
                               "type": "heal", "effective_amount": 500, "overheal": 0, "absorbed": 0})
        world = SimpleNamespace(char_guid=1, play=SimpleNamespace(
            objs={1: object(), 2: object()}, combat=SimpleNamespace(auras={1: bounce, 2: {1: initial[1]}})))
        result = track._snapshot(world, 1)
        self.assertEqual([(x["target_guid"], x["charges"]) for x in result["carriers"]], [("1", 4)])
        self.assertEqual([(event["sequence"], event["type"]) for event in result["events"]],
                         [(2, "aura"), (3, "aura"), (4, "heal")])
        self.assertEqual(result["events"][-1]["combat_sequence"], 58)
        self.assertEqual(result["healing"]["effective_amount"], 500)

    def test_expired_history_reports_a_gap_and_keeps_the_latest_sequence(self):
        track = HealingAuras("prayer-of-mending")
        for number in range(130):
            track.observe_auras(1, 2, {}, {0: (number, aura(1, 5))})
        world = SimpleNamespace(char_guid=1, play=SimpleNamespace(
            objs={}, combat=SimpleNamespace(auras={2: {0: (1, aura(1, 5))}})))
        result = track._snapshot(world, 1)
        self.assertFalse(result["history_complete"])
        self.assertEqual(result["last_sequence"], 130)
        self.assertEqual(result["events"][0]["sequence"], 3)
        self.assertEqual(result["carriers"], [])

    def test_shield_history_is_independent_of_prayer_of_mending(self):
        track = HealingAuras("earth-shield")
        first = {0: (1, dict(aura(1, 9), spell_id=974))}
        second = {0: (2, dict(aura(1, 8), spell_id=974))}
        track.observe_auras(1, 2, {}, first)
        track.observe_auras(1, 2, first, second)
        track.observe_auras(1, 3, {}, {0: (2, aura(1, 5))})
        track.observe_heal(1, {"sequence": 21, "source_guid": "1", "target_guid": "2", "spell_id": 33110})
        track.observe_heal(1, {"sequence": 22, "source_guid": "1", "target_guid": "2", "spell_id": 379})
        self.assertEqual([(event["spell_id"], event.get("charges")) for event in track.events],
                         [(974, 9), (974, 8), (379, None)])
        self.assertEqual(track.events[1]["action"], "charges_changed")

    def test_beacon_history_keeps_transfers_to_the_previous_target_after_replacement(self):
        track = HealingAuras("beacon-of-light")
        marker = {0: (1, dict(aura(1, 0), spell_id=53563))}
        track.observe_auras(1, 2, {}, marker)
        track.observe_heal(1, {"sequence": 12, "source_guid": "1", "target_guid": "2", "spell_id": 53652,
                               "type": "heal", "effective_amount": 500, "overheal": 0, "absorbed": 0})
        track.observe_auras(1, 2, marker, {})
        track.observe_auras(1, 3, {}, marker)
        track.observe_heal(1, {"sequence": 13, "source_guid": "5", "target_guid": "3", "spell_id": 53652})
        world = SimpleNamespace(char_guid=1, play=SimpleNamespace(
            objs={2: object(), 3: object()}, combat=SimpleNamespace(auras={3: marker})))
        result = track._snapshot(world, 0)
        self.assertEqual([row["target_guid"] for row in result["carriers"]], ["3"])
        self.assertNotIn("charges", result["carriers"][0])
        self.assertEqual([row["target_guid"] for row in result["events"] if row["type"] == "heal"], ["2"])
        self.assertEqual(result["healing"]["effective_amount"], 500)
