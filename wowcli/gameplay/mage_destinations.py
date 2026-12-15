"""Learnable mage city spells and their build 18414 realm destinations."""

from typing import NamedTuple


class Landing(NamedTuple):
    map_id: int
    position: tuple[float, float, float]


class Route(NamedTuple):
    key: str
    name: str
    teleport: int
    portal: int
    entry: int
    teleport_landing: Landing
    portal_landing: Landing | None = None

    def landing(self, action):
        return self.portal_landing if action != "teleport" and self.portal_landing else self.teleport_landing


# Learnable spells come from Mage SkillLineAbility 904. Portal entries follow
# the summon effect, and their landings follow the gameobject_template spell
# through its trigger to spell_target_position on the 18414 realm.
ROUTES = (
    Route("stormwind", "Stormwind", 3561, 10059, 176296, Landing(0, (-8998.14, 861.254, 29.6206))),
    Route("ironforge", "Ironforge", 3562, 11416, 176497, Landing(0, (-4613.62, -915.38, 501.062))),
    Route("undercity", "Undercity", 3563, 11418, 176501, Landing(0, (1773.47, 61.121, -46.3207))),
    Route("darnassus", "Darnassus", 3565, 11419, 176498, Landing(1, (9660.81, 2513.64, 1331.66))),
    Route("thunder-bluff", "Thunder Bluff", 3566, 11420, 176500, Landing(1, (-964.98, 283.433, 111.187))),
    Route("orgrimmar", "Orgrimmar", 3567, 11417, 176499, Landing(1, (1776.5, -4338.8, -7.50874))),
    Route("exodar", "Exodar", 32271, 32266, 182351, Landing(530, (-4029.93, -11572.2, -138.296))),
    Route("silvermoon", "Silvermoon", 32272, 32267, 182352, Landing(530, (9998.49, -7106.78, 47.7055))),
    Route("shattrath", "Shattrath", 33690, 33691, 183384,
          Landing(530, (-1800.75, 5408.09, -12.4274)), Landing(530, (-1902.49, 5442.86, -12.428))),
    Route("shattrath", "Shattrath", 35715, 35717, 184594,
          Landing(530, (-1904.76, 5443.43, -12.4272)), Landing(530, (-1824.86, 5416.85, -12.427))),
    Route("stonard", "Stonard", 49358, 49361, 189994, Landing(0, (-10442.0, -3291.46, 20.179))),
    Route("theramore", "Theramore", 49359, 49360, 189993, Landing(1, (-3730.72, -4422.21, 30.4836))),
    Route("dalaran", "Dalaran", 53140, 53142, 191164, Landing(571, (5807.75, 588.24, 661.93))),
    Route("tol-barad", "Tol Barad", 88342, 88345, 206615,
          Landing(732, (-344.6, 1043.8, 21.5)), Landing(732, (-369.208, 1058.73, 21.7719))),
    Route("tol-barad", "Tol Barad", 88344, 88346, 206616,
          Landing(732, (-601.4, 1382.03, 21.9)), Landing(732, (-603.724, 1387.67, 21.5383))),
    Route("ancient-dalaran", "Ancient Dalaran", 120145, 120146, 211835, Landing(0, (303.22, 347.21, 125.53))),
    Route("shrine-of-seven-stars", "Shrine of Seven Stars", 132621, 132620, 216057,
          Landing(870, (821.5, 253.2, 503.919))),
    Route("shrine-of-two-moons", "Shrine of Two Moons", 132627, 132626, 216058,
          Landing(870, (1678.73, 931.493, 471.5))),
)

PORTAL_ENTRIES = {route.entry: route for route in ROUTES}
