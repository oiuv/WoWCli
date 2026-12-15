# Divine Shield

Use this command on a Paladin to cast Divine Shield on yourself.

    divine-shield preview=1
    divine-shield
    divine-shield wait=6

Preview sends no cast request. It reports `forbearance` if that aura is
already active, otherwise it checks the observed cooldown. The cast
returns `applied` after both the shield and Forbearance arrive.
`forbearance_unconfirmed` means the shield arrived but the lockout
was not confirmed before the cast timeout. `harmful_auras_removed`
lists harmful effects that disappeared during the cast before their
expected expiration.

Set `wait` to watch for incoming IMMUNE combat events while the
confirmed shield is active. If no matching event arrives,
`immunity_observation.status` is `unconfirmed`.

Use `aura-cancel 642` to remove the shield early. Forbearance remains
and can still block Divine Shield, Hand of Protection, and Lay on Hands.
