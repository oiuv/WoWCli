import struct
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import party_resurrection, resurrection_packets
from wowcli.packet import BitWriter, ByteReader, guid_byte_seq


CASTER = 0x070000000000000A
ALLY = 0x0700000000000016
CORPSE = 0xF101000000000018
OWNER_FIELD, FLAGS_FIELD = 10, 12


def execute_log(effect=18, spell=50769, owner=ALLY, *, owners=None):
    bits = BitWriter()
    owners = (owner,) if owners is None else owners

    def masks(guid, order):
        for part in order:
            bits.bit(bool(guid & (0xff << (8 * part))))

    masks(CASTER, (0, 6, 5, 7, 2))
    bits.bits(1, 19)
    masks(CASTER, (4,))
    for count in (21, 20, 21, 22, 22):
        bits.bits(0, count)
    bits.bits(len(owners), 24)
    for guid in owners:
        masks(guid, (6, 5, 1, 0, 3, 4, 7, 2))
    masks(CASTER, (1, 3))
    bits.bit(False)
    recipients = b"".join(guid_byte_seq(guid, (7, 5, 1, 2, 6, 4, 0, 3)) for guid in owners)
    return (bits.flush() + recipients
            + struct.pack("<II", effect, spell) + guid_byte_seq(CASTER, (5, 7, 1, 6, 2, 0, 4, 3)))


