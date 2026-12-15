# Demonic Gateway

[All guides](../README.md#travel) · [Travel commands](../travel.md)

A warlock can place a purple gateway at their feet and a green gateway
at a ground point 20 to 70 yards away. Use `location` at the intended
exit to get its coordinates. The realm checks that it can reach
the selected point. The warlock and members of the same party or raid can
use a charged gateway in either direction.

```text
demonic-gateway place X,Y,Z preview=1
demonic-gateway place X,Y,Z
demonic-gateway
demonic-gateway use ENDPOINT_GUID preview=1
demonic-gateway use ENDPOINT_GUID
```

`placed` confirms that both owned endpoints appeared at the expected
positions. `demonic-gateway` lists visible endpoints with their color, owner,
distance and observed charges. `charges: null` means the client has yet
to observe charge information for that endpoint. If you arrive after the
summon, ask the owner for both endpoint GUIDs and use `demonic-gateway use
ENTRY_GUID to=EXIT_GUID`. The realm still checks who may use the gateway.

Stand within 3.5 yards of the endpoint you want to use. The command waits
for a charge if needed. `preview=1` reports readiness without casting or
clicking. Placement and use both accept `timeout=SECONDS`, which defaults
to 20 seconds.

`demonic_gateway_result` reports `arrived` after server movement places
your character at the opposite endpoint and the personal cooldown appears.
`arrival_unconfirmed` means the click was sent without a confirmed landing.
Read `cooldown.remaining_ms` to see when you can use a gateway again.

## Live check

In Goldshire, two ordinary characters verified both directions. The
warlock placed both endpoints and their charges became available.
A party member who logged in after placement entered the green endpoint
with the purple endpoint specified as the exit. The warlock later used
the purple endpoint with the exit identified from the summon event.
The client detected an out-of-party request and the teammate's personal
cooldown before sending either click.
