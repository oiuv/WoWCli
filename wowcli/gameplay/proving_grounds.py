"""Native preparation, wave and first-clear receipts for Proving Grounds."""

from time import monotonic

from wowcli.session import emit_data


MAP_ID = 1148
MEDALS = {1: "bronze", 2: "silver", 3: "gold", 4: "endless"}
_ACHIEVEMENTS = frozenset((8486, 8487, 8488, 8491, 8492, 8493, 8496, 8497, 8498,
                           8501, 8502, 8503, 8504, 8505, 8506, 8507, 8508, 8509))


class ProvingGrounds:
    def __init__(self):
        self.reset()

    def reset(self):
        self.phase = "ready"
        self.preparation = None
        self.wave = None
        self.deadline = None
        self.achievements_before = frozenset()
        self.last_attempt = None

    def _result(self, world):
        new_ids = sorted(_ACHIEVEMENTS.intersection(world.achievements.completed) - self.achievements_before)
        return {"status": "completed" if new_ids else "ended", "last_wave": self.wave,
                "new_achievement_ids": new_ids}

    def _begin(self, world):
        if self.phase == "ended":
            self.last_attempt = self._result(world)
        self.achievements_before = _ACHIEVEMENTS.intersection(world.achievements.completed)
        self.preparation = self.wave = None

    def observe_preparation(self, world, timer):
        if self.phase != "preparing":
            self._begin(world)
        self.phase = "preparing"
        self.preparation = {"duration_ms": timer["duration_ms"]}
        self.deadline = monotonic() + timer["remaining_ms"] / 1000
        emit_data(world, "proving_grounds_preparation", dict(timer, map_id=MAP_ID))

    def observe_state(self, world, state):
        if state["wave"] > 0:
            if self.phase not in ("preparing", "wave"):
                self._begin(world)
            self.phase = "wave"
            self.preparation = None
            self.wave = {"number": state["wave"], "maximum": state["max_wave"] or None,
                         "medal": MEDALS.get(state["medal"]), "duration_ms": state["timer"] * 1000}
            self.deadline = monotonic() + state["timer"]
        elif state["stage"] == 0 and self.phase in ("preparing", "wave"):
            self.phase = "ended"
            self.deadline = None

    def snapshot(self, world):
        result = {"status": self.phase, "preparation": None, "wave": None,
                  "last_attempt": self.last_attempt}
        if self.phase in ("preparing", "wave"):
            remaining = max(0, round((self.deadline - monotonic()) * 1000))
            if self.phase == "preparing":
                result["preparation"] = dict(self.preparation, remaining_ms=remaining)
            else:
                result["wave"] = dict(self.wave, remaining_ms=remaining)
        elif self.phase == "ended":
            result["last_attempt"] = self._result(world)
            result["status"] = result["last_attempt"]["status"]
        return result
