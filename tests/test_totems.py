import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay import totems


class TotemTests(unittest.TestCase):
    def setUp(self):
        self.world = world = Mock(map_id=1, char_guid=7)
        world.play.vehicle = False
        world.play.pending_worldport = None
        world.play.is_dead.return_value = False
        world.play.on_taxi.return_value = False
        world.play.spellbook_seen = True
        world.play.known_spells = {403, 5394}
        world.play.combat.auras = {}
        world.play.combat.blocking_cooldown.return_value = None
        world.play.combat.snapshot.return_value = {"auras": []}
        world._mguid.return_value = world.char_guid
        world.client_catalog.learned_replacements = {}
        world.client_catalog.totem_summons = {5394: (3, 3527)}
        world.combat_log = SimpleNamespace(sequence=10, events=[])
        world.play.totems = self.tracker = totems.Totems()
        world.play.objs = {}
        world.client_catalog.lookup.return_value = {"name": "Healing Stream Totem"}
        self.guid = self.create(0x11)

    def create(self, low, spell=5394):
        guid = 0xF100000000002200 | low
        # Bytes 0, 1 and 7 are present. Only byte 0 precedes the slot.
        packet = struct.pack("<BIIBBBB", 0x43, 15000, spell, low ^ 1, 2, 0x23, 0xF0)
        self.tracker.receive(self.world, cli.ByteReader(packet))
        self.world.play.objs[guid] = SimpleNamespace(guid=guid, kind="unit", entry=3527, position=lambda: (1, 2, 3))
        return guid

    def command(self, line):
        cli.run_verb(self.world, None, line, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_visible_slot_and_exact_guid_removal(self):
        row, = self.command("totems")["totems"]
        self.assertEqual((row["slot"], row["spell_id"], row["guid"]), (3, 5394, str(self.guid)))
        self.assertTrue(0 < row["remaining_ms"] <= 15000)
        self.assertEqual(row["position"], [1, 2, 3])

        def wait(check, _timeout):
            self.assertFalse(check())
            self.tracker.forget(42)
            self.assertFalse(check())
            self.tracker.forget(self.guid)
            return check()

        self.world.play._wait.side_effect = wait
        self.assertEqual(self.command(f"totem-dismiss 3 guid={self.guid}")["status"], "removed")
        self.world.send_packet.assert_called_once_with(0x1263, bytes.fromhex("022a2310f0"))
        self.assertEqual(self.command("totems")["totems"], [])

    def test_replacement_survives_late_removal_and_cannot_be_dismissed_by_stale_guid(self):
        other = self.create(0x12)
        self.tracker.forget(self.guid)
        result = self.command(f"totem-dismiss 3 guid={self.guid}")
        self.assertEqual((result["status"], result["guid"]), ("different_totem", str(other)))
        self.assertEqual(self.command("totem-dismiss 2")["status"], "empty")
        self.world.play.vehicle = True
        self.assertEqual(self.command("totem-dismiss 3")["status"], "not_controlled")
        self.world.play.vehicle = False
        self.world.play.objs.clear()
        self.assertEqual(self.command("totem-dismiss 3")["status"], "not_active")
        self.world.send_packet.assert_not_called()

    def test_timeout_and_invalid_arguments(self):
        self.world.play._wait.return_value = False
        for line in ("totems 1", "totem-dismiss", "totem-dismiss 5", "totem-dismiss 1 all"):
            with self.assertRaises(ValueError):
                self.command(line)
        self.world.send_packet.assert_not_called()
        self.assertEqual(self.command("totem-dismiss 3")["status"], "unconfirmed")
        self.assertIn(3, self.tracker.slots)
        with self.assertRaises(ValueError):
            totems.decode_created(cli.ByteReader(bytes(10)))

    def test_learned_totems_and_preview_identify_the_element_slot(self):
        row, = self.command("totems learned")["totems"]
        self.assertEqual((row["spell_id"], row["element"], row["entry"]), (5394, "water", 3527))
        preview = self.command("totem-place 5394 preview=1")
        self.assertEqual((preview["status"], preview["previous_slot_guid"]), ("ready", str(self.guid)))
        self.assertFalse(preview["request_sent"])
        self.assertEqual(self.command("totem-place 403")["status"], "not_totem")
        self.assertEqual(self.command("totem-place 8177")["status"], "spell_not_learned")
        self.world.casts.run.assert_not_called()

    def test_placement_excludes_old_and_other_summons_and_observes_exact_source(self):
        self.world.casts.run.return_value = {"status": "executed", "spell_id": 5394}
        new_guid = self.guid + 2

        def wait(check, _timeout):
            if self.tracker.last_created[3][1]["guid"] == str(self.guid):
                self.assertFalse(check())
                self.create(0x12, spell=16190)
                self.tracker.forget(self.guid)
                self.assertFalse(check())
                self.create(0x13)
                return check()
            self.world.combat_log.events = [
                {"sequence": 10, "source_guid": str(new_guid)},
                {"sequence": 11, "source_guid": str(self.guid)},
                {"sequence": 12, "source_guid": str(new_guid)},
            ]
            return check()

        self.world.play._wait.side_effect = wait
        result = self.command("totem-place 5394 wait=1")
        self.assertEqual((result["status"], result["totem"]["guid"]), ("placed", str(new_guid)))
        self.assertEqual(result["previous_slot_guid"], str(self.guid))
        self.assertTrue(result["slot_current"])
        self.assertEqual([event["sequence"] for event in result["effects"]["combat_log"]], [12])

    def test_successful_cast_without_new_slot_packet_does_not_confirm_placement(self):
        self.world.casts.run.return_value = {"status": "executed", "spell_id": 5394}
        self.world.play._wait.return_value = False
        result = self.command("totem-place 5394")
        self.assertEqual(result["status"], "summon_unconfirmed")
        self.assertTrue(result["request_sent"])
        self.assertNotIn("totem", result)
