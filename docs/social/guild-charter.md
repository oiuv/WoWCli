# Guild charters

Start with an unguilded character. Use `nearby 60 kind=unit` to find a guild charter vendor and pass its creature entry as `NPC_ENTRY`.

| Command | Effect |
| --- | --- |
| `guild-charter-quote NPC_ENTRY` | Read the price from the vendor. |
| `guild-charter-buy NPC_ENTRY "GUILD NAME" confirm=1` | Buy a guild charter. Use `replace=1` after the confirmation only if you want to invalidate a previous charter and its signatures. |
| `guild-charter [CHARTER_GUID]` | Read the carried charter's name, signature count, remaining signatures and signers. If you carry several charters, the result lists their GUIDs. |
| `guild-charter-rename "GUILD NAME" [CHARTER_GUID]` | Rename your charter through the realm. |
| `guild-charter-offer PLAYER_OR_GUID [CHARTER_GUID]` | Ask a visible character for a signature. |
| `guild-charter-offers` | Show received offers, their charter owners and their guild names. |
| `guild-charter-sign [CHARTER_GUID]` | Sign an offer you received. Each account can sign the same charter once. |
| `guild-charter-decline [CHARTER_GUID]` | Decline a received offer. |
| `guild-charter-turn-in NPC_ENTRY confirm=1 [CHARTER_GUID]` | Refresh the signature list and turn in the completed charter. The realm creates the guild and adds eligible signers. |

A signer can omit the GUID when there is one offer. The owner's `offer_sent` result confirms the request was sent. The recipient can confirm arrival via `guild_charter_offer`. The owner's `guild_charter_signature_notice` event records a response. Read `guild-charter` for the current signature list and the realm's required count.

All commands emit `guild_charter_result` with a status. A `created` result requires the server's success reply, a guild GUID on the character and removal of the charter from the bags. The usual 18414 charter holds up to four signatures. The configured requirement is shown by `guild-charter`.

## Live check

On an isolated 5.4.8 realm, an ordinary character bought a charter from
Aldwin Laughlin for 1,000 copper. The founder renamed it, and a fresh
invitation showed the new guild name. The realm recorded four signatures
from four other ordinary accounts. A declined offer left the signature
count unchanged, and a repeated signature was rejected. After logout and
login, the founder saw the same four signers and turned in the charter.
The realm created the guild, consumed the charter, and showed all five
accounts in the roster. A test administrator positioned the characters
near the vendor before the playtest.
