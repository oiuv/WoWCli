import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli, command_help
from wowcli.gameplay import cast_control


OTHER = 0x0700000000000201
NPC = 0xF130000001000007
HEARTHSTONE = 8690
CHANNEL = 131476


class VisibleCastTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.char_guid, w.pos = cli.player_guid(3), (0, 0, 0)
        w.group_members = {"ally": OTHER}
        w.emit, w.send_packet = Mock(), Mock()
        w.client_catalog = Mock()
        w.client_catalog.lookup.return_value = {"name": "Hearthstone"}
        w.play.objs = {g: cli.TrackedObject(g, kind) for g, kind in ((w.char_guid, 4), (OTHER, 4), (NPC, 3))}
        w.play.objs[OTHER].pos = (3, 4, 0)
        w.play.objs[NPC].pos = (0, 7, 0)
        w.play.objs[w.char_guid].fields.update({cli.UF_UNIT_TARGET: OTHER & 0xFFFFFFFF,
                                                cli.UF_UNIT_TARGET + 1: OTHER >> 32})
        self.control = w.play.cast_control
        timer = patch.object(cast_control.time, "monotonic", return_value=1000)
        self.clock = timer.start()
        self.addCleanup(timer.stop)

    def read(self, line):
        cli.run_verb(self.world, None, line, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def begin(self, guid=OTHER, duration=10000, flags=0):
        cast = {"caster_guid": str(guid), "target_guid": str(self.world.char_guid), "cast_time_ms": duration,
                "spell_id": HEARTHSTONE, "cast_sequence": 1, "flags": flags}
        with patch("wowcli.gameplay.casting.decode_spell_start", return_value=cast):
            self.world.auto(cli.SMSG_SPELL_START, bytes(42))
        return cast

    def test_visible_spell_timing_and_matching_interrupt_are_separate_from_own_cast(self):
        self.begin()
        self.world.auto(cast_control.SPELL_DELAYED, bytes.fromhex("52030600f4010000"))
        self.clock.return_value += 2
        row = self.read("cast-state @target")
        self.assertEqual((row["status"], row["spell_name"], row["remaining_ms"]), ("casting", "Hearthstone", 8500))
        self.assertEqual((row["target_guid"], row["distance"]), (str(self.world.char_guid), 5))
        self.assertEqual(self.read("cast-state")["status"], "idle")
        self.assertEqual(self.read("cast-stop")["status"], "idle")
        self.world.send_packet.assert_not_called()
        self.world.auto(cast_control.SPELL_FAILURE, bytes.fromhex("8a06000300f221000002"))
        self.assertEqual(self.read("cast-state Ally")["status"], "casting")
        self.world.auto(cast_control.SPELL_FAILURE, bytes.fromhex("8a06000300f221000001"))
        self.assertEqual(self.read("cast-state Ally")["status"], "no_cast_observed")

    @staticmethod
    def resume(spell=HEARTHSTONE, remaining=6350, total=10000):
        # OTHER is casting on NPC. Both GUIDs are interleaved with the timers.
        return (bytes.fromhex("34 a4 80 f0") + struct.pack("<I", spell) + bytes.fromhex("06 00 03")
                + struct.pack("<I", remaining) + bytes.fromhex("06 31") + struct.pack("<I", total) + b"\0")

    def test_resume_preserves_original_duration_but_uses_only_remaining_time(self):
        self.world.auto(cast_control.RESUME_CAST_BAR, self.resume())
        self.clock.return_value += .25
        row = self.read("cast-state @target")
        self.assertEqual((row["source"], row["status"], row["spell_id"], row["target_guid"]),
                         ("resume_cast_bar", "casting", HEARTHSTONE, str(NPC)))
        self.assertEqual((row["remaining_ms"], row["duration_ms"]), (6100, 10000))
        self.assertIsNone(row["cast_sequence"])
        self.assertEqual(self.read("cast-state")["status"], "idle")
        self.assertEqual(self.read("nearby-casts")["casts"], [row])
        self.clock.return_value += 6.1
        self.assertEqual(self.read("cast-state Ally")["status"], "no_cast_observed")

    def test_resumed_channel_obeys_unit_field_and_subsequent_channel_updates(self):
        fields = self.world.play.objs[OTHER].fields
        fields[cli.UF_UNIT_CHANNEL_SPELL] = CHANNEL
        self.world.auto(cast_control.RESUME_CAST_BAR, self.resume(CHANNEL, 15000, 17000))
        self.world.auto(cast_control.CHANNEL_UPDATE, bytes.fromhex("9106038813000000"))
        row = self.read("cast-state Ally")
        self.assertEqual((row["status"], row["remaining_ms"], row["duration_ms"]), ("channeling", 5000, 17000))
        self.assertEqual(row["target_guid"], str(NPC))
        fields.clear()
        self.assertFalse(self.read("nearby-casts")["casts"])

    def test_bad_or_invisible_resume_does_not_create_activity(self):
        with self.assertRaises(ValueError):
            cast_control.decode_resume(cli.ByteReader(self.resume() + b"x"))
        self.world.auto(cast_control.RESUME_CAST_BAR, self.resume(remaining=0))
        self.world.play.objs.pop(OTHER)
        self.world.auto(cast_control.RESUME_CAST_BAR, self.resume())
        self.assertFalse(self.control.units)

    def test_nearby_sorts_and_filters_and_does_not_keep_completed_casts(self):
        self.begin(duration=0)
        self.begin(flags=1)
        self.assertFalse(self.read("nearby-casts")["casts"])
        reply = self.begin()
        self.begin(NPC, duration=4000)
        self.assertEqual([r["caster_guid"] for r in self.read("nearby-casts")["casts"]], [str(NPC), str(OTHER)])
        self.assertEqual(len(self.read("nearby-casts range=5")["casts"]), 1)
        self.assertFalse(self.control.observe_success(self.world.char_guid, dict(reply, cast_sequence=2)))
        self.assertEqual(self.read("cast-state @target")["status"], "casting")
        self.assertFalse(self.control.observe_success(self.world.char_guid, reply))
        self.assertEqual(self.read("cast-state @target")["status"], "no_cast_observed")
        self.clock.return_value += 4.1
        self.assertFalse(self.read("nearby-casts")["casts"])
        self.assertEqual(command_help.lookup(["nearby-casts"])["guides"], ["docs/gameplay/casting.md"])

    def test_channel_updates_mid_channel_visibility_and_cleanup(self):
        w = self.world
        w.auto(cast_control.CHANNEL_START, bytes.fromhex("91000603006842000094010200"))
        channel = self.read("cast-state Ally")
        self.assertEqual((channel["status"], channel["remaining_ms"]), ("channeling", 17000))
        w.auto(cast_control.CHANNEL_UPDATE, bytes.fromhex("9106038813000000"))
        self.assertEqual(self.read("cast-state Ally")["remaining_ms"], 5000)
        w.auto(cast_control.CHANNEL_UPDATE, bytes.fromhex("9106030000000000"))
        self.assertEqual(self.read("cast-state Ally")["status"], "no_cast_observed")
        w.play.objs[OTHER].fields.update({cli.UF_UNIT_CHANNEL_SPELL: CHANNEL,
                                        cli.UF_UNIT_CHANNEL_OBJECT: NPC & 0xFFFFFFFF,
                                        cli.UF_UNIT_CHANNEL_OBJECT + 1: NPC >> 32})
        view = self.read("cast-state Ally")
        self.assertEqual(view["target_guid"], str(NPC))
        self.assertIsNone(view["remaining_ms"])
        self.assertEqual(view["source"], "channel_field")
        self.begin()
        w.play._forget(OTHER, out_of_range=True)
        self.assertNotIn(OTHER, self.control.units)
        self.begin(NPC)
        w.auto(cli.SMSG_NEW_WORLD, struct.pack("<fIfff", 4, 1, 0, 0, 0))
        self.assertFalse(self.control.units)

    def test_bounded_wait_handles_timeout_visibility_and_invalid_requests(self):
        w = self.world
        w.play._wait = Mock(return_value=False)
        self.assertEqual(self.read("cast-state @target wait=1")["status"], "timed_out")
        w.play._wait.side_effect = lambda *args, **kwargs: self.begin()
        self.assertEqual(self.read("cast-state @target wait=1")["status"], "casting")
        w.play._wait.side_effect = lambda *args, **kwargs: w.play._forget(OTHER)
        self.assertEqual(self.read("cast-state @target wait=1")["status"], "left_view")
        for line in ("cast-state Ally", "cast-state wait=nan", "cast-state 1 2", "cast-state wait=0",
                     "nearby-casts x", "nearby-casts range=inf", "nearby-casts range=10 extra"):
            with self.assertRaises(ValueError):
                self.read(line)