class PartyResurrectionTests(unittest.TestCase):
    def setUp(self):
        play = Mock(known_spells={50769, 20484}, spellbook_seen=True, pending_worldport=None)
        play.me.return_value.combat_reach = 1.5
        play.is_dead.return_value = False
        play.on_taxi.return_value = False
        play.in_combat.return_value = False
        play.combat.blocking_cooldown.return_value = None
        self.ally = Mock(guid=ALLY, kind="player", entry=0, combat_reach=1.5,
                         position=Mock(return_value=(18, 0, 0)), alive=Mock(return_value=False),
                         is_ghost=Mock(return_value=False))
        play.objs = {ALLY: self.ally}
        self.world = SimpleNamespace(play=play, char_guid=CASTER, map_id=0, pos=(0, 0, 0),
                                     _mguid=lambda: CASTER, resolve_target={"Ally": ALLY}.get,
                                     party=SimpleNamespace(group={"members": [{"guid": str(ALLY), "name": "Ally"}]}),
                                     client_catalog=Mock(), casts=Mock(), res_accept=Mock())
        self.world.casts.run.return_value = {"status": "executed"}
        self.raiser = party_resurrection.PartyResurrection()

    def cast(self, requested=None, preview=False, wait=0):
        return self.raiser._cast(self.world, "Ally", requested, preview, 15, wait, OWNER_FIELD, FLAGS_FIELD)

    def test_decode_only_resurrection_effects(self):
        self.assertEqual(resurrection_packets.execute_resurrections(ByteReader(execute_log())),
                         (CASTER, 50769, {ALLY}))
        self.assertEqual(resurrection_packets.execute_resurrections(ByteReader(execute_log(effect=50)))[2], set())

    def test_selects_normal_and_combat_spells(self):
        self.assertEqual(self.cast(preview=True)["spell_id"], 50769)
        self.world.play.in_combat.return_value = True
        self.assertEqual(self.cast(preview=True)["spell_id"], 20484)
        self.assertEqual(self.cast(requested=50769, preview=True)["status"], "out_of_combat_required")
        self.world.casts.run.assert_not_called()

    def test_released_player_uses_matching_corpse_and_waits_for_recovery(self):
        self.ally.is_ghost.return_value = True
        corpse = Mock(guid=CORPSE, kind="corpse", entry=0, combat_reach=0,
                      position=Mock(return_value=(16, 0, 0)), u64=Mock(return_value=ALLY), u32=Mock(return_value=0))
        self.world.play.objs = {CORPSE: corpse}

        def run(*args, **kwargs):
            self.raiser.observe_execute(execute_log())
            return {"status": "executed"}

        def wait(ready, timeout):
            if not ready():
                self.ally.alive.return_value = True
                self.world.play.objs[ALLY] = self.ally
            self.assertTrue(ready())

        self.world.casts.run.side_effect = run
        self.world.play._wait.side_effect = wait
        result = self.cast(wait=8)
        self.assertEqual(result["status"], "resurrected")
        self.assertEqual(result["body_guid"], str(CORPSE))
        self.world.casts.run.assert_called_once_with(self.world, 50769, CORPSE, 15, check_cooldown=True)

    def test_soulstone_storage_requires_a_fresh_aura_from_the_caster(self):
        spell = party_resurrection.SOULSTONE
        play = self.world.play
        play.known_spells.add(spell)
        self.ally.alive.return_value = True
        play.combat.auras = {ALLY: {4: (time.monotonic(), {
            "spell_id": spell, "caster_guid": str(CASTER + 1), "remaining_ms": 900000,
        })}}
        with patch.object(party_resurrection, "emit_data") as emit:
            self.raiser.soulstone(self.world, ["Ally", "preview=1"], ["Ally"], {"preview": "1"},
                                  OWNER_FIELD, FLAGS_FIELD)
            self.assertEqual(emit.call_args.args[2]["intended_effect"], "store_soul")
            self.world.casts.run.assert_not_called()
            self.raiser.soulstone(self.world, ["Ally"], ["Ally"], {}, OWNER_FIELD, FLAGS_FIELD)
            self.assertEqual(emit.call_args.args[2]["status"], "aura_unconfirmed")
            def run(*args, **kwargs):
                _, other = play.combat.auras[ALLY][4]
                play.combat.auras[ALLY][5] = (time.monotonic(), dict(other, caster_guid=str(CASTER)))
                return {"status": "executed"}

            self.world.casts.run.side_effect = run
            play._wait.side_effect = lambda ready, *_: self.assertTrue(ready())
            self.raiser.soulstone(self.world, ["Ally"], ["Ally"], {}, OWNER_FIELD, FLAGS_FIELD)
            result = emit.call_args.args[2]
        self.assertEqual(result["status"], "stored")
        self.assertEqual(result["aura"]["caster_guid"], str(CASTER))

    def test_soulstone_rejects_a_released_body_before_casting(self):
        spell = party_resurrection.SOULSTONE
        play = self.world.play
        play.known_spells.add(spell)
        play.objs = {CORPSE: Mock(guid=CORPSE, kind="corpse",
                                  position=Mock(return_value=(16, 0, 0)),
                                  u64=Mock(return_value=ALLY), u32=Mock(return_value=0))}
        result = self.cast(requested=spell)
        self.assertEqual(result["status"], "target_released")
        self.assertFalse(result["request_sent"])
        self.world.casts.run.assert_not_called()

    def test_soulstone_waits_for_the_triggered_resurrection_spell(self):
        spell = party_resurrection.SOULSTONE
        play = self.world.play
        play.known_spells = {spell}
        play.combat.auras = {}
        play.in_combat.return_value = True

        def run(*args, **kwargs):
            self.raiser.observe_execute(execute_log(spell=spell))
            self.assertFalse(self.raiser.sent)
            self.raiser.observe_execute(execute_log(spell=party_resurrection.SOULSTONE_RESURRECTION))
            self.assertEqual(self.raiser.sent, {ALLY})
            return {"status": "executed"}

        self.world.casts.run.side_effect = run
        play._wait.side_effect = lambda ready, *_: self.assertTrue(ready())
        result = self.cast()
        self.assertEqual(result["spell_id"], spell)
        self.assertEqual(result["intended_effect"], "resurrect")
        self.assertEqual(result["status"], "offer_sent")

    def test_spell_execution_alone_is_not_an_offer(self):
        def run(*args, **kwargs):
            self.raiser.observe_execute(execute_log(owner=ALLY + 1))
            return {"status": "executed"}

        self.world.casts.run.side_effect = run
        self.assertEqual(self.cast()["status"], "offer_unconfirmed")

    def test_mass_resurrection_reports_each_offer_and_its_observed_recovery(self):
        spell = party_resurrection.MASS_RESURRECTION
        play = self.world.play
        play.known_spells.add(spell)
        play.combat.snapshot.return_value = {"auras": []}
        other = ALLY + 1
        self.world.party.group["members"] = [
            {"guid": str(ALLY), "name": "Ally", "online": True},
            {"guid": str(other), "name": "Other", "online": True},
        ]

        def run(*args, **kwargs):
            self.raiser.observe_execute(execute_log(effect=172, spell=spell, owners=(ALLY, other)))
            self.ally.alive.return_value = True
            return {"status": "executed"}

        self.world.casts.run.side_effect = run
        result = self.raiser._mass_cast(self.world, False, 15, 0, OWNER_FIELD, FLAGS_FIELD)
        self.assertEqual(result["status"], "offers_sent")
        self.assertEqual(result["offers"], [
            {"guid": str(ALLY), "name": "Ally", "status": "resurrected"},
            {"guid": str(other), "name": "Other", "status": "offer_sent"},
        ])
        self.world.casts.run.assert_called_once_with(self.world, spell, None, 15, check_cooldown=True)

    def test_answer_waits_for_alive_and_reports_the_offer(self):
        self.world.resurrect_request_guid = ALLY
        play = self.world.play
        play.death.state.return_value = "dead"
        play._wait.side_effect = lambda *_: setattr(play.death.state, "return_value", "alive")
        with patch.object(party_resurrection, "emit_data") as emit:
            self.raiser.receive_offer(self.world, ALLY, 20484)
            self.raiser.answer(self.world, ["preview=1"], [], {"preview": "1"})
            self.assertEqual(emit.call_args.args[2]["status"], "offer_pending")
            self.world.res_accept.assert_not_called()
            self.raiser.answer(self.world, ["wait=8"], [], {"wait": "8"})
            result = emit.call_args.args[2]
        self.assertEqual(result["status"], "resurrected")
        self.assertEqual(result["offer"]["spell_id"], 20484)
        self.world.res_accept.assert_called_once_with(accept=True)
