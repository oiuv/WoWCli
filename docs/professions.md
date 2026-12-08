# Professions

Run `professions` in an interactive player session to see learned primary and
secondary professions. Each entry contains the live skill ID, tier, rank, and
maximum rank. Names and categories come from `SkillLine.dbc`.

Run `profession-recipes SKILL_ID` with one of those skill IDs to see the
character`s learned item-creation and enchanting recipes. Each recipe has a spell
ID, name, minimum skill rank, item materials with current bag counts, and fixed
product item IDs where available. Recipe data comes from the extracted 18414
tables. Server conditions and modifiers can affect whether a recipe can be
crafted or how many items it produces.

## Live check

The ordinary character who learned Apprentice First Aid reported rank 1 and
maximum rank 75. The learned recipe list contained Linen Bandage (spell 3275)
with product item 1251 and one required Linen Cloth (item 2589). The current bag
count for Linen Cloth was zero.
