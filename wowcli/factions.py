"""Playable race to faction mapping for build 18414."""

FACTION_BY_RACE = {
    **dict.fromkeys((1, 3, 4, 7, 11, 22, 25), "alliance"),
    **dict.fromkeys((2, 5, 6, 8, 9, 10, 26), "horde"),
}
