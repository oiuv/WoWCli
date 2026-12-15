import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay import demonic_gateway as gateway


FIELDS = gateway.Fields(cli.UF_UNIT_SUMMONED_BY, cli.UF_UNIT_CREATED_BY, cli.UF_UNIT_NPC_FLAGS)
ACTOR = 42
OWNER = 90


def unit(guid, entry, owner, x):
    return Mock(guid=guid, entry=entry, kind="unit", alive=Mock(return_value=True),
                position=Mock(return_value=(x, 10, 20)),
                u64=Mock(side_effect=lambda field: owner if field == FIELDS.summoner else 0),
                u32=Mock(return_value=gateway.SPELLCLICK))


class DemonicGatewayTests(unittest.TestCase):
    def setUp(self):
        self.purple = unit(1, gateway.PURPLE, OWNER, 0)
        self.green = unit(2, gateway.GREEN, OWNER, 28)
        self.endpoints = [self.purple, self.green, unit(3, gateway.GREEN, 91, 60)]
        self.auras = {1: [{"spell_id": 113915, "remaining_ms": None},
                         {"spell_id": 113917, "remaining_ms": None}]}
        play = Mock(own_spline=None, pending_worldport=None, pos_corrected=5)
        play.objs = {obj.guid: obj for obj in self.endpoints}
        play.is_dead.return_value = False
        play.on_taxi.return_value = False
        play.objects_of.side_effect = lambda entry, _: [obj for obj in self.endpoints if obj.entry == entry]
        play.combat.snapshot.side_effect = lambda guid: {"auras": self.auras.get(guid, []),
                                                        "aura_baseline_received": True}
        self.world = SimpleNamespace(play=play, char_guid=ACTOR, map_id=0, pos=(1, 10, 20),
                                     on_transport=False, party=SimpleNamespace(group=None),
                                     combat_log=SimpleNamespace(summons={}),
                                     spellclick=Mock(), _mguid=lambda: ACTOR, emit=Mock())
        self.world.party.group = {"members": [{"guid": str(OWNER), "name": "Warlock"}]}

    def test_pair_uses_only_the_other_endpoint_from_the_same_owner(self):
        self.assertIs(gateway._pair(self.world, self.purple, FIELDS), self.green)
        self.assertEqual(gateway._charges(self.world, self.purple), 3)

        self.endpoints.remove(self.green)
        result = gateway._use(self.world, FIELDS, self.purple.guid, False, 1)
        self.assertEqual(result["status"], "pair_unconfirmed")
        self.world.spellclick.assert_not_called()

    def test_summon_observations_pair_endpoints_with_hidden_owner_fields(self):
        self.purple.u64.side_effect = self.green.u64.side_effect = lambda field: 0
        self.world.combat_log.summons = {1: (OWNER, 113890), 2: (OWNER, 113886)}
        self.assertIs(gateway._pair(self.world, self.purple, FIELDS), self.green)
        self.world.combat_log.summons[2] = (OWNER, 113890)
        self.assertIsNone(gateway._pair(self.world, self.purple, FIELDS))

    def test_late_observer_can_specify_the_exit_without_inferring_an_owner(self):
        self.purple.u64.side_effect = self.green.u64.side_effect = lambda field: 0
        unpaired = gateway._use(self.world, FIELDS, 1, True, 1)
        checked = gateway._use(self.world, FIELDS, 1, True, 1, 2)
        self.assertEqual(unpaired["status"], "owner_unconfirmed")
        self.assertEqual(checked["status"], "ready")
        self.assertEqual(checked["pair_source"], "requested")
        self.assertIsNone(checked["source"]["group_access"])
        self.world.spellclick.assert_not_called()

    def test_preview_and_out_of_group_request_do_not_click(self):
        cli.run_verb(self.world, SimpleNamespace(), "demonic-gateway use 1 preview=1", strict=True)
        self.assertIn('"status":"ready"', self.world.emit.call_args.kwargs["data"])
        self.world.party.group = None
        rejected = gateway._use(self.world, FIELDS, self.purple.guid, False, 1)
        self.assertEqual(rejected["status"], "outside_group")
        self.world.spellclick.assert_not_called()

    def test_entrance_teleport_and_personal_aura_do_not_confirm_landing(self):
        world = self.world

        def enter(ready, timeout):
            world.play.pos_corrected += 1
            world.pos = self.purple.position()
            self.auras[ACTOR] = [{"spell_id": gateway.COOLDOWN_AURA, "remaining_ms": 60000}]
            self.assertFalse(ready())

        world.play._wait.side_effect = enter
        result = gateway._use(world, FIELDS, self.purple.guid, False, 1)
        self.assertEqual(result["status"], "arrival_unconfirmed")
        world.spellclick.assert_called_once_with(1)

    def test_arrival_matches_the_opposite_endpoint_after_the_spline(self):
        world = self.world

        def arrive(ready, timeout):
            world.play.pos_corrected += 1
            world.pos = self.green.position()
            self.auras[ACTOR] = [{"spell_id": gateway.COOLDOWN_AURA, "remaining_ms": 60000}]
            world.play.own_spline = (1, world.pos)
            self.assertFalse(ready())
            world.play.own_spline = None
            self.assertTrue(ready())

        world.play._wait.side_effect = arrive
        result = gateway._use(world, FIELDS, self.purple.guid, False, 1)
        self.assertEqual(result["status"], "arrived")
        self.assertEqual(result["arrival"]["position"], self.green.position())
        self.assertEqual(result["destination"]["guid"], "2")
        world.spellclick.assert_called_once_with(1)
