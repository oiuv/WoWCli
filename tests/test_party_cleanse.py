import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import dispels


HEALER, ALLY, GUEST = 11, 22, 33
MAGIC, POISON, CURSE = 116, 118253, 1490
PURIFY, DETOX, REMOVE_CURSE = 527, 115450, 475


class PartyCleanseTests(unittest.TestCase):
    def setUp(self):
        play = self.play = Mock(spellbook_seen=True, known_spells={PURIFY, DETOX}, pending_worldport=None)
        play.is_dead.return_value = False
        play.on_taxi.return_value = False
        play.objs = {guid: Mock(guid=guid, kind="player", entry=0, combat_reach=1.5,
                                position=Mock(return_value=(13, 0, 0)), alive=Mock(return_value=True))
                     for guid in (HEALER, ALLY, GUEST)}
        play.me.return_value = play.objs[HEALER]
        self.rows = []
        self.baseline = True
        play.combat.snapshot.side_effect = lambda guid: {"auras": self.rows, "aura_baseline_received": self.baseline}
        play.combat.blocking_cooldown.return_value = None
        catalog = Mock(direct_dispels={PURIFY: [(38, 21, 1)], DETOX: [(38, 21, 1), (38, 21, 4)],
                                       REMOVE_CURSE: [(38, 21, 2)], 30449: [(126, 6, 1)]})
        catalog.lookup.side_effect = lambda kind, spell: {"name": str(spell)}
        catalog.spell_dispel_type.side_effect = {MAGIC: 1, POISON: 4, CURSE: 2}.get
        catalog.spell_details.return_value = {"range": {"id": 5, "type": 0, "friendly": {"min": 0, "max": 40}}}
        self.client = SimpleNamespace(play=play, char_guid=HEALER, pos=(0, 0, 0),
                                      _mguid=lambda: HEALER, client_catalog=catalog, casts=Mock(),
                                      resolve_target={"Ally": ALLY, "Guest": GUEST}.get,
                                      party=SimpleNamespace(group={"members": [{"guid": str(ALLY)}]}))
        self.client.casts.run.return_value = {"status": "executed"}
        self.dispels = dispels.Dispels()

    def aura(self, spell, harmful=True):
        self.rows.append({"spell_id": spell, "flags": 16 if harmful else 2, "caster_guid": str(GUEST), "remaining_ms": 9000})

    def cleanse(self, *args):
        return self.dispels.cleanse(self.client, list(args))

    def test_preview_selects_the_appropriate_friendly_spell(self):
        self.aura(POISON)
        self.aura(CURSE)
        result = self.cleanse("Ally", "preview=1")
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["spell_id"], DETOX)
        self.assertEqual(result["choices"][0]["eligible_aura_ids"], [POISON])
        self.client.casts.run.assert_not_called()

    def test_detox_requires_internal_medicine_to_offer_a_magic_dispel(self):
        self.play.known_spells = {DETOX, 30449}
        self.aura(MAGIC)
        self.assertEqual(self.cleanse("Ally", "preview=1")["status"], "no_matching_spell")
        self.play.known_spells.add(dispels.INTERNAL_MEDICINE)
        self.assertEqual(self.cleanse("Ally", "preview=1")["spell_id"], DETOX)

    def test_skips_helpful_or_unobserved_effects_and_outsiders(self):
        self.aura(MAGIC, harmful=False)
        self.assertEqual(self.cleanse("Ally", f"aura={MAGIC}")["status"], "absent")
        self.baseline = False
        self.assertEqual(self.cleanse("Ally")["status"], "not_observed")
        self.assertEqual(self.cleanse("Guest")["status"], "outside_group")
        self.client.casts.run.assert_not_called()

    def test_selects_ready_spell_and_preserves_range_gate(self):
        self.aura(MAGIC)
        self.aura(CURSE)
        self.play.known_spells.add(REMOVE_CURSE)
        self.play.combat.blocking_cooldown.side_effect = lambda _, spell_id, **kwargs: (
            {"remaining_ms": 600} if spell_id == PURIFY else None)
        self.assertEqual(self.cleanse("Ally", "preview=1")["spell_id"], REMOVE_CURSE)
        self.play.objs[ALLY].position.return_value = (100, 0, 0)
        self.assertEqual(self.cleanse("Ally")["status"], "out_of_range")
        self.client.casts.run.assert_not_called()

    def test_explicit_aura_requires_a_matching_server_removal(self):
        self.aura(MAGIC)

        def other(*args, **kwargs):
            self.dispels.observe({"status": "dispelled", "caster_guid": str(HEALER), "target_guid": str(ALLY),
                                  "spell_id": PURIFY, "aura_ids": [POISON]})

        self.play._wait.side_effect = other
        result = self.cleanse("Ally", f"aura={MAGIC}")
        self.assertEqual(result["status"], "other_aura")
        self.assertEqual(result["logs"][0]["aura_ids"], [POISON])
        self.client.casts.run.assert_called_once_with(self.client, PURIFY, ALLY, 3.0)
