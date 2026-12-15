import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import mage_travel
from wowcli.gameplay.mage_destinations import ROUTES


SHATTRATH = next(route for route in ROUTES if route.teleport == 33690)
CHAR = 10
OWNER = 24
OWNER_FIELD = 12


class MageTravelTests(unittest.TestCase):
    def setUp(self):
        play = Mock(char_class=mage_travel.MAGE, known_spells={33690, 33691}, spellbook_seen=True,
                    pending_worldport=None, teleport_arrival=None, own_spline=None)
        play.is_dead.return_value = False
        play.on_taxi.return_value = False
        play.combat.blocking_cooldown.return_value = None
        play.objs = {}
        self.world = SimpleNamespace(play=play, char_guid=CHAR, map_id=0, pos=(1, 2, 3),
                                     party=SimpleNamespace(group=None), on_transport=False,
                                     client_catalog=Mock(lookup=Mock(return_value=None)),
                                     casts=Mock(), gameobject_use=Mock(), _mguid=lambda: CHAR)

    def test_routes_are_unique_by_spell_and_portal_entry(self):
        for attribute in ("teleport", "portal", "entry"):
            with self.subTest(attribute=attribute):
                self.assertEqual(len(ROUTES), len({getattr(route, attribute) for route in ROUTES}))

    def test_learned_faction_variant_and_personal_portal_landings(self):
        world = self.world
        personal = mage_travel._cast(world, OWNER_FIELD, "teleport", "shattrath", True, 2)
        portal = mage_travel._cast(world, OWNER_FIELD, "portal", "shattrath", True, 2)
        self.assertEqual(personal["spell_id"], 33690)
        self.assertEqual(portal["spell_id"], 33691)
        self.assertNotEqual(personal["destination"]["position"], portal["destination"]["position"])
        world.play.known_spells.add(35715)
        result = mage_travel._cast(world, OWNER_FIELD, "teleport", "shattrath", True, 2)
        self.assertEqual(result["status"], "ambiguous_destination")
        world.casts.run.assert_not_called()

    def test_creating_a_portal_requires_a_new_own_object(self):
        world = self.world
        existing = self.portal(30, CHAR)
        new = self.portal(31, CHAR)
        foreign = self.portal(32, OWNER)
        world.play.objs = {30: existing}
        world.play.objects_of.return_value = [existing, foreign]
        world.casts.run.return_value = {"status": "executed", "spell_id": 33691}

        def place(ready, timeout):
            self.assertFalse(ready())
            world.play.objects_of.return_value.append(new)
            self.assertTrue(ready())

        world.play._wait.side_effect = place
        result = mage_travel._cast(world, OWNER_FIELD, "portal", "33691", False, 2)
        self.assertEqual(result["status"], "portal_opened")
        self.assertEqual(result["portal"]["guid"], "31")

    def test_party_use_confirms_the_portal_landing_without_mage_spells(self):
        world = self.world
        world.play.char_class = 5
        world.play.known_spells.clear()
        world.play.objs = {30: self.portal(30, OWNER)}
        denied = mage_travel._use(world, OWNER_FIELD, "30", False, 2)
        self.assertEqual(denied["status"], "outside_group")
        world.gameobject_use.assert_not_called()
        world.party.group = {"members": [{"guid": str(OWNER)}]}

        def land(ready, timeout):
            self.assertFalse(ready())
            world.play.pending_worldport = {"map_id": 530}
            world.play.teleport_arrival = dict(SHATTRATH.portal_landing._asdict(), kind="cross_map")
            world.map_id = 530
            self.assertFalse(ready())
            world.play.pending_worldport = None
            self.assertTrue(ready())

        world.play._wait.side_effect = land
        arrived = mage_travel._use(world, OWNER_FIELD, "30", False, 2)
        self.assertEqual(arrived["status"], "arrived")
        self.assertEqual(arrived["arrival"]["position"], SHATTRATH.portal_landing.position)
        world.gameobject_use.assert_called_once_with(30)

    def portal(self, guid, owner):
        return Mock(guid=guid, kind="go", go_type=22, entry=SHATTRATH.entry, go_flags=0,
                    u64=Mock(return_value=owner), position=Mock(return_value=self.world.pos))
