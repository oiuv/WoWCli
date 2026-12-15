import json
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import aura_cancel


class MinimapTrackingTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        world = self.world
        world.char_guid = cli.player_guid(3)
        world.emit, world.send_packet, world.casts = Mock(), Mock(), Mock()
        world.play._wait = lambda condition, timeout: condition()
        self.player = cli.TrackedObject(world.char_guid, 4)
        world.play.objs[world.char_guid] = self.player
        world.play.known_spells.update((2383, 2580, 1494))
        world.play.combat.complete_auras.add(world.char_guid)
        world.play.combat.auras[world.char_guid] = {}
        world.client_catalog = Mock(tracking_spell_effects={
            2383: (("resource", 2),), 2580: (("resource", 3),), 1494: (("creature", 1),),
        })
        names = {2383: "Find Herbs", 2580: "Find Minerals", 1494: "Track Beasts"}
        world.client_catalog.lookup.side_effect = lambda kind, spell: {"name": names[spell]}
        world.client_catalog.spell_passive.return_value = False

    def command(self, suffix="", event="minimap_tracking_result"):
        cli.run_verb(self.world, None, ("minimap-tracking " + suffix).rstrip(), strict=True)
        self.assertEqual(self.world.emit.call_args.args, (event,))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_waits_for_flags_and_keeps_other_tracking_categories(self):
        world = self.world
        self.player.fields.update({cli.UF_PLAYER_TRACK_RESOURCES: 4, cli.UF_PLAYER_TRACK_CREATURES: 1})

        def cast(owner, spell, target, timeout, **options):
            self.player.fields[cli.UF_PLAYER_TRACK_RESOURCES] = 6
            world.play.combat.auras[world.char_guid][7] = (0, {"spell_id": spell, "flags": 2})
            return {"status": "executed"}

        world.casts.run.side_effect = cast
        self.assertEqual(self.command("on Find Herbs")["status"], "enabled")
        self.assertEqual(self.command("on 2383")["status"], "unchanged")
        world.casts.run.assert_called_once()
        status = self.command(event="minimap_tracking")
        self.assertEqual(status["masks"], {"resource_mask": 6, "creature_mask": 1, "hidden": False})
        self.assertTrue(all(row["targets"][0]["tracked"] for row in status["spells"]))

        def remove(opcode, packet):
            self.assertEqual(opcode, aura_cancel.CANCEL_AURA)
            self.player.fields[cli.UF_PLAYER_TRACK_RESOURCES] = 4
            world.play.combat.auras[world.char_guid].clear()

        world.send_packet.side_effect = remove
        after = self.command("off Find Herbs")
        self.assertEqual(after["status"], "disabled")
        self.assertEqual(after["masks"]["resource_mask"], 4)
        self.assertEqual(after["masks"]["creature_mask"], 1)

    def test_cast_success_alone_cannot_confirm_tracking(self):
        self.world.casts.run.return_value = {"status": "executed"}
        result = self.command("on Find Minerals")
        self.assertEqual(result["status"], "unconfirmed")
        self.assertEqual(result["masks"]["resource_mask"], 0)
        self.assertEqual(self.command("on 122026")["status"], "unavailable_spell")
        self.world.casts.run.assert_called_once()
