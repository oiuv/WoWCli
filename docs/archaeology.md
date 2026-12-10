# Archaeology

Learn Archaeology and Survey from a trainer. Use the matching 18414
`ResearchSite.dbc`, `QuestPOIPoint.dbc`, `ResearchProject.dbc`,
`ResearchBranch.dbc`, and `SpellEffect.dbc` in the active client data
directory. Use `professions` to check your skill.

| Command | Result |
|---|---|
| `archaeology-state` | Active digsites, map IDs, boundaries, observed dig progress, research projects and fragment balances. |
| `archaeology-survey` | Survey at the character's current position. Reports a direction indicator or an uncovered find. |
| `archaeology-loot` | Collect the find from the last successful Survey. Reports fragments from the wallet and any items. |
| `archaeology-solve PROJECT_ID [keystones=N]` | Restore an active project using fragments and optionally the branch's keystones. |
| `archaeology-history` | Request the realm's research history, including completion counts and the original completion times. |

Walk to an active digsite. Use `archaeology-state` to verify it is current.
A survey indicator gives its position, color, the distance band from the character, and
`bearing_radians`. Navigate using that bearing and survey again. Use
`archaeology-loot` when the result is `find`.

Use `archaeology-state` to choose a project and check its requirements.
The solve result is `solved` when the completion reply, fragment change,
keystone consumption, and any expected artifact in the bags agree.
After solving, the realm chooses the next project. Check
`archaeology-history` for the completion record.

## Live check

Two ordinary characters used an isolated 5.4.8 realm with preloaded
Archaeology skill, a known project and starting materials. At Ironband's
Excavation Site, a character followed a green indicator, uncovered a find,
and collected seven Dwarf Archaeology Fragments. The same character restored
a Pewter Drinking Cup for 35 fragments. The second restored the same project
for 23 fragments and one Dwarf Rune Stone. The cups and research histories
were present after fresh logins.
