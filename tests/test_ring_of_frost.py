import time
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import ring_of_frost


OWNER_FIELDS = (1, 2)
FACTION = 3


def creature(guid, x, y=0, z=0, entry=94, owner=0, faction=2):
    fields = {OWNER_FIELDS[0]: owner, FACTION: faction}
    return SimpleNamespace(guid=guid, kind="unit", entry=entry, position=lambda: (x, y, z),
                           alive=lambda: True, attackable=lambda: True,
                           u64=lambda field: fields.get(field, 0), u32=lambda field: fields.get(field, 0))


class RingOfFrostTests(unittest.TestCase):
    def setUp(self):
        me = creature(1, 0, faction=1)
        self.play = Mock(objs={2: creature(2, 5), 3: creature(3, 0), 4: creature(4, 9),
                               5: creature(5, 5, z=5.01), 6: creature(6, 5, faction=1)},
                         known_spells={113724}, pending_worldport=None)
        self.play.me.return_value = me
        self.play.is_dead.return_value = self.play.on_taxi.return_value = False
        self.play.combat.auras = {}
        self.play.combat.snapshot.side_effect = lambda guid: {
            "auras": [aura for _, aura in self.play.combat.auras.get(guid, {}).values()]}
        self.play.combat.blocking_cooldown.return_value = None
        self.play._wait.side_effect = lambda check, timeout, step: check()
        self.log = SimpleNamespace(sequence=5, events=deque(), summons={})
        self.world = SimpleNamespace(play=self.play, char_guid=1, pos=(0, 0, 0), map_id=0, _mguid=lambda: 1,
                                     client_catalog=None, casts=Mock(), combat_log=self.log)

    def test_preview_checks_annulus_and_height_without_a_cast(self):
        outcome = ring_of_frost._run(self.world, "place", (0, 0, 0), None, True, 7, OWNER_FIELDS, FACTION)
        self.assertEqual([row["guid"] for row in outcome["candidates"]], ["2"])
        self.assertEqual(ring_of_frost._band((0, 0, 0), (7.25, 0, 5)), (7.25, 5))
        self.assertEqual(ring_of_frost._band((0, 0, 0), (4, 0, -5)), (4, 5))
        self.world.casts.run.assert_not_called()

    def test_preview_excludes_static_allies_unless_the_observed_reaction_changes(self):
        self.play.objs[7] = creature(7, -6, faction=11)
        self.world.client_catalog = SimpleNamespace(
            faction_templates_friendly=lambda own, other: other in (own, 11),
            vendor_faction=lambda template: 72 if template == 11 else 1,
        )
        self.world.reputation = SimpleNamespace(reactions={}, for_faction=lambda world, faction: {"at_war": False})
        first = ring_of_frost._run(self.world, "place", None, None, True, 7, OWNER_FIELDS, FACTION)
        self.assertEqual([row["guid"] for row in first["candidates"]], ["2"])
        self.world.reputation.reactions[72] = 2
        forced = ring_of_frost._run(self.world, "place", None, None, True, 7, OWNER_FIELDS, FACTION)
        self.assertEqual([row["guid"] for row in forced["candidates"]], ["2", "7"])

    def test_accepts_fresh_own_aura_and_retains_separate_immunity(self):
        self.play.objs[7] = creature(7, -6)
        self.play.objs[30] = creature(30, 0, entry=44199, owner=1)

        def cast(*args, **kwargs):
            self.play.objs[31] = creature(31, 0, entry=44199, owner=8)
            self.play.objs[32] = creature(32, 0, entry=44199, owner=1)
            stamp = time.monotonic()
            freeze = {"spell_id": 82691, "slot": 0, "caster_guid": "1", "remaining_ms": 10000}
            self.play.combat.auras[2] = {0: (stamp, freeze)}
            self.play.combat.auras[3] = {0: (stamp, dict(freeze, caster_guid="8"))}
            self.log.events.append({"type": "miss", "sequence": 6, "source_guid": "1",
                                    "target_guid": "7", "spell_id": 82691, "reason_name": "IMMUNE"})
            return {"status": "executed"}

        self.world.casts.run.side_effect = cast
        outcome = ring_of_frost._run(self.world, "place", None, None, False, 7, OWNER_FIELDS, FACTION)

        self.assertEqual(outcome["status"], "partially_frozen")
        self.assertEqual(outcome["ring"]["guid"], "32")
        self.assertEqual([row["guid"] for row in outcome["candidates"]], ["2", "7"])
        self.assertEqual([row["guid"] for row in outcome["frozen"]], ["2"])
        self.assertEqual([row["reason_name"] for row in outcome["misses"]], ["IMMUNE"])
        self.assertEqual(outcome["unconfirmed_guids"], [])
