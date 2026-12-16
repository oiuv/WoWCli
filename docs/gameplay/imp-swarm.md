# Imp Swarm

Learn the Glyph of Imp Swarm and equip it in your Demonology specialization.
Imp Swarm summons four Wild Imps to attack a hostile target.

```text
imp-swarm status
imp-swarm @target preview=1
imp-swarm @target
```

Status shows the glyph, the learned spell, visible imps, and the Disrupted
Nether and Demonic Calling auras. Disrupted Nether temporarily suspends the
passive source of Wild Imps.

Preview reports any observed cooldown. An estimated timer uses the base
cooldown and can differ from the realm's haste-adjusted timing. The realm
decides whether the spell is ready when you cast it.

The cast confirms newly observed owned imps. Its five-second follow-up
window collects their Firebolts and each attack's actual target. Set
`wait=SECONDS` for a longer observation or `wait=0` to return after checking the initial
summon.

## Live check

On a local build 18414 realm, applying the glyph taught an ordinary
Demonology Warlock Imp Swarm. A cast produced four new owned Wild Imps.
All four landed Fel Firebolts during the observation window. The realm
also applied Disrupted Nether and rejected an immediate recast.
