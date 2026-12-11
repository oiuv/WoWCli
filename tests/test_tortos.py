import math
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import ByteReader
from wowcli.gameplay import casting, tortos


class TortosTests(unittest.TestCase):
    def test_interrupt_log_decodes_both_guids_and_spell_ids(self):
        caster = bytes(range(1, 9))
        victim = bytes(range(11, 19))
        body = (b"\xff\xff" + bytes((victim[0] ^ 1, caster[2] ^ 1))
                + struct.pack("<I", tortos.INTERRUPT)
                + bytes((caster[1] ^ 1, victim[2] ^ 1, caster[3] ^ 1))
                + struct.pack("<I", tortos.STONE_BREATH)
                + bytes(value ^ 1 for value in (victim[4], caster[4], victim[3], victim[1],
                   caster[5], caster[6], caster[7], victim[5], victim[6], caster[0], victim[7])))
        self.assertEqual(casting.decode_interrupt_log(ByteReader(body)), {
            "caster_guid": str(int.from_bytes(caster, "little")),
            "target_guid": str(int.from_bytes(victim, "little")),
            "spell_id": tortos.INTERRUPT, "interrupted_spell_id": tortos.STONE_BREATH,
        })

    def test_shell_targets_boss_and_reports_only_its_own_native_interrupt(self):
        boss = SimpleNamespace(guid=10, position=lambda: (10, 0, 0), alive=lambda: True,
                               u32=lambda _field: tortos.STONE_BREATH)
        shell = SimpleNamespace(guid=20, position=lambda: (4, 0, 0), alive=lambda: True)
        auras = {20: {1: (0, {"spell_id": tortos.SHELL_BLOCK})},
                 30: {1: (0, {"spell_id": tortos.KICK_GRANT})}}
        play = SimpleNamespace(objs={20: shell}, combat=SimpleNamespace(auras=auras),
                               pending_worldport=None, flight=SimpleNamespace(airborne=False),
                               is_dead=lambda: False, on_taxi=lambda: False, known_spells=set(),
                               vehicle=False, _wait=Mock())
        observations = tortos.Observations()
        world = SimpleNamespace(map_id=1098, char_guid=30, pos=(1, 0, 0), play=play, on_transport=False,
                                tortos_observations=observations, move_face=Mock(),
                                casts=SimpleNamespace(run=Mock(return_value={"status": "executed"})))

        for caster, expected in ((21, "boss_hit"), (20, "breath_interrupted")):
            with self.subTest(caster=caster):
                def observe(predicate, *_args, **_options):
                    self.assertFalse(predicate())
                    auras[10] = {1: (0, {"spell_id": tortos.CONCUSSION, "caster_guid": "20"})}
                    observations.observe_interrupt(world, {"caster_guid": str(caster), "target_guid": "10",
                                                             "spell_id": tortos.INTERRUPT,
                                                             "interrupted_spell_id": tortos.STONE_BREATH})
                    return predicate()

                play._wait.side_effect = observe
                auras.pop(10, None)
                result = tortos._use_shell(world, boss, shell, "interrupt", lambda: 8)
                self.assertEqual(result["status"], expected)
                facing = world.move_face.call_args.args[0]
                self.assertAlmostEqual(math.cos(facing), 1.0)
                world.casts.run.assert_called_with(world, tortos.KICK_SHELL, shell.guid, 5)
