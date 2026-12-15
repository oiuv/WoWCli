import unittest
from types import SimpleNamespace

from wowcli.gameplay import lightwell


class LightwellClickTests(unittest.TestCase):
    def click(self, refresh):
        caster, owner, well = 1, 2, 3
        old = {"spell_id": 7001, "caster_guid": str(owner), "remaining_ms": None, "stacks_or_charges": 0}
        charge = {"spell_id": 59907, "caster_guid": str(well), "remaining_ms": None, "stacks_or_charges": 15}
        slots = {caster: {0: (11, old)}, well: {0: (10, charge)}}
        unit = SimpleNamespace(guid=well, kind="unit", entry=31897, u64=lambda field: owner,
                               alive=lambda: True, position=lambda: (1, 0, 0), combat_reach=1)
        me = SimpleNamespace(combat_reach=1)
        log = SimpleNamespace(sequence=4, started=10, events=[])
        sent = []

        def wait(check, timeout, step):
            log.events.append({"sequence": 5, "time_ms": 2100, "type": "heal", "spell_id": 7001,
                               "source_guid": str(owner), "target_guid": str(caster),
                               "effective_amount": 120, "absorbed": 0, "overheal": 0})
            check()
            if refresh:
                slots[caster] = {1: (13, old)}
                log.events.append(dict(log.events[-1], sequence=6, time_ms=3300))
                check()

        play = SimpleNamespace(objs={well: unit}, combat=SimpleNamespace(auras=slots),
                               _wait=wait, me=lambda: me)
        world = SimpleNamespace(play=play, char_guid=caster, char_name="Receiver", pos=(0, 0, 0), combat_log=log,
                                party=SimpleNamespace(group={"members": [{"guid": str(owner)}]}),
                                check_action_budget=lambda: None, spellclick=sent.append)
        result = lightwell._click(world, {"request_sent": False}, well, False, 7, (0, 1), lambda: True)
        self.assertEqual(sent, [well])
        return result

    def test_existing_hot_cannot_confirm_a_new_click(self):
        result = self.click(refresh=False)
        self.assertEqual(result["status"], "unconfirmed")
        self.assertEqual(result["heals"], [])

    def test_new_aura_excludes_ticks_from_before_application(self):
        result = self.click(refresh=True)
        self.assertEqual(result["status"], "healing_observed")
        self.assertEqual([event["sequence"] for event in result["heals"]], [6])
