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

## Craft an item

Run `craft SPELL_ID [count=N]` with a learned recipe that has fixed item products.
`count` is the number of casts. The client checks the bag materials before each
cast and verifies the product increase before continuing. The `craft_result`
event reports the number of confirmed casts and the item quantities added.
If it reports `missing_materials`, gather the listed items and request the remaining
casts. If it reports `unconfirmed`, check the bags before trying again.

## Gather herbs and ore

Learn Herbalism or Mining from a profession trainer. Run
`gather-nearby [RADIUS]` to list visible herbs and veins within 100 yards
by default. Each row includes the node GUID, position, profession, and the
skill rank in the client data. WoWCli uses the realm's game object template
and the extracted 18414 `Lock.dbc` to identify the profession.

Run `gather NODE_GUID` to approach and collect one of those nodes. It
uses a learned gathering spell and confirms the stack quantities added to
the bags. The `gather_result` event includes the selected node and the
loot result. If the route fails, `approach_failed` leaves the session
available for another command. If the result is `loot_pending`, use
`loot-state` to check the window before trying another node.

## Skin a corpse

Learn Skinning from a profession trainer and collect the corpse's ordinary
loot. Use `gather-nearby` to find corpses listed with
`profession: "skinning"`. The realm checks the required skill for each
corpse.

Pass a corpse's GUID to `gather TARGET_GUID` to approach it, skin it,
and confirm the items added to the bags. If the corpse still has ordinary
loot, `gather_result` reports `loot_required`. Use
`loot-open SOURCE_GUID` followed by `loot-all`, then gather the
same corpse. See the [loot guide](loot.md) for individual loot commands.

## Live check

The ordinary character who learned Apprentice First Aid reported rank 1 and
maximum rank 75. The learned recipe list contained Linen Bandage (spell 3275)
with product item 1251 and one required Linen Cloth (item 2589). The current bag
count for Linen Cloth was zero.

A test character attempted Charred Wolf Meat (2538) away from a fire and the
realm rejected it with code 105. After creating a Basic Campfire, the recipe
produced one Charred Wolf Meat (2679) and consumed one Stringy Wolf Meat
(2672). The craft result reported one confirmed cast and one product.

An ordinary level 5 character learned Herbalism and Mining from Lien Farner
in Goldshire. A Peacebloom node yielded three Peacebloom (2447). A Copper Vein
yielded one Copper Ore (2770) and four Rough Stone (2835). The bags contained
the same items after reconnecting. Both professions gained a skill point.

An ordinary level 4 character learned Skinning from Runda in Razor Hill.
The character defeated a Dire Mottled Boar and the first gathering request
reported `loot_required`. After collecting the ordinary loot, the character
skinned the same corpse and gained one Ruined Leather Scraps (2934).
A second attempt found the corpse unavailable. The scrap and Skinning rank 2
were still present after reconnecting.
