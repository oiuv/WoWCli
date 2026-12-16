# Doom

A Demonology Warlock applies Doom in [Metamorphosis](metamorphosis.md).
It replaces Corruption on the spell bar and costs 60 Demonic Fury.

```text
metamorphosis enter
doom @target preview=1
doom @target
metamorphosis leave
doom watch @target wait=18
```

Preview shows your visible Doom aura on the target, range, and estimated
cost. A cast confirms whether the aura was applied or refreshed. Use
`doom @target wait=18` to cast and watch in one step. Use `doom watch`
for an aura you have already applied, including after leaving demon form.

Doom normally ticks every 15 seconds before haste. The observation
reports your Doom ticks and critical hits on the chosen enemy. It records
summon events when the realm sends them and uses unit ownership to identify
your newly visible Wild Imps. Firebolt receipts include the target each
imp actually attacked. Other spells may summon imps during the same
window.

## Live check

On a local build 18414 realm, an ordinary Demonology Warlock applied Doom
for 60 Fury. The aura kept dealing damage after leaving Metamorphosis.
A refresh carried the remaining duration into the new application.

In the isolated test, Perfect Aim made a Doom tick critically hit. The
client confirmed the resulting Wild Imp from its unit ownership and
recorded its Firebolts, including attacks on a nearby enemy other than
the Doom target.
