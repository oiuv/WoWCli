import unittest

from wowcli.gameplay import atonement


def event(sequence, kind, spell, time_ms, *, method="spell", target="enemy", source="priest", amount=10):
    return {
        "sequence": sequence, "time_ms": time_ms, "type": kind, "spell_id": spell,
        "method": method, "source_guid": source, "target_guid": target, "amount": amount,
        "power_type": 0, "effective_amount": amount, "overheal": 0, "absorbed": 0,
    }


class AtonementLogTests(unittest.TestCase):
    def test_periodic_holy_fire_requires_a_fresh_direct_hit_to_the_requested_target(self):
        events = [
            event(1, "damage", 14914, 8, method="periodic"),
            event(2, "heal", 81751, 9, target="ally"),
            event(3, "damage", 14914, 11, method="periodic"),
            event(4, "heal", 81751, 13, target="ally"),
            event(5, "damage", 14914, 22),
            event(6, "heal", 94472, 25, target="priest"),
            event(7, "damage", 14914, 114, method="periodic", target="different"),
            event(8, "heal", 81751, 116, target="priest"),
            event(9, "damage", 14914, 222, method="periodic"),
            event(10, "heal", 81751, 226, target="ally"),
        ]
        result = atonement._match(events, 1, atonement.HOLY_FIRE, "enemy")
        self.assertEqual(result["links"], [{"damage_sequence": 5, "heal_sequence": 6},
                                          {"damage_sequence": 9, "heal_sequence": 10}])
        self.assertEqual([row["guid"] for row in result["healing"]["recipients"]], ["priest", "ally"])

    def test_ambiguous_and_expired_atonement_hits_do_not_claim_a_heal(self):
        events = [
            event(1, "damage", 47666, 100),
            event(2, "damage", 14914, 102, method="periodic"),
            event(3, "heal", 81751, 104, target="ally"),
            event(4, "damage", 47666, 1200),
            event(5, "heal", 81751, 1900, target="ally"),
        ]
        result = atonement._match(events, 0, atonement.PENANCE, "enemy")
        self.assertEqual([row["sequence"] for row in result["damage"]], [1, 4])
        self.assertEqual(result["links"], [])
        self.assertEqual([row["sequence"] for row in result["unmatched_heals"]], [3, 5])

    def test_solace_has_its_own_heal_family_and_reports_only_the_casters_mana(self):
        events = [
            event(1, "damage", 14914, 10, method="periodic"),
            event(2, "damage", 129250, 11),
            event(3, "heal", 140816, 12, target="ally"),
            event(4, "heal", 81751, 13, target="ally"),
            event(5, "energize", 129253, 14, target="priest", amount=3000),
            event(6, "energize", 129253, 15, target="priest", source="other"),
            event(7, "energize", 129253, 16, target="ally"),
            event(8, "damage", 129250, 150, method="periodic"),
            event(9, "heal", 140815, 152, target="priest"),
        ]
        eligible = [row for row in events if atonement._event(row, "priest")]
        result = atonement._match(eligible, 1, atonement.SOLACE, "enemy")
        self.assertEqual(result["links"], [{"damage_sequence": 2, "heal_sequence": 3},
                                          {"damage_sequence": 8, "heal_sequence": 9}])
        self.assertEqual(result["mana_restored"], 3000)
        self.assertEqual([row["sequence"] for row in result["energizes"]], [5])
