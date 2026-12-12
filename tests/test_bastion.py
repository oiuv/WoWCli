from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay import bastion, travel
from wowcli.gameplay.instance_progress import InstanceProgress


class BastionPortalTests(unittest.TestCase):
    def setUp(self):
        self.portal = SimpleNamespace(npc_flags=travel.NPC_SPELLCLICK_FLAG, guid=501, position=lambda: (3, 0, 0))
        self.play = SimpleNamespace(
            objects_of=Mock(return_value=[self.portal]), pending_worldport=None,
            nearest=lambda entry, kinds, pred: self.portal if pred(self.portal) else None,
            nav_path=lambda a, b, **kwargs: ([a, b], "ok"), rooted=False, vehicle=False, transfer_aborts={},
            teleport_arrival=None, is_dead=lambda: False, on_taxi=lambda: False, walk_to=Mock(return_value="ok"),
            _wait=Mock(),
        )
        self.progress = Mock(return_value={"status": "no_matching_lockout"})
        self.areas = [SimpleNamespace(id=i, map_id=671, center=(i, 3, 5)) for i in (6437, 6442, 6626, 6444)]
        self.world = SimpleNamespace(
            play=self.play, map_id=671, pos=(0, 0, 0), char_race=1, raid_difficulty=4, on_transport=False,
            client_catalog=SimpleNamespace(area_triggers=lambda: self.areas), spellclick=Mock(),
            instance_progress=InstanceProgress(), instance_lockouts=SimpleNamespace(current_progress=self.progress),
            party=SimpleNamespace(group={"raid_difficulty": 3}),
        )

    def command(self, verb="travel-route", selector="checkpoint"):
        with patch.object(travel, "available_edges", return_value=[]), patch.object(travel, "emit_data") as emit:
            travel.execute(self.world, verb, ["671", selector])
        return emit.call_args.args[-1]

    def test_encounter_ids_select_the_furthest_unlocked_trigger_in_boss_order(self):
        saved = []
        self.progress.return_value = dict(status="confirmed", source="instance_lockout", completed_encounters=saved)
        for boss, trigger in ((1030, 6437), (1032, 6442), (1028, 6626), (1029, 6444)):
            saved.append({"encounter_id": boss, "name": str(boss)})
            plan = self.command()
            self.assertEqual(plan["checkpoint"]["trigger_id"], trigger)
            self.assertEqual(plan["destination"], (trigger, 3, 5))
            self.assertEqual(plan["legs"][0]["entry"], 51551)
        self.assertEqual(self.progress.call_args.args[1], 3)
        self.world.spellclick.assert_not_called()

    def test_zero_or_missing_progress_never_guesses_a_checkpoint(self):
        self.assertEqual(self.command("travel-to")["status"], "checkpoint_unconfirmed")
        self.progress.return_value = {"status": "confirmed", "encounter_mask": 0}
        self.assertEqual(self.command("travel-to")["status"], "checkpoint_locked")
        self.world.spellclick.assert_not_called()
        self.play.walk_to.assert_not_called()

    def test_live_defeat_applies_to_the_current_visit_and_requires_a_clickable_portal(self):
        self.world.instance_progress.defeats[2] = {"encounter_id": 1030, "name": "Halfus"}
        self.assertEqual(self.command()["checkpoint"]["source"], "defeat_observed")
        self.assertEqual(self.command(selector="6437,3,5")["legs"][0]["entry"], 51551)
        self.portal.npc_flags = travel.NPC_GOSSIP_FLAG
        self.assertEqual(self.command()["status"], "portal_unavailable")
        self.world.instance_progress.reset()
        self.assertEqual(self.command()["status"], "checkpoint_unconfirmed")

    def test_missing_trigger_and_map_change_do_not_offer_a_stale_landing(self):
        self.world.instance_progress.defeats[2] = {"encounter_id": 1030, "name": "Halfus"}
        self.areas.clear()
        self.assertEqual(self.command()["status"], "portal_data_unavailable")

        def leave(*args, **kwargs):
            self.world.instance_progress.reset()
            return {"status": "no_matching_lockout"}

        self.progress.side_effect = leave
        self.assertEqual(self.command()["status"], "context_changed")

    def test_click_must_produce_a_new_arrival_at_the_expected_boss(self):
        self.world.instance_progress.defeats[2] = {"encounter_id": 1030, "name": "Halfus"}
        self.play.teleport_arrival = dict(map_id=671, kind="same_map", position=(6437, 3, 5))
        self.assertEqual(self.command("travel-to")["status"], "portal_unconfirmed")

        def teleport(guid):
            self.world.pos = (6442, 3, 5)
            self.play.teleport_arrival = dict(map_id=671, kind="same_map", position=self.world.pos)

        self.world.spellclick.side_effect = teleport
        self.assertEqual(self.command("travel-to")["status"], "unexpected_arrival")
        self.world.spellclick.assert_called_with(501)
