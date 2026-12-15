import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call

from wowcli.cli import PlayState, TrackedObject
from wowcli.gameplay import cast_control, far_sight, world_view
from wowcli.gameplay.social import Contacts


class FarSightTests(unittest.TestCase):
    def setUp(self):
        self.player = TrackedObject(0x0700000000000001, 4)
        self.focus = TrackedObject(0xF100000000000002, 6)
        self.focus.pos = (100, 0, 0)
        self.focus.fields.update({8: 1, 9: 0x07000000, 11: 6197})
        target = TrackedObject(3, 4)
        target.pos = (103, 0, 0)
        self.player.fields.update({0x471: 2, 0x472: 0xF1000000})
        self.world = SimpleNamespace(char_guid=self.player.guid, pos=(0, 0, 0), map_id=0, group_members={},
                                     social=Contacts(), query_player_name=Mock(), send_packet=Mock())
        self.play = self.world.play = SimpleNamespace(
            w=self.world, objs={o.guid: o for o in (self.player, self.focus, target)},
            cast_control=SimpleNamespace(active=SimpleNamespace(kind="channel", spell_id=6197)),
            is_dead=lambda: False, quest_prev={}, _wait=lambda cond, timeout: cond())

    def test_own_update_switches_visibility_once_then_restores_it(self):
        def update(obj, *parts):
            PlayState._merge(self.play, obj, dict(parts))

        self.player.fields.clear()
        update(self.play.objs[3], (0x471, 2), (0x472, 0xF1000000))
        update(self.player, (0x471, 4), (0x472, 0xF1300000))  # vehicle
        update(self.player, (0x471, 0), (0x472, 0))
        self.world.send_packet.assert_not_called()
        update(self.player, (0x471, 2), (0x472, 0xF1000000))
        update(self.player, (0x471, 2))
        update(self.player, (0x471, 0), (0x472, 0))
        self.assertEqual(self.world.send_packet.call_args_list, [call(0x1341, b"\x80"), call(0x1341, b"\x00")])

    def test_remote_origin_is_explicit_and_never_moves_the_player(self):
        fields = world_view.UnitFields(1, 2, 3)
        self.assertEqual(world_view.nearby(self.world, fields, 5)["matched"], 0)
        result = world_view.nearby(self.world, fields, 5, "player", focus=True)
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["focus_guid"], str(self.focus.guid))
        self.assertEqual(result["spell_id"], 6197)
        self.assertEqual(result["position"], self.focus.pos)
        row, = result["objects"]
        self.assertEqual((row["distance"], row["player_distance"]), (3, 103))
        self.world.query_player_name.assert_called_once_with(3)
        self.assertEqual(self.world.pos, (0, 0, 0))
        with self.assertRaisesRegex(ValueError, "usage"):
            world_view.execute(self.world, fields, [], {"from": "target"})

    def test_stale_or_unrelated_focus_never_falls_back_to_the_player(self):
        def check(status):
            result = world_view.nearby(self.world, world_view.UnitFields(1, 2, 3), 200, focus=True)
            self.assertEqual((result["status"], result["matched"], result["objects"]), (status, None, []))

        self.focus.fields[8] = 5
        check("unconfirmed")
        self.focus.fields.update({8: 1, 11: 6196})
        check("unconfirmed")
        self.play.objs.pop(self.focus.guid)
        check("unconfirmed")
        self.play.cast_control.active = None
        check("no_focus")

    def test_mind_vision_follows_the_unit_matching_the_channel_fields(self):
        self.play.cast_control.active.spell_id = far_sight.MIND_VISION
        self.player.fields.update({far_sight.FOCUS: 3, far_sight.FOCUS + 1: 0})
        target = self.play.objs[3]
        self.player.fields.update({cast_control.CHANNEL_SPELL_FIELD: far_sight.MIND_VISION,
                                   cast_control.CHANNEL_OBJECT_FIELD: 9})
        self.assertEqual(far_sight.observe(self.world)["status"], "unconfirmed")
        self.player.fields[cast_control.CHANNEL_OBJECT_FIELD] = target.guid
        first = far_sight.observe(self.world)
        self.assertEqual((first["focus_guid"], first["position_source"]), ("3", "unit_focus"))
        target.pos = (113, 0, 0)
        self.assertEqual(far_sight.observe(self.world)["position"], (113, 0, 0))
        self.assertEqual(self.world.pos, (0, 0, 0))
        self.player.fields[cast_control.CHANNEL_SPELL_FIELD] = 0
        self.assertEqual(far_sight.observe(self.world)["status"], "unconfirmed")

    def test_channel_ends_while_waiting_for_object_update(self):
        self.play.objs.pop(self.focus.guid)

        def finish(cond, timeout):
            self.assertFalse(cond())
            self.play.cast_control.active = None
            return cond()

        self.play._wait = finish
        self.assertEqual(far_sight.observe(self.world)["status"], "no_focus")
