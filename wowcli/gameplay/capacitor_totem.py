"""Read a Shaman's Capacitor Totem charge and confirmed Static Charge targets."""

import math

from wowcli.gameplay import totems
from wowcli.session import emit_data


SPELL = 108269
DISCHARGE = 118905
GLYPH = 55442
GLYPH_ID = 215
AIR_SLOT = 4
RADIUS_YARDS = 8.0
DEFAULT_WAIT = 6.0
USAGE = "usage: capacitor-totem [place [preview=1] [timeout=SECONDS] [wait=SECONDS]]"


class CapacitorTotem:
    def __init__(self):
        self.totem = None
        self.discharge = None

    def observe_totem(self, row):
        if row["slot"] == AIR_SLOT and row["spell_id"] == SPELL and row != self.totem:
            self.totem = row
            self.discharge = None

    def observe_spell(self, cast):
        if (cast["spell_id"] == DISCHARGE and self.totem is not None
                and cast["caster_guid"] == self.totem["guid"]):
            self.discharge = {key: cast[key] for key in ("spell_id", "server_time_ms", "hits", "misses")}

    def _targets(self, play):
        if self.totem is None:
            return
        source = self.totem["guid"]
        for guid, unit in play.objs.items():
            if unit.kind not in ("unit", "player") or not unit.alive():
                continue
            for aura in play.combat.snapshot(guid)["auras"]:
                if (aura["spell_id"] == DISCHARGE and aura["caster_guid"] == source
                        and aura["remaining_ms"] != 0):
                    yield {"guid": str(guid), "entry": unit.entry, "aura": aura}

    def _state(self, world, targets):
        play = world.play
        if self.totem is None:
            return {"totem": None, "last_totem_guid": None, "phase": "no_totem", "targets": targets,
                    "discharge": None, "charge_remaining_ms": None}
        guid = self.totem["guid"]
        current = play.totems.slots.get(AIR_SLOT)
        active = current is not None and current[1]["guid"] == guid
        activity = play.cast_control.units.get(int(guid))
        remaining = activity.remaining_ms() if activity and activity.spell_id == DISCHARGE else None
        if self.discharge is not None or targets:
            phase = "discharged"
        elif not active:
            phase = "removed"
        elif remaining:
            phase = "charging"
        else:
            phase = "charge_unconfirmed"
        return {"totem": play.totems.describe(world, AIR_SLOT) if active else None,
                "last_totem_guid": guid, "phase": phase, "targets": targets,
                "discharge": self.discharge, "charge_remaining_ms": remaining if phase == "charging" else None}

    def _place(self, world, preview, timeout, wait):
        play, caster, map_id = world.play, world.char_guid, world.map_id
        layout = play.talent_layout
        if layout is not None and layout.active_group is not None:
            glyphed = GLYPH_ID in layout.groups[layout.active_group].glyph_ids
        else:
            auras = play.combat.snapshot(caster)["auras"]
            glyphed = any(aura["spell_id"] == GLYPH and aura["remaining_ms"] != 0 for aura in auras)
        result = play.totems.place(world, SPELL, preview, timeout, 0)
        result["nominal_charge_ms"] = 3000 if glyphed else 5000
        if result["status"] != "placed":
            return result
        if self.totem is None or self.totem["guid"] != result["totem"]["guid"]:
            return dict(result, phase="charge_unconfirmed", targets=[], discharge=None, charge_remaining_ms=None)

        observed = {}
        guid = self.totem["guid"]

        def same_placement():
            return (world.play is play and world.char_guid == caster and world.map_id == map_id
                    and play.pending_worldport is None and self.totem["guid"] == guid)

        def finished():
            if not same_placement():
                return True
            observed.update((row["guid"], row) for row in self._targets(play))
            if self.discharge is not None:
                return set(self.discharge["hits"]) <= observed.keys()
            return False

        if wait:
            play._wait(finished, wait, step=0.05)
        finished()
        if not same_placement():
            return dict(result, status="session_changed")
        state = self._state(world, list(observed.values()))
        return dict(result, **state, placement=result["totem"], slot_current=state["totem"] is not None)

    def execute(self, world, args, positional, options):
        if (positional not in ([], ["place"]) or (not positional and options)
                or len(args) != len(positional) + len(options) or set(options) - {"preview", "timeout", "wait"}
                or options.get("preview", "1") != "1"):
            raise ValueError(USAGE)
        timeout = float(options.get("timeout", totems.DEFAULT_TIMEOUT))
        wait = float(options.get("wait", DEFAULT_WAIT))
        if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(wait) or wait < 0:
            raise ValueError("capacitor-totem timeout must be positive and wait must be nonnegative")
        if positional:
            result = self._place(world, "preview" in options, timeout, wait)
        else:
            result = dict(self._state(world, list(self._targets(world.play))), status="observed")
        emit_data(world, "capacitor_totem", {"action": "place" if positional else "state", "radius_yards": RADIUS_YARDS, **result})
