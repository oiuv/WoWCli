# Mage city travel

[All guides](../README.md#travel) · [Travel commands](../travel.md)

`mage-travel` lists learned city spells and the mage portals visible to the
active character. Each spell includes its destination key, spell ID and
expected landing. Use an ID to distinguish two learned spells with the same
destination name.

```text
mage-travel
mage-travel teleport stormwind preview=1
mage-travel teleport stormwind
mage-travel portal shattrath
mage-travel use PORTAL_GUID
```

A mage can use a learned `teleport` spell to travel alone or use `portal` to
create a gateway for their party or raid. `portal_opened` includes the newly
created portal's GUID. Teammates can also find that GUID with `mage-travel`
and use it while within 5 yards. A mage can enter their own portal.

Add `preview=1` before casting or using a portal to check the destination
and current access. `mage_travel_result` reports `arrived` after a fresh
realm teleport matches the expected landing. Personal teleports and portals
have separate landing data, including the two Shattrath spell variants.
`timeout=SECONDS` covers casting and confirmation and defaults to 25 seconds.

## Live check

An ordinary mage teleported from Goldshire to Stormwind on the same map
and from Stormwind to Shattrath on another map. A party member used a
Stormwind portal in Shattrath and arrived at the expected Stormwind
landing. The client stopped the outside-group attempt before sending it.
The 18 spell pairs were checked against the 18414 skill and spell data
and the realm's portal templates and destination table.
