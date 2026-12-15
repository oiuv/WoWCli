"""Travel to the Peak of Serenity and confirm the monk's recall landing."""

import math
from time import monotonic

from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


OUTWARD = 126892
RETURN = 126895
MONK = 10
# The realm's spell_target_position entry for the outward teleport.
PEAK = {"map_id": 870, "position": (3810.16, 1790.78, 950.352)}
DEFAULT_TIMEOUT = 25.0
USAGE = "usage: zen-pilgrimage [return] [preview=1] [timeout=SECONDS]"


def _near(landing, expected, yards):
    return (landing["map_id"] == expected["map_id"]
            and math.dist(landing["position"], expected["position"]) <= yards)


class ZenPilgrimage:
    def __init__(self):
        self.departure = None

    def travel(self, world, returning, preview, timeout):
        play, character = world.play, world.char_guid
        destination = self.departure if returning else PEAK
        origin = {"map_id": world.map_id, "position": world.pos}
        effective = RETURN if returning else OUTWARD
        result = {"direction": "return" if returning else "outward", "spell_id": effective,
                  "preview": preview, "from": origin, "expected_destination": destination}

        if play.me() is None or world.pos is None or world.map_id is None or play.pending_worldport is not None:
            return dict(result, status="unavailable")
        if play.char_class != MONK:
            return dict(result, status="not_monk")
        if OUTWARD not in play.known_spells:
            return dict(result, status="spell_not_learned")
        if play.is_dead():
            return dict(result, status="dead")
        if play.on_taxi() or world._mguid() != character:
            return dict(result, status="movement_unavailable")

        replacement = spell_override(world, OUTWARD)
        current_spell = replacement["spell_id"] if replacement else OUTWARD
        result["active_spell_id"] = current_spell
        if returning and (current_spell != RETURN or world.map_id != PEAK["map_id"]):
            return dict(result, status="return_unavailable")
        if not returning and current_spell != OUTWARD:
            return dict(result, status="return_active" if current_spell == RETURN else "unexpected_spell")
        if not returning and _near(origin, PEAK, 10):
            return dict(result, status="already_at_peak")

        cooldown = play.combat.blocking_cooldown(character, spell_id=effective, catalog=world.client_catalog)
        if cooldown:
            return dict(result, status="cooldown", cooldown=cooldown)
        if preview:
            return dict(result, status="ready")

        previous = play.teleport_arrival
        deadline = monotonic() + timeout
        # Both buttons send the learned spell. The aura changes the realm's
        # effective spell on the return leg.
        cast = world.casts.run(world, OUTWARD, None, timeout, check_cooldown=True)
        result["cast"] = cast

        def same_character():
            return world.play is play and world.char_guid == character

        if not same_character():
            return dict(result, status="session_changed")
        if cast["status"] != "executed":
            return dict(result, status=cast["status"])
        if cast["spell_id"] != effective:
            return dict(result, status="unexpected_spell")
        self.departure = None

        def landing():
            current = play.teleport_arrival
            if (current is not None and current is not previous and play.pending_worldport is None
                    and current["map_id"] == world.map_id):
                return current
            return None

        play._wait(lambda: not same_character() or landing() is not None, max(0.0, deadline - monotonic()))
        if not same_character():
            return dict(result, status="session_changed")
        arrival = landing()
        if arrival is None:
            return dict(result, status="arrival_unconfirmed")
        result["arrival"] = arrival
        if destination is None:
            return dict(result, status="return_point_unverified")
        if not _near(arrival, destination, 5 if returning else 10):
            return dict(result, status="unexpected_destination")
        if not returning:
            self.departure = origin
        return dict(result, status="arrived")

    def execute(self, world, args, positional, options):
        if (positional not in ([], ["return"]) or len(args) != len(positional) + len(options)
                or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
            raise ValueError(USAGE)
        timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("zen-pilgrimage timeout must be finite and positive")
        emit_data(world, "zen_pilgrimage_result", self.travel(world, bool(positional), "preview" in options, timeout))
