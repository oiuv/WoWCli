import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import spirit_kings as kings


def unit(guid, kind, point, *, seat=None):
    return SimpleNamespace(guid=guid, kind=kind, health=100, seated_transport=seat, position=lambda: point,
                           alive=lambda: True, attackable=lambda: True)


class SpiritKingsTests(unittest.TestCase):
    def setUp(self):
        self.auras = {}
        self.arrow = unit(8, "unit", (4, 2, 3), seat=(2, 0))
        self.ally = unit(2, "player", (4, 2, 3))
        self.play = SimpleNamespace(
            combat=SimpleNamespace(auras=self.auras), objs={2: self.ally},
            objects_of=Mock(return_value=[self.arrow]), face=Mock(), _wait=Mock(),
        )
        self.world = SimpleNamespace(
            play=self.play, party=SimpleNamespace(group={"members": [{"guid": "2", "name": "Allyn"}]}),
            char_guid=1, map_id=kings.MAP_ID, pos=(1, 2, 3),
            casts=Mock(), combat_log=SimpleNamespace(sequence=4, events=[]),
        )
        self.world.casts.run.return_value = {"status": "executed"}

    def add_kings(self):
        self.play.pending_worldport = None
        self.play.is_dead = Mock(return_value=False)
        self.play.flight = SimpleNamespace(airborne=False)
        self.play.vehicle = self.world.on_transport = False
        self.play.walk_to = Mock()
        self.qiang = unit(10, "unit", (4, 6, 3))
        self.qiang.unit_flags = kings._IN_COMBAT
        self.subetai = unit(11, "unit", None)
        self.play.objs.update({10: self.qiang, 11: self.subetai})
        self.subetai.unit_flags = 0
        self.subetai.attackable = Mock(return_value=False)
        self.door = SimpleNamespace(u32=Mock(return_value=0x101))
        units = {60709: self.qiang, 60710: self.subetai, 213373: self.door}
        self.play.nearest = lambda entry, kinds, pred=None: units.get(entry)
        self.aura(11, kings.ACTIVATION_VISUAL)

    def invoke(self, command):
        with patch.object(kings, "emit_data") as emit:
            kings.execute(self.world, command.split(), 27)
        self.assertEqual(emit.call_args.args[1], "spirit_kings_result")
        return emit.call_args.args[-1]

    def test_activation_visual_distinguishes_incoming_from_engaged(self):
        self.add_kings()
        self.aura(10, kings.ACTIVATION_VISUAL)
        result = self.invoke("status")
        self.assertEqual((result["active"], result["incoming"]), (["qiang"], ["subetai"]))
        self.assertEqual([row["distance"] for row in result["kings"]], [5, None])
        self.play._wait.assert_not_called()

    def test_wait_requires_both_current_attackability_and_combat_for_requested_king(self):
        self.add_kings()

        def update(predicate, timeout, step):
            self.assertEqual(timeout, 6)
            self.assertFalse(predicate())
            self.subetai.attackable.return_value = True
            self.assertFalse(predicate())
            self.qiang.attackable = lambda: False
            self.subetai.unit_flags = kings._IN_COMBAT
            self.assertTrue(predicate())

        self.play._wait.side_effect = update
        result = self.invoke("wait-active subetai timeout=6")
        self.assertEqual((result["status"], result["requested"], result["target_guid"]), ("active", "subetai", "11"))
        self.assertEqual((result["active"], result["incoming"]), (["subetai"], []))
        self.world.casts.run.assert_not_called()

    def test_wait_does_not_report_a_defeated_king_or_mistake_a_timeout_for_a_wipe(self):
        self.add_kings()
        self.qiang.attackable = lambda: False
        result = self.invoke("wait-active qiang")
        self.assertEqual(result["status"], "timed_out")
        self.assertNotIn("target_guid", result)
        self.assertEqual(result["active"], [])

    def test_approach_walks_only_to_the_announced_king_and_checks_distance(self):
        self.add_kings()
        self.subetai.position = lambda: (10, 2, 3)

        def walk(destination, stop_range, verb, args, **kw):
            self.assertEqual((destination(), verb, args), ((10, 2, 3), "spirit-kings", ["approach"]))
            self.assertEqual(kw["timeout"], 15)
            self.assertTrue(kw["require_path"])
            self.assertFalse(kw["allow_ground_links"])
            self.assertFalse(kw["abort_fn"]())
            self.world.pos = (9, 2, 3)
            return "ok"

        self.play.walk_to.side_effect = walk
        result = self.invoke("approach timeout=15")
        self.assertEqual((result["status"], result["king"], result["target_guid"]), ("positioned", "subetai", "11"))
        self.assertEqual(self.invoke("approach")["movement"], "held_position")
        self.play.walk_to.assert_called_once()
        self.world.casts.run.assert_not_called()

    def test_approach_does_not_guess_or_redirect_to_a_new_king(self):
        self.add_kings()
        self.assertEqual(self.invoke("approach")["status"], "incoming_unavailable")
        self.subetai.position = lambda: (10, 2, 3)
        self.aura(10, kings.ACTIVATION_VISUAL)
        self.qiang.attackable = lambda: False
        self.assertEqual(self.invoke("approach")["status"], "incoming_ambiguous")
        self.play.walk_to.assert_not_called()
        self.auras[10].clear()

        def change(*args, **kw):
            self.auras[11].clear()
            self.aura(10, kings.ACTIVATION_VISUAL)
            self.assertTrue(kw["abort_fn"]())
            return "abort"

        self.play.walk_to.side_effect = change
        result = self.invoke("approach")
        self.assertEqual((result["status"], result["king"]), ("incoming_unavailable", "subetai"))

    def test_approach_rechecks_stuck_movement_and_pinning(self):
        self.add_kings()
        self.subetai.position = lambda: (10, 2, 3)
        self.play.walk_to.return_value = "stuck"
        self.assertEqual(self.invoke("approach")["status"], "position_unconfirmed")

        def pinned(*args, **kw):
            self.aura(1, kings.PINNED)
            self.assertTrue(kw["abort_fn"]())
            return "abort"

        self.play.walk_to.side_effect = pinned
        self.assertEqual(self.invoke("approach")["status"], "character_pinned")

    def test_exit_open_prevents_cleanup_from_being_mistaken_for_a_new_pull(self):
        self.add_kings()
        self.assertEqual(self.invoke("status")["exit_state"], "closed")

        def open_exit(predicate, timeout, step):
            self.assertFalse(predicate())
            self.door.u32.return_value = 0x100
            self.assertTrue(predicate())

        self.play._wait.side_effect = open_exit
        result = self.invoke("wait-complete")
        self.assertEqual((result["status"], result["exit_state"]), ("completed", "open"))
        self.assertEqual((result["active"], result["incoming"]), ([], []))
        self.assertTrue(result["kings"][0]["attackable"])
        self.door.u32.assert_called_with(27, None)
        self.play._wait.side_effect = None
        self.assertEqual(self.invoke("wait-active qiang")["status"], "completed")
        self.assertEqual(self.invoke("approach")["status"], "completed")
        self.play.walk_to.assert_not_called()

    def test_no_credit_for_disappearing_bosses_or_unknown_exit_state(self):
        self.add_kings()
        self.play.nearest = Mock(return_value=None)
        result = self.invoke("wait-complete timeout=1")
        self.assertEqual((result["status"], result["exit_state"]), ("timed_out", "unknown"))
        self.play.nearest.side_effect = lambda entry, kinds, pred=None: self.door if entry == 213373 else None
        for value in (None, 3):
            self.door.u32.return_value = value
            self.assertEqual(self.invoke("wait-complete")["status"], "timed_out")

    def test_wait_stops_during_world_transfer(self):
        self.add_kings()
        self.play._wait.side_effect = lambda *a, **kw: setattr(self.play, "pending_worldport", {})
        self.assertEqual(self.invoke("wait-active zian")["status"], "character_unavailable")
        self.world.map_id = 0
        self.assertEqual(self.invoke("wait-active meng")["status"], "outside_instance")

    def test_wait_rejects_unknown_name_and_invalid_arguments(self):
        for args in ("wait-complete zian", "approach meng", "wait-active", "wait-active other", "wait-active subetai 3", "wait-active meng timeout=nan",
                     "wait-active zian timeout=0", "status timeout=2"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                kings.execute(self.world, args.split(), 27)

    def aura(self, player, spell):
        self.auras.setdefault(player, {})[spell] = (0, {"spell_id": spell})

    def test_arrow_passenger_link_wins_and_both_pin_auras_must_clear(self):
        self.aura(2, kings.PINNED)
        self.aura(2, kings.PINNED_DAMAGE)
        self.aura(3, kings.PINNED)
        self.play.objs[3] = unit(3, "player", (4, 2, 3))
        self.world.party.group["members"].append({"guid": "3", "name": "Rynn"})

        def update(predicate, timeout, step):
            del self.auras[2][kings.PINNED]
            self.assertFalse(predicate())
            del self.auras[2][kings.PINNED_DAMAGE]
            self.assertTrue(predicate())

        self.play._wait.side_effect = update
        result = kings._assist(self.world, "free", 20271, None, 10)
        self.assertEqual((result["status"], result["target_guid"], result["ally_guid"]), ("freed", "8", "2"))
        self.world.casts.run.assert_called_once_with(self.world, 20271, 8, 8)

    def test_pinned_player_gets_specific_feedback_with_server_vehicle_state(self):
        self.aura(1, kings.PINNED)
        self.play.pending_worldport = None
        self.play.vehicle = True
        with patch.object(kings, "emit_data") as emit:
            kings.execute(self.world, ["free", "20271"], 27)
        self.assertEqual(emit.call_args.args[-1]["status"], "character_pinned")
        self.world.casts.run.assert_not_called()

    def test_shout_cast_requires_affected_party_member_and_observed_clear(self):
        self.assertEqual(kings._assist(self.world, "break-shout", 20271, "Allyn", 10)["status"], "shout_inactive")
        self.assertEqual(kings._assist(self.world, "break-shout", 20271, "3", 10)["status"], "ally_unavailable")
        self.world.casts.run.assert_not_called()

        self.aura(2, kings.SHOUT)
        result = kings._assist(self.world, "break-shout", 20271, "allyn", 10)
        self.assertEqual((result["status"], result["target_guid"]), ("shout_active", "2"))
        self.world.casts.run.assert_called_once_with(self.world, 20271, 2, 8)
