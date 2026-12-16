# Ember Tap

Use Ember Tap on a Destruction Warlock to trade one Burning Ember for
self-healing. The normal spell heals immediately. Glyph of Ember Tap
provides a larger heal over ten seconds.

```text
ember-tap preview=1
ember-tap
```

The preview reports current health, the ember balance, and the expected
healing mode before casting. Ember values in the event are in tenths,
so `ember_units_spent: 10` is one Burning Ember.

`cast` contains the realm's reply. `heals` lists healing packets for this
cast and `healing` summarizes effective healing, overhealing and absorbs.
`before` and `after` show the observed health and ember balances. Other
damage, healing, and passive recovery may affect those snapshots. The
status is `no_effective_healing` when the heal packets report zero effective
healing, such as an instant heal at full health.

When the glyph applies a healing aura, `aura` shows the observed effect.
The client waits for its removal and reports `aura_ended`. If the full effect
outlasts the observation window, the result reports `timed_out` and preserves
the ticks already received. Use `timeout=SECONDS` to set the total cast and
observation window. The default is 13 seconds.

## Live check

On a local build 18414 realm, both versions spent one Burning Ember on an
injured Destruction Warlock. The normal spell recorded one immediate heal.
The glyph recorded ten healing ticks over ten seconds, followed by the aura
removal. Effective healing and overhealing were recorded separately.
A cast at full health reported overhealing and zero effective healing.
