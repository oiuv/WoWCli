import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import mounts
from wowcli.packet import ByteReader


class MountTests(unittest.TestCase):
    def setUp(self):
        self.fields = {1: 0, 2: 0}
        self.world = SimpleNamespace(
            client_catalog=SimpleNamespace(known_mount_spells=lambda known: [{"spell_id": 458, "name": "Brown Horse"}]),
            play=SimpleNamespace(me=lambda: SimpleNamespace(u32=self.fields.get),
                                 on_taxi=lambda: False, known_spells={458}, spellbook_seen=True,
                                 _wait=lambda condition, timeout: condition()),
            send_packet=Mock(), casts=SimpleNamespace(run=Mock()), emit=Mock(),
        )

    def command(self, verb, *args):
        mounts.execute(self.world, verb, args, 1, 2)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_cast_success_requires_server_mounted_flag(self):
        self.world.casts.run.return_value = {"status": "executed"}
        self.assertEqual(self.command("mount", "458")["status"], "unconfirmed")

        def apply_mount(*args):
            self.fields.update({1: mounts.UNIT_FLAG_MOUNT, 2: 2404})
            return {"status": "executed"}

        self.world.casts.run.side_effect = apply_mount
        self.assertEqual(self.command("mount", "Brown", "Horse"), {
            "status": "mounted", "mounted": True, "display_id": 2404, "spell_id": 458, "on_taxi": False,
        })

    def test_a_larger_budget_accepts_a_late_confirmation_without_recasting(self):
        def cast(world, spell, target, timeout):
            if timeout >= 21:
                self.fields.update({1: mounts.UNIT_FLAG_MOUNT, 2: 2404})
                return {"status": "executed"}
            return {"status": "timed_out"}

        self.world.casts.run.side_effect = cast
        observe = lambda: mounts.state(self.world, 1, 2)
        self.assertEqual(mounts.summon(self.world, 458, observe, 4)["status"], "unconfirmed")
        self.world.casts.run.assert_called_once_with(self.world, 458, None, 4)
        self.world.casts.run.reset_mock()
        self.assertEqual(mounts.summon(self.world, 458, observe, 30)["status"], "mounted")
        self.world.casts.run.assert_called_once_with(self.world, 458, None, 28)

    def test_dismount_waits_for_the_server_flag_and_sends_empty_native_request(self):
        self.fields.update({1: mounts.UNIT_FLAG_MOUNT, 2: 2404})

        def clear_mount(predicate, timeout):
            self.fields.update({1: 0, 2: 0})
            return predicate()

        self.world.play._wait = clear_mount
        self.assertEqual(self.command("dismount"), {
            "status": "dismounted", "mounted": False, "display_id": 0, "on_taxi": False,
        })
        self.world.send_packet.assert_called_once_with(mounts.CANCEL_MOUNT_AURA, b"")

    def test_mount_special_sends_only_from_a_riding_character(self):
        self.assertEqual(self.command("mount-special")["status"], "not_mounted")
        self.fields.update({1: mounts.UNIT_FLAG_MOUNT, 2: 2404})
        self.world.play.on_taxi = lambda: True
        self.assertEqual(self.command("mount-special")["status"], "on_taxi")
        self.world.send_packet.assert_not_called()

        self.world.play.on_taxi = lambda: False
        action = self.command("mount-special")
        self.assertEqual((action["status"], action["sent"]), ("sent", True))
        self.world.send_packet.assert_called_once_with(0x0082, b"")

    def test_mount_special_observer_reads_rider_and_current_mount_model(self):
        rider = 0x0807060504030201
        self.fields[2] = 2404
        self.world.play.objs = {rider: self.world.play.me()}
        packet = bytes.fromhex("ff 09 02 00 04 07 06 03 05")
        mounts.receive_special(self.world, ByteReader(packet), 2)
        self.assertEqual(self.world.emit.call_args.args[0], "mount_special")
        self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"]),
                         {"rider_guid": str(rider), "mount_display_id": 2404})

        with self.assertRaises(ValueError):
            mounts.receive_special(self.world, ByteReader(packet + bytes(1)), 2)

    def test_mount_collection_matches_known_spells_in_the_mount_skill_line(self):
        rows = [(1, 777, 458), (2, 762, 33388), (3, 777, 6648), (4, 777, 458)]
        header = struct.pack("<4s4I", b"WDBC", len(rows), 13, 52, 0)
        table = ClientTable(header + b"".join(struct.pack("<13I", *row, *([0] * 10)) for row in rows))
        catalog = ClientCatalog()
        catalog.tables["skill-abilities"] = table, "SkillLineAbility.dbc"
        catalog.lookup = Mock(return_value={"name": "Brown Horse"})
        self.assertEqual(catalog.known_mount_spells({458, 33388}), [{"spell_id": 458, "name": "Brown Horse"}])
        catalog.lookup.assert_called_once_with("spell", 458)
